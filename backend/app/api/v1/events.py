import json
import re
import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from geoalchemy2.functions import ST_AsGeoJSON, ST_Intersects, ST_MakeEnvelope
from sqlalchemy import Select, func, select

from app.api.deps import CurrentUser, DbSession, Pagination, require_permission
from app.core.config import get_settings
from app.core.security import create_token
from app.domain.enums import (
    DataOrigin,
    EventStatus,
    ImageStatus,
    LocalVideoStatus,
    ReviewStatus,
    VerificationStatus,
    VideoStatus,
)
from app.models import (
    Country,
    DocumentImage,
    DocumentVideo,
    Event,
    EventClaim,
    EventCountry,
    EventLocation,
    EventSource,
    ProcessedDocument,
    User,
    VerificationRecord,
)
from app.schemas.common import Page
from app.schemas.events import EventDetail, EventListItem, EventReviewUpdate
from app.services import audit, geocoding, geodata, visibility

router = APIRouter(prefix="/events", tags=["events"], dependencies=[Depends(require_permission("events:read"))])
Reviewer = Annotated[User, Depends(require_permission("events:review"))]

SORTABLE = {
    "event_date": Event.event_date,
    "published_at": Event.published_at,
    "created_at": Event.created_at,
    "updated_at": Event.updated_at,
    "source_count": Event.source_count,
}


class EventFilters:
    """Shared by list, map and timeline endpoints so all views stay in sync."""

    def __init__(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        date_field: Annotated[
            Literal["event_date", "published_at"],
            Query(description="event_date: when it happened, or the publication date when the sources do not say"),
        ] = "event_date",
        category_id: Annotated[list[int] | None, Query()] = None,
        subcategory_id: Annotated[list[int] | None, Query()] = None,
        country: Annotated[list[str] | None, Query(description="ISO 3166-1 alpha-2")] = None,
        source_id: Annotated[list[uuid.UUID] | None, Query()] = None,
        verification_status: Annotated[list[VerificationStatus] | None, Query()] = None,
        status_: Annotated[list[EventStatus] | None, Query(alias="status")] = None,
        review_status: Annotated[list[ReviewStatus] | None, Query()] = None,
        q: Annotated[str | None, Query(max_length=200)] = None,
        bbox: Annotated[
            str | None, Query(pattern=r"^-?\d+(\.\d+)?(,-?\d+(\.\d+)?){3}$", description="minLon,minLat,maxLon,maxLat")
        ] = None,
        include_demo: Annotated[bool, Query(description="Demo data is excluded unless explicitly requested")] = False,
        has_video: Annotated[bool | None, Query(description="true: only events with a video report")] = None,
        hidden: Annotated[bool, Query(description="true: only events hidden as irrelevant")] = False,
    ):
        self.date_from, self.date_to, self.date_field = date_from, date_to, date_field
        self.category_id, self.subcategory_id, self.country = category_id, subcategory_id, country
        self.source_id, self.verification_status, self.status = source_id, verification_status, status_
        self.review_status, self.q, self.bbox, self.include_demo = review_status, q, bbox, include_demo
        self.has_video, self.hidden = has_video, hidden

    def apply(self, stmt: Select) -> Select:
        stmt = stmt.where(
            Event.merged_into_id.is_(None), Event.hidden_at.is_not(None) if self.hidden else Event.hidden_at.is_(None)
        )
        if not self.include_demo:
            stmt = stmt.where(Event.data_origin != DataOrigin.DEMO)
        col = func.date(Event.published_at)
        if self.date_field == "event_date":  # unknown for most events: same basis as the timeline and the safety page
            col = func.coalesce(Event.event_date, col)
        if self.date_from:
            stmt = stmt.where(col >= self.date_from)
        if self.date_to:
            stmt = stmt.where(col <= self.date_to)
        if self.category_id:
            stmt = stmt.where(Event.category_id.in_(self.category_id))
        if self.subcategory_id:
            stmt = stmt.where(Event.subcategory_id.in_(self.subcategory_id))
        if self.country:
            codes = [c.upper() for c in self.country]
            stmt = stmt.where(Event.id.in_(select(EventCountry.event_id).where(EventCountry.country_iso2.in_(codes))))
        if self.source_id:
            stmt = stmt.where(
                Event.id.in_(select(EventSource.event_id).where(EventSource.source_id.in_(self.source_id)))
            )
        if self.verification_status:
            stmt = stmt.where(Event.verification_status.in_(self.verification_status))
        if self.status:
            stmt = stmt.where(Event.status.in_(self.status))
        if self.review_status:
            stmt = stmt.where(Event.review_status.in_(self.review_status))
        if self.q:
            stmt = stmt.where(Event.search_tsv.op("@@")(func.websearch_to_tsquery("simple", self.q)))
        if self.has_video is not None:
            with_video = Event.id.in_(video_events())
            stmt = stmt.where(with_video if self.has_video else ~with_video)
        if self.bbox:  # events have country-level precision: match countries intersecting the box
            x1, y1, x2, y2 = (float(v) for v in self.bbox.split(","))
            in_box = select(Country.iso2).where(ST_Intersects(Country.boundary, ST_MakeEnvelope(x1, y1, x2, y2, 4326)))
            stmt = stmt.where(Event.id.in_(select(EventCountry.event_id).where(EventCountry.country_iso2.in_(in_box))))
        return stmt


