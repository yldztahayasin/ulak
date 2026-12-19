"""Contradiction detection and explainable verification assessment (pure).

The assessment score is a transparent sum of criteria (0–100). It is NOT a probability that the event is
true; it summarizes how much independent, primary and mutually consistent support the record has.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from app.domain.enums import VerificationStatus

# ---------------- contradictions ----------------


@dataclass
class ClaimInfo:
    id: int
    doc_key: str
    claim_type: str
    text: str
    quote: str
    value: dict | None = None


@dataclass
class FoundContradiction:
    claim_a: int
    claim_b: int
    field: str
    severity: str  # low | medium | high
    description: str


_FIGURE = re.compile(r"(\d+(?:[.,]\d+)*)\s+(?:[\w'’-]+\s+){0,2}?([^\W\d_]{4,})", re.UNICODE)
_FIGURE_SKIP = {"percent", "yüzde", "years", "year", "yıl", "yıllık", "million", "billion", "milyon", "milyar"}


def _date_of(c: ClaimInfo) -> tuple[date, str] | None:
    v = c.value or {}
    try:
        return date.fromisoformat(v["date"]), v.get("precision") or "day"
    except (KeyError, TypeError, ValueError):
        return None


def _date_conflict(a: ClaimInfo, b: ClaimInfo) -> FoundContradiction | None:
    da, db_ = _date_of(a), _date_of(b)
    if not da or not db_:
        return None
    (x, px), (y, py) = da, db_
    if px == "day" and py == "day":
        gap = abs((x - y).days)
        if gap == 0:
            return None
        sev = "low" if gap <= 2 else "medium" if gap <= 7 else "high"
        note = " (may be reporting lag / time zone)" if gap <= 2 else ""
        return FoundContradiction(
            a.id, b.id, "event_date", sev, f"Event dates differ by {gap} day(s): {x} vs {y}{note}"
        )
    if "year" in (px, py):
        if x.year != y.year:
            return FoundContradiction(a.id, b.id, "event_date", "medium", f"Event years differ: {x.year} vs {y.year}")
        return None
    if (x.year, x.month) != (y.year, y.month):
        return FoundContradiction(a.id, b.id, "event_date", "medium", f"Event months differ: {x:%Y-%m} vs {y:%Y-%m}")
    return None


def _figures(text: str) -> dict[str, str]:
    out = {}
    for num, noun in _FIGURE.findall(text):
        n = noun.casefold()
        if n in _FIGURE_SKIP:
            continue
        out[n[:5]] = re.sub(r"[.,]", "", num)
    return out


def find_contradictions(claims: list[ClaimInfo], group_of: dict[str, int]) -> list[FoundContradiction]:
    """Compare claims from different independence groups only (a copy cannot contradict its original)."""
    found: list[FoundContradiction] = []
    dates = [c for c in claims if c.claim_type == "event_date"]
    figures = [c for c in claims if c.claim_type == "figure"]
    for i, a in enumerate(dates):
        for b in dates[i + 1 :]:
            if group_of.get(a.doc_key) == group_of.get(b.doc_key):
                continue
            if (c := _date_conflict(a, b)) is not None:
                found.append(c)
    for i, a in enumerate(figures):
        fa = _figures(a.quote)
        for b in figures[i + 1 :]:
            if group_of.get(a.doc_key) == group_of.get(b.doc_key):
                continue
            fb = _figures(b.quote)
            for stem in sorted(set(fa) & set(fb)):
                if fa[stem] != fb[stem]:
                    found.append(
                        FoundContradiction(
                            a.id,
                            b.id,
                            "figure",
                            "low",
                            f"Different figures for '{stem}…': {fa[stem]} vs {fb[stem]} "
                            "(possible contradiction; may reflect an update)",
                        )
                    )
                    break
    return found


# ---------------- assessment ----------------


@dataclass
class AssessmentInput:
    independent_groups: int
    primary_groups: int  # independent groups that contain an official/primary source
    reliabilities: list[float]  # 0..1 of group representatives with an assessed reliability
    facts_total: int  # distinct grounded facts (countries, event date)
    facts_corroborated: int  # facts supported by >= 2 independent groups
    extraction_score: float | None  # 0..100
    open_contradictions: dict[str, int] = field(default_factory=dict)  # severity -> count
    current_status: VerificationStatus | None = None


@dataclass
class Assessment:
    score: float
    status: VerificationStatus
    criteria: list[dict]

    def breakdown(self) -> dict:
        return {
            "score": self.score,
            "status": self.status.value,
            "criteria": self.criteria,
            "note": "Assessment score summarizes support; it is not a probability of truth.",
        }


_INDEPENDENT_POINTS = {0: 0, 1: 10, 2: 25, 3: 33}
_PENALTY = {"high": 15, "medium": 8, "low": 2}
_STICKY = {VerificationStatus.HUMAN_REVIEWED, VerificationStatus.RETRACTED}


def assess(x: AssessmentInput) -> Assessment:
    c: list[dict] = []
    ind = _INDEPENDENT_POINTS.get(x.independent_groups, 40)
    c.append(
        {
            "key": "independent_sources",
            "points": ind,
            "max": 40,
            "explanation": (
                f"{x.independent_groups} independent source group(s) (same outlet, same agency and copies count once)"
            ),
        }
    )
    prim = 20 if x.primary_groups else 0
    c.append(
        {
            "key": "primary_source",
            "points": prim,
            "max": 20,
            "explanation": "Reported by an official/primary source" if prim else "No official/primary source yet",
        }
    )
    if x.facts_total and x.independent_groups >= 2:
        corr = round(15 * x.facts_corroborated / x.facts_total, 2)
        expl = f"{x.facts_corroborated}/{x.facts_total} key facts (countries, date) confirmed by ≥2 independent groups"
    else:
        corr, expl = 0, "Cross-source corroboration not possible (single independent group or no key facts)"
    c.append({"key": "corroboration", "points": corr, "max": 15, "explanation": expl})
    if x.reliabilities:
        rel = round(10 * sum(x.reliabilities) / len(x.reliabilities), 2)
        expl = f"Average assessed reliability of {len(x.reliabilities)} source(s)"
    else:
        rel, expl = 0, "Source reliability not assessed"
    c.append({"key": "source_reliability", "points": rel, "max": 10, "explanation": expl})
    ext = round((x.extraction_score or 0) / 100 * 15, 2)
    c.append(
        {
            "key": "extraction_grounding",
            "points": ext,
            "max": 15,
            "explanation": "Share of AI-extracted items backed by verbatim evidence in the source text",
        }
    )
    pen = sum(_PENALTY[s] * n for s, n in x.open_contradictions.items() if s in _PENALTY)
    if pen:
        detail = ", ".join(f"{n} {s}" for s, n in sorted(x.open_contradictions.items()) if n)
        c.append({"key": "contradictions", "points": -pen, "max": 0, "explanation": f"Open contradictions: {detail}"})
    # Machine-readable code + params so the UI can render the explanation in its own language.
    corroborable = bool(x.facts_total and x.independent_groups >= 2)
    codes: dict[str, tuple[str, dict]] = {
        "independent_sources": ("independent_sources", {"n": x.independent_groups}),
        "primary_source": ("primary_yes" if prim else "primary_no", {}),
        "corroboration": (
            "corroboration_ok" if corroborable else "corroboration_na",
            {"a": x.facts_corroborated, "b": x.facts_total},
        ),
        "source_reliability": ("reliability_ok" if x.reliabilities else "reliability_na", {"n": len(x.reliabilities)}),
        "extraction_grounding": ("extraction", {}),
        "contradictions": ("contradictions", {s: x.open_contradictions.get(s, 0) for s in ("high", "medium", "low")}),
    }
    for item in c:
        item["code"], item["params"] = codes[item["key"]]
    score = round(max(0.0, min(100.0, sum(i["points"] for i in c))), 2)

    serious = x.open_contradictions.get("high", 0) + x.open_contradictions.get("medium", 0)
    if x.current_status in _STICKY:
        status = x.current_status  # human decisions are not overwritten automatically
    elif serious:
        status = VerificationStatus.DISPUTED
    elif x.independent_groups >= 2:
        status = VerificationStatus.MULTIPLE_SOURCES
    elif x.primary_groups:
        status = VerificationStatus.PRIMARY_SOURCE_SUPPORTED
    elif x.independent_groups == 1:
        status = VerificationStatus.SINGLE_SOURCE
    else:
        status = VerificationStatus.UNVERIFIED
    return Assessment(score, status, c)
