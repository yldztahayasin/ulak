"""AI processing queue, for administrators only (`ai:admin`).

Shows what was fetched and where it stands in the pipeline (pending → processed / irrelevant / insufficient text /
failed), how fast the single AI worker drains the backlog, and lets an administrator move one report to the front.

"Move to front" sends the report to the AI worker's `priority` queue, which the worker reads before `ai` (but after
`assistant`, so a waiting question is still answered first). It does not cancel or reorder anything else, and it
does not bypass the pipeline: relevance, evidence and verification checks run exactly as for any other report.
Titles are untrusted source text: returned as data, rendered as text.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import redis
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import exists, func, select

from app.api.deps import DbSession, Pagination, require_permission
from app.core.config import get_settings
from app.domain import priority as rules
from app.domain.enums import ProcessingStatus, VideoStatus
from app.models import DocumentVideo, EventSource, ProcessedDocument, RawDocument, Source, User
from app.schemas.common import Page
from app.services import audit
from app.services import priority as prio_service

log = logging.getLogger(__name__)

router = APIRouter(prefix="/queue", tags=["queue"])
Admin = Annotated[User, Depends(require_permission("ai:admin"))]

QUEUED_KEY = "stratos:queued:doc:{}"  # set by dispatch_pending / prioritize, cleared when the task ends
PRIORITY_KEY = "stratos:priority:doc:{}"  # set by prioritize, cleared when the task ends
MARKER_TTL = 3600
PRIORITIZABLE = (ProcessingStatus.PENDING, ProcessingStatus.FAILED)


def get_queue_redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)


QueueRedis = Annotated[redis.Redis, Depends(get_queue_redis)]


class QueueSummary(BaseModel):
    by_status: dict[str, int]
    pending: int
    pending_with_video: int
    processed_last_hour: int
    processed_last_day: int
    eta_hours: float | None  # pending / last-hour rate; None when nothing was processed in the last hour
    oldest_pending_fetched_at: datetime | None


class QueueItem(BaseModel):
    id: uuid.UUID
    title: str | None
    url: str
    source_id: uuid.UUID | None
    source_name: str | None
    language_hint: str | None
    published_at: datetime | None
    fetched_at: datetime
    status: ProcessingStatus
    video_provider: str | None  # youtube, vimeo, dvids, ... ; "" = a video at the publisher's own site
    has_video: bool
    event_id: uuid.UUID | None
    position: int | None  # approximate place among pending reports (worker order); None if not pending
    sent_to_worker: bool  # already handed to the AI worker (waiting in the broker or running)
    prioritized: bool
    priority_score: float | None  # order of the queue, not importance or relevance
    priority_country: str | None
    priority_group: str | None  # group key | impact | None (no known country named)


def _video_exists():
    return exists().where(DocumentVideo.raw_document_id == RawDocument.id, DocumentVideo.status == VideoStatus.ACTIVE)


@router.get("/summary", response_model=QueueSummary)
def summary(db: DbSession, _: Admin) -> QueueSummary:
    by_status = {
        k.value: v for k, v in db.execute(select(RawDocument.status, func.count()).group_by(RawDocument.status))
    }
    pending = by_status.get(ProcessingStatus.PENDING.value, 0)
    with_video = db.scalar(
        select(func.count())
        .select_from(RawDocument)
        .where(RawDocument.status == ProcessingStatus.PENDING, _video_exists())
    )
    now = datetime.now(UTC)
    done = (ProcessingStatus.PROCESSING,)

    def finished_since(delta: timedelta) -> int:
        # a processed_documents row is written for every report the pipeline finished, whatever the outcome
        return db.scalar(
            select(func.count())
            .select_from(ProcessedDocument)
            .where(ProcessedDocument.updated_at >= now - delta, ProcessedDocument.status.not_in(done))
        )

    last_hour, last_day = finished_since(timedelta(hours=1)), finished_since(timedelta(days=1))
    oldest = db.scalar(select(func.min(RawDocument.fetched_at)).where(RawDocument.status == ProcessingStatus.PENDING))
    return QueueSummary(
        by_status=by_status,
        pending=pending,
        pending_with_video=with_video or 0,
        processed_last_hour=last_hour,
        processed_last_day=last_day,
        eta_hours=round(pending / last_hour, 1) if last_hour else None,
        oldest_pending_fetched_at=oldest,
    )


def _markers(r: redis.Redis, ids: list[uuid.UUID]) -> tuple[set[str], set[str]]:
    if not ids:
        return set(), set()
    try:
        queued = r.mget([QUEUED_KEY.format(i) for i in ids])
        prio = r.mget([PRIORITY_KEY.format(i) for i in ids])
    except redis.RedisError as exc:  # markers are informational: the list still works without Redis
        log.warning("queue markers unavailable: %s", exc)
        return set(), set()
    return (
        {str(i) for i, v in zip(ids, queued, strict=True) if v},
        {str(i) for i, v in zip(ids, prio, strict=True) if v},
    )


@router.get("/capacity")
def capacity(db: DbSession, _: Admin, hours: int = Query(24, ge=6, le=72)) -> dict:
    """Is the single AI worker keeping up? Arrivals vs finished reports per hour, measured worker time per report,
    the share of capacity the arrivals need (above 1.0 the backlog grows), drain time, loaded Ollama models.
    Model-call time stands in for GPU use: the host GPU's utilisation is not visible from the containers."""
    from app.services import capacity as cap

    return cap.summary(db, hours=hours)


