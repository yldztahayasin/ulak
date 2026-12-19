"""Phase 8 assistant: chunk indexing, hybrid retrieval (pgvector + full-text, RRF) and grounded answers.

Only documents that belong to an event (event_sources) are indexed: those passed relevance filtering and
extraction. Demo data follows the same rule as the rest of the API: excluded unless explicitly requested.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.ai import rag as rag_ai
from app.domain.enums import DataOrigin
from app.domain.rag import check_sentence, chunk_spans, rrf
from app.models import (
    AIProcessingLog,
    AssistantQuery,
    DocumentChunk,
    Event,
    EventSource,
    ProcessedDocument,
    RawDocument,
    Source,
)
from app.services import pipeline

log = logging.getLogger(__name__)

Embedder = Callable[[Session, list[str]], tuple[str, list[list[float]]] | None]
_WORD = re.compile(r"[\w]+", re.UNICODE)
TOP_K = 8
CANDIDATES = 40
MAX_PER_DOCUMENT = 2


# ---------------------------------------------------------------- indexing
def _hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def index_document(db: Session, pd: ProcessedDocument) -> int:
    """Create chunks for one processed document (idempotent). Embeddings are filled by embed_pending()."""
    text_ = pd.clean_text or ""
    existing = {
        c.chunk_index: c for c in db.scalars(select(DocumentChunk).where(DocumentChunk.processed_document_id == pd.id))
    }
    spans = chunk_spans(text_)
    if (
        existing
        and len(existing) == len(spans)
        and all(existing[i].text_hash == _hash(text_[a:b]) for i, (a, b) in enumerate(spans) if i in existing)
    ):
        return 0
    for c in existing.values():
        db.delete(c)
    db.flush()
    for i, (a, b) in enumerate(spans):
        piece = text_[a:b]
        db.add(
            DocumentChunk(
                processed_document_id=pd.id,
                chunk_index=i,
                char_start=a,
                char_end=b,
                text=piece,
                language=pd.language,
                text_hash=_hash(piece),
            )
        )
    db.flush()
    return len(spans)


def unindexed_documents(db: Session, limit: int = 200) -> list[ProcessedDocument]:
    has_chunks = select(DocumentChunk.id).where(DocumentChunk.processed_document_id == ProcessedDocument.id).exists()
    in_event = select(EventSource.id).where(EventSource.processed_document_id == ProcessedDocument.id).exists()
    return list(db.scalars(select(ProcessedDocument).where(in_event, ~has_chunks).limit(limit)))


def embed_pending(db: Session, embedder: Embedder | None = None, batch: int = 16, limit: int = 400) -> int:
    embedder = embedder or pipeline.embed_texts
    rows = list(db.scalars(select(DocumentChunk).where(DocumentChunk.embedding.is_(None)).limit(limit)))
    done = 0
    for i in range(0, len(rows), batch):
        part = rows[i : i + batch]
        try:
            res = embedder(db, [r.text for r in part])
        except Exception as exc:  # embedding service unreachable: retry on the next run
            log.warning("chunk embedding failed: %s", exc)
            break
        if res is None:
            break  # no embedding model configured / offline: text search still works
        model, vectors = res
        for r, v in zip(part, vectors, strict=True):
            r.embedding, r.embedding_model = v, model
        db.flush()
        done += len(part)
    return done


def index_backfill(db: Session, embedder: Embedder | None = None) -> dict:
    docs = unindexed_documents(db)
    chunks = sum(index_document(db, d) for d in docs)
    db.commit()
    embedded = embed_pending(db, embedder)
    db.commit()
    return {"documents": len(docs), "chunks": chunks, "embedded": embedded}


# ---------------------------------------------------------------- retrieval
@dataclass
class Hit:
    chunk_id: int
    score: float
    text: str
    document_id: str
    title: str | None
    url: str
    source: str | None
    published_at: str | None
    language: str | None
    data_origin: str
    events: list[dict] = field(default_factory=list)
    via: list[str] = field(default_factory=list)  # "vector" / "text"


def _tsquery(q: str) -> str | None:
    words = [w for w in _WORD.findall(q.casefold()) if len(w) >= 2][:12]
    if not words:
        return None
    # prefix match so Turkish suffixes ("israil'in" -> israil:*) and plurals still hit
    return " | ".join(f"{w}:*" for w in words)


def _scope(event_ids: Select | None, include_demo: bool):
    """Chunk ids restricted to documents of live (non-merged) events, optionally pre-filtered."""
    q = (
        select(DocumentChunk.id)
        .join(EventSource, EventSource.processed_document_id == DocumentChunk.processed_document_id)
        .join(Event, Event.id == EventSource.event_id)
        .where(Event.merged_into_id.is_(None), Event.hidden_at.is_(None))
    )
    if not include_demo:
        q = q.where(Event.data_origin != DataOrigin.DEMO)  # uploaded documents are searchable too
    if event_ids is not None:
        q = q.where(Event.id.in_(event_ids))
    return q


def search(
    db: Session,
    query: str,
    *,
    event_ids: Select | None = None,
    include_demo: bool = False,
    k: int = TOP_K,
    embedder: Embedder | None = None,
) -> tuple[list[Hit], dict]:
    scope = _scope(event_ids, include_demo).scalar_subquery()
    rankings: list[list[int]] = []
    modes: list[str] = []
    via: dict[int, list[str]] = {}

    embedder = embedder or pipeline.embed_texts
    emb = None
    try:
        emb = embedder(db, [query])
    except Exception as exc:  # embedding service down: degrade to text search, say so
        log.warning("query embedding failed: %s", exc)
    if emb:
        vec = emb[1][0]
        ids = list(
            db.scalars(
                select(DocumentChunk.id)
                .where(DocumentChunk.embedding.is_not(None), DocumentChunk.id.in_(scope))
                .order_by(DocumentChunk.embedding.cosine_distance(vec))
                .limit(CANDIDATES)
            )
        )
        rankings.append(ids)
        modes.append("vector")
        for i in ids:
            via.setdefault(i, []).append("vector")

    tsq = _tsquery(query)
    if tsq:
        tq = func.to_tsquery("simple", tsq)
        ids = list(
            db.scalars(
                select(DocumentChunk.id)
                .where(DocumentChunk.tsv.op("@@")(tq), DocumentChunk.id.in_(scope))
                .order_by(func.ts_rank_cd(DocumentChunk.tsv, tq).desc(), DocumentChunk.id)
                .limit(CANDIDATES)
            )
        )
        rankings.append(ids)
        modes.append("text")
        for i in ids:
            via.setdefault(i, []).append("text")

    fused = rrf(rankings)[: k * 4]
    hits, per_doc = [], {}
    for h in _hydrate(db, fused, via):  # at most 2 passages per document -> more distinct sources
        if per_doc.get(h.document_id, 0) < MAX_PER_DOCUMENT:
            per_doc[h.document_id] = per_doc.get(h.document_id, 0) + 1
            hits.append(h)
        if len(hits) == k:
            break
    return hits, {"modes": modes, "candidates": {m: len(r) for m, r in zip(modes, rankings, strict=True)}}


def _hydrate(db: Session, fused: list[tuple[int, float]], via: dict[int, list[str]]) -> list[Hit]:
    if not fused:
        return []
    ids = [i for i, _ in fused]
    rows = db.execute(
        select(DocumentChunk, ProcessedDocument, RawDocument, Source.name)
        .join(ProcessedDocument, ProcessedDocument.id == DocumentChunk.processed_document_id)
        .join(RawDocument, RawDocument.id == ProcessedDocument.raw_document_id)
        .outerjoin(Source, Source.id == RawDocument.source_id)
        .where(DocumentChunk.id.in_(ids))
    ).all()
    by_id = {r[0].id: r for r in rows}
    doc_ids = {r[1].id for r in rows}
    ev_rows = db.execute(
        select(
            EventSource.processed_document_id,
            Event.id,
            Event.title,
            Event.title_tr,
            Event.title_en,
            Event.verification_status,
        )
        .join(Event, Event.id == EventSource.event_id)
        .where(
            EventSource.processed_document_id.in_(doc_ids), Event.merged_into_id.is_(None), Event.hidden_at.is_(None)
        )
    ).all()
    events: dict = {}
    for pd_id, eid, title, ttr, ten, vs in ev_rows:
        events.setdefault(pd_id, []).append(
            {"id": str(eid), "title": title, "title_tr": ttr, "title_en": ten, "verification_status": vs.value}
        )
    out = []
    for cid, score in fused:
        if cid not in by_id:
            continue
        chunk, pd, raw, source = by_id[cid]
        out.append(
            Hit(
                chunk_id=cid,
                score=round(score, 5),
                text=chunk.text,
                document_id=str(pd.id),
                title=pd.title or raw.title,
                url=raw.url,
                source=source,
                published_at=raw.published_at.isoformat() if raw.published_at else None,
                language=chunk.language,
                data_origin=pd.data_origin.value,
                events=events.get(pd.id, []),
                via=via.get(cid, []),
            )
        )
    return out


def hit_dict(h: Hit) -> dict:
    return {
        "chunk_id": h.chunk_id,
        "score": h.score,
        "text": h.text,
        "document_id": h.document_id,
        "title": h.title,
        "url": h.url,
        "source": h.source,
        "published_at": h.published_at,
        "language": h.language,
        "data_origin": h.data_origin,
        "events": h.events,
        "via": h.via,
    }


# ---------------------------------------------------------------- answering
def answer_query(
    db: Session,
    q: AssistantQuery,
    *,
    event_ids: Select | None = None,
    embedder: Embedder | None = None,
    providers=None,
) -> AssistantQuery:
    t0 = time.monotonic()
    q.status = "running"
    db.commit()
    include_demo = bool((q.filters or {}).get("include_demo"))
    hits, meta = search(db, q.question, event_ids=event_ids, include_demo=include_demo, embedder=embedder)
    retrieved = [{"n": n, **hit_dict(h)} for n, h in enumerate(hits, start=1)]
    q.retrieved = retrieved
    if not hits:
        q.answer = {"insufficient": True, "sentences": [], "rejected": [], "retrieval": meta}
        return _finish(db, q, "done", t0)

    providers = providers if providers is not None else pipeline.chat_providers(db)
    if not providers:
        q.answer = {"insufficient": None, "sentences": [], "rejected": [], "retrieval": meta}
        q.error = "no_llm_available"
        return _finish(db, q, "failed", t0)

    snippets = [
        (r["n"], f"{r['source'] or '?'} | {(r['published_at'] or '')[:10]} | {r['title'] or ''}", r["text"])
        for r in retrieved
    ]
    run = rag_ai.run_answer([p for _, p in providers], rag_ai.build_messages(q.question, snippets, q.language))
    model_rows = {row.model: row for row, _ in providers}
    for a in run.attempts:
        row = next((r for m, r in model_rows.items() if a.model.endswith(m)), None)
        db.add(
            AIProcessingLog(
                ai_model_id=row.id if row else None,
                model_version=a.model,
                task="assistant",
                prompt_version=rag_ai.RAG_PROMPT_VERSION,
                attempt=a.attempt,
                status=a.status,
                validation_errors={"error": a.error} if a.error else None,
                input_tokens=a.input_tokens,
                output_tokens=a.output_tokens,
                latency_ms=a.latency_ms,
            )
        )
    q.model_version, q.prompt_version = run.model_version, rag_ai.RAG_PROMPT_VERSION
    if run.answer is None:
        q.error = "invalid_model_output"
        q.answer = {"insufficient": None, "sentences": [], "rejected": [], "retrieval": meta}
        return _finish(db, q, "failed", t0)

    by_n = {r["n"]: r["text"] for r in retrieved}
    kept, rejected = [], []
    for s in run.answer.sentences:
        c = check_sentence(s.text, s.citations, s.quote, by_n)
        item = {"text": c.text, "citations": c.citations, "quote": c.quote}
        (kept if c.ok else rejected).append(item if c.ok else {**item, "reasons": c.reasons})
    q.answer = {
        "insufficient": run.answer.insufficient or not kept,
        "sentences": kept,
        "rejected": rejected,
        "retrieval": meta,
    }
    return _finish(db, q, "done", t0)


def _finish(db: Session, q: AssistantQuery, status: str, t0: float) -> AssistantQuery:
    q.status = status
    q.latency_ms = int((time.monotonic() - t0) * 1000)
    q.finished_at = datetime.now(UTC)
    db.commit()
    return q
