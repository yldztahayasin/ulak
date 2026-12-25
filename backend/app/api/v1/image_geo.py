"""Image location page: upload an image without an event and see where it may have been taken.

Every endpoint needs events:review and works on the caller's own images only; another user's image is a 404. An image
reaches the map only after it is attached to an event and a suggestion is approved there (api/v1/media_geo.py).
"""

import uuid
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from pydantic import BaseModel

from app.api.deps import DbSession
from app.api.v1.media_geo import Enqueue, Reviewer, _http, _read
from app.services import image_geo, satellite
from app.services.media_geo import MediaGeoError, view

router = APIRouter(prefix="/image-geo", tags=["image-geo"])


def get_satellite_enqueue() -> Callable[[uuid.UUID], None]:
    from app.workers.tasks import satellite_search

    return lambda search_id: satellite_search.apply_async(args=[str(search_id)])


SatelliteEnqueue = Annotated[Callable[[uuid.UUID], None], Depends(get_satellite_enqueue)]


@router.get("")
def list_mine(db: DbSession, user: Reviewer) -> dict:
    return {
        "images": image_geo.listing(db, user),
        "keep_days": image_geo.KEEP_DAYS,
        "daily_limit": image_geo.DAILY_LIMIT,
        "used_today": image_geo.used_today(db, user),
        "satellite_enabled": satellite.enabled(),
    }


@router.get("/places")
def places(db: DbSession, user: Reviewer, q: Annotated[str, Query(min_length=2, max_length=100)]) -> dict:
    return {"items": satellite.places(db, q)}


class SatelliteIn(BaseModel):
    geonameid: int | None = None  # none: search the whole Earth (wide views only)


@router.post("/{image_id}/satellite", status_code=status.HTTP_202_ACCEPTED)
def satellite_start(
    image_id: uuid.UUID, body: SatelliteIn, db: DbSession, user: Reviewer, enqueue: SatelliteEnqueue
) -> dict:
    try:
        s = satellite.request(db, image_id, user, body.geonameid)
    except MediaGeoError as exc:
        raise _http(exc) from exc
    enqueue(s.id)
    return satellite.view(s)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def upload(
    db: DbSession,
    user: Reviewer,
    enqueue: Enqueue,
    file: Annotated[UploadFile, File(description="JPEG, PNG, WebP or GIF")],
    note: Annotated[str | None, Form(max_length=1000)] = None,
    kind: Annotated[Literal["photo", "satellite"], Form()] = "photo",
) -> dict:
    data = await _read(file)
    try:
        if kind == "satellite":
            return {"id": str(image_geo.upload_satellite(db, data, user, file.filename, note).id)}
        a = image_geo.upload(db, data, user, filename=file.filename, note=note)
    except MediaGeoError as exc:
        raise _http(exc) from exc
    enqueue(a.id)
    return {"id": str(a.analyst_image_id)}


@router.get("/{image_id}/image", response_class=Response, responses={200: {"content": {"image/webp": {}}}})
def image(image_id: uuid.UUID, db: DbSession, user: Reviewer) -> Response:
    try:
        ai = image_geo.get(db, image_id, user)
    except MediaGeoError as exc:
        raise _http(exc) from exc
    return Response(content=ai.data, media_type="image/webp", headers={"Cache-Control": "private, no-store"})


@router.post("/{image_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry(image_id: uuid.UUID, db: DbSession, user: Reviewer, enqueue: Enqueue) -> dict:
    try:
        a = image_geo.retry(db, image_id, user)
    except MediaGeoError as exc:
        raise _http(exc) from exc
    enqueue(a.id)
    return view(a)


class AttachIn(BaseModel):
    event_id: uuid.UUID


@router.post("/{image_id}/attach")
def attach(image_id: uuid.UUID, body: AttachIn, db: DbSession, user: Reviewer) -> dict:
    try:
        image_geo.attach(db, image_id, body.event_id, user)
    except MediaGeoError as exc:
        raise _http(exc) from exc
    return {"event_id": str(body.event_id)}


@router.delete("/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove(image_id: uuid.UUID, db: DbSession, user: Reviewer) -> None:
    try:
        image_geo.remove(db, image_id, user)
    except MediaGeoError as exc:
        raise _http(exc) from exc
