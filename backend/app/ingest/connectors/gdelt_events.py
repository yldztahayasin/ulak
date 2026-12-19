"""GDELT 2.0 Event export connector (15-minute open files, no key, no API rate limit).

Reads lastupdate.txt, downloads the latest *.export.CSV.zip, verifies its MD5 against the manifest,
keeps events whose CAMEO root code is in scope, and emits ONE item per unique source URL.

Only metadata is stored (actor countries, CAMEO codes, counts, country of action). GDELT's point
coordinates are deliberately NOT stored: Haberci maps at country/region level.
"""

from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from datetime import UTC, datetime

from app.ingest.connectors.base import ConnectorConfigError, ConnectorResult, FetchedItem, SourceSpec
from app.ingest.http import FetchError, SafeHttpClient

MANIFEST_URL = "http://data.gdeltproject.org/gdeltv2/lastupdate.txt"

# CAMEO root codes in scope by default:
# 03 intent to cooperate, 04 consult, 05 diplomatic cooperation, 06 material cooperation,
# 15 exhibit military posture, 16 reduce relations (incl. sanctions/embargo), 19 fight
DEFAULT_ROOT_CODES = ["03", "04", "05", "06", "15", "16", "19"]

# GDELT 2.0 export column indexes
C_ID, C_SQLDATE = 0, 1
C_A1_NAME, C_A1_COUNTRY, C_A2_NAME, C_A2_COUNTRY = 6, 7, 16, 17
C_IS_ROOT, C_CODE, C_BASE, C_ROOT, C_QUAD, C_GOLDSTEIN = 25, 26, 27, 28, 29, 30
C_MENTIONS, C_SOURCES, C_ARTICLES, C_TONE = 31, 32, 33, 34
C_GEO_TYPE, C_GEO_NAME, C_GEO_COUNTRY_FIPS = 51, 52, 53
C_DATEADDED, C_URL = 59, 60
EXPECTED_COLUMNS = 61


class IntegrityError(FetchError):
    retryable = True


def parse_manifest(text: str) -> tuple[int, str, str]:
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2].endswith(".export.CSV.zip"):
            return int(parts[0]), parts[1], parts[2]
    raise ConnectorConfigError("export file not found in GDELT manifest")


def _dt(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    except ValueError:
        return None


def parse_export(
    rows: list[list[str]],
    root_codes: set[str],
    min_articles: int = 1,
    max_items: int = 300,
    root_events_only: bool = True,
) -> list[FetchedItem]:
    by_url: dict[str, FetchedItem] = {}
    for row in rows:
        if len(row) != EXPECTED_COLUMNS:
            continue
        if row[C_ROOT] not in root_codes:
            continue
        if root_events_only and row[C_IS_ROOT] != "1":
            continue
        try:
            articles = int(row[C_ARTICLES] or 0)
        except ValueError:
            continue
        if articles < min_articles:
            continue
        url = row[C_URL].strip()
        if not url.startswith(("http://", "https://")):
            continue
        event = {
            "gdelt_event_id": row[C_ID],
            "event_date": row[C_SQLDATE],
            "cameo_code": row[C_CODE],
            "cameo_root": row[C_ROOT],
            "quad_class": row[C_QUAD],
            "goldstein": row[C_GOLDSTEIN],
            "actor1": {"name": row[C_A1_NAME] or None, "country_cameo": row[C_A1_COUNTRY] or None},
            "actor2": {"name": row[C_A2_NAME] or None, "country_cameo": row[C_A2_COUNTRY] or None},
            "num_mentions": row[C_MENTIONS],
            "num_sources": row[C_SOURCES],
            "num_articles": row[C_ARTICLES],
            "avg_tone": row[C_TONE],
            "action_geo": {"type": row[C_GEO_TYPE], "name": row[C_GEO_NAME], "country_fips": row[C_GEO_COUNTRY_FIPS]},
        }
        item = by_url.get(url)
        if item is None:
            if len(by_url) >= max_items:
                continue
            item = FetchedItem(
                url=url,
                published_at=_dt(row[C_DATEADDED]),
                metadata={"gdelt_events": [], "date_is_gdelt_dateadded": True},
            )
            by_url[url] = item
        if len(item.metadata["gdelt_events"]) < 10:
            item.metadata["gdelt_events"].append(event)
    return list(by_url.values())


class GDELTEventsConnector:
    key = "gdelt_events"

    def fetch(self, source: SourceSpec, http: SafeHttpClient) -> ConnectorResult:
        cfg = source.config
        manifest = http.get(source.feed_url or MANIFEST_URL, respect_robots=source.respect_robots, rate_per_minute=30)
        size, md5, export_url = parse_manifest(manifest.text)
        res = http.get(export_url, respect_robots=source.respect_robots, rate_per_minute=30)
        if len(res.content) != size or hashlib.md5(res.content).hexdigest() != md5:  # noqa: S324 (integrity, not security)
            raise IntegrityError(f"GDELT export integrity check failed for {export_url}")
        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            with zf.open(zf.namelist()[0]) as fh:
                rows = list(csv.reader(io.TextIOWrapper(fh, "utf-8", errors="replace"), delimiter="\t"))
        items = parse_export(
            rows,
            set(cfg.get("root_codes", DEFAULT_ROOT_CODES)),
            int(cfg.get("min_articles", 1)),
            int(cfg.get("max_items", 300)),
            bool(cfg.get("root_events_only", True)),
        )
        return ConnectorResult(
            items=items,
            http_status=res.status,
            details={"export_url": export_url, "rows": len(rows), "md5": md5},
        )
