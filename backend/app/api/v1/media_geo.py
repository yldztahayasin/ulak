"""Phase 3: place-name suggestions for event images (local vision model), approved by an analyst.

Reading suggestions needs events:read; asking for one and deciding needs events:review. No endpoint returns a
coordinate from the model: candidates are gazetteer names and levels, in the listing also the gazetteer point of a
suggested town (`city_point`, not where the photo was taken) and, for reviewers, the camera GPS (`camera_point`);
an approved candidate becomes an ordinary
event location and is served by the normal location rules (recent conflict events at district level).
"""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select

from app.api.deps import DbSession, require_permission, user_permissions
from app.domain.exif import date_check
from app.models import AnalystImage, DocumentImage, Event, MediaGeoAnalysis, User
from app.services import media_geo
from app.services.media import UPLOAD_MAX_BYTES

router = APIRouter(tags=["media-geo"])
Reader = Annotated[User, Depends(require_permission("events:read"))]
Reviewer = Annotated[User, Depends(require_permission("events:review"))]


def get_enqueue() -> Callable[[uuid.UUID], None]:
    def enqueue(analysis_id: uuid.UUID) -> None:
        from app.workers.tasks import media_geo_analyze

        # an analyst is waiting: the priority queue (same GPU worker) jumps the news backlog
        media_geo_analyze.apply_async(args=[str(analysis_id)], queue="priority")

    return enqueue


Enqueue = Annotated[Callable[[uuid.UUID], None], Depends(get_enqueue)]


def _http(exc: media_geo.MediaGeoError) -> HTTPException:
    return HTTPException(exc.code, str(exc))


@router.get("/events/{event_id}/media-geo")
def list_for_event(event_id: uuid.UUID, db: DbSession, user: Reader) -> dict:
    ev = db.get(Event, event_id)
    if ev is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
    images = media_geo.event_images(db, event_id)
    exifs = dict(
        db.execute(
            select(DocumentImage.raw_document_id, DocumentImage.exif).where(
                DocumentImage.raw_document_id.in_([i for i, _ in images])
            )
        ).all()
    )
    day = ev.event_date or (ev.published_at.date() if ev.published_at else None)
    analyses = db.scalars(
        select(MediaGeoAnalysis)
        .where(MediaGeoAnalysis.event_id == event_id)
        .order_by(MediaGeoAnalysis.created_at.desc())
    ).all()
    views = [media_geo.view(a) for a in analyses]
    media_geo.add_city_points(db, views)
    if "events:review" in user_permissions(user):
        media_geo.add_camera_points(analyses, views)
    by_image: dict[uuid.UUID, list] = {}
    for a, v in zip(analyses, views, strict=True):
        by_image.setdefault(a.raw_document_id or a.analyst_image_id, []).append(v)
    uploads = db.execute(
        select(AnalystImage.id, AnalystImage.filename, AnalystImage.note, AnalystImage.exif, AnalystImage.created_at)
        .where(AnalystImage.event_id == event_id)
        .order_by(AnalystImage.created_at)
    ).all()
    return {
        "images": [
            {
                "raw_document_id": str(rid),
                "title": title,
                "exif": exifs.get(rid),
                "date_check": date_check(exifs.get(rid), day),
                "analyses": by_image.get(rid, []),
            }
            for rid, title in images
        ],
        "uploads": [
            {
                "id": str(uid),
                "filename": fname,
                "note": note,
                "exif": exif,
                "date_check": date_check(exif, day),
                "analyses": by_image.get(uid, []),
            }
            for uid, fname, note, exif, _ in uploads
        ],
        "note": "Suggestions from a local vision model; a location is created only when an analyst approves a "
        "gazetteer match. Photos showing forces, equipment or launches are not geolocated.",
    }


@router.post("/events/{event_id}/media-geo/{raw_document_id}", status_code=status.HTTP_202_ACCEPTED)
def ask(event_id: uuid.UUID, raw_document_id: uuid.UUID, db: DbSession, user: Reviewer, enqueue: Enqueue) -> dict:
    try:
        a = media_geo.request(db, event_id, raw_document_id, user)
    except media_geo.MediaGeoError as exc:
        raise _http(exc) from exc
    enqueue(a.id)
    return media_geo.view(a)


class ApproveIn(BaseModel):
    index: int = Field(ge=0, le=10)


