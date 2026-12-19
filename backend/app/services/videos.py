"""Local copies of public-domain videos (DVIDS: U.S. Government works), played from our own origin.

Only DVIDS videos are copied (other publishers' videos are copyrighted: link or click-to-play embed only), and
only those whose report became part of an event (the ones people look at). The file comes from the asset's MP4
list via SafeHttpClient (SSRF guard, robots.txt of the file host, rate limit, size cap) and is stored as
<MEDIA_VIDEO_DIR>/<raw_document_id>.mp4 — never transcoded, never executed; the browser plays it in <video>.
Disk use is capped (MEDIA_VIDEO_MAX_TOTAL_GB): the oldest copies are evicted first. A video DVIDS unpublishes is
deleted here too (media.recheck_dvids -> delete_local).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domain.enums import LocalVideoStatus, VideoStatus
from app.ingest.connectors import dvids
from app.ingest.http import (
    BlockedURLError,
    FetchError,
    HTTPStatusError,
    ResponseTooLargeError,
    RobotsDisallowedError,
    SafeHttpClient,
)
from app.models import DocumentVideo, EventSource, ProcessedDocument

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
PREFERRED_MAX_HEIGHT = 720
PREFERRED_MAX_BITRATE = 1600  # kbps: DVIDS' 720p/800k-1500k variants, not the 9 Mbps master


class VideoRejected(ValueError):
    pass


def video_dir() -> Path:
    return Path(get_settings().media_video_dir)


def video_path(raw_document_id) -> Path:
    return video_dir() / f"{raw_document_id}.mp4"


def pick_file(files: list, max_bytes: int) -> dict | None:
    """The MP4 rendition to keep: the best one up to 720p / ~1.5 Mbps that fits the size cap, otherwise the
    smallest that fits; None if nothing fits."""
    mp4 = [
        f
        for f in files or []
        if isinstance(f, dict)
        and (f.get("type") or "").lower() == "video/mp4"
        and str(f.get("src", "")).startswith("https://")
        and isinstance(f.get("size"), int)
        and 0 < f["size"] <= max_bytes
    ]
    if not mp4:
        return None
    good = [
        f
        for f in mp4
        if (f.get("height") or 0) <= PREFERRED_MAX_HEIGHT and (f.get("bitrate") or 0) <= PREFERRED_MAX_BITRATE
    ]
    if good:
        return max(good, key=lambda f: ((f.get("height") or 0), (f.get("bitrate") or 0)))
    return min(mp4, key=lambda f: f["size"])


def delete_local(v: DocumentVideo, status: LocalVideoStatus) -> None:
    try:
        video_path(v.raw_document_id).unlink(missing_ok=True)
    except OSError as exc:
        log.warning("could not delete local video %s: %s", v.raw_document_id, exc)
    v.local_status, v.local_size, v.local_sha256 = status, None, None


def queue_local(db: Session) -> int:
    """Mark DVIDS videos of event-linked reports for copying (once)."""
    linked = exists().where(
        ProcessedDocument.raw_document_id == DocumentVideo.raw_document_id,
        EventSource.processed_document_id == ProcessedDocument.id,
    )
    rows = db.scalars(
        select(DocumentVideo)
        .where(DocumentVideo.provider == "dvids", DocumentVideo.status == VideoStatus.ACTIVE)
        .where(DocumentVideo.local_status.is_(None), DocumentVideo.external_id.is_not(None), linked)
    ).all()
    for v in rows:
        v.local_status = LocalVideoStatus.PENDING
    db.commit()
    return len(rows)


def ensure_space(db: Session, need: int) -> None:
    """Evict the oldest local copies until `need` more bytes fit under the cap."""
    cap = int(get_settings().media_video_max_total_gb * 1024**3)
    if need > cap:
        raise VideoRejected("larger than the total video budget")
    used = db.scalar(
        select(func.coalesce(func.sum(DocumentVideo.local_size), 0)).where(
            DocumentVideo.local_status == LocalVideoStatus.OK
        )
    )
    if used + need <= cap:
        return
    for v in db.scalars(
        select(DocumentVideo)
        .where(DocumentVideo.local_status == LocalVideoStatus.OK)
        .order_by(DocumentVideo.local_fetched_at.asc().nulls_first())
    ):
        used -= v.local_size or 0
        delete_local(v, LocalVideoStatus.EVICTED)
        log.info("evicted local video %s", v.raw_document_id)
        if used + need <= cap:
            break
    db.flush()


def _is_mp4(path: Path) -> bool:
    with path.open("rb") as fh:
        head = fh.read(12)
    return len(head) == 12 and head[4:8] == b"ftyp"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch_local(db: Session, http: SafeHttpClient, batch: int = 3) -> dict[str, int]:
    settings = get_settings()
    counts = {s.value: 0 for s in LocalVideoStatus}
    key = dvids.api_key()
    if not settings.media_videos_enabled or settings.is_offline or not key:
        return counts
    queue_local(db)
    max_bytes = settings.media_video_max_file_mb * 1024 * 1024
    rows = db.scalars(
        select(DocumentVideo)
        .where(DocumentVideo.local_status.in_([LocalVideoStatus.PENDING, LocalVideoStatus.FAILED]))
        .where(DocumentVideo.local_attempts < MAX_ATTEMPTS, DocumentVideo.status == VideoStatus.ACTIVE)
        .order_by(DocumentVideo.created_at.desc())
        .limit(batch)
    ).all()
    if rows:
        video_dir().mkdir(parents=True, exist_ok=True)
    for v in rows:
        v.local_attempts += 1
        v.local_fetched_at = datetime.now(UTC)
        final, part = video_path(v.raw_document_id), video_path(v.raw_document_id).with_suffix(".part")
        try:
            res = http.get(
                f"{dvids.API_BASE}/asset",
                params=[("api_key", key), ("id", v.external_id), ("fields", "id,files")],
                rate_per_minute=10,
                accept=dvids.ACCEPT,
            )
            files = (json.loads(res.content).get("results") or {}).get("files") or []
            chosen = pick_file(files, max_bytes)
            if chosen is None:
                raise VideoRejected(f"no MP4 rendition up to {settings.media_video_max_file_mb} MB")
            with part.open("wb") as fh:
                http.download(chosen["src"], fh, max_bytes=max_bytes, rate_per_minute=10, accept="video/mp4")
            if not _is_mp4(part):
                raise VideoRejected("not an MP4 file")
            size = part.stat().st_size
            ensure_space(db, size)  # only a verified file may push older copies out
            v.local_sha256, v.local_size = _sha256(part), size
            os.replace(part, final)
            v.local_width, v.local_height = chosen.get("width"), chosen.get("height")
            v.local_status, v.local_error = LocalVideoStatus.OK, None
        except (VideoRejected, ResponseTooLargeError, ValueError) as exc:
            v.local_status, v.local_error = LocalVideoStatus.REJECTED, f"{type(exc).__name__}: {exc}"[:500]
        except (RobotsDisallowedError, BlockedURLError) as exc:
            v.local_status, v.local_error = LocalVideoStatus.REJECTED, f"{type(exc).__name__}: {exc}"[:500]
        except HTTPStatusError as exc:
            permanent = exc.status in (401, 403, 404, 410, 451)
            v.local_status = LocalVideoStatus.REJECTED if permanent else LocalVideoStatus.FAILED
            v.local_error = f"HTTP {exc.status}"
        except (FetchError, OSError) as exc:
            v.local_status, v.local_error = LocalVideoStatus.FAILED, f"{type(exc).__name__}: {exc}"[:500]
        finally:
            part.unlink(missing_ok=True)
        counts[v.local_status.value] += 1
        db.commit()
    if rows:
        log.info("local videos: %s", counts)
    return counts
