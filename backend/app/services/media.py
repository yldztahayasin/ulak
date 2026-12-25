"""Lead images of fetched articles.

The feed names the image (see connectors/rss.py::image_url); this module downloads it with
SafeHttpClient (SSRF guard, robots.txt of the image host, per-host rate limit, offline block),
decodes it with Pillow under strict limits and re-encodes it to a bounded WebP. Re-encoding drops
EXIF/GPS and any payload riding along in the original file; the original bytes are never stored or
served. The browser only ever loads the WebP from our own origin.
"""

from __future__ import annotations

import hashlib
import io
import logging
import warnings
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from PIL import Image, UnidentifiedImageError
from sqlalchemy import exists, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domain import exif as exif_rules
from app.domain.enums import DataOrigin, ImageStatus, LocalVideoStatus, VideoStatus
from app.ingest.connectors import dvids, rss
from app.ingest.http import (
    BlockedURLError,
    FetchError,
    HTTPStatusError,
    ResponseTooLargeError,
    RobotsDisallowedError,
    SafeHttpClient,
)
from app.models import DocumentImage, DocumentVideo, EventSource, ProcessedDocument, RawDocument, Source
from app.services import videos
from app.services.ingest import store_video

log = logging.getLogger(__name__)

MAX_DOWNLOAD_BYTES = 5_000_000
# files an analyst uploads by hand; the same limit is in main.py, nginx.conf and the pages
UPLOAD_MAX_BYTES = 20_000_000
UPLOAD_MAX_PIXELS = 100_000_000
MAX_PIXELS = 40_000_000  # decompression-bomb guard (Pillow raises above 2x this)
MIN_SIDE = 64  # smaller = tracking pixel / icon
MAX_SIDE = 960  # stored size
ALLOWED_FORMATS = {"JPEG", "MPO", "PNG", "WEBP", "GIF"}  # MPO: phone JPEG with extra frames; the first is used
MAX_ATTEMPTS = 3
ACCEPT = "image/webp,image/jpeg,image/png,image/gif;q=0.8"


class ImageRejected(ValueError):
    pass


@dataclass
class Encoded:
    data: bytes
    width: int
    height: int


def _exif_ifds(raw: bytes) -> tuple[dict, dict, dict]:
    """(IFD0, Exif IFD, GPS IFD) of already-validated bytes; empty dicts when absent or unreadable."""
    Image.MAX_IMAGE_PIXELS = UPLOAD_MAX_PIXELS  # headers only, no pixels are decoded
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as img:
                ex = img.getexif()
                return dict(ex), dict(ex.get_ifd(exif_rules.EXIF_IFD)), dict(ex.get_ifd(exif_rules.GPS_IFD))
    except Exception:  # noqa: BLE001 - metadata is optional; a broken EXIF block never rejects the image
        return {}, {}, {}


def exif_summary(raw: bytes) -> dict | None:
    """Stored EXIF summary (no coordinates, no serials or names). See app/domain/exif.py."""
    s = exif_rules.summarize(*_exif_ifds(raw))
    return s.as_json() if s else None


def exif_gps(raw: bytes) -> tuple[float, float] | None:
    """Transient camera position; callers must not persist it."""
    return exif_rules.gps_point(_exif_ifds(raw)[2])


def reencode(raw: bytes, max_bytes: int = MAX_DOWNLOAD_BYTES, max_pixels: int = MAX_PIXELS) -> Encoded:
    """Untrusted bytes -> bounded WebP. Raises ImageRejected."""
    if len(raw) > max_bytes:
        raise ImageRejected("too large")
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as probe:
                fmt = probe.format
                probe.verify()
            if fmt not in ALLOWED_FORMATS:
                raise ImageRejected(f"format {fmt} not allowed")
            with Image.open(io.BytesIO(raw)) as img:
                img.seek(0)  # first frame of animations
                w, h = img.size
                if min(w, h) < MIN_SIDE:
                    raise ImageRejected(f"too small ({w}x{h})")
                img = img.convert("RGB")
                img.thumbnail((MAX_SIDE, MAX_SIDE))
                out = io.BytesIO()
                quality = get_settings().media_image_quality
                img.save(out, "WEBP", quality=quality, method=4)  # no exif/icc passed -> metadata dropped
                return Encoded(out.getvalue(), img.width, img.height)
    except ImageRejected:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageRejected(f"{type(exc).__name__}") from exc
    except (OSError, SyntaxError, ValueError) as exc:  # truncated / corrupt files
        raise ImageRejected(f"undecodable: {type(exc).__name__}") from exc


PAGE_SCAN_BYTES = 400_000
PAGE_ACCEPT = "text/html,application/xhtml+xml;q=0.9"


