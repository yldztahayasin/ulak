from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import DbSession, require_permission
from app.core.config import get_settings
from app.models import SystemSetting, User
from app.services import audit

router = APIRouter(prefix="/settings", tags=["settings"])
Admin = Annotated[User, Depends(require_permission("settings:write"))]


class SettingOut(BaseModel):
    key: str
    value: Any
    description: str | None
    is_public: bool


class SettingUpdate(BaseModel):
    value: Any


@router.get("/public")
def public_settings(db: DbSession) -> dict:
    """Non-sensitive settings for the UI (no secrets, no auth)."""
    s = get_settings()
    rows = db.scalars(select(SystemSetting).where(SystemSetting.is_public.is_(True)))
    return {"mode": s.stratos_mode, "default_locale": s.default_locale, **{r.key: r.value for r in rows}}


@router.get("", response_model=list[SettingOut])
def list_settings(db: DbSession, _: Admin) -> list[SystemSetting]:
    return list(db.scalars(select(SystemSetting).order_by(SystemSetting.key)))


@router.patch("/{key}", response_model=SettingOut)
def update_setting(key: str, body: SettingUpdate, db: DbSession, user: Admin) -> SystemSetting:
    row = db.get(SystemSetting, key)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown setting")
    if row.value is not None and body.value is not None and type(row.value) is not type(body.value):
        # keep types stable (e.g. thresholds stay numeric); int->float allowed
        if not (
            isinstance(row.value, (int, float))
            and isinstance(body.value, (int, float))
            and not isinstance(body.value, bool)
        ):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Value type mismatch")
    audit.record(
        db,
        "setting.update",
        user=user,
        entity_type="setting",
        entity_id=key,
        diff={"value": {"old": row.value, "new": body.value}},
    )
    row.value = body.value
    row.updated_by = user.id
    db.commit()
    return row