def video_events():
    """Event ids with at least one source report carrying an active (not withdrawn) video."""
    return (
        select(EventSource.event_id)
        .join(ProcessedDocument, ProcessedDocument.id == EventSource.processed_document_id)
        .join(DocumentVideo, DocumentVideo.raw_document_id == ProcessedDocument.raw_document_id)
        .where(DocumentVideo.status == VideoStatus.ACTIVE)
    )


@router.get("", response_model=Page[EventListItem])
def list_events(
    db: DbSession,
    filters: Annotated[EventFilters, Depends()],
    page: Annotated[Pagination, Depends()],
    sort: Literal["event_date", "published_at", "created_at", "updated_at", "source_count"] = "published_at",
    order: Literal["asc", "desc"] = "desc",
) -> Page[EventListItem]:
    stmt = filters.apply(select(Event))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    col = SORTABLE[sort]
    stmt = stmt.order_by(col.asc().nulls_last() if order == "asc" else col.desc().nulls_last(), Event.id)
    rows = list(db.scalars(stmt.offset(page.offset).limit(page.page_size)))
    ids = [r.id for r in rows]
    images = lead_images(db, ids)
    videos = set(db.scalars(video_events().where(EventSource.event_id.in_(ids)))) if ids else set()
    return Page(
        items=[
            EventListItem.model_validate(r).model_copy(
                update={"image_document_id": images.get(r.id), "has_video": r.id in videos}
            )
            for r in rows
        ],
        total=total,
        page=page.page,
        page_size=page.page_size,
    )


