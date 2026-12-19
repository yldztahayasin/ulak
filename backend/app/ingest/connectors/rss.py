"""RSS / Atom connector. The feed is downloaded with SafeHttpClient; feedparser only parses bytes
(it is never allowed to fetch URLs itself)."""

from __future__ import annotations

import calendar
import html
import re
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

import feedparser

from app.ingest.connectors.base import ConnectorConfigError, ConnectorResult, FetchedItem, SourceSpec
from app.ingest.http import SafeHttpClient

ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5"


def _ts(entry, *keys: str) -> datetime | None:
    for key in keys:
        value = entry.get(key)
        if value:
            return datetime.fromtimestamp(calendar.timegm(value), tz=UTC)
    return None


_IMG_SRC = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["']""", re.I)
_IMG_EXT = re.compile(r"\.(jpe?g|png|webp|gif)(\?|$)", re.I)


def _http_url(url: str | None, base: str) -> str | None:
    if not url:
        return None
    url = urljoin(base, html.unescape(url.strip()))
    return url if urlsplit(url).scheme in ("http", "https") and len(url) <= 2000 else None


def image_url(entry, base: str) -> str | None:
    """Lead image the feed itself names for the item (no page fetch). Order: media:content (images only),
    media:thumbnail, image enclosure, first <img> in the item HTML. Only a URL; downloading happens later."""
    for m in entry.get("media_content") or []:
        kind = (m.get("medium") or m.get("type") or "").lower()
        if kind.startswith("image") or (not kind and _IMG_EXT.search(m.get("url") or "")):
            if u := _http_url(m.get("url"), base):
                return u
    for m in entry.get("media_thumbnail") or []:
        if u := _http_url(m.get("url"), base):
            return u
    for link in entry.get("links") or []:
        if link.get("rel") == "enclosure" and (link.get("type") or "").lower().startswith("image"):
            if u := _http_url(link.get("href"), base):
                return u
    bodies = [c.get("value") or "" for c in entry.get("content") or []] + [entry.get("summary") or ""]
    for body in bodies:
        if m := _IMG_SRC.search(body):
            if u := _http_url(m.group(1), base):
                return u
    return None


_YT = re.compile(r"(?:youtube(?:-nocookie)?\.com/(?:embed/|watch\?v=|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})", re.I)
_VIMEO = re.compile(r"player\.vimeo\.com/video/(\d{1,12})", re.I)
_VIDEO_TAG = re.compile(
    r"""<(?:video|source)\b[^>]*?\bsrc\s*=\s*["']([^"']+\.(?:mp4|webm|m3u8)(?:\?[^"']*)?)["']""", re.I
)
# Article URLs under a video section, e.g. /video/..., /videolar/..., /video-galeri/ (heuristic, labelled as such)
_VIDEO_PATH = re.compile(r"^/(?:[a-z]{2}/)?(?:video|videos|videolar|video-galeri|videogaleri|video-haber)(?:/|$)", re.I)


_EMBED_HINT = re.compile(rb"youtube|youtu\.be|vimeo|&lt;video|<video", re.I)


def _duration(value) -> int | None:
    try:
        d = int(float(value))
    except (TypeError, ValueError):
        return None
    return d if 0 < d < 86_400 else None


def video_info(entry, link: str, raw_entry=None) -> dict | None:
    """Whether the feed item carries a video, and where to watch it (no page fetch, nothing downloaded).
    Order: media:content video, video enclosure, media:player, YouTube/Vimeo/<video> embed in the item HTML,
    then the article URL itself living under a video section (heuristic)."""
    for m in entry.get("media_content") or []:
        kind = (m.get("medium") or m.get("type") or "").lower()
        if kind.startswith("video") and (u := _http_url(m.get("url"), link)):
            # the media file itself is not opened by the UI: the article page is the watch link
            return {
                "url": link,
                "detected_by": "media_content",
                "mime": (m.get("type") or None),
                "duration_seconds": _duration(m.get("duration")),
                "provider": video_provider(u),
            }
    for lk in entry.get("links") or []:
        if lk.get("rel") == "enclosure" and (lk.get("type") or "").lower().startswith("video"):
            if u := _http_url(lk.get("href"), link):
                return {"url": link, "detected_by": "enclosure", "mime": lk.get("type"), "provider": video_provider(u)}
    player = entry.get("media_player")
    if isinstance(player, dict) and (u := _http_url(player.get("url"), link)):
        return {"url": watch_url(u) or link, "detected_by": "media_player", "provider": video_provider(u)}
    # feedparser's sanitizer strips <iframe>/<video>: embeds are looked for in the unsanitized twin entry
    src = raw_entry if raw_entry is not None else entry
    bodies = [c.get("value") or "" for c in src.get("content") or []] + [src.get("summary") or ""]
    for body in bodies:
        if m := _YT.search(body):
            return {
                "url": f"https://www.youtube.com/watch?v={m.group(1)}",
                "detected_by": "embed",
                "provider": "youtube",
            }
        if m := _VIMEO.search(body):
            return {"url": f"https://vimeo.com/{m.group(1)}", "detected_by": "embed", "provider": "vimeo"}
        if m := _VIDEO_TAG.search(body):
            if _http_url(m.group(1), link):
                return {"url": link, "detected_by": "embed", "provider": None}
    if _VIDEO_PATH.search(urlsplit(link).path or ""):
        return {"url": link, "detected_by": "url_path", "provider": None}
    return None


