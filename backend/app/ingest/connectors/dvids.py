"""DVIDS (Defense Visual Information Distribution Service) search API: U.S. DoD public media.

https://api.dvidshub.net/docs — free key (DVIDS_API_KEY), JSON over HTTPS. Only the *search* endpoint is
used: title, short description, keywords, dates, country, thumbnail and the asset page URL. Video files,
HLS streams and captions are never downloaded. The key travels as a query parameter (the API requires it);
SafeHttpClient masks it in every log line and error message, and it is never stored.

Deliberately not kept, so the platform never builds a who-was-where record of units or service members:
city/state of capture, unit name/id and the individual photographer credit. Attribution is
"DVIDS · <service branch>". Content is a U.S. Government work (public domain); DVIDS' API terms ask clients to
drop cached assets that DVIDS unpublishes, which services/media.py::recheck_dvids does.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta

from app.ingest.connectors.base import ConnectorConfigError, ConnectorResult, FetchedItem, SourceSpec
from app.ingest.http import HTTPStatusError, SafeHttpClient

API_BASE = "https://api.dvidshub.net"
KEY_ENV = "DVIDS_API_KEY"
LICENSE = "U.S. Government work (public domain) via DVIDS"
ACCEPT = "application/json"
# Video categories that carry no news value for this platform
DEFAULT_EXCLUDE = ["Greetings", "Commercials", "PSA"]


def api_key() -> str | None:
    return os.environ.get(KEY_ENV) or None


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _int(value) -> int | None:
    try:
        v = int(float(value))
    except (TypeError, ValueError):
        return None
    return v if 0 < v < 86_400 else None


def search_params(config: dict, key: str, now: datetime | None = None) -> list[tuple[str, str]]:
    now = now or datetime.now(UTC)
    days = max(1, min(int(config.get("lookback_days", 3)), 30))
    params: list[tuple[str, str]] = [
        ("api_key", key),
        ("type", str(config.get("type", "video"))),
        ("sort", "publishdate"),
        ("sortdir", "desc"),
        ("max_results", str(max(1, min(int(config.get("max_items", 50)), 50)))),
        ("short_description_length", "300"),
        ("thumb_width", "960"),
        ("from_publishdate", (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")),
    ]
    for cat in config.get("categories") or []:
        params.append(("category[]", str(cat)))
    for cat in config.get("categories_exclude", DEFAULT_EXCLUDE) or []:
        params.append(("categories_exclude[]", str(cat)))
    if q := config.get("q"):
        params.append(("q", str(q)))
    return params


def parse_search(payload: dict) -> list[FetchedItem]:
    if payload.get("errors"):
        raise ConnectorConfigError(f"DVIDS error: {str(payload['errors'])[:200]}")
    items: list[FetchedItem] = []
    for r in payload.get("results") or []:
        url, asset_id = r.get("url"), r.get("id")
        if not url or not asset_id or not str(url).startswith("https://www.dvidshub.net/"):
            continue
        thumb = r.get("thumbnail")
        if isinstance(thumb, dict):
            thumb = thumb.get("url")
        keywords = [k.strip() for k in (r.get("keywords") or "").split(",") if k.strip()][:20]
        branch = (r.get("branch") or "").strip()
        desc = (r.get("short_description") or "").strip()
        country = (r.get("country") or "").strip()
        # body = what the publisher wrote; the capture country is a fact DVIDS states (not a location guess)
        body = "\n\n".join(x for x in (desc, f"Country: {country}" if country else "") if x)
        items.append(
            FetchedItem(
                url=url,
                title=r.get("title"),
                content=body or None,
                content_type="text/plain",
                published_at=_dt(r.get("date_published") or r.get("publishdate")),
                author=None,  # individual credit deliberately not stored
                external_id=str(asset_id),
                language_hint="en",
                metadata={
                    "tags": keywords,
                    "image_url": thumb if isinstance(thumb, str) and thumb.startswith("https://") else None,
                    "dvids": {"category": r.get("category"), "branch": branch or None, "captured_at": r.get("date")},
                    "video": {
                        "url": url,
                        "detected_by": "api",
                        "provider": "dvids",
                        "duration_seconds": _int(r.get("duration")),
                        "external_id": str(asset_id),
                        "license": LICENSE,
                        "credit": f"DVIDS · {branch}" if branch else "DVIDS",
                    }
                    if str(asset_id).startswith("video:")
                    else None,
                },
            )
        )
    return items


class DVIDSConnector:
    key = "dvids"

    def fetch(self, source: SourceSpec, http: SafeHttpClient) -> ConnectorResult:
        key = api_key()
        if not key:
            raise ConnectorConfigError(f"{KEY_ENV} is not set")
        try:
            res = http.get(
                f"{API_BASE}/search",
                params=search_params(source.config, key),
                respect_robots=source.respect_robots,
                rate_per_minute=source.rate_limit_per_minute,
                accept=ACCEPT,
            )
        except HTTPStatusError as exc:
            if exc.status in (401, 403):
                raise ConnectorConfigError(f"DVIDS rejected the API key (HTTP {exc.status})") from exc
            raise
        try:
            payload = json.loads(res.content)
        except ValueError as exc:
            raise ConnectorConfigError("DVIDS returned non-JSON") from exc
        items = parse_search(payload)
        info = payload.get("page_info") or {}
        return ConnectorResult(
            items=items, http_status=res.status, details={"total_results": info.get("total_results")}
        )