def lead_images(db, event_ids: list[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """One downloaded image per event: primary source first, then the earliest report."""
    if not event_ids:
        return {}
    rows = db.execute(
        select(EventSource.event_id, ProcessedDocument.raw_document_id)
        .distinct(EventSource.event_id)
        .join(ProcessedDocument, ProcessedDocument.id == EventSource.processed_document_id)
        .join(DocumentImage, DocumentImage.raw_document_id == ProcessedDocument.raw_document_id)
        .where(EventSource.event_id.in_(event_ids), DocumentImage.status == ImageStatus.OK)
        .order_by(EventSource.event_id, EventSource.is_primary.desc(), EventSource.published_at.asc().nulls_last())
    ).all()
    return dict(rows)


def _detail(db: DbSession, ev: Event) -> EventDetail:
    geojson = db.scalar(select(ST_AsGeoJSON(Event.geom)).where(Event.id == ev.id))
    return EventDetail.model_validate(ev).model_copy(
        update={
            "geometry": json.loads(geojson) if geojson else None,
            "image_document_id": lead_images(db, [ev.id]).get(ev.id),
            "has_video": db.scalar(video_events().where(EventSource.event_id == ev.id).limit(1)) is not None,
        }
    )


@router.get("/{event_id}", response_model=EventDetail)
def get_event(event_id: uuid.UUID, db: DbSession) -> EventDetail:
    ev = db.get(Event, event_id)
    if ev is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    return _detail(db, ev)


@router.patch("/{event_id}", response_model=EventDetail)
def review_event(event_id: uuid.UUID, body: EventReviewUpdate, db: DbSession, user: Reviewer) -> EventDetail:
    ev = db.get(Event, event_id)
    if ev is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    diff = audit.apply_update(ev, body, exclude={"note", "hidden"})
    if body.hidden is not None and body.hidden != (ev.hidden_at is not None):
        diff["hidden"] = {"old": not body.hidden, "new": body.hidden}
        if body.hidden:
            visibility.hide(ev, body.note or "user")
        else:
            visibility.show(ev)
    if diff:
        ev.version += 1
        if body.review_status == ReviewStatus.APPROVED and ev.verification_status != VerificationStatus.HUMAN_REVIEWED:
            db.add(
                VerificationRecord(
                    event_id=ev.id,
                    previous_status=ev.verification_status,
                    new_status=VerificationStatus.HUMAN_REVIEWED,
                    method="human",
                    reviewer_id=user.id,
                    note=body.note,
                )
            )
            diff["verification_status"] = {"old": ev.verification_status.value, "new": "human_reviewed"}
            ev.verification_status = VerificationStatus.HUMAN_REVIEWED
        audit.record(
            db,
            "event.review",
            user=user,
            entity_type="event",
            entity_id=ev.id,
            diff={**diff, **({"note": body.note} if body.note else {})},
        )
    db.commit()
    db.refresh(ev)
    return _detail(db, ev)


@router.get("/{event_id}/history")
def event_history(event_id: uuid.UUID, db: DbSession) -> list[dict]:
    from app.models import AuditLog

    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.entity_type == "event", AuditLog.entity_id == str(event_id))
        .order_by(AuditLog.created_at.desc())
    )
    return [{"action": r.action, "user_id": r.user_id, "diff": r.diff, "created_at": r.created_at} for r in rows]


@router.get(
    "/{event_id}/images/{raw_document_id}",
    response_class=Response,
    responses={200: {"content": {"image/webp": {}}}},
)
def event_image(event_id: uuid.UUID, raw_document_id: uuid.UUID, db: DbSession) -> Response:
    """Re-encoded lead image of one of the event's source reports (never the original file)."""
    belongs = db.scalar(
        select(EventSource.id)
        .join(ProcessedDocument, ProcessedDocument.id == EventSource.processed_document_id)
        .where(EventSource.event_id == event_id, ProcessedDocument.raw_document_id == raw_document_id)
        .limit(1)
    )
    img = db.get(DocumentImage, raw_document_id) if belongs else None
    if img is None or img.status != ImageStatus.OK or not img.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Image not found")
    return Response(
        content=img.data,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=86400", "ETag": f'"{img.sha256}"'},
    )


_YT_ID = re.compile(r"^https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]{11})$")
_VIMEO_ID = re.compile(r"^https://vimeo\.com/(\d{1,12})$")


def _embed(v: DocumentVideo) -> dict | None:
    """Click-to-play player id (YouTube / Vimeo only). The browser builds the player URL from the id; nothing
    loads before the user presses play. Off in offline mode or with MEDIA_EMBEDS_ENABLED=false."""
    s = get_settings()
    if not s.media_embeds_enabled or s.is_offline:
        return None
    if v.provider == "youtube" and (m := _YT_ID.match(v.url)):
        return {"provider": "youtube", "id": m.group(1)}
    if v.provider == "vimeo" and (m := _VIMEO_ID.match(v.url)):
        return {"provider": "vimeo", "id": m.group(1)}
    return None