@router.get("/priority")
def get_priority(db: DbSession, _: Admin) -> dict:
    """Country-based order of the queue: configuration, defaults, automatic weights, suggestions, effect."""
    return prio_service.overview(db)


@router.put("/priority")
def put_priority(body: prio_service.Config, db: DbSession, user: Admin) -> dict:
    """Applies at once to every waiting report. Reports already handed to the worker (at most ~20) keep their place."""
    try:
        old = prio_service.save(db, body, user.id)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    audit.record(
        db,
        "queue.priority_update",
        user=user,
        entity_type="setting",
        entity_id=prio_service.KEY,
        diff={"value": {"old": old, "new": body.model_dump()}},
    )
    prio_service.refresh(db, body)
    db.commit()
    return prio_service.overview(db)


@router.get("/documents", response_model=Page[QueueItem])
def documents(
    db: DbSession,
    r: QueueRedis,
    _: Admin,
    page: Annotated[Pagination, Depends()],
    status_: Annotated[ProcessingStatus | None, Query(alias="status")] = ProcessingStatus.PENDING,
    source_id: uuid.UUID | None = None,
    has_video: bool = False,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> Page[QueueItem]:
    stmt = select(RawDocument)
    if status_:
        stmt = stmt.where(RawDocument.status == status_)
    if source_id:
        stmt = stmt.where(RawDocument.source_id == source_id)
    if has_video:
        stmt = stmt.where(_video_exists())
    if q:
        stmt = stmt.where(RawDocument.title.ilike(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    # same order as pipeline.pending_documents (the order dispatch_pending feeds the worker)
    cfg = prio_service.load(db)
    order = prio_service.order(cfg)
    rows = list(db.scalars(stmt.order_by(*order).offset(page.offset).limit(page.page_size)))
    ids = [d.id for d in rows]

    positions: dict[uuid.UUID, int] = {}
    pending_ids = [d.id for d in rows if d.status == ProcessingStatus.PENDING]
    if pending_ids:
        ranked = (
            select(RawDocument.id, func.row_number().over(order_by=order).label("pos"))
            .where(RawDocument.status == ProcessingStatus.PENDING)
            .subquery()
        )
        positions = dict(db.execute(select(ranked.c.id, ranked.c.pos).where(ranked.c.id.in_(pending_ids))).all())

    sources = dict(
        db.execute(
            select(Source.id, Source.name).where(Source.id.in_({d.source_id for d in rows if d.source_id}))
        ).all()
    )
    videos = dict(
        db.execute(
            select(DocumentVideo.raw_document_id, DocumentVideo.provider).where(
                DocumentVideo.raw_document_id.in_(ids), DocumentVideo.status == VideoStatus.ACTIVE
            )
        ).all()
    )
    events: dict = {}
    if ids:
        events = dict(
            db.execute(
                select(ProcessedDocument.raw_document_id, EventSource.event_id)
                .join(EventSource, EventSource.processed_document_id == ProcessedDocument.id)
                .where(ProcessedDocument.raw_document_id.in_(ids))
                .distinct(ProcessedDocument.raw_document_id)
            ).all()
        )
    queued, prio = _markers(r, ids)
    weights = prio_service.weights(db, cfg) if cfg.enabled else {}
    why = {d.id: rules.score(d.priority_facts, weights) for d in rows if cfg.enabled and d.priority_facts}

    items = [
        QueueItem(
            id=d.id,
            title=d.title,
            url=d.url,
            source_id=d.source_id,
            source_name=sources.get(d.source_id),
            language_hint=d.language_hint,
            published_at=d.published_at,
            fetched_at=d.fetched_at,
            status=d.status,
            video_provider=(videos[d.id] or "") if d.id in videos else None,
            has_video=d.id in videos,
            event_id=events.get(d.id),
            position=positions.get(d.id),
            sent_to_worker=str(d.id) in queued,
            prioritized=str(d.id) in prio,
            priority_score=why[d.id].value if d.id in why else None,
            priority_country=why[d.id].country if d.id in why else None,
            priority_group=why[d.id].group if d.id in why else None,
        )
        for d in rows
    ]
    return Page(items=items, total=total, page=page.page, page_size=page.page_size)


@router.post("/documents/{document_id}/prioritize", status_code=status.HTTP_202_ACCEPTED)
def prioritize(document_id: uuid.UUID, db: DbSession, r: QueueRedis, user: Admin) -> dict:
    from app.workers.tasks import process_document

    doc = db.get(RawDocument, document_id)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    if doc.status not in PRIORITIZABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Only pending or failed reports can be moved up ({doc.status})")
    try:
        if not r.set(PRIORITY_KEY.format(document_id), "1", nx=True, ex=MARKER_TTL):
            raise HTTPException(status.HTTP_409_CONFLICT, "Already moved to the front")
        # also blocks dispatch_pending from enqueueing it a second time while it waits
        r.set(QUEUED_KEY.format(document_id), "1", ex=MARKER_TTL)
    except redis.RedisError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Queue unavailable") from exc
    # the pipeline itself retries failed reports and skips anything already finished
    t = process_document.apply_async(args=[str(document_id)], queue="priority")
    audit.record(db, "queue.prioritize", user=user, entity_type="raw_document", entity_id=document_id)
    db.commit()
    return {"task_id": t.id}
