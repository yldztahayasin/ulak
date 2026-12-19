"""User administration (users:admin) and self-service password change.

Safety rules: an administrator cannot deactivate themselves or drop their own admin role, and the
last active admin can never be deactivated or demoted (no lock-out). Deactivation, role changes and
password resets bump token_version, which revokes every existing session of that user at once.
Passwords are never returned or logged; the audit log records who changed what, not the secret.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, require_permission
from app.core.security import hash_password, verify_password
from app.domain.passwords import password_problems
from app.models import Role, User
from app.services import audit

router = APIRouter(tags=["users"])
Admin = Annotated[User, Depends(require_permission("users:admin"))]
EMAIL = r"^[^@\s]+@[^@\s]+$"


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    is_active: bool
    roles: list[str]
    last_login_at: datetime | None
    created_at: datetime


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=255, pattern=EMAIL)
    full_name: str | None = Field(default=None, max_length=200)
    password: str = Field(min_length=1, max_length=256)
    roles: list[str] = Field(min_length=1)


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    is_active: bool | None = None
    roles: list[str] | None = Field(default=None, min_length=1)


class PasswordReset(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


def _out(u: User) -> UserOut:
    return UserOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        is_active=u.is_active,
        roles=sorted(r.name for r in u.roles),
        last_login_at=u.last_login_at,
        created_at=u.created_at,
    )


def _roles(db, names: list[str]) -> list[Role]:
    found = list(db.scalars(select(Role).where(Role.name.in_(names))))
    missing = set(names) - {r.name for r in found}
    if missing:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown role(s): {sorted(missing)}")
    return found


def _check_password(password: str, email: str) -> None:
    if problems := password_problems(password, email):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, " ".join(problems))


def _active_admins(db) -> int:
    return (
        db.scalar(
            select(func.count(func.distinct(User.id)))
            .join(User.roles)
            .where(Role.name == "admin", User.is_active.is_(True))
        )
        or 0
    )


def _get(db, user_id: uuid.UUID) -> User:
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return u


@router.get("/roles")
def list_roles(db: DbSession, _: Admin) -> list[dict]:
    return [
        {"name": r.name, "description": r.description, "permissions": sorted(p.code for p in r.permissions)}
        for r in db.scalars(select(Role).order_by(Role.name))
    ]


@router.get("/users", response_model=list[UserOut])
def list_users(db: DbSession, _: Admin) -> list[UserOut]:
    return [_out(u) for u in db.scalars(select(User).order_by(User.email))]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, db: DbSession, admin: Admin) -> UserOut:
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with this e-mail already exists")
    _check_password(body.password, email)
    u = User(
        email=email,
        full_name=(body.full_name or "").strip() or None,
        password_hash=hash_password(body.password),
        roles=_roles(db, body.roles),
    )
    db.add(u)
    db.flush()
    audit.record(db, "user.create", user=admin, entity_type="user", entity_id=u.id, diff={"roles": sorted(body.roles)})
    db.commit()
    db.refresh(u)
    return _out(u)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserUpdate, db: DbSession, admin: Admin) -> UserOut:
    u = _get(db, user_id)
    new_roles = _roles(db, body.roles) if body.roles is not None else list(u.roles)
    new_active = u.is_active if body.is_active is None else body.is_active
    old_names, new_names = sorted(r.name for r in u.roles), sorted(r.name for r in new_roles)

    # lock-out protection, checked before anything changes
    if u.id == admin.id and not new_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot deactivate yourself")
    if u.id == admin.id and "admin" not in new_names:
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot remove your own admin role")
    was_admin = "admin" in old_names and u.is_active
    if was_admin and not ("admin" in new_names and new_active) and _active_admins(db) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "At least one active admin must remain")

    diff: dict = {}
    revoke = False
    if body.full_name is not None and body.full_name.strip() != (u.full_name or ""):
        diff["full_name"] = {"old": u.full_name, "new": body.full_name.strip() or None}
        u.full_name = body.full_name.strip() or None
    if old_names != new_names:
        u.roles = new_roles
        diff["roles"] = {"old": old_names, "new": new_names}
        revoke = True
    if new_active != u.is_active:
        diff["is_active"] = {"old": u.is_active, "new": new_active}
        u.is_active = new_active
        revoke = revoke or not new_active
    if revoke:
        u.token_version += 1  # ends every session: new permissions apply at the next login
    if diff:
        audit.record(db, "user.update", user=admin, entity_type="user", entity_id=u.id, diff=diff)
    db.commit()
    db.refresh(u)
    return _out(u)


@router.post("/users/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(user_id: uuid.UUID, body: PasswordReset, db: DbSession, admin: Admin) -> None:
    """Admin sets a new password (e.g. forgotten); all sessions of the user end."""
    u = _get(db, user_id)
    _check_password(body.password, u.email)
    u.password_hash = hash_password(body.password)
    u.token_version += 1
    audit.record(db, "user.password_reset", user=admin, entity_type="user", entity_id=u.id)
    db.commit()


@router.post("/auth/password", status_code=status.HTTP_204_NO_CONTENT)
def change_own_password(body: PasswordChange, db: DbSession, user: CurrentUser) -> None:
    """Any signed-in user. Requires the current password; other sessions end (this one must log in again)."""
    if not verify_password(body.current_password, user.password_hash):
        audit.record(db, "user.password_change_failed", user=user, entity_type="user", entity_id=user.id)
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Current password is wrong")
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Yeni parola eskisiyle aynı olamaz.")
    _check_password(body.new_password, user.email)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    audit.record(db, "user.password_change", user=user, entity_type="user", entity_id=user.id)
    db.commit()
