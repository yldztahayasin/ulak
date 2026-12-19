from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import get_settings

_hasher = PasswordHasher()
ALGORITHM = "HS256"

TokenType = Literal["access", "refresh", "media"]
MEDIA_TOKEN_TTL = timedelta(hours=2)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_token(subject: str, token_type: TokenType, token_version: int = 0, **extra: Any) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    ttl = {
        "access": timedelta(minutes=s.jwt_access_ttl_minutes),
        "refresh": timedelta(days=s.jwt_refresh_ttl_days),
        "media": MEDIA_TOKEN_TTL,  # one video file, for a <video> element that cannot send headers
    }[token_type]
    payload = {"sub": subject, "type": token_type, "tv": token_version, "iat": now, "exp": now + ttl, **extra}
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str, expected_type: TokenType) -> dict[str, Any]:
    """Raises jwt.PyJWTError on any problem."""
    payload = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGORITHM])
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError("wrong token type")
    return payload