def _video_out(v: DocumentVideo | None) -> dict | None:
    if v is None:
        return None
    removed = v.status == VideoStatus.REMOVED
    local_ok = not removed and v.local_status == LocalVideoStatus.OK
    return {
        "raw_document_id": str(v.raw_document_id),
        "embed": None if removed else _embed(v),
        "local": {"width": v.local_width, "height": v.local_height, "size": v.local_size} if local_ok else None,
        "url": None if removed else v.url,  # opened in a new tab via safeHref; never embedded
        "provider": v.provider,
        "detected_by": v.detected_by,
        "duration_seconds": v.duration_seconds,
        "license": v.license,
        "credit": v.credit,
        "status": v.status,
    }


@router.get("/{event_id}/videos/{raw_document_id}/play")
def play_local_video(event_id: uuid.UUID, raw_document_id: uuid.UUID, db: DbSession, user: CurrentUser) -> dict:
    """Short-lived URL of the local copy of one of the event's videos (for <video src>; see api/v1/media.py)."""
    belongs = db.scalar(
        select(EventSource.id)
        .join(ProcessedDocument, ProcessedDocument.id == EventSource.processed_document_id)
        .where(EventSource.event_id == event_id, ProcessedDocument.raw_document_id == raw_document_id)
        .limit(1)
    )
    v = db.get(DocumentVideo, raw_document_id) if belongs else None
    if v is None or v.status != VideoStatus.ACTIVE or v.local_status != LocalVideoStatus.OK:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Video not found")
    token = create_token(str(user.id), "media", user.token_version, doc=str(raw_document_id))
    return {"url": f"/api/v1/media/videos/{raw_document_id}?token={token}", "mime": "video/mp4"}


@router.get("/{event_id}/evidence")
def event_evidence(event_id: uuid.UUID, db: DbSession) -> dict:
    """Grounded claims with verbatim quotes and character spans, grouped by source report."""
    from app.models import RawDocument, Source

    ev = db.get(Event, event_id)
    if ev is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    docs = db.execute(
        select(EventSource, ProcessedDocument.language, Source.name, DocumentImage.raw_document_id, DocumentVideo)
        .join(ProcessedDocument, ProcessedDocument.id == EventSource.processed_document_id)
        .join(RawDocument, RawDocument.id == ProcessedDocument.raw_document_id)
        .outerjoin(Source, Source.id == EventSource.source_id)
        .outerjoin(
            DocumentImage,
            (DocumentImage.raw_document_id == RawDocument.id) & (DocumentImage.status == ImageStatus.OK),
        )
        .outerjoin(DocumentVideo, DocumentVideo.raw_document_id == RawDocument.id)
        .where(EventSource.event_id == ev.id)
        .order_by(EventSource.published_at)
    ).all()
    claims = db.scalars(select(EventClaim).where(EventClaim.event_id == ev.id).order_by(EventClaim.id)).all()
    by_doc: dict = {}
    for c in claims:
        by_doc.setdefault(c.processed_document_id, []).append(
            {
                "id": c.id,
                "type": c.claim_type,
                "text": c.text,
                "value": c.value,
                "quote": c.quote,
                "span": [c.span_start, c.span_end],
                "span_verified": c.span_verified,
                "model_version": c.model_version,
            }
        )
    locations = db.scalars(select(EventLocation).where(EventLocation.event_id == ev.id)).all()
    return {
        "documents": [
            {
                "event_source_id": es.id,
                "processed_document_id": es.processed_document_id,
                "source_name": name,
                "url": es.url,
                "title": es.title,
                "language": lang,
                "published_at": es.published_at,
                "is_independent": es.is_independent,
                "syndicated_from": es.syndicated_from,
                "claims": by_doc.get(es.processed_document_id, []),
                "image_document_id": image_doc,
                "video": _video_out(video),
            }
            for es, lang, name, image_doc, video in docs
        ],
        "locations": geocoding.location_view(db, ev, list(locations)),
        "location_attribution": geodata.ATTRIBUTION,
    }
