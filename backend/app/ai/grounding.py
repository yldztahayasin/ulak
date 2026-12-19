"""Evidence grounding: an extracted value is kept only if its quote exists in the source text.

Matching is done on a normalized form (casefold, unified quotes/dashes, collapsed whitespace) while keeping a
map back to original character offsets, so every accepted quote has an exact (start, end) span in clean_text.
"""

from __future__ import annotations

import re
import unicodedata

_QUOTES = str.maketrans(
    {
        "’": "'",
        "‘": "'",
        "‚": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "«": '"',
        "»": '"',
        "–": "-",
        "—": "-",
        "‑": "-",
        "\xa0": " ",
    }
)
MIN_QUOTE_CHARS = 3


def _normalize_with_map(text: str) -> tuple[str, list[int]]:
    out: list[str] = []
    index: list[int] = []
    prev_space = False
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKC", ch).translate(_QUOTES).casefold():
            if c.isspace():
                if prev_space:
                    continue
                c, prev_space = " ", True
            else:
                prev_space = False
            out.append(c)
            index.append(i)
    return "".join(out), index


def _normalize(text: str) -> str:
    return _normalize_with_map(text)[0].strip()


class Grounder:
    def __init__(self, source_text: str):
        self.source = source_text
        self._norm, self._map = _normalize_with_map(source_text)

    def find(self, quote: str | None) -> tuple[int, int] | None:
        """Span (start, end) of quote in the source text, or None when not found verbatim."""
        if not quote:
            return None
        q = _normalize(quote).strip(" .,;:\"'")
        if len(q) < MIN_QUOTE_CHARS:
            return None
        pos = self._norm.find(q)
        if pos < 0:
            return None
        start = self._map[pos]
        end = self._map[pos + len(q) - 1] + 1
        return start, end

    def supports(self, quote: str | None, *must_contain: str | None) -> tuple[int, int] | None:
        """Quote must be in the source AND mention at least one of the given names (if any are given)."""
        span = self.find(quote)
        if span is None:
            return None
        names = [n for n in must_contain if n]
        if names:
            nq = _normalize(quote or "")
            if not any(_normalize(n) in nq for n in names):
                return None
        return span


_DIGITS = re.compile(r"\d+")

MONTH_NAMES: dict[int, list[str]] = {
    1: ["ocak", "january", "jan", "janvier", "januar", "enero", "gennaio", "январ"],
    2: ["şubat", "subat", "february", "feb", "février", "fevrier", "februar", "febrero", "febbraio", "феврал"],
    3: ["mart", "march", "mar", "mars", "märz", "marz", "marzo", "март"],
    4: ["nisan", "april", "apr", "avril", "abril", "aprile", "апрел"],
    5: ["mayıs", "mayis", "may", "mai", "mayo", "maggio", "мая", "май"],
    6: ["haziran", "june", "jun", "juin", "juni", "junio", "giugno", "июн"],
    7: ["temmuz", "july", "jul", "juillet", "juli", "julio", "luglio", "июл"],
    8: ["ağustos", "agustos", "august", "aug", "août", "aout", "agosto", "август"],
    9: ["eylül", "eylul", "september", "sep", "sept", "septembre", "septiembre", "settembre", "сентябр"],
    10: ["ekim", "october", "oct", "octobre", "oktober", "octubre", "ottobre", "октябр"],
    11: ["kasım", "kasim", "november", "nov", "novembre", "noviembre", "ноябр"],
    12: ["aralık", "aralik", "december", "dec", "décembre", "decembre", "dezember", "diciembre", "dicembre", "декабр"],
}


_LETTERS = "a-zа-яçğıöşüéèêûôâîäëïñ"


def _month_pattern(name: str) -> str:
    # Full names may carry suffixes (TR "Aralık'ta"/"Aralıkta", RU declension); 3-letter abbreviations must end
    # at a word boundary ("may" != "maybe", "mar" != "market")
    tail = rf"(?![{_LETTERS}])" if len(name) <= 3 else ""
    return rf"(?<![{_LETTERS}]){re.escape(name)}{tail}"


def date_parts_in_quote(quote: str, year: int, month: int | None, day: int | None) -> dict[str, bool]:
    """Which parts of a date literally appear in the quote. Used to forbid dates the source doesn't state."""
    nq = _normalize(quote)
    nums = [int(n) for n in _DIGITS.findall(nq) if len(n) <= 4]
    has_year = year in nums
    has_month = month is not None and (
        any(re.search(_month_pattern(m), nq) for m in MONTH_NAMES.get(month, []))
        or (month in nums and (day is None or day in nums) and len(nums) >= 2)
    )
    has_day = day is not None and day in nums
    return {"year": has_year, "month": bool(has_month), "day": has_day}