def watch_url(url: str) -> str | None:
    if m := _YT.search(url):
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    if m := _VIMEO.search(url):
        return f"https://vimeo.com/{m.group(1)}"
    return None


def video_provider(url: str) -> str | None:
    host = (urlsplit(url).hostname or "").lower()
    for name, dom in (
        ("youtube", "youtube.com"),
        ("youtube", "youtu.be"),
        ("youtube", "youtube-nocookie.com"),
        ("vimeo", "vimeo.com"),
        ("dailymotion", "dailymotion.com"),
    ):
        if host == dom or host.endswith("." + dom):
            return name
    return None


def _twin(raw_entries: list, idx: int, link: str):
    twin = raw_entries[idx] if idx < len(raw_entries) else None
    return twin if twin is not None and twin.get("link") == link else None


def parse_feed(content: bytes, base_url: str, max_items: int = 200, default_language: str | None = None):
    parsed = feedparser.parse(content, response_headers={"content-location": base_url})
    if parsed.bozo and not parsed.entries:
        raise ConnectorConfigError(f"not a valid feed: {parsed.get('bozo_exception')!r}")
    # Unsanitized second parse, only to spot video embeds (never stored, never rendered); skipped when the
    # feed cannot contain one. Entries come out in the same order.
    raw_entries = []
    if _EMBED_HINT.search(content[:10_000_000]):
        raw_entries = feedparser.parse(
            content, response_headers={"content-location": base_url}, sanitize_html=False
        ).entries
    feed_lang = (parsed.feed.get("language") or default_language or "") or None
    items: list[FetchedItem] = []
    for idx, entry in enumerate(parsed.entries[:max_items]):
        link = entry.get("link")
        if not link:
            continue
        body, ctype = None, None
        if entry.get("content"):
            body, ctype = entry.content[0].get("value"), entry.content[0].get("type")
        elif entry.get("summary"):
            body, ctype = entry.summary, entry.get("summary_detail", {}).get("type")
        items.append(
            FetchedItem(
                url=link,
                title=entry.get("title"),
                content=body,
                content_type=ctype,
                published_at=_ts(entry, "published_parsed", "updated_parsed"),
                author=entry.get("author"),
                external_id=entry.get("id") or entry.get("guid"),
                language_hint=(feed_lang or "")[:10] or None,
                metadata={
                    "tags": [t.get("term") for t in entry.get("tags", []) if t.get("term")][:20],
                    "image_url": image_url(entry, link),
                    "video": video_info(entry, link, _twin(raw_entries, idx, link)),
                },
            )
        )
    return items, parsed


class RSSConnector:
    key = "rss"

    def fetch(self, source: SourceSpec, http: SafeHttpClient) -> ConnectorResult:
        url = source.feed_url or source.url
        if not url:
            raise ConnectorConfigError("feed_url missing")
        res = http.get(
            url, respect_robots=source.respect_robots, rate_per_minute=source.rate_limit_per_minute, accept=ACCEPT
        )
        items, parsed = parse_feed(res.content, res.url, int(source.config.get("max_items", 200)), source.language)
        return ConnectorResult(
            items=items,
            http_status=res.status,
            details={"feed_title": parsed.feed.get("title"), "final_url": res.url, "bozo": bool(parsed.bozo)},
        )
