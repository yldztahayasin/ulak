"""Password policy (pure). Length over complexity rules (NIST SP 800-63B): at least 12 characters,
not the e-mail address, not a well-known password, not one repeated character."""

from __future__ import annotations

MIN_LENGTH = 12
MAX_LENGTH = 256
_COMMON = {
    "password1234", "123456789012", "qwertyuiopas", "passwordpassword", "adminadmin12",
    "stratosstratos", "changemechangeme", "111111111111", "abcdefghijkl", "parola123456",
    "sifre1234567", "şifre1234567", "iloveyou1234", "welcome12345", "letmein12345",
}  # fmt: skip


def password_problems(password: str, email: str | None = None) -> list[str]:
    """Empty list = acceptable. Messages are user-facing (Turkish)."""
    problems: list[str] = []
    if len(password) < MIN_LENGTH:
        problems.append(f"Parola en az {MIN_LENGTH} karakter olmalı.")
    if len(password) > MAX_LENGTH:
        problems.append(f"Parola en fazla {MAX_LENGTH} karakter olabilir.")
    low = password.lower()
    if email and (low == email.lower() or low == email.split("@")[0].lower()):
        problems.append("Parola e-posta adresiyle aynı olamaz.")
    if low in _COMMON:
        problems.append("Bu parola çok yaygın.")
    if password and len(set(password)) == 1:
        problems.append("Parola tek bir karakterin tekrarı olamaz.")
    return problems