class _MetaImage(HTMLParser):
    """Collects og:image / twitter:image from <meta> tags (first occurrence wins). Not limited to <head>:
    real pages (e.g. AA) close </head> early and declare og:* after it. Never executes anything."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        if tag != "meta":
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        key = (a.get("property") or a.get("name") or "").lower()
        if key in ("og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src") or (
            key in VIDEO_META
        ):
            self.found.setdefault(key, a.get("content", "").strip())


VIDEO_META = ("og:video:secure_url", "og:video", "og:video:url", "twitter:player")


def page_video(html: str, page_url: str) -> dict | None:
    """Video the article page declares (og:video / twitter:player). The watch link is the article page itself,
    or the YouTube/Vimeo page when the declared player is one of those. Nothing is fetched or embedded."""
    p = _MetaImage()
    try:
        p.feed(html[:PAGE_SCAN_BYTES])
    except Exception:  # noqa: BLE001, S110 - malformed markup: use what was collected
        pass
    for key in VIDEO_META:
        if raw := p.found.get(key):
            url = urljoin(page_url, raw)
            if urlsplit(url).scheme in ("http", "https") and len(url) <= 2000:
                return {
                    "url": rss.watch_url(url) or page_url,
                    "detected_by": "og_video",
                    "provider": rss.video_provider(url),
                }
    return None


def page_image_url(html: str, page_url: str) -> str | None:
    """Publisher-declared share image of an article page (og:image preferred), absolute http(s) or None."""
    p = _MetaImage()
    try:
        p.feed(html[:PAGE_SCAN_BYTES])
    except Exception:  # noqa: BLE001, S110 - malformed markup: whatever was collected so far is still usable
        pass
    for key in ("og:image:secure_url", "og:image", "og:image:url", "twitter:image", "twitter:image:src"):
        if raw := p.found.get(key):
            url = urljoin(page_url, raw)
            if urlsplit(url).scheme in ("http", "https") and len(url) <= 2000:
                return url
    return None


def discover_page_images(db: Session, http: SafeHttpClient, batch: int = 10) -> dict[str, int]:
    """For sources with config.page_image (feed carries no image): read the article page once and queue its
    og:image. Only reports that became part of an event (those are the ones shown); robots.txt and the
    source's rate limit apply; a page that refuses (403, robots) is recorded and never asked again."""
    settings = get_settings()
    counts = {"queued": 0, "none": 0, "blocked": 0, "failed": 0}
    if not settings.media_images_enabled or settings.is_offline:
        return counts
    linked = exists().where(
        ProcessedDocument.raw_document_id == RawDocument.id,
        EventSource.processed_document_id == ProcessedDocument.id,
    )
    rows = db.execute(
        select(RawDocument.id, RawDocument.url, Source.rate_limit_per_minute, Source.respect_robots)
        .join(Source, Source.id == RawDocument.source_id)
        .where(Source.config["page_image"].as_boolean().is_(True), RawDocument.data_origin == DataOrigin.REAL)
        .where(~exists().where(DocumentImage.raw_document_id == RawDocument.id), linked)
        .order_by(RawDocument.fetched_at.desc())
        .limit(batch)
    ).all()
    for doc_id, url, rate, respect in rows:
        img = DocumentImage(raw_document_id=doc_id, source_url=url, attempts=0)
        try:
            res = http.get(url, respect_robots=respect is not False, rate_per_minute=rate or 10, accept=PAGE_ACCEPT)
            page = res.content[:PAGE_SCAN_BYTES].decode(res.encoding, errors="replace")
            found = page_image_url(page, res.url)
            if video := page_video(page, res.url):
                store_video(db, doc_id, video)
            if found:
                img.source_url, img.status = found, ImageStatus.PENDING
                counts["queued"] += 1
            else:
                img.status, img.error = ImageStatus.REJECTED, "page: no og:image"
                counts["none"] += 1
        except (RobotsDisallowedError, BlockedURLError) as exc:
            img.status, img.error = ImageStatus.BLOCKED, f"page: {type(exc).__name__}"
            counts["blocked"] += 1
        except HTTPStatusError as exc:
            img.status, img.error = ImageStatus.REJECTED, f"page: HTTP {exc.status}"
            counts["blocked" if exc.status in (401, 403, 451) else "failed"] += 1
        except LookupError:  # unknown charset
            img.status, img.error = ImageStatus.REJECTED, "page: undecodable"
            counts["failed"] += 1
        except FetchError as exc:  # transient: try again on a later run
            log.info("page image lookup failed for %s: %s", url, exc)
            counts["failed"] += 1
            continue
        # another worker may have handled the same report meanwhile: first writer wins
        db.execute(
            insert(DocumentImage)
            .values(raw_document_id=doc_id, source_url=img.source_url, status=img.status, error=img.error)
            .on_conflict_do_nothing(index_elements=["raw_document_id"])
        )
        db.commit()
    if rows:
        log.info("page images: %s", counts)
    return counts


