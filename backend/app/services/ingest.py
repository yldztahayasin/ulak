"""Use case: fetch one source and store new raw documents (idempotent per URL)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain.documents import content_hash, normalize_url
from app.domain.enums import DataOrigin, FetchStatus, ProcessingStatus, SourceStatus, VideoDetection
from app.ingest.connectors import ConnectorConfigError, SourceSpec, get_connector
from app.ingest.http import FetchError, SafeHttpClient
from app.models import DocumentImage, DocumentVideo, RawDocument, Source, SourceFetchLog

log = logging.getLogger(__name__)
MAX_CONTENT_CHARS = 200_000


@dataclass
class FetchOutcome:
    log_id: int
    status: FetchStatus
    items_found: int = 0
    items_new: int = 0
    items_duplicate: int = 0
    retryable: bool = False
    error: str | None = None


def source_spec(src: Source) -> SourceSpec:
    return SourceSpec(
        slug=src.slug,
        url=src.url,
        feed_url=src.feed_url,
        config=src.config or {},
        language=src.language,
        respect_robots=src.respect_robots,
        rate_limit_per_minute=src.rate_limit_per_minute,
    )


def fetch_source(db: Session, src: Source, http: SafeHttpClient, *, force: bool = False) -> FetchOutcome:
    now = datetime.now(UTC)
    fetch_log = SourceFetchLog(source_id=src.id, started_at=now, status=FetchStatus.SKIPPED)
    db.add(fetch_log)
    src.last_attempt_at = now
    db.flush()

    if src.status != SourceStatus.ACTIVE and not force:
        fetch_log.finished_at = datetime.now(UTC)
        fetch_log.error = f"source status is {src.status.value}"
        db.commit()
        return FetchOutcome(fetch_log.id, FetchStatus.SKIPPED, error=fetch_log.error)

    try:
        result = get_connector(src.connector).fetch(source_spec(src), http)
    except (FetchError, ConnectorConfigError) as exc:
        retryable = bool(getattr(exc, "retryable", False))
        msg = f"{type(exc).__name__}: {exc}"[:2000]
        fetch_log.status, fetch_log.error, fetch_log.finished_at = FetchStatus.FAILED, msg, datetime.now(UTC)
        fetch_log.http_status = getattr(exc, "status", None)
        src.last_error = msg  # status is left to the admin; a failing source keeps being retried on schedule
        db.commit()
        log.warning("fetch failed for %s: %s", src.slug, msg)
        return FetchOutcome(fetch_log.id, FetchStatus.FAILED, retryable=retryable, error=msg)

    found = len(result.items)
    new = dup = invalid = content_dups = 0
    seen: set[str] = set()
    for item in result.items:
        try:
            norm = normalize_url(item.url)
        except ValueError:
            invalid += 1
            continue
        if norm in seen:
            dup += 1
            continue
        seen.add(norm)
        chash = content_hash(item.title, item.content)
        metadata = dict(item.metadata)
        if chash:
            same = db.scalar(
                select(RawDocument.id).where(RawDocument.content_hash == chash, RawDocument.url_normalized != norm)
            )
            if same:  # same text under another URL (syndication); keep it, Phase 5 uses it for independence
                metadata["content_duplicate_of"] = str(same)
                content_dups += 1
        stmt = (
            insert(RawDocument)
            .values(
                source_id=src.id,
                fetch_log_id=fetch_log.id,
                url=item.url,
                url_normalized=norm,
                external_id=(item.external_id or "")[:300] or None,
                title=item.title,
                author=(item.author or "")[:300] or None,
                published_at=item.published_at,
                content_type=item.content_type,
                raw_content=(item.content or "")[:MAX_CONTENT_CHARS] or None,
                raw_metadata=metadata,
                content_hash=chash,
                # the configured language wins: some feeds declare the wrong one (a Turkish edition says "ar")
                language_hint=src.language or item.language_hint,
                data_origin=DataOrigin.REAL,
                status=ProcessingStatus.PENDING,
            )
            .on_conflict_do_nothing(index_elements=["url_normalized"])
            .returning(RawDocument.id)
        )
        doc_id = db.execute(stmt).scalar()
        if doc_id is None:
            dup += 1
        else:
            new += 1
        video = item.metadata.get("video")
        if item.metadata.get("image_url") or video:
            # also for already-known items (backfill); the raw document itself is never touched
            target = doc_id or db.scalar(select(RawDocument.id).where(RawDocument.url_normalized == norm))
            if target and item.metadata.get("image_url"):
                db.execute(
                    insert(DocumentImage)
                    .values(raw_document_id=target, source_url=item.metadata["image_url"])
                    .on_conflict_do_nothing(index_elements=["raw_document_id"])
                )
            if target and video:
                store_video(db, target, video)

    finished = datetime.now(UTC)
    fetch_log.status = FetchStatus.SUCCESS if invalid == 0 else FetchStatus.PARTIAL
    fetch_log.finished_at = finished
    fetch_log.http_status = result.http_status
    fetch_log.items_found, fetch_log.items_new, fetch_log.items_duplicate = found, new, dup
    fetch_log.details = {**result.details, "invalid_urls": invalid, "content_duplicates": content_dups}
    src.last_success_at, src.last_error = finished, None
    src.document_count = db.scalar(select(func.count()).where(RawDocument.source_id == src.id)) or 0
    db.commit()
    log.info("fetched %s: found=%s new=%s dup=%s", src.slug, found, new, dup)
    return FetchOutcome(fetch_log.id, fetch_log.status, found, new, dup)


VIDEO_FIELDS = ("url", "provider", "detected_by", "mime", "duration_seconds", "external_id", "license", "credit")


def store_video(db: Session, raw_document_id, video: dict) -> None:
    """Record that a report carries a video (first detection wins; a removed video is never revived)."""
    values = {k: video.get(k) for k in VIDEO_FIELDS}
    values["detected_by"] = VideoDetection(values["detected_by"])
    for k, n in (("provider", 40), ("mime", 60), ("external_id", 120), ("license", 80), ("credit", 200)):
        if values[k] is not None:
            values[k] = str(values[k])[:n]
    if not values["url"]:
        return
    db.execute(
        insert(DocumentVideo)
        .values(raw_document_id=raw_document_id, **values)
        .on_conflict_do_nothing(index_elements=["raw_document_id"])
    )


def due_sources(db: Session, now: datetime | None = None) -> list[Source]:
    """Active sources whose interval elapsed since the last attempt."""
    now = now or datetime.now(UTC)
    stmt = select(Source).where(Source.status == SourceStatus.ACTIVE)
    return [
        s
        for s in db.scalars(stmt)
        if s.last_attempt_at is None or (now - s.last_attempt_at).total_seconds() >= s.fetch_interval_minutes * 60
    ]
