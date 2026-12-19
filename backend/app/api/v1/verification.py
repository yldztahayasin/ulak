"""Phase 5 verification center API: review queue, same-event candidates, merge/split, contradictions."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased

from app.api.deps import DbSession, Pagination, require_permission
from app.domain.enums import ContradictionStatus, DataOrigin, RelationshipType, ReviewStatus, VerificationStatus
from app.models import (
    Contradiction,
    Event,
    EventClaim,
    EventRelationship,
    EventSource,
    User,
    VerificationRecord,
)
from app.schemas.common import Page
from app.services import audit, pipeline
from app.services import verification as svc

router = APIRouter(tags=["verification"])
Reader = Annotated[User, Depends(require_permission("events:read"))]
Reviewer = Annotated[User, Depends(require_permission("events:review"))]


class MergeIn(BaseModel):
    target_event_id: uuid.UUID
    note: str | None = Field(default=None, max_length=2000)


class SplitIn(BaseModel):
    event_source_ids: list[int] = Field(min_length=1)
    note: str | None = Field(default=None, max_length=2000)


class DecisionIn(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class ContradictionUpdate(BaseModel):
    status: Literal["resolved", "dismissed", "open"]
    note: str | None = Field(default=None, max_length=2000)


def _event_or_404(db, event_id) -> Event:
    ev = db.get(Event, event_id)
    if ev is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    if ev.merged_into_id:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Event was merged into {ev.merged_into_id}")
    return ev


def _brief(ev: Event) -> dict:
    return {
        "id": ev.id,
        "title": ev.title,
        "title_tr": ev.title_tr,
        "title_en": ev.title_en,
        "event_date": ev.event_date,
        "published_at": ev.published_at,
        "category_id": ev.category_id,
        "source_count": ev.source_count,
        "independent_source_count": ev.independent_source_count,
        "verification_status": ev.verification_status,
        "source_assessment_score": ev.source_assessment_score,
        "has_contradictions": ev.has_contradictions,
        "review_status": ev.review_status,
        "data_origin": ev.data_origin,
        "countries": [{"country_iso2": c.country_iso2, "role": c.role} for c in ev.countries],
    }


# ---------------- queue ----------------
@router.get("/verification/queue", response_model=Page[dict])
def review_queue(
    db: DbSession,
    user: Reader,
    page: Annotated[Pagination, Depends()],
    reason: Annotated[list[Literal["contradictions", "disputed", "candidate", "unreviewed"]] | None, Query()] = None,
    include_demo: bool = False,
) -> Page[dict]:
    """Events needing human attention, most urgent first. Reasons are listed per event."""
    cand = (
        select(EventRelationship.from_event_id.label("eid"))
        .where(EventRelationship.relationship_type == RelationshipType.SAME_EVENT_CANDIDATE)
        .union(
            select(EventRelationship.to_event_id).where(
                EventRelationship.relationship_type == RelationshipType.SAME_EVENT_CANDIDATE
            )
        )
        .subquery()
    )
    conds = {
        "contradictions": Event.has_contradictions.is_(True),
        "disputed": Event.verification_status == VerificationStatus.DISPUTED,
        "candidate": Event.id.in_(select(cand.c.eid)),
        "unreviewed": Event.review_status == ReviewStatus.PENDING,
    }
    wanted = reason or ["contradictions", "disputed", "candidate"]
    stmt = select(Event).where(
        Event.merged_into_id.is_(None), Event.hidden_at.is_(None), or_(*(conds[r] for r in wanted))
    )
    if not include_demo:
        stmt = stmt.where(Event.data_origin != DataOrigin.DEMO)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(
            Event.has_contradictions.desc(),
            (Event.verification_status == VerificationStatus.DISPUTED).desc(),
            Event.source_count.desc(),
            Event.published_at.desc().nulls_last(),
        )
        .offset(page.offset)
        .limit(page.page_size)
    ).all()
    cand_ids = set(db.scalars(select(cand.c.eid)))
    items = []
    for ev in rows:
        reasons = []
        if ev.has_contradictions:
            reasons.append("contradictions")
        if ev.verification_status == VerificationStatus.DISPUTED:
            reasons.append("disputed")
        if ev.id in cand_ids:
            reasons.append("candidate")
        if ev.review_status == ReviewStatus.PENDING:
            reasons.append("unreviewed")
        items.append({**_brief(ev), "reasons": reasons})
    return Page(items=items, total=total, page=page.page, page_size=page.page_size)


@router.get("/verification/candidates", response_model=Page[dict])
def same_event_candidates(
    db: DbSession, user: Reader, page: Annotated[Pagination, Depends()], include_demo: bool = False
) -> Page[dict]:
    a, b = aliased(Event), aliased(Event)
    stmt = (
        select(EventRelationship, a, b)
        .join(a, a.id == EventRelationship.from_event_id)
        .join(b, b.id == EventRelationship.to_event_id)
        .where(
            EventRelationship.relationship_type == RelationshipType.SAME_EVENT_CANDIDATE,
            and_(a.merged_into_id.is_(None), b.merged_into_id.is_(None)),
            and_(a.hidden_at.is_(None), b.hidden_at.is_(None)),
        )
    )
    if not include_demo:
        stmt = stmt.where(a.data_origin != DataOrigin.DEMO)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(EventRelationship.score.desc().nulls_last()).offset(page.offset).limit(page.page_size)
    ).all()
    items = [
        {
            "id": rel.id,
            "score": rel.score,
            "details": rel.details,
            "created_at": rel.created_at,
            "event_a": _brief(ea),
            "event_b": _brief(eb),
        }
        for rel, ea, eb in rows
    ]
    return Page(items=items, total=total, page=page.page, page_size=page.page_size)


def _candidate_or_404(db, rel_id: int) -> EventRelationship:
    rel = db.get(EventRelationship, rel_id)
    if rel is None or rel.relationship_type != RelationshipType.SAME_EVENT_CANDIDATE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Candidate not found")
    return rel


@router.post("/verification/candidates/{rel_id}/accept")
def accept_candidate(rel_id: int, body: DecisionIn, db: DbSession, user: Reviewer) -> dict:
    rel = _candidate_or_404(db, rel_id)
    a, b = _event_or_404(db, rel.from_event_id), _event_or_404(db, rel.to_event_id)
    src, dst = (a, b) if a.created_at >= b.created_at else (b, a)  # keep the older record
    details = {**(rel.details or {}), "accepted_by": str(user.id), "note": body.note}
    try:
        svc.merge_events(db, src, dst, actor=f"user:{user.id}", details=details)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    audit.record(
        db,
        "event.merge",
        user=user,
        entity_type="event",
        entity_id=dst.id,
        diff={"merged": str(src.id), "candidate": rel_id, "note": body.note},
    )
    db.commit()
    return {"event_id": dst.id, "merged_event_id": src.id}


@router.post("/verification/candidates/{rel_id}/reject")
def reject_candidate(rel_id: int, body: DecisionIn, db: DbSession, user: Reviewer) -> dict:
    rel = _candidate_or_404(db, rel_id)
    rel.relationship_type = RelationshipType.RELATED  # kept so the pair is not proposed again
    rel.created_by = f"user:{user.id}"
    rel.details = {**(rel.details or {}), "rejected_by": str(user.id), "note": body.note}
    audit.record(
        db,
        "event.candidate_reject",
        user=user,
        entity_type="event_relationship",
        entity_id=rel.id,
        diff={"note": body.note},
    )
    db.commit()
    return {"id": rel.id, "relationship_type": rel.relationship_type}


# ---------------- per event ----------------
@router.get("/events/{event_id}/verification")
def event_verification(event_id: uuid.UUID, db: DbSession, user: Reader) -> dict:
    ev = db.get(Event, event_id)
    if ev is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    sources = db.scalars(select(EventSource).where(EventSource.event_id == ev.id).order_by(EventSource.published_at))
    contradictions = []
    for c in db.scalars(select(Contradiction).where(Contradiction.event_id == ev.id).order_by(Contradiction.id)):
        ca, cb = db.get(EventClaim, c.claim_a_id), db.get(EventClaim, c.claim_b_id)
        contradictions.append(
            {
                "id": c.id,
                "field": c.field,
                "severity": c.severity,
                "status": c.status,
                "description": c.description,
                "resolution_note": c.resolution_note,
                "claim_a": {"text": ca.text, "quote": ca.quote, "processed_document_id": ca.processed_document_id},
                "claim_b": {"text": cb.text, "quote": cb.quote, "processed_document_id": cb.processed_document_id},
            }
        )
    records = db.scalars(
        select(VerificationRecord).where(VerificationRecord.event_id == ev.id).order_by(VerificationRecord.id.desc())
    )
    rels = db.scalars(
        select(EventRelationship).where(
            or_(EventRelationship.from_event_id == ev.id, EventRelationship.to_event_id == ev.id)
        )
    )
    return {
        "event": _brief(ev),
        "merged_into_id": ev.merged_into_id,
        "assessment": ev.verification_breakdown,
        "sources": [
            {
                "id": s.id,
                "source_id": s.source_id,
                "url": s.url,
                "title": s.title,
                "published_at": s.published_at,
                "is_primary": s.is_primary,
                "is_independent": s.is_independent,
                "syndicated_from": s.syndicated_from,
                "match_score": s.match_score,
                "match_details": s.match_details,
            }
            for s in sources
        ],
        "contradictions": contradictions,
        "relationships": [
            {
                "id": r.id,
                "type": r.relationship_type,
                "from_event_id": r.from_event_id,
                "to_event_id": r.to_event_id,
                "score": r.score,
                "created_by": r.created_by,
                "details": r.details,
            }
            for r in rels
        ],
        "history": [
            {
                "previous_status": r.previous_status,
                "new_status": r.new_status,
                "score": r.score,
                "method": r.method,
                "reviewer_id": r.reviewer_id,
                "note": r.note,
                "created_at": r.created_at,
            }
            for r in records
        ],
    }


@router.post("/events/{event_id}/merge")
def merge_event(event_id: uuid.UUID, body: MergeIn, db: DbSession, user: Reviewer) -> dict:
    src, dst = _event_or_404(db, event_id), _event_or_404(db, body.target_event_id)
    try:
        svc.merge_events(db, src, dst, actor=f"user:{user.id}", details={"manual": True, "note": body.note})
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    audit.record(
        db,
        "event.merge",
        user=user,
        entity_type="event",
        entity_id=dst.id,
        diff={"merged": str(src.id), "note": body.note},
    )
    db.commit()
    return {"event_id": dst.id, "merged_event_id": src.id}


@router.post("/events/{event_id}/split")
def split_event(event_id: uuid.UUID, body: SplitIn, db: DbSession, user: Reviewer) -> dict:
    ev = _event_or_404(db, event_id)
    try:
        new = svc.split_event(db, ev, body.event_source_ids, actor=f"user:{user.id}", embedder=pipeline.embed_texts)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    audit.record(
        db,
        "event.split",
        user=user,
        entity_type="event",
        entity_id=ev.id,
        diff={"new_event": str(new.id), "event_source_ids": body.event_source_ids, "note": body.note},
    )
    db.commit()
    return {"event_id": ev.id, "new_event_id": new.id}


@router.post("/events/{event_id}/recompute")
def recompute_event(event_id: uuid.UUID, db: DbSession, user: Reviewer) -> dict:
    ev = _event_or_404(db, event_id)
    a = svc.recompute(db, ev)
    db.commit()
    return a.breakdown()


@router.patch("/contradictions/{contradiction_id}")
def update_contradiction(contradiction_id: int, body: ContradictionUpdate, db: DbSession, user: Reviewer) -> dict:
    c = db.get(Contradiction, contradiction_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contradiction not found")
    old = c.status
    c.status = ContradictionStatus(body.status)
    c.resolution_note = body.note
    c.resolved_by = None if c.status == ContradictionStatus.OPEN else user.id
    ev = db.get(Event, c.event_id)
    audit.record(
        db,
        "contradiction.update",
        user=user,
        entity_type="contradiction",
        entity_id=c.id,
        diff={"status": {"old": old.value, "new": c.status.value}, "note": body.note},
    )
    a = svc.recompute(db, ev, method="human")
    db.commit()
    return {"id": c.id, "status": c.status, "event_verification_status": a.status, "score": a.score}
