"""Scores pending reports with the semantic relevance filter (app/ai/relevance.py) before any LLM call."""

from __future__ import annotations

import logging
from collections.abc import Callable

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai import relevance
from app.ai.text import build_clean_text
from app.domain.enums import ProcessingStatus
from app.models import RawDocument

log = logging.getLogger(__name__)
BATCH = 32
Embedder = Callable[[Session, list[str]], "tuple[str, list[list[float]]] | None"]


def _embed(db: Session, embedder: Embedder, texts: list[str]) -> list[list[float]] | None:
    """None: no embedding model, or not the one the filter was trained for."""
    res = embedder(db, texts)
    if res is None or res[0].split(":")[1] != relevance.EMBEDDING:
        return None
    return res[1]


def score_pending(db: Session, embedder: Embedder, limit: int | None = 640) -> int:
    """-> reports scored. Reports stay unscored (and the keyword rule applies) while embeddings are unavailable."""
    stale = RawDocument.relevance_version.is_(None) | (RawDocument.relevance_version != relevance.VERSION)
    rows = db.execute(
        select(RawDocument.id, RawDocument.title, RawDocument.raw_content)
        .where(RawDocument.status == ProcessingStatus.PENDING, stale)
        .order_by(RawDocument.published_at.desc().nulls_last(), RawDocument.id)
        .limit(limit)
    ).all()
    done = 0
    for k in range(0, len(rows), BATCH):
        part = rows[k : k + BATCH]
        texts = [relevance.model_input(t, build_clean_text(None, body)) for _, t, body in part]
        try:
            vectors = _embed(db, embedder, texts)
        except httpx.HTTPStatusError:  # bge-m3 returns NaN (HTTP 500) for some texts: find them one by one
            vectors = _one_by_one(db, embedder, texts, [t or "" for _, t, _ in part])
        except httpx.HTTPError as exc:
            log.warning("relevance filter: embeddings unavailable: %s", type(exc).__name__)
            vectors = None
        if vectors is None:
            break
        db.execute(
            update(RawDocument),
            [
                {"id": r[0], "relevance_score": relevance.score(v), "relevance_version": relevance.VERSION}
                for r, v in zip(part, vectors, strict=True)
            ],
        )
        db.commit()
        done += len(part)
    return done


def _one_by_one(db: Session, embedder: Embedder, texts: list[str], titles: list[str]) -> list[list[float]] | None:
    out: list[list[float]] = []
    for text, title in zip(texts, titles, strict=True):
        vector: list[float] = []
        for candidate in (text, title):
            try:
                vector = (_embed(db, embedder, [candidate]) or [[]])[0]
                break
            except httpx.HTTPStatusError:
                continue
            except httpx.HTTPError:
                return None
        out.append(vector)
    return out if any(out) else None  # every text failed: the service is broken, not the texts
