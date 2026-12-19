"""Phase 9: in-app notifications and saved filters / subscriptions (own records only)."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from app.api.deps import CurrentUser, DbSession, require_permission
from app.api.v1.reports import ReportParams
from app.models import Notification, SavedFilter, User

router = APIRouter(tags=["notifications"])
Reader = Annotated[User, Depends(require_permission("events:read"))]


def _n(n: Notification) -> dict:
    return {
        "id": str(n.id),
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "payload": n.payload,
        "read_at": n.read_at.isoformat() if n.read_at else None,
        "created_at": n.created_at.isoformat(),
    }


@router.get("/notifications")
def list_notifications(
    db: DbSession, user: CurrentUser, unread: bool = False, limit: Annotated[int, Query(ge=1, le=100)] = 30
) -> dict:
    q = select(Notification).where(Notification.user_id == user.id)
    if unread:
        q = q.where(Notification.read_at.is_(None))
    rows = db.scalars(q.order_by(Notification.created_at.desc()).limit(limit))
    count = db.scalar(select(func.count()).where(Notification.user_id == user.id, Notification.read_at.is_(None)))
    return {"items": [_n(n) for n in rows], "unread": count or 0}


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: uuid.UUID, db: DbSession, user: CurrentUser) -> dict:
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    n.read_at = n.read_at or datetime.now(UTC)
    db.commit()
    return _n(n)


@router.post("/notifications/read-all")
def mark_all_read(db: DbSession, user: CurrentUser) -> dict:
    res = db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    db.commit()
    return {"updated": res.rowcount}


# ---------------------------------------------------------------- saved filters / subscriptions
class FilterSpec(ReportParams):
    q: str | None = Field(default=None, max_length=200)


class SavedFilterIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    filters: FilterSpec
    is_subscription: bool = False
    # Only in-app delivery exists; e-mail/webhook would send data to external systems and are not configured.
    notify_channels: list[Literal["in_app"]] = ["in_app"]


def _sf(s: SavedFilter) -> dict:
    return {
        "id": str(s.id),
        "name": s.name,
        "filters": s.filters,
        "is_subscription": s.is_subscription,
        "notify_channels": s.notify_channels or [],
        "last_notified_at": s.last_notified_at.isoformat() if s.last_notified_at else None,
        "created_at": s.created_at.isoformat(),
    }


@router.get("/saved-filters")
def list_saved(db: DbSession, user: Reader) -> list[dict]:
    rows = db.scalars(select(SavedFilter).where(SavedFilter.user_id == user.id).order_by(SavedFilter.created_at))
    return [_sf(s) for s in rows]


@router.post("/saved-filters", status_code=status.HTTP_201_CREATED)
def create_saved(body: SavedFilterIn, db: DbSession, user: Reader) -> dict:
    n = db.scalar(select(func.count()).where(SavedFilter.user_id == user.id)) or 0
    if n >= 50:
        raise HTTPException(status.HTTP_409_CONFLICT, "At most 50 saved filters per user")
    s = SavedFilter(
        user_id=user.id,
        name=body.name,
        filters=body.filters.model_dump(mode="json", exclude_none=True, exclude={"language"}),
        is_subscription=body.is_subscription,
        notify_channels=list(body.notify_channels),
        last_notified_at=datetime.now(UTC),  # only events created from now on are "new"
    )
    db.add(s)
    db.commit()
    return _sf(s)


class SavedFilterPatch(BaseModel):
    is_subscription: bool | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)


@router.patch("/saved-filters/{filter_id}")
def update_saved(filter_id: uuid.UUID, body: SavedFilterPatch, db: DbSession, user: Reader) -> dict:
    s = db.get(SavedFilter, filter_id)
    if s is None or s.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if body.is_subscription is not None:
        if body.is_subscription and not s.is_subscription:
            s.last_notified_at = datetime.now(UTC)
        s.is_subscription = body.is_subscription
    if body.name is not None:
        s.name = body.name
    db.commit()
    return _sf(s)


@router.delete("/saved-filters/{filter_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved(filter_id: uuid.UUID, db: DbSession, user: Reader) -> Response:
    s = db.get(SavedFilter, filter_id)
    if s is None or s.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    db.delete(s)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


ChannelInfo = {"in_app": "active", "email": "not_configured", "webhook": "not_configured"}


@router.get("/notifications/channels")
def channels(user: CurrentUser) -> dict:
    return ChannelInfo
