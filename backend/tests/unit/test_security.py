import jwt
import pytest

from app.core.security import create_token, decode_token, hash_password, verify_password


def test_password_hash_roundtrip():
    h = hash_password("s3cret-pass")
    assert h != "s3cret-pass"
    assert verify_password("s3cret-pass", h)
    assert not verify_password("wrong", h)
    assert not verify_password("x", "not-a-hash")


def test_token_type_enforced():
    access = create_token("user-1", "access", 3)
    payload = decode_token(access, "access")
    assert payload["sub"] == "user-1" and payload["tv"] == 3
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(access, "refresh")


def test_tampered_token_rejected():
    token = create_token("user-1", "access")
    with pytest.raises(jwt.PyJWTError):
        decode_token(token[:-2] + ("A" if token[-2] != "A" else "B") + token[-1], "access")
