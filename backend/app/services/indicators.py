"""Country indicators from the World Bank World Development Indicators API (public, no key, CC BY 4.0).

Every stored value keeps its provenance: dataset, original source organisation (e.g. SIPRI for military
expenditure), indicator code, year, licence, API URL and retrieval time. Values are national aggregates;
nothing here tracks units, facilities or individuals.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.ingest.http import FetchError, SafeHttpClient
from app.models import Country

log = logging.getLogger(__name__)

API = "https://api.worldbank.org/v2"
DATASET = "World Bank — World Development Indicators"
LICENSE = "CC BY 4.0"
TERMS_URL = "https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets"


@dataclass(frozen=True)
class Indicator:
    code: str
    key: str
    unit: str


INDICATORS = (
    Indicator("SP.POP.TOTL", "population", "people"),
    Indicator("NY.GDP.MKTP.CD", "gdp", "current_usd"),
    Indicator("MS.MIL.XPND.CD", "military_expenditure", "current_usd"),
    Indicator("MS.MIL.XPND.GD.ZS", "military_expenditure_gdp", "percent_gdp"),
    Indicator("MS.MIL.TOTL.P1", "armed_forces_personnel", "people"),
    Indicator("MS.MIL.XPRT.KD", "arms_exports", "sipri_tiv"),
    Indicator("MS.MIL.MPRT.KD", "arms_imports", "sipri_tiv"),
)


def parse_values(payload: bytes, iso3_to_iso2: dict[str, str]) -> tuple[dict[str, tuple[float, int]], int]:
    """WB response -> {iso2: (value, year)} for real countries only (aggregates have no matching ISO3)."""
    data = json.loads(payload)
    if not isinstance(data, list) or len(data) < 2 or data[1] is None:
        raise ValueError(f"unexpected World Bank response: {str(data)[:200]}")
    meta, rows = data[0], data[1]
    out: dict[str, tuple[float, int]] = {}
    for row in rows:
        iso2 = iso3_to_iso2.get(row.get("countryiso3code") or "")
        if iso2 is None or row.get("value") is None:
            continue
        try:
            out[iso2] = (float(row["value"]), int(row["date"]))
        except (TypeError, ValueError):
            continue
    return out, int(meta.get("pages", 1))


def parse_meta(payload: bytes) -> dict:
    data = json.loads(payload)
    m = data[1][0]
    return {"name": m.get("name"), "source_org": (m.get("sourceOrganization") or "").strip()[:500]}


def _fetch(client: SafeHttpClient, ind: Indicator, iso3_to_iso2: dict[str, str]):
    meta = parse_meta(
        client.get(
            f"{API}/indicator/{ind.code}", params={"format": "json"}, rate_per_minute=20, accept="application/json"
        ).content
    )
    values: dict[str, tuple[float, int]] = {}
    page, pages = 1, 1
    while page <= pages:
        res = client.get(
            f"{API}/country/all/indicator/{ind.code}",
            params={"format": "json", "mrnev": 1, "per_page": 400, "page": page},
            rate_per_minute=20,
            accept="application/json",
        )
        got, pages = parse_values(res.content, iso3_to_iso2)
        values.update(got)
        page += 1
    return values, meta


def refresh(db: Session, client: SafeHttpClient | None = None) -> dict:
    """Fetch the latest non-empty value per indicator and country; returns counts per indicator."""
    own = client is None
    client = client or SafeHttpClient()
    try:
        countries = {c.iso2: c for c in db.scalars(select(Country).where(Country.iso3.is_not(None)))}
        iso3_to_iso2 = {c.iso3: c.iso2 for c in countries.values()}
        now = datetime.now(UTC).isoformat(timespec="seconds")
        counts: dict[str, int | str] = {}
        for ind in INDICATORS:
            try:
                values, meta = _fetch(client, ind, iso3_to_iso2)
            except (FetchError, ValueError, KeyError, IndexError) as exc:  # one failing indicator must not block others
                log.warning("WDI %s failed: %s", ind.code, exc)
                counts[ind.key] = f"error: {exc}"[:200]
                continue
            for iso2, (value, year) in values.items():
                c = countries[iso2]
                profile = dict(c.profile or {})
                inds = dict(profile.get("indicators") or {})
                inds[ind.key] = {
                    "value": value,
                    "year": year,
                    "unit": ind.unit,
                    "indicator": ind.code,
                    "name": meta["name"],
                    "source_org": meta["source_org"],
                    "dataset": DATASET,
                    "license": LICENSE,
                    "terms_url": TERMS_URL,
                    "url": f"https://data.worldbank.org/indicator/{ind.code}?locations={iso2}",
                    "retrieved_at": now,
                }
                profile["indicators"] = inds
                c.profile = profile
                flag_modified(c, "profile")
            counts[ind.key] = len(values)
            db.commit()
            log.info("WDI %s: %d countries", ind.code, len(values))
        db.commit()
        return counts
    finally:
        if own:
            client.close()
