"""64-bit SimHash for near-duplicate text detection (pure, no framework imports)."""

from __future__ import annotations

import hashlib
import re
import unicodedata

_WORD = re.compile(r"\w+", re.UNICODE)
_MASK = (1 << 64) - 1


def _tokens(text: str) -> list[str]:
    words = _WORD.findall(unicodedata.normalize("NFKC", text).casefold())
    if len(words) < 3:
        return words
    return [" ".join(words[i : i + 3]) for i in range(len(words) - 2)]  # word 3-shingles


def simhash64(text: str | None) -> int | None:
    """Signed 64-bit SimHash (fits PostgreSQL BIGINT). None for empty text."""
    tokens = _tokens(text or "")
    if not tokens:
        return None
    v = [0] * 64
    for t in tokens:
        h = int.from_bytes(hashlib.blake2b(t.encode(), digest_size=8).digest(), "big")
        for i in range(64):
            v[i] += 1 if (h >> i) & 1 else -1
    out = 0
    for i in range(64):
        if v[i] > 0:
            out |= 1 << i
    return out - (1 << 64) if out >= 1 << 63 else out


def hamming(a: int | None, b: int | None) -> int | None:
    if a is None or b is None:
        return None
    return bin((a ^ b) & _MASK).count("1")
