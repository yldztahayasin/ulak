"""AI assessment of how two countries may act: what is accepted of the model's answer, and how sure it may be. Pure."""

from __future__ import annotations

import re
from collections.abc import Mapping

from app.domain.relations import eu_called_us, has_coordinates

HORIZON_MONTHS = 3
LEVELS = ("low", "medium", "high")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# CLAUDE.md: never positions of forces, launch points or targets, whatever the model proposes
_FORBIDDEN = re.compile(
    r"koordinat|f[ıi]rlatma (?:nokta|yer|rampa)|at[ıi]ş nokta|konuşlan\w* (?:nokta|yer|konum)|birliklerin (?:yer|konum)"
    r"|vurula\w* (?:hedef|tesis|üs)|hedef (?:list|koordinat)|hedef al[ıi]nacak",
    re.I,
)


def _numbers(text: str) -> set[str]:
    return {re.sub(r"[.,]", "", n).lstrip("0") for n in _NUMBER.findall(text)}


def problem(text: str, refs: list[str], evidence: Mapping[str, str], pair: tuple[str, str]) -> str | None:
    """Why a statement is not shown; None if it may be. Numbers must stand in the evidence it cites."""
    cited = [evidence[r] for r in refs if r in evidence]
    if not cited or len(cited) < len(refs):
        return "unknown evidence" if refs else "no evidence"
    if has_coordinates(text) or _FORBIDDEN.search(text):
        return "forbidden content"
    if _numbers(text) - _numbers(" ".join(cited)) - {str(HORIZON_MONTHS)}:
        return "number not in the evidence"
    if eu_called_us(text, pair):
        return "EU called US"
    return None


def capped_likelihood(stated: str, refs: list[str], sources: Mapping[str, int], names: Mapping[str, str | None]) -> str:
    """ "likely" needs two sources: one cited topic reported by two, or cited acts of two different ones."""
    reported = max((sources.get(r) or 0 for r in refs), default=0)
    different = len({names[r] for r in refs if not r.startswith("P") and names.get(r)})
    return "possible" if stated == "likely" and max(reported, different) < 2 else stated


def capped_confidence(stated: str, sources: int, waiting: int) -> str:
    """The model may be less sure than the evidence allows, never more. Unread reports also limit it."""
    cap = 0 if sources < 3 else 1 if sources < 5 or waiting > 100 else 2
    return LEVELS[min(LEVELS.index(stated), cap)]
