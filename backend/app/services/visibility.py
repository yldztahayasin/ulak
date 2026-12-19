"""Hiding irrelevant events from the map, lists, statistics, reports and the assistant. Nothing is deleted."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.enums import DataOrigin
from app.models import Event, EventSource, ProcessedDocument, RawDocument
from app.services import audit

AUTO_PREFIX = "relevance<"


def hide(ev: Event, reason: str) -> None:
    ev.hidden_at, ev.hidden_reason = datetime.now(UTC), reason[:200]


def show(ev: Event) -> None:
    ev.hidden_at = ev.hidden_reason = None


def low_relevance(db: Session, below: float) -> list[Event]:
    """Visible, real events whose every report scores under the limit; events a person worked on are left out."""
    from app.services.pipeline import touched_by_person

    ids = (
        select(EventSource.event_id)
        .join(ProcessedDocument, ProcessedDocument.id == EventSource.processed_document_id)
        .join(RawDocument, RawDocument.id == ProcessedDocument.raw_document_id)
        .group_by(EventSource.event_id)
        .having(
            func.max(RawDocument.relevance_score) < below,
            func.count() == func.count(RawDocument.relevance_score),  # an unscored report: not decided
        )
    )
    rows = db.scalars(
        select(Event)
        .where(
            Event.id.in_(ids),
            Event.data_origin == DataOrigin.REAL,
            Event.merged_into_id.is_(None),
            Event.hidden_at.is_(None),
        )
        .order_by(Event.published_at.desc().nulls_last(), Event.id)
    ).all()
    return [ev for ev in rows if not touched_by_person(db, ev)]


def hide_low_relevance(db: Session, below: float) -> list[Event]:
    events = low_relevance(db, below)
    for ev in events:
        hide(ev, f"{AUTO_PREFIX}{below:g}")
    if events:
        # one entry of its own type: an automatic decision must not look like a person's work on each event
        audit.record(db, "event.hide_bulk", entity_type="event_batch", diff={"below": below, "events": len(events)})
    db.commit()
    return events


def show_auto_hidden(db: Session) -> int:
    """Undo hide_low_relevance; events hidden by a person stay hidden."""
    rows = db.scalars(select(Event).where(Event.hidden_reason.startswith(AUTO_PREFIX, autoescape=True))).all()
    for ev in rows:
        show(ev)
    if rows:
        audit.record(db, "event.show_bulk", entity_type="event_batch", diff={"events": len(rows)})
    db.commit()
    return len(rows)
