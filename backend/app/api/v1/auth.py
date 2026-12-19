import uuid
from datetime import UTC, datetime
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, user_permissions
from app.core.security import create_token, decode_token, verify_password
from app.models import User
from app.services import audit, metrics
from app.services.login_throttle import LoginThrottle, get_login_throttle

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    # Plain str: EmailStr rejects special-use domains (.local/.test) used on closed networks.
    email: str = Field(min_length=3, max_length=255, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=1, max_length=256)


class RefreshIn(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    roles: list[str]
    permissions: list[str]


def _issue(user: User) -> TokenPair:
    return TokenPair(
        access_token=create_token(str(user.id), "access", user.token_version),
        refresh_token=create_token(str(user.id), "refresh", user.token_version),
    )


@router.post("/login", response_model=TokenPair)
def login(
    body: LoginIn,
    db: DbSession,
    request: Request,
    response: Response,
    throttle: Annotated[LoginThrottle, Depends(get_login_throttle)],
) -> TokenPair:
    email = body.email.lower()
    ip = request.client.host if request.client else None
    if (wait := throttle.retry_after(email, ip)) is not None:
        metrics.LOGIN_FAILURES.labels("throttled").inc()
        audit.record(db, "auth.login_throttled", entity_type="user", entity_id=email)
        db.commit()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed logins, try later", headers={"Retry-After": str(wait)}
        )
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        throttle.record_failure(email, ip)
        metrics.LOGIN_FAILURES.labels("invalid_credentials").inc()
        audit.record(db, "auth.login_failed", entity_type="user", entity_id=email)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    throttle.record_success(email)
    response.headers["Cache-Control"] = "no-store"
    user.last_login_at = datetime.now(UTC)
    audit.record(db, "auth.login", user=user, entity_type="user", entity_id=user.id)
    db.commit()
    return _issue(user)


@router.post("/refresh", response_model=TokenPair)
def refresh(body: RefreshIn, db: DbSession) -> TokenPair:
    try:
        payload = decode_token(body.refresh_token, "refresh")
        user = db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token") from None
    if user is None or not user.is_active or payload.get("tv") != user.token_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    return _issue(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(user: CurrentUser, db: DbSession) -> None:
    """Revokes all tokens of the user (token_version bump)."""
    user.token_version += 1
    audit.record(db, "auth.logout", user=user, entity_type="user", entity_id=user.id)
    db.commit()


@router.get("/me", response_model=MeOut)
def me(user: CurrentUser) -> MeOut:
    return MeOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        roles=sorted(r.name for r in user.roles),
        permissions=sorted(user_permissions(user)),
    )
