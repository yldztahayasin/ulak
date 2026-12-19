"""Use case: AI assessment of how two countries may act, from their present acts and past records.

Every run is a new row; old ones stay, so that an expectation can later be compared with what happened.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import assessments as ai
from app.ai.providers import LLMError, LLMProvider, ProviderUnavailableError
from app.domain.history import JME_RU
from app.models import AIModel, AIProcessingLog, Country, CountryAssessment
from app.services import history, relations
from app.services.titles import default_model

log = logging.getLogger(__name__)
DATASET_TR = {"agreement": "savunma anlaşması", "exercise": "ortak tatbikat (en çok 5 ülke)"}
STAGE_NOTE = {"denied": "denied", "statement_only": "statement only", "proposed": "proposed", "negotiating": "in talks"}
PAIR_ACTS, SIDE_ACTS, PER_TOPIC = 18, 8, 4
PERSON_SHARE = 1.0  # a person asked for it
AUTO_SHARE = 0.9
PENDING = ("queued", "running")


# ---------------- evidence ----------------
def _act_text(a: dict) -> str:
    said = a["summary_tr"] or a["quote"]
    notes = [a["date"], f"{a['a']}→{a['b']}", a["type"], STAGE_NOTE.get(a["stage"]), a["system"]]
    if a["claimed_by"]:
        notes.append(f"claimed by {a['claimed_by']}")
    notes.append(f"source: {a['source'] or 'uploaded document'}")
    return f"{said} [{'; '.join(str(x) for x in notes if x)}]"


def _act(n: str, a: dict, sources: int) -> dict:
    keys = ("date", "source", "url", "event_id", "quote", "claimed_by", "stage")
    return {
        "n": n,
        "text": _act_text(a),
        "said": a["summary_tr"] or a["title"],
        "sources": sources,
        **{k: a[k] for k in keys},
    }


def evidence(db: Session, a: str, b: str) -> tuple[list[dict], int]:
    """(numbered evidence, number of news sources about the pair itself)"""
    since = (datetime.now(UTC).date() - relations.PRESENT).isoformat()
    own = [t for t in relations.topics(db, a, b)["topics"] if (t["last"] or "") >= since]
    own.sort(key=lambda t: (t["sources"], t["last"]), reverse=True)
    out: list[dict] = []
    for topic in own:
        seen: set = set()
        for act in topic["acts"]:
            # reports repeat each other: one act per kind and stage, and the denial or claim next to it
            key = (act["a"], act["type"], act["stage"], bool(act["claimed_by"]))
            if key in seen or len(seen) >= PER_TOPIC or len(out) >= PAIR_ACTS:
                continue
            seen.add(key)
            out.append(_act(f"G{len(out) + 1}", act, topic["sources"]))
    sources = len({act["source"] for t in own for act in t["acts"] if act["source"]})

    side = []
    for me, other in ((a, b), (b, a)):
        rest = [t for t in relations.topics(db, me)["topics"] if t["partner"] != other and (t["last"] or "") >= since]
        rest.sort(key=lambda t: (t["sources"], t["last"]), reverse=True)
        side += rest[: SIDE_ACTS // 2]
    out += [_act(f"B{i}", t["acts"][0], t["sources"]) for i, t in enumerate(side, 1)]

    past = history.past(db, a, b, limit=10_000)
    n = 0
    for d in past["datasets"]:
        records = [r for r in past["records"] if r["dataset"] == d["key"]]
        if d["key"] == JME_RU and "RU" not in (a, b):
            continue  # it lists only exercises with Russia: "none recorded" would be false for other pairs
        for text in _past_lines(d, records):
            n += 1
            out.append({"n": f"P{n}", "text": text, "said": text, "source": d["name"], "url": d["url"]})
    return out, sources


def _past_lines(d: dict, records: list[dict]) -> list[str]:
    covers = f"veri {d['from']}–{d['to']}"
    if d["kind"] == "document_act":
        return [f"{r['year']}: {r['title'] or r['quote']} [uploaded document: {r['document']}]" for r in records[:6]]
    if d["kind"] == "arms_sale_notice":
        return [
            f"{r['day']}: ABD'den satış bildirimi: {r['title'] or 'konu yok'}"
            + (f", en çok {round(r['value_usd'] / 1e6)} milyon dolar" if r["value_usd"] else "")
            + " [teslimat değildir]"
            for r in records[:6]
        ]
    if not records:
        return [f"Kayıtlı {DATASET_TR[d['kind']]} yok [{covers}]"]
    years = Counter(r["year"] for r in records)
    shown = ", ".join(f"{y}: {k}" for y, k in sorted(years.items())[-12:])
    return [f"{len(records)} {DATASET_TR[d['kind']]}; yıllara göre (son yıllar): {shown} [{covers}]"]


def _hash(items: list[dict]) -> str:
    """Changes when the present acts change, not when a past dataset grows."""
    body = [e["text"] for e in items if not e["n"].startswith("P")]
    return hashlib.sha256(json.dumps([ai.ASSESSMENT_VERSION, body], ensure_ascii=False).encode()).hexdigest()


# ---------------- making ----------------
def request(db: Session, a: str, b: str, user_id: uuid.UUID | None) -> CountryAssessment:
    a, b = sorted((a, b))
    open_one = db.scalar(_rows(a, b).where(CountryAssessment.status.in_(PENDING)).limit(1))
    if open_one and open_one.created_at > datetime.now(UTC) - timedelta(minutes=15):
        return open_one
    row = CountryAssessment(country_a=a, country_b=b, status="queued", requested_by=user_id)
    db.add(row)
    db.commit()
    return row


def make(
    db: Session,
    row: CountryAssessment,
    providers_factory: Callable[[Session], list[tuple[AIModel, LLMProvider]]],
    share: float = PERSON_SHARE,
) -> str:
    a, b = row.country_a, row.country_b
    items, sources = evidence(db, a, b)
    row.evidence, row.evidence_hash, row.prompt_version = items, _hash(items), ai.ASSESSMENT_VERSION
    row.status = "running"
    pair = [{"iso2": c, "name": db.get(Country, c).name_tr} for c in (a, b)]
    chosen = default_model(providers_factory(db))
    error = None
    if not any(e["n"].startswith("G") for e in items):
        error = "no_present_acts"
    elif chosen is None:
        # a model over its daily limit is not offered by chat_providers
        active = select(AIModel).where(AIModel.purpose == "chat", AIModel.is_default, AIModel.is_active)
        error = "daily_limit" if db.scalar(active) else "no_model"
    elif not relations.share_left(db, chosen[0], share):
        error = "daily_limit"
    row_id = row.id
    db.commit()  # no transaction stays open during the model call
    if error is None:
        model, provider = chosen
        content, dropped, resp, refused = None, [], None, None
        for attempt in (1, 2):
            try:
                resp, parsed, bad = ai.ask(provider, pair, items, datetime.now(UTC).date().isoformat(), refused)
            except ProviderUnavailableError:
                error = "model_unreachable"
                break
            except LLMError as exc:
                log.warning("assessment %s-%s: %s", a, b, exc)
                error = "model_error"
                break
            if parsed:
                content, dropped = ai.check(parsed, (a, b), items, sources, relations.waiting(db))
            db.add(
                AIProcessingLog(
                    ai_model_id=model.id,
                    model_version=resp.model,
                    task="assessment",
                    prompt_version=ai.ASSESSMENT_VERSION,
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
            if content:
                break
            refused = bad or "; ".join(sorted({d["reason"] for d in dropped})) or "no expectation"
        if content:
            row = db.get(CountryAssessment, row_id)
            row.content, row.model_version, row.confidence = content, resp.model, content["confidence"]
            error = None
        elif error is None:
            error = "unsupported_answer"
    row = db.get(CountryAssessment, row_id)
    row.status, row.error, row.finished_at = ("failed" if error else "done"), error, datetime.now(UTC)
    db.commit()
    return row.status


def refresh(db: Session, providers_factory, limit: int = 10) -> dict:
    """Pairs whose reports come from two sources or more and have changed since their last assessment."""
    out = {"made": 0, "unchanged": 0, "stopped": None}
    for p in history.patterns(db)["patterns"]:
        if p["sources"] < 2 or out["made"] >= limit:
            break  # sorted by the number of sources
        last = db.scalar(_rows(p["a"], p["b"]).where(CountryAssessment.status == "done").limit(1))
        recent = last and last.created_at > datetime.now(UTC) - timedelta(days=1)
        if last and (recent or last.evidence_hash == _hash(evidence(db, p["a"], p["b"])[0])):
            out["unchanged"] += 1
            continue
        row = request(db, p["a"], p["b"], None)
        if make(db, row, providers_factory, AUTO_SHARE) == "done":
            out["made"] += 1
        elif row.error in ("daily_limit", "no_model", "model_unreachable"):
            out["stopped"] = row.error
            break
    return out


# ---------------- reading ----------------
def _rows(a: str, b: str):
    a, b = sorted((a, b))
    return (
        select(CountryAssessment)
        .where(CountryAssessment.country_a == a, CountryAssessment.country_b == b)
        .order_by(CountryAssessment.created_at.desc())
    )


def read(db: Session, a: str, b: str) -> dict:
    """The latest finished assessment, and whether a newer one is being made or failed."""
    newest = db.scalar(_rows(a, b).limit(1))
    done = db.scalar(_rows(a, b).where(CountryAssessment.status == "done").limit(1))
    stale = newest is not None and newest.created_at < datetime.now(UTC) - timedelta(minutes=15)
    return {
        "pending": bool(newest and newest.status in PENDING and not stale),
        "error": newest.error if newest and newest.status == "failed" else None,
        "assessment": item(done) if done else None,
        "outdated": bool(done and done.evidence_hash != _hash(evidence(db, a, b)[0])),
    }


def item(r: CountryAssessment) -> dict:
    return {
        "id": str(r.id),
        "a": r.country_a,
        "b": r.country_b,
        "content": r.content,
        "evidence": r.evidence,
        "model_version": r.model_version,
        "created_at": r.created_at.isoformat(),
        "review": r.review,
        "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
        "review_note": r.review_note,
    }


def headlines(db: Session) -> dict[tuple[str, str], dict]:
    """(a, b) -> first expectation of the latest assessment, for the list of patterns. Rejected ones are left out."""
    rows = db.scalars(
        select(CountryAssessment)
        .where(CountryAssessment.status == "done")
        .distinct(CountryAssessment.country_a, CountryAssessment.country_b)
        .order_by(CountryAssessment.country_a, CountryAssessment.country_b, CountryAssessment.created_at.desc())
    )
    out = {}
    for r in rows:
        if r.review != "rejected":
            first = r.content["outlook"][0]
            out[(r.country_a, r.country_b)] = {
                "text": first["text"],
                "likelihood": first["likelihood"],
                "confidence": r.confidence,
                "review": r.review,
            }
    return out
