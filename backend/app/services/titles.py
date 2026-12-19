"""Use case: the Turkish title of an event (app/ai/titles.py), for new events and for existing ones.

events.title_tr_version: NULL = still the title written by the extraction, to be replaced; "original" = Turkish
headline; "title-v2:<model>" = translated; "title-v2:rejected" = no acceptable translation, the old title stays;
"person" = edited by an analyst; "restored" = put back by `cli titles --undo`. The last three are never replaced.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.providers import LLMError, LLMProvider, ProviderUnavailableError
from app.ai.titles import TITLE_VERSION, TitleAttempt, translate_title
from app.domain.enums import DataOrigin
from app.models import AIModel, AIProcessingLog, Event, EventSource, ProcessedDocument, Translation

log = logging.getLogger(__name__)
ORIGINAL, REJECTED, PERSON, RESTORED = "original", f"{TITLE_VERSION}:rejected", "person", "restored"
Providers = list[tuple[AIModel, LLMProvider]]


@dataclass
class NewTitle:
    text: str | None = None
    version: str | None = None  # None: not done, try again later
    attempts: list[TitleAttempt] = field(default_factory=list)
    unavailable: bool = False


def default_model(providers: Providers) -> tuple[AIModel, LLMProvider] | None:
    """Only the default chat model translates. Its fallbacks are the models whose titles this step replaces."""
    return next(((row, p) for row, p in providers if row.is_default), None)


def make_title(provider: LLMProvider | None, headline: str, article: str | None, language: str | None) -> NewTitle:
    if language == "tr":
        return NewTitle(" ".join(headline.split()), ORIGINAL)
    if provider is None:
        return NewTitle(unavailable=True)
    try:
        result = translate_title(provider, headline, article)
    except ProviderUnavailableError as exc:
        log.warning("title translation postponed: %s", exc)
        return NewTitle(unavailable=True)
    except LLMError as exc:
        log.warning("title translation failed: %s", exc)
        return NewTitle()
    if result.title is None:
        return NewTitle(None, REJECTED, result.attempts)
    return NewTitle(result.title, f"{TITLE_VERSION}:{provider.config.model}"[:120], result.attempts)


def log_attempts(db: Session, new: NewTitle, model: AIModel | None, pd_id, event_id) -> None:
    for n, a in enumerate(new.attempts, 1):
        db.add(
            AIProcessingLog(
                processed_document_id=pd_id,
                event_id=event_id,
                ai_model_id=model.id if model else None,
                model_version=a.response.model,
                task="title",
                prompt_version=TITLE_VERSION,
                attempt=n,
                status=a.status,
                validation_errors={"error": "; ".join(a.problems)} if a.problems else None,
                input_tokens=a.response.input_tokens,
                output_tokens=a.response.output_tokens,
                latency_ms=a.response.latency_ms,
                output={"text": a.response.text[:1000]},
            )
        )


# ---------------- existing events ----------------
def _waiting():
    return (
        Event.title_tr_version.is_(None),
        Event.merged_into_id.is_(None),
        Event.hidden_at.is_(None),
        Event.data_origin != DataOrigin.DEMO,
    )


def waiting(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Event).where(*_waiting())) or 0


def _document(db: Session, ev: Event) -> ProcessedDocument | None:
    """The report whose headline is the event title; its language decides whether a translation is needed."""
    return db.scalar(
        select(ProcessedDocument)
        .join(EventSource, EventSource.processed_document_id == ProcessedDocument.id)
        .where(EventSource.event_id == ev.id, EventSource.title == ev.title)
        .order_by(EventSource.published_at.asc().nulls_last())
        .limit(1)
    )


def _store(db: Session, event_id, headline: str, pd_id, new: NewTitle) -> bool:
    ev = db.get(Event, event_id, with_for_update=True, populate_existing=True)
    if ev is None or ev.title_tr_version is not None or ev.title != headline:  # changed in the meantime
        return False
    if new.text is not None and new.text != ev.title_tr:
        ev.title_tr_previous, ev.title_tr = ev.title_tr, new.text
        ev.version += 1
        row = db.scalar(
            select(Translation).where(
                Translation.processed_document_id == pd_id,
                Translation.field == "title",
                Translation.target_language == "tr",
            )
        )
        if row is not None:
            # the names check belonged to the replaced text
            row.text, row.model_version, row.entity_check_passed = new.text, new.version, None
    ev.title_tr_version = new.version
    return True


def refresh(db: Session, providers_factory: Callable[[Session], Providers], limit: int = 20, workers: int = 1) -> dict:
    """Newest events first. Stops at the first batch in which the model cannot be reached."""
    out = {"original": 0, "translated": 0, "rejected": 0, "postponed": 0}
    ids = db.scalars(
        select(Event.id).where(*_waiting()).order_by(Event.published_at.desc().nulls_last()).limit(limit)
    ).all()
    for start in range(0, len(ids), 10):
        chosen = default_model(providers_factory(db))  # asked again for each batch: the daily limit may be reached
        model, provider = chosen or (None, None)
        jobs = []
        for eid in ids[start : start + 10]:
            ev = db.get(Event, eid)
            pd = _document(db, ev) if ev else None
            if pd is not None:
                jobs.append((eid, ev.title, pd.id, pd.clean_text, pd.language))
        db.commit()  # no transaction stays open during the model calls
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda j, p=provider: make_title(p, j[1], j[3], j[4]), jobs))
        for (eid, headline, pd_id, _, _), new in zip(jobs, results, strict=True):
            log_attempts(db, new, model, pd_id, eid)
            if new.version is None:
                out["postponed"] += 1
            elif _store(db, eid, headline, pd_id, new):
                out["original" if new.version == ORIGINAL else "rejected" if new.text is None else "translated"] += 1
            db.commit()
        if any(r.unavailable for r in results):
            break
    return out


def undo(db: Session) -> int:
    """Put the replaced titles back. Titles edited by a person since then stay."""
    rows = db.scalars(
        select(Event).where(Event.title_tr_previous.is_not(None), Event.title_tr_version.not_in([PERSON, RESTORED]))
    ).all()
    for ev in rows:
        ev.title_tr, ev.title_tr_previous = ev.title_tr_previous, ev.title_tr
        ev.title_tr_version = RESTORED
        ev.version += 1
    db.commit()
    return len(rows)
