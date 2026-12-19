"""Same-event matching decision (pure).

Calibrated on live data (2026-12-17, bge-m3 over title + summary): same-event pairs scored 0.71–0.75,
related-but-different events (reaction statements, follow-ups) 0.65–0.72. Cosine alone therefore cannot
decide; a merge in the middle band also needs shared countries, the same category and a shared "anchor"
(a non-year number or a specific acronym). Same-language reaction pieces ("X condemns attack") reached 0.80
against the incident report, so the plain-cosine merge threshold is 0.85. Wrong merges are worse than missed ones:
everything uncertain becomes a review candidate instead.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date

from app.domain.simhash import hamming

_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_ACRONYM = re.compile(r"\b[A-ZÇĞİÖŞÜ]{2,7}\b")
_YEAR = re.compile(r"^(19|20)\d\d$")
_STOP_ACRONYMS = {
    "US",
    "UK",
    "EU",
    "UN",
    "ABD",
    "BM",
    "AB",
    "AND",
    "THE",
    "FOR",
    "NEW",
    "AI",
    "YZ",
    "TV",
    "CEO",
    "PM",
    "IT",
}


@dataclass
class EventSignature:
    event_id: str
    countries: set[str]
    category_id: int | None
    event_date: date | None
    event_date_precision: str | None
    published: date | None
    anchors: set[str] = field(default_factory=set)
    simhashes: list[int] = field(default_factory=list)
    data_origin: str = "real"


@dataclass
class Thresholds:
    cosine_merge: float = 0.85
    cosine_anchor_merge: float = 0.70
    cosine_candidate: float = 0.62
    simhash_max_distance: int = 6
    date_window_days: int = 3
    require_country_overlap: bool = True
    require_same_category: bool = True


@dataclass
class MatchDecision:
    action: str  # merge | candidate | none
    score: float
    reasons: list[str]
    features: dict

    def as_dict(self) -> dict:
        return asdict(self)


def anchors_from(texts: list[str | None], names: list[str | None] | None = None) -> set[str]:
    """Language-neutral, specific anchors: numbers (not years) and acronyms.

    Organization/place names are deliberately NOT anchors: generic ones ("United Nations", "southern Syria")
    caused a live false merge of a background timeline with the incident it listed (2026-12-17).
    """
    out: set[str] = set()
    for t in texts:
        if not t:
            continue
        for n in _NUM.findall(t):
            digits = re.sub(r"[.,]", "", n)
            if len(digits) >= 2 and not _YEAR.match(digits):
                out.add(f"n:{digits}")
        for a in _ACRONYM.findall(t):
            if a not in _STOP_ACRONYMS:
                out.add(f"a:{a}")
    for name in names or []:  # acronyms written as organization names ("NDAA", "UNDOF")
        if name and _ACRONYM.fullmatch(name) and name not in _STOP_ACRONYMS:
            out.add(f"a:{name}")
    return out


def _date_gap(a: EventSignature, b: EventSignature) -> tuple[int | None, str]:
    if a.event_date and b.event_date and a.event_date_precision == "day" and b.event_date_precision == "day":
        return abs((a.event_date - b.event_date).days), "event_date"
    if a.published and b.published:
        return abs((a.published - b.published).days), "published"
    return None, "unknown"


def same_pool(a: str, b: str) -> bool:
    """Demo data only meets demo data. Uploaded (manual) and imported reports are real reports like crawled ones."""
    return (a == "demo") == (b == "demo")


def decide(new: EventSignature, other: EventSignature, cosine: float | None, t: Thresholds) -> MatchDecision:
    reasons: list[str] = []
    gap, gap_basis = _date_gap(new, other)
    shared_countries = new.countries & other.countries
    union = new.countries | other.countries
    country_j = len(shared_countries) / len(union) if union else 0.0
    same_cat = new.category_id is not None and new.category_id == other.category_id
    cat_conflict = new.category_id is not None and other.category_id is not None and not same_cat
    shared_anchors = sorted(new.anchors & other.anchors)
    dists = [d for a in new.simhashes for b in other.simhashes if (d := hamming(a, b)) is not None]
    min_dist = min(dists) if dists else None
    features = {
        "cosine": round(cosine, 4) if cosine is not None else None,
        "date_gap_days": gap,
        "date_basis": gap_basis,
        "country_jaccard": round(country_j, 3),
        "shared_countries": sorted(shared_countries),
        "same_category": same_cat,
        "shared_anchors": shared_anchors[:20],
        "simhash_distance": min_dist,
    }
    score = round(cosine or 0.0, 4)

    def out(action: str) -> MatchDecision:
        return MatchDecision(action, score, reasons, features)

    if not same_pool(new.data_origin, other.data_origin):
        reasons.append("different data origin (demo/real never merged)")
        return out("none")
    if gap is not None and gap > t.date_window_days:
        reasons.append(f"date gap {gap} d > window {t.date_window_days} d ({gap_basis})")
        return out("none")
    if t.require_country_overlap and new.countries and other.countries and not shared_countries:
        reasons.append("no shared country")
        return out("none")

    if min_dist is not None and min_dist <= t.simhash_max_distance:
        reasons.append(f"near-duplicate text (SimHash distance {min_dist})")
        return out("merge")
    if cosine is None:
        reasons.append("no embedding")
        return out("none")

    blockers = []
    if t.require_same_category and cat_conflict:
        blockers.append("different category")
    if t.require_country_overlap and not shared_countries:
        blockers.append("country overlap unknown")
    if cosine >= t.cosine_merge and not blockers:
        reasons.append(f"cosine {cosine:.3f} >= {t.cosine_merge}")
        return out("merge")
    if cosine >= t.cosine_anchor_merge and not blockers and same_cat and country_j >= 0.5 and shared_anchors:
        reasons.append(
            f"cosine {cosine:.3f} >= {t.cosine_anchor_merge}, same category, country overlap {country_j:.2f}, "
            f"shared anchors {', '.join(shared_anchors[:5])}"
        )
        return out("merge")
    if cosine >= t.cosine_candidate:
        reasons.append(f"cosine {cosine:.3f} >= candidate threshold {t.cosine_candidate}")
        reasons.extend(blockers)
        if not shared_anchors:
            reasons.append("no shared anchor")
        return out("candidate")
    reasons.append(f"cosine {cosine:.3f} < {t.cosine_candidate}")
    return out("none")
