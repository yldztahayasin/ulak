"""GDELT DOC 2.0 API connector (https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/).

Open API, no key. GDELT asks clients to keep to ~1 request / 5 s. Returns article metadata only
(url, title, seen date, domain, language, source country); article bodies are NOT fetched here.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from app.ingest.connectors.base import ConnectorConfigError, ConnectorResult, FetchedItem, SourceSpec
from app.ingest.http import FetchError, SafeHttpClient

API_URL = "https://api.gdeltproject.org/api/v2/doc/doc"

LANGUAGE_CODES = {
    "english": "en",
    "turkish": "tr",
    "russian": "ru",
    "arabic": "ar",
    "chinese": "zh",
    "french": "fr",
    "german": "de",
    "spanish": "es",
    "persian": "fa",
    "ukrainian": "uk",
    "hebrew": "he",
    "greek": "el",
    "italian": "it",
    "japanese": "ja",
    "korean": "ko",
    "portuguese": "pt",
    "polish": "pl",
    "dutch": "nl",
}


class GDELTRateLimitedError(FetchError):
    retryable = True


def parse_seendate(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def parse_response(text: str) -> list[FetchedItem]:
    stripped = text.strip()
    if not stripped:
        return []  # GDELT returns an empty body when nothing matches
    if not stripped.startswith("{"):
        # GDELT reports query/rate problems as plain text with HTTP 200
        if "limit requests" in stripped.lower():
            raise GDELTRateLimitedError(stripped[:200])
        raise ConnectorConfigError(f"GDELT error: {stripped[:200]}")
    data = json.loads(stripped)
    items = []
    for art in data.get("articles", []):
        if not art.get("url"):
            continue
        lang_name = (art.get("language") or "").strip().lower()
        items.append(
            FetchedItem(
                url=art["url"],
                title=art.get("title"),
                published_at=parse_seendate(art.get("seendate")),
                language_hint=LANGUAGE_CODES.get(lang_name),
                metadata={
                    "domain": art.get("domain"),
                    "language": art.get("language"),
                    "source_country": art.get("sourcecountry"),
                    "seen_date_is_gdelt_crawl_time": True,
                },
            )
        )
    return items


class GDELTDocConnector:
    key = "gdelt_doc"

    def fetch(self, source: SourceSpec, http: SafeHttpClient) -> ConnectorResult:
        query = source.config.get("query")
        if not query:
            raise ConnectorConfigError("config.query is required for gdelt_doc")
        params = {
            "query": query,
            "mode": "ArtList",
            "format": "json",
            "sort": "DateDesc",
            "maxrecords": str(min(int(source.config.get("max_records", 100)), 250)),
            "timespan": source.config.get("timespan", "3h"),
        }
        res = http.get(
            source.feed_url or API_URL,
            params=params,
            respect_robots=source.respect_robots,
            rate_per_minute=min(source.rate_limit_per_minute, 12),  # >= 5 s spacing
            accept="application/json",
        )
        return ConnectorResult(items=parse_response(res.text), http_status=res.status, details={"query": query})