def _get(db, analysis_id: uuid.UUID, user: User) -> MediaGeoAnalysis:
    a = db.get(MediaGeoAnalysis, analysis_id)
    # not attached to an event: only the uploader may see or use it
    if a is None or (a.event_id is None and a.requested_by != user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return a


@router.post("/media-geo/{analysis_id}/approve")
def approve(analysis_id: uuid.UUID, body: ApproveIn, db: DbSession, user: Reviewer) -> dict:
    a = _get(db, analysis_id, user)
    try:
        loc = media_geo.approve(db, a, body.index, user)
    except media_geo.MediaGeoError as exc:
        raise _http(exc) from exc
    return {**media_geo.view(a), "location_id": loc.id}


@router.post("/media-geo/{analysis_id}/reject")
def reject(analysis_id: uuid.UUID, db: DbSession, user: Reviewer) -> dict:
    a = _get(db, analysis_id, user)
    try:
        media_geo.reject(db, a, user)
    except media_geo.MediaGeoError as exc:
        raise _http(exc) from exc
    return media_geo.view(a)


class ShadowIn(BaseModel):
    time_utc: AwareDatetime = Field(description="When the photo was taken, with UTC offset")
    object_height: float = Field(gt=0, le=10_000)
    shadow_length: float = Field(gt=0, le=100_000)
    tolerance_deg: float = Field(default=2.0, ge=0.5, le=10)
    time_uncertainty_min: int = Field(default=0, ge=0, le=180)


@router.post("/media-geo/{analysis_id}/shadow-check")
def shadow_check(analysis_id: uuid.UUID, body: ShadowIn, db: DbSession, user: Reviewer) -> dict:
    """ShadowFinder-style aid: is each suggested place consistent with the sun elevation measured from a shadow?
    Returns verdicts and country names only, never a coordinate or a band; not stored."""
    a = _get(db, analysis_id, user)
    try:
        return media_geo.shadow_check(
            db,
            a,
            body.time_utc,
            body.object_height,
            body.shadow_length,
            user,
            tolerance_deg=body.tolerance_deg,
            time_uncertainty_min=body.time_uncertainty_min,
        )
    except media_geo.MediaGeoError as exc:
        raise _http(exc) from exc


MAX_UPLOAD = UPLOAD_MAX_BYTES


async def _read(file: UploadFile) -> bytes:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Image larger than 20 MB")
    return data


@router.post("/events/{event_id}/media-geo-uploads", status_code=status.HTTP_202_ACCEPTED)
async def upload(
    event_id: uuid.UUID,
    db: DbSession,
    user: Reviewer,
    enqueue: Enqueue,
    file: Annotated[UploadFile, File(description="JPEG, PNG, WebP or GIF")],
    note: Annotated[str | None, Form(max_length=1000)] = None,
) -> dict:
    """Attach an image to the event and ask for place suggestions. Stored re-encoded without EXIF; the
    original file and its GPS are not stored. Same screening and analyst approval as news images."""
    data = await _read(file)
    try:
        a = media_geo.upload(db, event_id, data, user, filename=file.filename, note=note)
    except media_geo.MediaGeoError as exc:
        raise _http(exc) from exc
    enqueue(a.id)
    return media_geo.view(a)


@router.get(
    "/events/{event_id}/media-geo-uploads/{image_id}",
    response_class=Response,
    responses={200: {"content": {"image/webp": {}}}},
)
def uploaded_image(event_id: uuid.UUID, image_id: uuid.UUID, db: DbSession, user: Reader) -> Response:
    ai = db.get(AnalystImage, image_id)
    if ai is None or ai.event_id != event_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Image not found")
    return Response(
        content=ai.data,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=86400", "ETag": f'"{ai.sha256}"'},
    )


@router.post("/media-geo/{analysis_id}/exif-gps")
async def exif_gps(
    analysis_id: uuid.UUID,
    db: DbSession,
    user: Reviewer,
    file: Annotated[UploadFile, File(description="the same original file, re-sent after screening")],
) -> dict:
    a = _get(db, analysis_id, user)
    data = await _read(file)
    try:
        media_geo.add_upload_gps(db, a, data, user)
    except media_geo.MediaGeoError as exc:
        raise _http(exc) from exc
    return media_geo.view(a)
