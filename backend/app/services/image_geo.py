"""Images located on their own page ("Görselden Konum"), without an event.

Same analysis as event images (services/media_geo.py). Until the uploader attaches an image to an event it is private
to them, cannot be approved onto the map and is deleted after KEEP_DAYS. Attached, it is an ordinary event upload.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.orm import Session

from app.domain.enums import MediaGeoStatus
from app.models import AnalystImage, AuditLog, Event, MediaGeoAnalysis, User
from app.services import audit, media_geo
from app.services.media_geo import MediaGeoError

KEEP_DAYS = 7
DAILY_LIMIT = 20  # per user; one analysis takes minutes on the GPU shared with the news queue
USES_MODEL = ("image_geo.upload", "image_geo.retry", "image_geo.satellite")


def used_today(db: Session, user: User) -> int:
    """Counted in the audit log, so deleting an image does not give the slot back."""
    return (
        db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.user_id == user.id,
                AuditLog.action.in_(USES_MODEL),
                AuditLog.created_at > datetime.now(UTC) - timedelta(hours=24),
            )
        )
        or 0
    )


def check_limit(db: Session, user: User) -> None:
    if used_today(db, user) >= DAILY_LIMIT:
        raise MediaGeoError(f"daily limit reached ({DAILY_LIMIT} images per 24 hours)", 429)


def upload(db: Session, raw: bytes, user: User, filename: str | None, note: str | None) -> MediaGeoAnalysis:
    check_limit(db, user)
    return media_geo.upload(db, None, raw, user, filename=filename, note=note)


def upload_satellite(db: Session, raw: bytes, user: User, filename: str | None, note: str | None) -> AnalystImage:
    """Stored only: the vision model has nothing to do with a satellite image. The search (services/satellite.py)
    is started from the page and takes the daily slot. retry() analyses it as a photo if the choice was wrong."""
    check_limit(db, user)
    ai = media_geo.store_image(db, None, raw, user, filename, note)
    audit.record(db, "image_geo.upload_satellite", user=user, entity_type="analyst_image", entity_id=ai.id)
    db.commit()
    return ai


def get(db: Session, image_id: uuid.UUID, user: User) -> AnalystImage:
    ai = db.get(AnalystImage, image_id)
    if ai is None or ai.event_id is not None or ai.uploaded_by != user.id:
        raise MediaGeoError("image not found", 404)
    return ai


def listing(db: Session, user: User) -> list[dict]:
    from app.services import satellite  # imports this module

    images = db.scalars(
        select(AnalystImage)
        .where(AnalystImage.uploaded_by == user.id, AnalystImage.event_id.is_(None))
        .order_by(AnalystImage.created_at.desc())
    ).all()
    analyses = list(
        db.scalars(
            select(MediaGeoAnalysis)
            .where(MediaGeoAnalysis.analyst_image_id.in_([i.id for i in images]))
            .order_by(MediaGeoAnalysis.created_at.desc())
        )
    )
    views = [media_geo.view(a) for a in analyses]
    media_geo.add_city_points(db, views)
    media_geo.add_camera_points(analyses, views)
    by_image: dict[uuid.UUID | None, list[dict]] = {}
    for a, v in zip(analyses, views, strict=True):
        by_image.setdefault(a.analyst_image_id, []).append(v)
    searches = satellite.views_by_image(db, [i.id for i in images])
    return [
        {
            "id": str(i.id),
            "filename": i.filename,
            "note": i.note,
            "exif": i.exif,
            "created_at": i.created_at.isoformat(),
            "expires_at": (i.created_at + timedelta(days=KEEP_DAYS)).isoformat(),
            "analyses": by_image.get(i.id, []),
            "satellite": searches.get(i.id),
        }
        for i in images
    ]


def retry(db: Session, image_id: uuid.UUID, user: User) -> MediaGeoAnalysis:
    ai = get(db, image_id, user)
    last = db.scalar(
        select(MediaGeoAnalysis)
        .where(MediaGeoAnalysis.analyst_image_id == ai.id)
        .order_by(MediaGeoAnalysis.created_at.desc())
        .limit(1)
    )
    if last is not None and last.status != MediaGeoStatus.FAILED:
        raise MediaGeoError("only failed analyses can be retried", 409)
    check_limit(db, user)
    a = MediaGeoAnalysis(
        analyst_image_id=ai.id, requested_by=user.id, candidates=last.candidates if last is not None else None
    )
    db.add(a)
    audit.record(db, "image_geo.retry", user=user, entity_type="analyst_image", entity_id=ai.id)
    db.commit()
    return a


def attach(db: Session, image_id: uuid.UUID, event_id: uuid.UUID, user: User) -> None:
    """From here on everyone who can open the event sees the image; approval works as for any event image."""
    ai = get(db, image_id, user)
    ev = db.get(Event, event_id)
    if ev is None or ev.merged_into_id is not None or ev.hidden_at is not None:
        raise MediaGeoError("event not found", 404)
    ai.event_id = ev.id
    if not db.scalar(select(func.count()).where(MediaGeoAnalysis.analyst_image_id == ai.id)):
        ai.original_data = None  # otherwise cleared by the analysis
    db.execute(update(MediaGeoAnalysis).where(MediaGeoAnalysis.analyst_image_id == ai.id).values(event_id=ev.id))
    audit.record(
        db,
        "image_geo.attach",
        user=user,
        entity_type="event",
        entity_id=ev.id,
        diff={"analyst_image": {"old": None, "new": str(ai.id)}},
    )
    db.commit()


def remove(db: Session, image_id: uuid.UUID, user: User) -> None:
    ai = get(db, image_id, user)
    audit.record(db, "image_geo.delete", user=user, entity_type="analyst_image", entity_id=ai.id)
    db.execute(delete(AnalystImage).where(AnalystImage.id == ai.id))  # analyses go with it (FK cascade)
    db.commit()


def purge(db: Session) -> int:
    res: CursorResult = db.execute(  # type: ignore[assignment]
        delete(AnalystImage).where(
            AnalystImage.event_id.is_(None), AnalystImage.created_at < datetime.now(UTC) - timedelta(days=KEEP_DAYS)
        )
    )
    db.commit()
    return res.rowcount