def fetch_pending(db: Session, http: SafeHttpClient, batch: int = 20) -> dict[str, int]:
    """Download up to `batch` pending images, newest documents first."""
    settings = get_settings()
    counts = {s.value: 0 for s in ImageStatus}
    if not settings.media_images_enabled or settings.is_offline:
        return counts
    rows = db.execute(
        select(DocumentImage, Source.rate_limit_per_minute, Source.respect_robots)
        .join(RawDocument, RawDocument.id == DocumentImage.raw_document_id)
        .outerjoin(Source, Source.id == RawDocument.source_id)
        .where(DocumentImage.status.in_([ImageStatus.PENDING, ImageStatus.FAILED]))
        .where(DocumentImage.attempts < MAX_ATTEMPTS)
        .order_by(RawDocument.fetched_at.desc())
        .limit(batch)
    ).all()
    for img, rate, respect in rows:
        img.attempts += 1
        img.fetched_at = datetime.now(UTC)
        try:
            res = http.get(
                img.source_url, respect_robots=respect is not False, rate_per_minute=rate or 10, accept=ACCEPT
            )
            ctype = res.headers.get("content-type", "").split(";")[0].strip().lower()
            if ctype and not ctype.startswith("image/") and ctype != "application/octet-stream":
                raise ImageRejected(f"content-type {ctype}")
            enc = reencode(res.content)
            img.data, img.width, img.height = enc.data, enc.width, enc.height
            img.mime, img.sha256 = "image/webp", hashlib.sha256(enc.data).hexdigest()
            img.exif = exif_summary(res.content)  # read before the bytes are dropped
            img.status, img.error = ImageStatus.OK, None
        except (RobotsDisallowedError, BlockedURLError) as exc:
            img.status, img.error = ImageStatus.BLOCKED, f"{type(exc).__name__}: {exc}"[:500]
        except (ImageRejected, ResponseTooLargeError) as exc:
            img.status, img.error = ImageStatus.REJECTED, f"{type(exc).__name__}: {exc}"[:500]
        except HTTPStatusError as exc:
            permanent = exc.status in (401, 403, 404, 410, 451)
            img.status = ImageStatus.REJECTED if permanent else ImageStatus.FAILED
            img.error = f"HTTP {exc.status}"
        except FetchError as exc:
            img.status, img.error = ImageStatus.FAILED, f"{type(exc).__name__}: {exc}"[:500]
        counts[img.status.value] += 1
        db.commit()
    if rows:
        log.info("images: %s", counts)
    return counts


RECHECK_AFTER = timedelta(days=7)


def _forget_image(db: Session, raw_document_id) -> None:
    img = db.get(DocumentImage, raw_document_id)
    if img is not None:
        img.data, img.sha256, img.width, img.height = None, None, None, None
        img.status, img.error = ImageStatus.REJECTED, "removed at source"


def recheck_dvids(db: Session, http: SafeHttpClient, batch: int = 50) -> dict[str, int]:
    """DVIDS API terms: assets DVIDS unpublishes must leave the client's cache. Re-ask DVIDS about each stored
    video at most weekly (oldest check first); an asset that is gone (403 "not currently published", 404/410)
    is marked removed and its cached thumbnail deleted. A 403 is only trusted once a search with the same key
    still works (otherwise the key, not the asset, is the problem and nothing is changed)."""
    counts = {"ok": 0, "removed": 0, "failed": 0}
    key = dvids.api_key()
    if not key or get_settings().is_offline:
        return counts
    now = datetime.now(UTC)
    rows = db.scalars(
        select(DocumentVideo)
        .where(DocumentVideo.provider == "dvids", DocumentVideo.status == VideoStatus.ACTIVE)
        .where(DocumentVideo.external_id.is_not(None))
        .where(or_(DocumentVideo.checked_at.is_(None), DocumentVideo.checked_at < now - RECHECK_AFTER))
        .order_by(DocumentVideo.checked_at.asc().nulls_first())
        .limit(batch)
    ).all()
    key_ok: bool | None = None
    for v in rows:
        try:
            http.get(
                f"{dvids.API_BASE}/asset",
                params=[("api_key", key), ("id", v.external_id), ("fields", "id")],
                rate_per_minute=10,
                accept=dvids.ACCEPT,
            )
            v.checked_at, counts["ok"] = now, counts["ok"] + 1
        except HTTPStatusError as exc:
            if exc.status not in (403, 404, 410):
                counts["failed"] += 1
                continue
            if exc.status == 403 and key_ok is None:
                try:
                    http.get(
                        f"{dvids.API_BASE}/search",
                        params=[("api_key", key), ("max_results", "1")],
                        rate_per_minute=10,
                        accept=dvids.ACCEPT,
                    )
                    key_ok = True
                except FetchError:
                    key_ok = False
            if exc.status == 403 and not key_ok:
                log.warning("DVIDS recheck stopped: the API key is rejected")
                counts["failed"] += 1
                break
            v.status, v.checked_at = VideoStatus.REMOVED, now
            _forget_image(db, v.raw_document_id)
            if v.local_status is not None:
                videos.delete_local(v, LocalVideoStatus.REMOVED)
            counts["removed"] += 1
        except FetchError as exc:
            log.info("DVIDS recheck failed for %s: %s", v.external_id, exc)
            counts["failed"] += 1
        db.commit()
    if rows:
        log.info("DVIDS recheck: %s", counts)
    return counts
