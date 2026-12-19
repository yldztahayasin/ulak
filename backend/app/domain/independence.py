"""Source independence analysis (pure).

Reports are NOT independent when they:
- come from the same source (several articles of one outlet count once),
- come from sources with the same parent / wire agency (e.g. AA English + AA Turkish),
- carry a wire-agency dateline/attribution ("(Reuters) -", "according to AFP") -> grouped with that agency,
- are byte-identical copies (content_duplicate_of) or near-duplicates (SimHash distance <= threshold).
Each group counts as ONE independent source; its earliest report is the representative.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from app.domain.simhash import hamming

# Agency key -> attribution patterns. Datelines and explicit attributions only, to avoid matching
# a casual mention ("Reuters" as a topic). Keys match sources.parent_agency values.
_AGENCIES: dict[str, list[str]] = {
    "reuters": [
        r"\(Reuters\)",
        r"according to Reuters",
        r"Reuters reported",
        r"told Reuters",
        r"Reuters'?(?:a|e) göre",
    ],
    "ap": [r"\(AP\)", r"according to (?:the )?Associated Press", r"Associated Press reported"],
    "afp": [r"\(AFP\)", r"according to AFP", r"AFP reported", r"told AFP", r"AFP'?(?:ye|ya) göre"],
    "anadolu": [r"\(AA\)", r"Anadolu Agency", r"Anadolu Ajansı", r"\bAA muhabiri"],
    "dpa": [r"\(dpa\)", r"according to dpa"],
    "xinhua": [r"\(Xinhua\)", r"according to Xinhua", r"Xinhua reported"],
    "tass": [r"\bTASS\b reported", r"according to TASS", r"\(TASS\)"],
    "ria": [r"RIA Novosti"],
    "efe": [r"\(EFE\)"],
    "irna": [r"\bIRNA\b reported", r"according to IRNA"],
    "yonhap": [r"Yonhap"],
    "kyodo": [r"Kyodo News"],
}
_AGENCY_RE = {k: re.compile("|".join(v)) for k, v in _AGENCIES.items()}


def wire_attributions(text: str | None) -> set[str]:
    if not text:
        return set()
    return {k for k, rx in _AGENCY_RE.items() if rx.search(text)}


@dataclass
class DocInfo:
    key: str  # processed document id
    raw_id: str
    source_id: str | None
    source_name: str | None = None
    parent_agency: str | None = None
    is_primary: bool = False
    reliability: float | None = None
    content_duplicate_of: str | None = None  # raw document id
    simhash: int | None = None
    published_at: datetime | None = None
    text: str | None = None


@dataclass
class IndependenceGroup:
    representative: str  # doc key
    members: list[str]
    reasons: list[str] = field(default_factory=list)


@dataclass
class IndependenceResult:
    groups: list[IndependenceGroup]
    group_of: dict[str, int]  # doc key -> group index
    syndicated_from: dict[str, str]  # doc key -> why it is not independent

    @property
    def independent_count(self) -> int:
        return len(self.groups)


class _UF:
    def __init__(self) -> None:
        self.p: dict[str, str] = {}
        self.why: dict[tuple[str, str], str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def analyze(docs: list[DocInfo], simhash_max_distance: int = 3) -> IndependenceResult:
    uf = _UF()
    reason: dict[str, str] = {}
    raw_to_key = {d.raw_id: d.key for d in docs}
    for d in docs:
        uf.find(d.key)
        if d.source_id:
            uf.union(f"source:{d.source_id}", d.key)
        if d.parent_agency:
            uf.union(f"agency:{d.parent_agency}", d.key)
        for agency in sorted(wire_attributions(d.text)):
            if agency != d.parent_agency:
                uf.union(f"agency:{agency}", d.key)
                reason[d.key] = f"attributes {agency}"
        if d.content_duplicate_of:
            other = raw_to_key.get(d.content_duplicate_of, f"raw:{d.content_duplicate_of}")
            uf.union(other, d.key)
            reason[d.key] = "identical text published elsewhere"
    for i, a in enumerate(docs):
        for b in docs[i + 1 :]:
            dist = hamming(a.simhash, b.simhash)
            if dist is not None and dist <= simhash_max_distance:
                uf.union(a.key, b.key)
                reason.setdefault(b.key, f"near-duplicate text (SimHash distance {dist})")

    by_root: dict[str, list[DocInfo]] = {}
    for d in docs:
        by_root.setdefault(uf.find(d.key), []).append(d)
    far = datetime.max

    groups: list[IndependenceGroup] = []
    group_of: dict[str, int] = {}
    syndicated: dict[str, str] = {}
    for members in by_root.values():
        members.sort(key=lambda d: ((d.published_at.replace(tzinfo=None) if d.published_at else far), d.key))
        rep = members[0]
        reasons = []
        for m in members[1:]:
            if m.source_id and m.source_id == rep.source_id:
                why = "same source"
            elif m.parent_agency and m.parent_agency == rep.parent_agency:
                why = f"same parent agency ({m.parent_agency})"
            else:
                why = reason.get(m.key) or reason.get(rep.key) or "shares agency/copy lineage"
            syndicated[m.key] = why
            reasons.append(f"{m.source_name or m.key}: {why}")
        idx = len(groups)
        groups.append(IndependenceGroup(rep.key, [m.key for m in members], reasons))
        for m in members:
            group_of[m.key] = idx
    return IndependenceResult(groups, group_of, syndicated)
