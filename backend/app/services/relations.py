"""Use case: acts between states per report, and the topics they form for a country or a country pair."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.ai import relations as ai
from app.ai.providers import LLMError, LLMProvider, LLMResponse, ProviderUnavailableError
from app.domain.enums import DataOrigin
from app.domain.relations import Act, group_topics, system_keys
from app.models import (
    AIModel,
    AIProcessingLog,
    Category,
    Country,
    DocumentRelation,
    Event,
    EventEmbedding,
    EventSource,
    ProcessedDocument,
    Source,
)
from app.services.titles import default_model

log = logging.getLogger(__name__)
FAILED = f"{ai.RELATIONS_VERSION}:failed"
DAILY_SHARE = 0.8  # of the model's daily limit; the rest stays free for new reports
# Same matter reported twice: cosine distance of the event embeddings.
SAME_TOPIC_DISTANCE = 0.25
_FIRST = ("defense_agreements", "military_exercises", "alliances", "defense_industry", "diplomacy", "sanctions")


def _waiting():
    return (
        select(ProcessedDocument.id, func.min(case((Category.slug.in_(_FIRST), 0), else_=1)).label("later"))
        .join(EventSource, EventSource.processed_document_id == ProcessedDocument.id)
        .join(Event, Event.id == EventSource.event_id)
        .outerjoin(Category, Category.id == Event.category_id)
        .where(
            ProcessedDocument.relations_version.is_(None),
            Event.merged_into_id.is_(None),
            Event.hidden_at.is_(None),
            Event.data_origin != DataOrigin.DEMO,
        )
        .group_by(ProcessedDocument.id)
    )


def waiting(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(_waiting().subquery())) or 0


def _share_left(db: Session, model: AIModel) -> bool:
    if not model.daily_limit:
        return True
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    used = db.scalar(
        select(func.count()).where(AIProcessingLog.ai_model_id == model.id, AIProcessingLog.created_at >= today)
    )
    return (used or 0) < model.daily_limit * DAILY_SHARE


def _log(db: Session, model: AIModel, resp: LLMResponse, pd_id, attempt: int, dropped: list, error: str | None) -> None:
    db.add(
        AIProcessingLog(
            processed_document_id=pd_id,
            ai_model_id=model.id,
            model_version=resp.model,
            task="relations",
            prompt_version=ai.RELATIONS_VERSION,
            attempt=attempt,
            status="invalid_json" if error else "ok",
            validation_errors={"error": error} if error else None,
            **({"unsupported_fields": dropped} if dropped else {}),
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            latency_ms=resp.latency_ms,
        )
    )


def refresh(
    db: Session,
    providers_factory: Callable[[Session], list[tuple[AIModel, LLMProvider]]],
    limit: int = 20,
    pause: float = 0.0,
) -> dict:
    out = {"reports": 0, "relations": 0, "dropped": 0, "failed": 0, "stopped": None}
    q = _waiting().subquery()
    ids = db.scalars(
        select(ProcessedDocument.id)
        .join(q, q.c.id == ProcessedDocument.id)
        .order_by(q.c.later, ProcessedDocument.created_at.desc())
        .limit(limit)
    ).all()
    countries = set(db.scalars(select(Country.iso2)))
    for n, pd_id in enumerate(ids):
        chosen = default_model(providers_factory(db))
        if chosen is None or not _share_left(db, chosen[0]):
            out["stopped"] = "no default model" if chosen is None else "daily share used"
            break
        model, provider = chosen
        pd = db.get(ProcessedDocument, pd_id)
        text, published, language = pd.clean_text, pd.raw_document.published_at, pd.language
        db.commit()  # no transaction stays open during the model call
        attempt = 1
        if n and pause:
            time.sleep(pause)
        try:
            day = published.date().isoformat() if published else None
            resp, parsed, error = ai.extract(provider, text, day, language)
            kept, dropped = ai.check(parsed, text, countries) if parsed else ([], [])
            if any(d["reason"] == ai.NO_QUOTE for d in dropped):  # often translated instead of copied
                _log(db, model, resp, pd_id, 1, dropped, None)
                first, attempt = (kept, dropped), 2
                resp, parsed, error = ai.extract(provider, text, day, language, again=resp.text)
                kept, dropped = ai.check(parsed, text, countries) if parsed else first
                parsed = parsed or ai.ActsOut(acts=[])  # the first answer was valid
        except ProviderUnavailableError as exc:
            out["stopped"] = str(exc)[:200]
            break
        except LLMError as exc:  # e.g. HTTP 400 for this report only
            log.warning("relations of %s failed: %s", pd_id, exc)
            db.get(ProcessedDocument, pd_id).relations_version = FAILED
            out["failed"] += 1
            db.commit()
            continue
        pd = db.get(ProcessedDocument, pd_id, with_for_update={"of": ProcessedDocument}, populate_existing=True)
        if pd.relations_version is None and pd.clean_text == text:
            for i, r in enumerate(kept):
                db.add(DocumentRelation(processed_document_id=pd_id, position=i, model_version=resp.model, **r))
            pd.relations_version = ai.RELATIONS_VERSION if parsed else FAILED
            out["reports"] += 1
            out["relations"] += len(kept)
            out["dropped"] += len(dropped)
            out["failed"] += parsed is None
        _log(db, model, resp, pd_id, attempt, dropped, error)
        db.commit()
    return out


# ---------------- reading ----------------
def topics(db: Session, code: str, partner: str | None = None, include_demo: bool = False) -> dict:
    """Acts of one country (optionally with one partner), grouped so that one matter counts once."""
    out = [
        {"partner": next(c for c in pair if c != code), **topic}
        for pair, topic in all_topics(db, code, include_demo, partner)
    ]
    out.sort(key=lambda t: (t["last"] or "", t["reports"]), reverse=True)
    n = sum(len(t["acts"]) for t in out)
    return {"country": code, "partner": partner, "topics": out, "acts": n, "reports_waiting": waiting(db)}


def all_topics(
    db: Session, code: str | None = None, include_demo: bool = False, partner: str | None = None
) -> list[tuple[tuple[str, str], dict]]:
    """(pair, topic) of every pair, of one country, or of one country with one partner."""
    r = DocumentRelation
    stmt = (
        select(r, Event, EventSource.url, Source.name, EventSource.published_at)
        .join(EventSource, EventSource.processed_document_id == r.processed_document_id)
        .join(Event, Event.id == EventSource.event_id)
        .outerjoin(Source, Source.id == EventSource.source_id)
        .where(Event.merged_into_id.is_(None), Event.hidden_at.is_(None))
        .order_by(EventSource.published_at.desc().nulls_last(), r.position)
        .limit(5000)
    )
    if code:
        stmt = stmt.where(or_(r.actor_a == code, r.actor_b == code))
    if partner:
        stmt = stmt.where(or_(r.actor_a == partner, r.actor_b == partner))
    if not include_demo:
        stmt = stmt.where(Event.data_origin != DataOrigin.DEMO)
    rows = {str(rel.id): (rel, ev, url, src, pub) for rel, ev, url, src, pub in db.execute(stmt)}
    acts = [
        Act(
            id=k,
            event_id=str(ev.id),
            pair=tuple(sorted((rel.actor_a, rel.actor_b))),
            type=rel.relation_type,
            day=_day(ev, pub),
            keys=system_keys(rel.system, rel.quote),
        )
        for k, (rel, ev, _, _, pub) in rows.items()
    ]
    groups = group_topics(acts, _similar(db, {ev.id for _, ev, _, _, _ in rows.values()}))
    out = []
    for g in groups:
        items = [_item(*rows[a.id], a.day) for a in g]
        days = [a.day for a in g if a.day]
        topic = {
            "types": sorted({a.type for a in g}),
            "systems": sorted({i["system"] for i in items if i["system"]}),
            "reports": len({i["url"] or i["event_id"] for i in items}),
            "events": len({a.event_id for a in g}),
            "sources": len({i["source"] for i in items if i["source"]}),
            "first": min(days).isoformat() if days else None,
            "last": max(days).isoformat() if days else None,
            "acts": items,
        }
        out.append((g[0].pair, topic))
    return out


def _day(ev: Event, published: datetime | None):
    """The event day when the report names one; a year or month alone is stored as its first day, so it is not used."""
    if ev.event_date and ev.event_date_precision == "day":
        return ev.event_date
    return published.date() if published else None


def _item(rel: DocumentRelation, ev: Event, url, source, published, day) -> dict:
    return {
        "id": str(rel.id),
        "a": rel.actor_a,
        "b": rel.actor_b,
        "type": rel.relation_type,
        "stage": rel.stage,
        "basis": rel.basis,
        "claimed_by": rel.claimed_by,
        "system": rel.system,
        "summary_tr": rel.summary_tr,
        "quote": rel.quote,
        "date": day.isoformat() if day else None,
        "event_id": str(ev.id),
        "title": ev.title,
        "title_tr": ev.title_tr,
        "title_en": ev.title_en,
        "url": url,
        "source": source,
        "model_version": rel.model_version,
    }


def _similar(db: Session, event_ids: set) -> set[tuple[str, str]]:
    if len(event_ids) < 2:
        return set()
    x, y = aliased(EventEmbedding), aliased(EventEmbedding)
    rows = db.execute(
        select(x.event_id, y.event_id).where(
            x.event_id.in_(event_ids),
            y.event_id.in_(event_ids),
            x.event_id < y.event_id,
            x.model == y.model,
            x.embedding.cosine_distance(y.embedding) <= SAME_TOPIC_DISTANCE,
        )
    )
    return {tuple(sorted((str(a), str(b)))) for a, b in rows}
