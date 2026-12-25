"""Use case: AI summary of the reports in one province / district (safety page, app/ai/area_summary.py).

Asked for by a person; made on the AI worker. Rests on the same events the safety page lists for the area
(services/safety.area_summary), so every sentence can be checked against the list. A row per run; the latest
finished one is shown and marked outdated when the listed events change.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import area_summary as ai
from app.ai.providers import LLMError, LLMProvider, ProviderUnavailableError
from app.models import AIModel, AIProcessingLog, AreaSummary, Category
from app.services import relations, safety
from app.services.titles import default_model

log = logging.getLogger(__name__)
DAYS = 90  # the safety page lists the events of the last 90 days
PENDING = ("queued", "running")
STALE = timedelta(minutes=15)  # a queued/running row older than this is treated as lost
PERSON_SHARE = 1.0
VERIFICATION = {  # app/domain/enums.py VerificationStatus -> words the prompt explains
    "unverified": "unverified",
    "single_source": "single source",
    "multiple_sources": "multiple sources",
    "primary_source_supported": "official source",
    "human_reviewed": "reviewed by an analyst",
    "disputed": "disputed",
    "retracted": "retracted",
}


class AreaSummaryError(ValueError):
    pass


# ---------------- evidence ----------------
def evidence(db: Session, area_id: int, days: int = DAYS) -> tuple[str, list[dict]] | None:
    """(area label, numbered evidence) or None for an unknown area. No coordinates: names and headlines only."""
    s = safety.area_summary(db, area_id, days)
    if s is None:
        return None
    names = dict(db.execute(select(Category.slug, Category.name_tr)).all())
    w = s["windows"][str(days)] if str(days) in s["windows"] else {"total": 0, "safety": 0, "by_category": {}}
    kinds = ", ".join(f"{names.get(k, k)} {n}" for k, n in sorted(w["by_category"].items(), key=lambda x: -x[1]))
    items = [
        {
            "n": "C",
            "text": f"son {days} gün: {w['total']} olay bildirildi, {w['safety']} tanesi güvenlikle ilgili"
            + (f"; türlere göre: {kinds}" if kinds else ""),
            "event_id": None,
        }
    ]
    for i, e in enumerate(s["events"], 1):
        status = e["verification_status"].split(".")[-1].lower()
        items.append(
            {
                "n": f"E{i}",
                "text": " · ".join(
                    x
                    for x in (
                        e["date"] or "tarih yok",
                        names.get(e["category"], e["category"] or "tür yok"),
                        e["place_name"],
                        e["title_tr"] or e["title"],
                        VERIFICATION.get(status, status),
                    )
                    if x
                ),
                "event_id": e["id"],
            }
        )
    a = s["area"]
    label = ", ".join(x for x in (a["name"], (a["parent"] or {}).get("name"), a["country_iso2"]) if x)
    return label, items


def _hash(items: list[dict]) -> str:
    return hashlib.sha256(
        json.dumps([ai.AREA_SUMMARY_VERSION, [e["text"] for e in items]], ensure_ascii=False).encode()
    ).hexdigest()


# ---------------- making ----------------
def _rows(area_id: int, days: int):
    return (
        select(AreaSummary)
        .where(AreaSummary.area_id == area_id, AreaSummary.days == days)
        .order_by(AreaSummary.created_at.desc())
    )


def request(db: Session, area_id: int, user_id: uuid.UUID | None, days: int = DAYS) -> AreaSummary:
    open_one = db.scalar(_rows(area_id, days).where(AreaSummary.status.in_(PENDING)).limit(1))
    if open_one and open_one.created_at > datetime.now(UTC) - STALE:
        return open_one
    row = AreaSummary(area_id=area_id, days=days, status="queued", requested_by=user_id)
    db.add(row)
    db.commit()
    return row


def make(
    db: Session,
    row: AreaSummary,
    providers_factory: Callable[[Session], list[tuple[AIModel, LLMProvider]]],
    share: float = PERSON_SHARE,
) -> str:
    got = evidence(db, row.area_id, row.days)
    row.status = "running"
    error = None
    chosen = None
    label, items = got if got else ("", [])
    if got is None:
        error = "unknown_area"
    else:
        row.evidence, row.evidence_hash, row.prompt_version = items, _hash(items), ai.AREA_SUMMARY_VERSION
        chosen = default_model(providers_factory(db))
        if len(items) < 2:
            error = "no_events"
        elif chosen is None:
            active = select(AIModel).where(AIModel.purpose == "chat", AIModel.is_default, AIModel.is_active)
            error = "daily_limit" if db.scalar(active) else "no_model"
        elif not relations.share_left(db, chosen[0], share):
            error = "daily_limit"
    row_id = row.id
    db.commit()  # no transaction stays open during the model call
    if error is None and chosen is not None:
        model, provider = chosen
        kept, resp, refused = [], None, None
        for attempt in (1, 2):
            try:
                resp, parsed, bad = ai.ask(provider, label, items, refused)
            except ProviderUnavailableError:
                error = "model_unreachable"
                break
            except LLMError as exc:
                log.warning("area summary %s: %s", row_id, exc)
                error = "model_error"
                break
            dropped: list[dict] = []
            if parsed:
                kept, dropped = ai.check(parsed, items)
            db.add(
                AIProcessingLog(
                    ai_model_id=model.id,
                    model_version=resp.model,
                    task="area_summary",
                    prompt_version=ai.AREA_SUMMARY_VERSION,
                    attempt=attempt,
                    status="invalid_json" if bad else "ok",
                    validation_errors={"error": bad} if bad else None,
                    **({"unsupported_fields": dropped} if dropped else {}),
                    input_tokens=resp.input_tokens,
                    output_tokens=resp.output_tokens,
                    latency_ms=resp.latency_ms,
                )
            )
            db.commit()
            if kept:
                break
            refused = bad or "; ".join(sorted({d["reason"] for d in dropped})) or "no sentence"
        if kept:
            row = db.get(AreaSummary, row_id)
            row.content, row.model_version = {"sentences": kept}, resp.model
        elif error is None:
            error = "unsupported_answer"
    row = db.get(AreaSummary, row_id)
    row.status, row.error, row.finished_at = ("failed" if error else "done"), error, datetime.now(UTC)
    db.commit()
    return row.status


# ---------------- reading ----------------
def item(r: AreaSummary) -> dict:
    ids = {e["n"]: e.get("event_id") for e in (r.evidence or [])}
    return {
        "id": str(r.id),
        "area_id": r.area_id,
        "days": r.days,
        "sentences": [
            {"text": s["text"], "refs": s["refs"], "event_ids": [ids[x] for x in s["refs"] if ids.get(x)]}
            for s in (r.content or {}).get("sentences", [])
        ],
        "model_version": r.model_version,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def read(db: Session, area_id: int, days: int = DAYS) -> dict:
    """The latest finished summary, and whether a newer one is being made or failed."""
    newest = db.scalar(_rows(area_id, days).limit(1))
    done = db.scalar(_rows(area_id, days).where(AreaSummary.status == "done").limit(1))
    stale = newest is not None and newest.created_at < datetime.now(UTC) - STALE
    outdated = False
    if done:
        got = evidence(db, area_id, days)
        outdated = bool(got and done.evidence_hash != _hash(got[1]))
    return {
        "pending": bool(newest and newest.status in PENDING and not stale),
        "error": newest.error if newest and newest.status == "failed" else None,
        "summary": item(done) if done else None,
        "outdated": outdated,
    }
