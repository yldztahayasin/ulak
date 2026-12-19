"""Pure RAG helpers: chunking, rank fusion and answer grounding checks (no framework imports)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def chunk_spans(text: str, max_chars: int = 900, overlap: int = 150) -> list[tuple[int, int]]:
    """Split text into overlapping spans, preferring sentence boundaries. Spans index the original text."""
    n = len(text)
    if n == 0:
        return []
    if n <= max_chars:
        return [(0, n)]
    spans: list[tuple[int, int]] = []
    start = 0
    while start < n:
        end = min(n, start + max_chars)
        if end < n:
            window = text[start:end]
            cut = max((m.start() for m in _SENTENCE_END.finditer(window)), default=0)
            if cut > max_chars // 2:
                end = start + cut
            else:
                space = window.rfind(" ")
                if space > max_chars // 2:
                    end = start + space
        spans.append((start, end))
        if end >= n:
            break
        nxt = max(end - overlap, start + 1)
        # do not start in the middle of a word
        while nxt < end and not text[nxt - 1].isspace():
            nxt += 1
        start = nxt if nxt < end else end
    return spans


def rrf(rankings: list[list[int]], k: int = 60) -> list[tuple[int, float]]:
    """Reciprocal rank fusion of several ranked id lists -> [(id, score)] best first."""
    score: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking):
            score[item] = score.get(item, 0.0) + 1.0 / (k + rank + 1)
    return sorted(score.items(), key=lambda x: (-x[1], x[0]))


def _fold(s: str) -> str:
    return re.sub(r"\s+", " ", s).casefold().strip().strip("\"'“”‘’«»")


def _numbers(s: str) -> set[str]:
    return {re.sub(r"[.,]", "", n) for n in _NUM.findall(s)}


@dataclass
class CheckedSentence:
    text: str
    citations: list[int]
    quote: str | None
    ok: bool
    reasons: list[str] = field(default_factory=list)


def check_sentence(text: str, citations: list[int], quote: str | None, snippets: dict[int, str]) -> CheckedSentence:
    """A sentence is kept only if it cites existing snippets, its quote occurs verbatim in one of them and every
    number it states appears in its own quote (numbers are the most damaging hallucination; checking against the
    quote rather than the whole snippet stops figures being recombined from different facts).
    This does NOT verify that the sentence means what the quote says; the UI shows the quote for that reason."""
    reasons: list[str] = []
    valid = [c for c in dict.fromkeys(citations) if c in snippets]
    if not valid:
        reasons.append("no_valid_citation")
    cited_text = " ".join(snippets[c] for c in valid)
    if not quote or not quote.strip():
        reasons.append("no_quote")
    elif valid and _fold(quote) not in _fold(cited_text):
        reasons.append("quote_not_in_cited_source")
    missing = sorted(_numbers(text) - _numbers(quote or ""))
    if missing:
        reasons.append("number_not_in_quote:" + ",".join(missing[:5]))
    return CheckedSentence(text.strip(), valid, quote, not reasons, reasons)
