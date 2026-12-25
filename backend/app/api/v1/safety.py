"""Phase 2 safety: danger areas, trip check, gazetteer search and the user's own watch zones.

Province / district level only for anything recent and conflict-related; no positions of forces or launch points,
ever (see app/services/safety.py). Watch zones are personal: each user sees and edits only their own.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DbSession, require_permission
from app.models import GeoAdminArea, User, WatchZone
from app.services import area_summaries, safety

router = APIRouter(tags=["safety"])
Reader = Annotated[User, Depends(require_permission("events:read"))]
Days = Annotated[int, Query(ge=1, le=365)]


@router.get("/safety/danger")
def danger(db: DbSession, user: Reader, level: Annotated[int, Query(ge=1, le=2)] = 1, days: Days = 30) -> dict:
    """Reported conflict / humanitarian / exercise events per province or district over the last N days."""
    return safety.danger_areas(db, level, days)


@router.get("/safety/search")
def search(db: DbSession, user: Reader, q: Annotated[str, Query(min_length=2, max_length=100)]) -> dict:
    return safety.search(db, q)


@router.get("/safety/areas/{area_id}")
def area(area_id: int, db: DbSession, user: Reader, days: Days = 90) -> dict:
    """Trip check: what has been reported in this province / district and around it."""
    out = safety.area_summary(db, area_id, days)
    if out is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown area")
    return out


def _known_area(db, area_id: int) -> None:
    if db.get(GeoAdminArea, area_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown area")


@router.get("/safety/areas/{area_id}/summary")
def area_ai_summary(area_id: int, db: DbSession, user: Reader) -> dict:
    """The AI summary of the listed reports (last 90 days), if one was made. A restatement, not a risk assessment."""
    _known_area(db, area_id)
    return area_summaries.read(db, area_id)


@router.post("/safety/areas/{area_id}/summary", status_code=status.HTTP_202_ACCEPTED)
def request_area_ai_summary(
    area_id: int, db: DbSession, user: Annotated[User, Depends(require_permission("assistant:use"))]
) -> dict:
    """Made on the AI worker (one or two model calls); the client polls the GET above."""
    from app.workers.tasks import summarize_area

    _known_area(db, area_id)
    if not area_summaries.read(db, area_id)["pending"]:
        summarize_area.delay(str(area_summaries.request(db, area_id, user.id).id))
    return area_summaries.read(db, area_id)


class ZoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    area_id: int | None = None
    place_id: int | None = None
    radius_km: int | None = Field(default=None, ge=1, le=200)
    category_slugs: list[str] | None = Field(default=None, max_length=20)


class ZonePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    is_active: bool | None = None
    radius_km: int | None = Field(default=None, ge=1, le=200)
    category_slugs: list[str] | None = Field(default=None, max_length=20)


def _own(db, zone_id: uuid.UUID, user: User) -> WatchZone:
    z = db.get(WatchZone, zone_id)
    if z is None or z.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return z


@router.get("/safety/watch-zones")
def list_zones(db: DbSession, user: Reader) -> list[dict]:
    zones = db.scalars(select(WatchZone).where(WatchZone.user_id == user.id).order_by(WatchZone.created_at)).all()
    return [safety.zone_view(db, z) for z in zones]


@router.post("/safety/watch-zones", status_code=status.HTTP_201_CREATED)
def create_zone(body: ZoneIn, db: DbSession, user: Reader) -> dict:
    try:
        safety.validate_zone(db, user.id, body.area_id, body.place_id, body.radius_km, body.category_slugs, new=True)
    except safety.SafetyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    z = WatchZone(
        user_id=user.id,
        name=body.name,
        area_id=body.area_id,
        place_id=body.place_id,
        radius_km=body.radius_km,
        category_slugs=body.category_slugs,
    )
    db.add(z)
    db.commit()
    db.refresh(z)
    return safety.zone_view(db, z)


@router.patch("/safety/watch-zones/{zone_id}")
def update_zone(zone_id: uuid.UUID, body: ZonePatch, db: DbSession, user: Reader) -> dict:
    z = _own(db, zone_id, user)
    radius = body.radius_km if body.radius_km is not None else z.radius_km
    slugs = body.category_slugs if "category_slugs" in body.model_fields_set else z.category_slugs
    try:
        safety.validate_zone(db, user.id, z.area_id, z.place_id, radius, slugs, new=False)
    except safety.SafetyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.name is not None:
        z.name = body.name
    if body.is_active is not None:
        z.is_active = body.is_active
    z.radius_km, z.category_slugs = radius, slugs
    db.commit()
    db.refresh(z)
    return safety.zone_view(db, z)


@router.delete("/safety/watch-zones/{zone_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_zone(zone_id: uuid.UUID, db: DbSession, user: Reader) -> Response:
    db.delete(_own(db, zone_id, user))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
