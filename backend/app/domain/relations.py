"""Acts between states ("who did what with whom"): vocabulary, evidence check and grouping into topics. Pure."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

ORGANIZATIONS = ("EU", "NATO", "UN")  # collective actors next to ISO 3166 countries
_ALIASES = {"EL": "GR", "UK": "GB", "USA": "US", "TUR": "TR"}

TYPES = (
    "agreement",
    "joint_exercise",
    "military_cooperation",  # training, joint flight or patrol, allied mission in/with the other state
    "arms_transfer",
    "co_production",
    "visit_or_talks",
    "support",
    "sanction_or_restriction",
    "dispute",
    "military_incident",  # hostile only
    "mediation",
)
STAGES = (
    "proposed",
    "negotiating",
    "signed_or_decided",
    "in_progress",
    "completed",
    "ended_or_cancelled",
    "denied",
    "statement_only",
)
COOPERATIVE = frozenset(
    {"agreement", "joint_exercise", "military_cooperation", "arms_transfer", "co_production", "visit_or_talks"}
    | {"support", "mediation"}
)

_ELLIPSIS = re.compile(r"\s*(?:\[?(?:\.{3,}|…)\]?)\s*")
_DROP = set("\"'“”‘’«»„`´*")
# the source text may name coordinates; they are never copied into the relations table (CLAUDE.md)
_COORDINATES = re.compile(r"\d{1,3}\s*°|\d{1,2}[.,]\d{3,}\s*[,;/ ]\s*\d{1,3}[.,]\d{3,}")


def actor(code: str, countries: Iterable[str]) -> str | None:
    c = _ALIASES.get(code.strip().upper(), code.strip().upper())
    return c if c in ORGANIZATIONS or c in countries else None


def _normalized(text: str) -> tuple[str, list[int]]:
    """Case, quotation marks and spacing ignored; index i of the result -> position in `text`."""
    out, pos, space = [], [], True
    for i, ch in enumerate(text):
        if ch in _DROP:
            continue
        if ch.isspace():
            if not space:
                out.append(" ")
                pos.append(i)
            space = True
            continue
        for low in ch.casefold():
            out.append(low)
            pos.append(i)
        space = False
    return "".join(out), pos


def locate_quote(quote: str, text: str) -> tuple[int, int] | None:
    """Where the quote stands in the report; None if it is not there word for word. A quote shortened with "..."
    counts when every part (three words or more) occurs, in order, within 600 characters."""
    norm, pos = _normalized(text)
    parts = [_normalized(p)[0].strip(" .,;:") for p in _ELLIPSIS.split(quote)]
    parts = [p for p in parts if p]
    if not parts or any(len(p.split()) < 3 for p in parts):
        return None
    start = end = -1
    for p in parts:
        at = norm.find(p, max(end, 0))
        if at < 0:
            return None
        start = at if start < 0 else start
        end = at + len(p)
    if end - start > 600 and len(parts) > 1:
        return None
    return pos[start], pos[end - 1] + 1


def has_coordinates(text: str) -> bool:
    return bool(_COORDINATES.search(text))


_TURKISH_CYPRIOT = re.compile(
    r"KKTC|TRNC|ΤΔΒΚ|Kuzey Kıbrıs|North(?:ern)? Cyprus|Turkish Cypriot|Τουρκοκ[υύ]πρι|ψευδοκρ", re.I
)


def misnames_cyprus(sentence: str, quote: str) -> bool:
    """The sentence speaks of the KKTC although the quote does not mention the Turkish Cypriot side."""
    return bool(re.search(r"KKTC|Kuzey Kıbrıs", sentence)) and not _TURKISH_CYPRIOT.search(quote)


def eu_called_us(sentence: str, pair: tuple[str, str]) -> bool:
    """The EU acts, but the Turkish sentence names only the US (AB / ABD)."""
    return (
        "EU" in pair
        and "US" not in pair
        and bool(re.search(r"\bABD\b", sentence))
        and not re.search(r"\bAB\b|Avrupa", sentence)
    )


_DESIGNATION = re.compile(r"(?<![\w-])([A-ZÇĞİÖŞÜ]{1,6})[- ]?(\d{1,4})(?![\d%])")
_NAMED = re.compile(
    r"CAATSA|Eurofighter|Patriot|Bayraktar|K[ıi]z[ıi]lelma|KAAN|Belharra|Rafale|Leopard|Taurus|Starlink|"
    r"TRIPP|Trump Route|Made in E(?:U|urope)|Akkuyu|SAFE\b|TurkStream|İ?Istif",
    re.IGNORECASE,
)
_NOT_SYSTEMS = {"G", "ART", "ARTICLE", "COVID", "R"}  # G20, R4...


def system_keys(*texts: str | None) -> frozenset[str]:
    """Weapon and project names that tie reports to the same topic: F-35, S-400, CAATSA, Made in EU."""
    keys = set()
    for t in texts:
        if not t:
            continue
        keys |= {f"{a}{n}" for a, n in _DESIGNATION.findall(t) if a not in _NOT_SYSTEMS}
        keys |= {re.sub(r"europe$", "eu", m.casefold()) for m in _NAMED.findall(t)}
    return frozenset(keys)


@dataclass(frozen=True)
class Act:
    id: str
    event_id: str
    pair: tuple[str, str]  # sorted
    type: str
    day: date | None
    keys: frozenset[str]


def group_topics(acts: list[Act], similar: set[tuple[str, str]], max_days: int = 21) -> list[list[Act]]:
    """Reports about one matter count once. Two acts of the same pair belong together when they name the same
    system or project, or when they are of the same type, close in time, and their events are near-identical in
    meaning (`similar`: sorted event id pairs)."""
    parent = list(range(len(acts)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, x in enumerate(acts):
        for j in range(i):
            y = acts[j]
            if x.pair != y.pair:
                continue
            near = x.day is None or y.day is None or abs((x.day - y.day).days) <= max_days
            same_event = x.event_id == y.event_id
            alike = same_event or tuple(sorted((x.event_id, y.event_id))) in similar
            if (x.keys & y.keys) or (x.type == y.type and near and alike):
                parent[root(i)] = root(j)
    groups: dict[int, list[Act]] = {}
    for i, x in enumerate(acts):
        groups.setdefault(root(i), []).append(x)
    return list(groups.values())
