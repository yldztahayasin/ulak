"""OSV-5M country hints for screened images (optional; compose profile "geoml").

Model: OSV-5M baseline (MIT; Astruc et al. 2024, arXiv 2404.18873) — CLIP ViT-L/14 (LAION DataComp, MIT) + an
MLP over 11,399 quadtree cells. We run only the CELL CLASSIFIER: the regression head that refines a point is not
converted and never computed. The `osv5m` container returns cell indices + scores and knows no coordinates; here
the scores are summed per country through a cell -> country table and only countries leave this module.

Weights are published only as a pickle (`pytorch_model.bin`). They are downloaded once (SafeHttpClient, sha256
recorded), converted once in a network-less container with torch.load(weights_only=True) (restricted unpickler:
tensors and primitive types only) into safetensors; the service loads safetensors only. OPERATIONS.md §10.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings

log = logging.getLogger(__name__)

HF = "https://huggingface.co"
GH = "https://raw.githubusercontent.com/gastruc/osv5m/main"
# (local name, url, size cap). Pinned to "main": the sha256 of what we got is recorded in SOURCES.json.
FILES = [
    ("osv5m_config.json", f"{HF}/osv5m/baseline/resolve/main/config.json", 1_000_000),
    ("serve/clip_config.json", f"{HF}/laion/CLIP-ViT-L-14-DataComp.XL-s13B-b90K/resolve/main/config.json", 1_000_000),
    ("quadtree_10_1000.csv", f"{GH}/utils/quadtree_10_1000.csv", 50_000_000),
    ("LICENSE.osv5m", f"{GH}/LICENSE", 1_000_000),
    ("raw/pytorch_model.bin", f"{HF}/osv5m/baseline/resolve/main/pytorch_model.bin", 1_700_000_000),
]
CELLS = 11399
MIN_SCORE = 0.03  # countries below this summed score are not shown
TOP = 3


class Osv5mError(RuntimeError):
    pass


def model_dir() -> Path:
    return Path(get_settings().osv5m_dir)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(http, directory: Path | None = None, force: bool = False) -> dict:
    """Download the model files (SafeHttpClient: robots, SSRF, size caps). Existing files are kept unless force."""
    directory = directory or model_dir()
    (directory / "raw").mkdir(parents=True, exist_ok=True)
    (directory / "serve").mkdir(parents=True, exist_ok=True)
    manifest_path = directory / "SOURCES.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    for name, url, cap in FILES:
        dst = directory / name
        if dst.exists() and not force and name in manifest:
            continue
        part = dst.with_name(dst.name + ".part")
        with part.open("wb") as fh:
            http.download(url, fh, max_bytes=cap, rate_per_minute=6)
        os.replace(part, dst)
        manifest[name] = {
            "url": url,
            "sha256": _sha256(dst),
            "bytes": dst.stat().st_size,
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        log.info("osv5m: %s %d bytes", name, dst.stat().st_size)
    return manifest


def build_cell_countries(db: Session, directory: Path | None = None) -> dict:
    """cell index -> ISO2 of the province containing the cell's mean training point (nearest province within
    50 km for coastal cells). Coordinates are read from the public quadtree file and dropped; only the ISO2
    list is written (cell_country.json)."""
    directory = directory or model_dir()
    with (directory / "quadtree_10_1000.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if len(rows) != CELLS:
        raise Osv5mError(f"quadtree has {len(rows)} cells, expected {CELLS}")
    out: list[str | None] = [None] * CELLS
    if sorted(int(r["cluster_id"]) for r in rows) != list(range(CELLS)):
        raise Osv5mError("quadtree cluster_id is not 0..N-1")
    # one set-based query: containing province via the GiST index, else the single nearest one (KNN) if it is
    # within 50 km (the geography distance is computed for that one row only)
    result = db.execute(
        text(
            "WITH pts AS (SELECT id, ST_SetSRID(ST_Point(lon, lat), 4326) p "
            "  FROM unnest(CAST(:ids AS int[]), CAST(:lats AS float8[]), CAST(:lons AS float8[])) AS t(id, lat, lon)) "
            "SELECT pts.id, COALESCE(c.cc, n.cc) FROM pts "
            "LEFT JOIN LATERAL (SELECT country_iso2 cc FROM geo_admin_areas a "
            "  WHERE a.level = 1 AND ST_Covers(a.geom, pts.p) LIMIT 1) c ON true "
            "LEFT JOIN LATERAL (SELECT k.country_iso2 cc FROM (SELECT country_iso2, geom FROM geo_admin_areas "
            "  WHERE level = 1 ORDER BY geom <-> pts.p LIMIT 1) k "
            "  WHERE c.cc IS NULL AND ST_DWithin(k.geom::geography, pts.p::geography, 50000)) n ON true"
        ),
        {
            "ids": [int(r["cluster_id"]) for r in rows],
            "lats": [float(r["mean_lat"]) for r in rows],
            "lons": [float(r["mean_lon"]) for r in rows],
        },
    ).all()
    for idx, cc in result:
        out[idx] = cc
    (directory / "cell_country.json").write_text(json.dumps(out), encoding="utf-8")
    mapped = sum(1 for c in out if c)
    return {"cells": len(out), "mapped": mapped, "countries": len({c for c in out if c})}


_cell_country: list[str | None] | None = None


def cell_countries() -> list[str | None] | None:
    global _cell_country
    if _cell_country is None:
        p = model_dir() / "cell_country.json"
        if p.exists():
            _cell_country = json.loads(p.read_text(encoding="utf-8"))
    return _cell_country


def aggregate(cells: list[tuple[int, float]], cell_country: list[str | None]) -> list[dict]:
    """Sum cell scores per country; top countries above MIN_SCORE. Unmapped cells (sea, no boundary) count
    towards nothing."""
    per: dict[str, float] = {}
    for idx, score in cells:
        if 0 <= idx < len(cell_country) and (cc := cell_country[idx]):
            per[cc] = per.get(cc, 0.0) + float(score)
    ranked = sorted(per.items(), key=lambda kv: -kv[1])
    return [{"country_iso2": cc, "score": round(s, 3)} for cc, s in ranked[:TOP] if s >= MIN_SCORE]


def country_hints(image_jpeg: bytes, client: httpx.Client | None = None) -> list[dict] | None:
    """None when the service or the cell table is not set up (hints are optional)."""
    s = get_settings()
    table = cell_countries()
    if not s.osv5m_url or table is None:
        return None
    try:
        with client or httpx.Client(timeout=60) as c:
            r = c.post(f"{s.osv5m_url.rstrip('/')}/predict", content=image_jpeg, headers={"Content-Type": "image/jpeg"})
            r.raise_for_status()
            cells = [(int(i), float(p)) for i, p in r.json()["cells"]]
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        log.info("osv5m unavailable: %s", exc)
        return None
    return aggregate(cells, table)
