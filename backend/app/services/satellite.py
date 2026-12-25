"""Where on the map is this satellite image? For images on the image location page (services/image_geo.py).

Two searches, both answered by the internal `satloc` service (infra/satloc), which reports a place only when the image
can be laid over the reference:
- region: the analyst names a town; the part around it of the newest nearly cloud-free Sentinel-2 scene is
  downloaded (Copernicus data on the AWS open data registry, no key) and searched. 10 m pixels.
- world: the EarthLoc 2021 archive, whose tiles are 75-300 km wide: wide views from space only.
Accuracy on news images has not been measured (AI_PIPELINE.md). A result is a hint for the uploader; it
is never written to an event.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import struct
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.ingest.http import TransientFetchError
from app.models import AnalystImage, GeoPlace, GeoPlaceName, SatelliteSearch, User
from app.services import audit, image_geo
from app.services.geocoding import norm
from app.services.media_geo import MediaGeoError, _jpeg_bytes

log = logging.getLogger(__name__)

STAC = "https://earth-search.aws.element84.com/v1/search"
SCENE_URL = re.compile(
    r"https://sentinel-cogs\.s3\.us-west-2\.amazonaws\.com/sentinel-s2-l2a-cogs/[A-Za-z0-9_/]+/TCI\.tif"
)
SCENE_ID = re.compile(r"[A-Za-z0-9_]{5,70}")
RADIUS_KM = 10
MAX_CLOUD = 10  # percent
LOOKBACK_DAYS = 120
HEADER_BYTES = 65_536
PART_BYTES = 40_000_000  # one row of tiles
ATTEMPTS = 4  # per part: connections to the bucket sometimes stall
KEEP_SCENES = 20  # about 30 MB each
STALE = timedelta(minutes=30)  # a search whose worker died


def enabled() -> bool:
    return bool(get_settings().satloc_url)


def places(db: Session, q: str) -> list[dict]:
    """Towns with this name prefix, largest first, for the region picker."""
    key = norm(q)
    if len(key) < 2:
        return []
    ids = select(GeoPlaceName.geonameid).where(GeoPlaceName.name_norm.startswith(key, autoescape=True))
    rows = db.execute(
        select(GeoPlace.geonameid, GeoPlace.name, GeoPlace.admin1_name, GeoPlace.country_iso2)
        .where(GeoPlace.geonameid.in_(ids), GeoPlace.geom.is_not(None))
        .order_by(GeoPlace.population.desc())
        .limit(8)
    )
    return [{"id": i, "name": n, "admin1": a, "country_iso2": c} for i, n, a, c in rows]


def request(db: Session, image_id: uuid.UUID, user: User, geonameid: int | None) -> SatelliteSearch:
    """geonameid None: world-wide."""
    if not enabled():
        raise MediaGeoError("satellite image search is not set up", 503)
    ai = image_geo.get(db, image_id, user)
    last = db.scalar(
        select(SatelliteSearch)
        .where(SatelliteSearch.analyst_image_id == ai.id)
        .order_by(SatelliteSearch.created_at.desc())
        .limit(1)
    )
    if last is not None and last.status == "pending" and last.created_at > datetime.now(UTC) - STALE:
        raise MediaGeoError("a search is already running for this image", 409)
    image_geo.check_limit(db, user)
    s = SatelliteSearch(analyst_image_id=ai.id)
    if geonameid is not None:
        row = db.execute(
            select(GeoPlace.name, func.ST_Y(GeoPlace.geom), func.ST_X(GeoPlace.geom)).where(
                GeoPlace.geonameid == geonameid, GeoPlace.geom.is_not(None)
            )
        ).first()
        if row is None:
            raise MediaGeoError("place not found", 404)
        s.place, s.lat, s.lon, s.radius_km = row[0], row[1], row[2], RADIUS_KM
    db.add(s)
    audit.record(db, "image_geo.satellite", user=user, entity_type="analyst_image", entity_id=ai.id)
    db.commit()
    return s


def view(s: SatelliteSearch) -> dict:
    stale = s.status == "pending" and s.created_at < datetime.now(UTC) - STALE
    return {
        "id": str(s.id),
        "status": "failed" if stale else s.status,
        "place": s.place,
        "radius_km": s.radius_km,
        "scene_date": s.scene_date.isoformat() if s.scene_date else None,
        "matches": s.matches,
        "error": "the search did not finish" if stale else s.error,
        "created_at": s.created_at.isoformat(),
    }


def views_by_image(db: Session, image_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    """Newest search per image."""
    rows = db.scalars(
        select(SatelliteSearch)
        .where(SatelliteSearch.analyst_image_id.in_(image_ids))
        .distinct(SatelliteSearch.analyst_image_id)
        .order_by(SatelliteSearch.analyst_image_id, SatelliteSearch.created_at.desc())
    )
    return {s.analyst_image_id: view(s) for s in rows}


def pick_scene(http, lat: float, lon: float, today: date | None = None) -> dict:
    """Newest Sentinel-2 scene around the point with few clouds and no missing part:
    {id, url, date, epsg, transform}."""
    today = today or datetime.now(UTC).date()
    res = http.get(
        STAC,
        params={
            "collections": "sentinel-2-l2a",
            "bbox": f"{lon - 0.01:.4f},{lat - 0.01:.4f},{lon + 0.01:.4f},{lat + 0.01:.4f}",
            "datetime": f"{today - timedelta(days=LOOKBACK_DAYS)}T00:00:00Z/{today}T23:59:59Z",
            "limit": 100,
        },
        accept="application/geo+json",
    )
    best = None
    for f in json.loads(res.text).get("features", []):
        p, asset = f["properties"], f["assets"].get("visual", {})
        url, transform = asset.get("href", ""), asset.get("proj:transform")
        epsg = str(p.get("proj:code") or p.get("proj:epsg") or "").removeprefix("EPSG:")
        if not SCENE_ID.fullmatch(f["id"]) or not SCENE_URL.fullmatch(url) or not epsg.isdigit() or not transform:
            continue
        if p.get("eo:cloud_cover", 100) > MAX_CLOUD or p.get("s2:nodata_pixel_percentage", 100) > 5:
            continue
        if best is None or p["datetime"] > best[0]:
            best = (p["datetime"], {"id": f["id"], "url": url, "epsg": int(epsg), "transform": transform})
    if best is None:
        raise MediaGeoError(f"no clear Sentinel-2 scene of this place in the last {LOOKBACK_DAYS} days", 404)
    return {**best[1], "date": date.fromisoformat(best[0][:10])}


def pixel(db: Session, scene: dict, lat: float, lon: float) -> tuple[int, int]:
    x, y = db.execute(
        text("SELECT ST_X(p), ST_Y(p) FROM ST_Transform(ST_SetSRID(ST_Point(:lon, :lat), 4326), CAST(:e AS int)) p"),
        {"lon": lon, "lat": lat, "e": scene["epsg"]},
    ).one()
    t = scene["transform"]
    return int((x - t[2]) / t[0]), int((y - t[5]) / t[4])


def tile_layout(header: bytes) -> dict:
    """Size and tile positions of the full-resolution image (first directory) of a cloud-optimised GeoTIFF."""
    order = {b"II": "<", b"MM": ">"}.get(header[:2], "")
    magic = struct.unpack_from(order + "H", header, 2)[0] if order else 0
    if magic not in (42, 43):
        raise ValueError("not a TIFF")
    big = magic == 43
    pos = struct.unpack_from(order + ("Q" if big else "I"), header, 8 if big else 4)[0]
    count = struct.unpack_from(order + ("Q" if big else "H"), header, pos)[0]
    pos += 8 if big else 2
    size, inline = (20, 8) if big else (12, 4)
    tags: dict[int, tuple[int, ...]] = {}
    for i in range(min(count, 200)):
        at = pos + i * size
        tag, kind, n = struct.unpack_from(order + ("HHQ" if big else "HHI"), header, at)
        code = {3: "H", 4: "I", 16: "Q"}.get(kind)
        if tag not in (256, 257, 322, 323, 324, 325) or code is None:
            continue
        value = at + size - inline
        if struct.calcsize(code) * n > inline:
            value = struct.unpack_from(order + ("Q" if big else "I"), header, value)[0]
        tags[tag] = struct.unpack_from(f"{order}{n}{code}", header, value)
    return {
        "width": tags[256][0],
        "height": tags[257][0],
        "tile_w": tags[322][0],
        "tile_h": tags[323][0],
        "offsets": tags[324],
        "sizes": tags[325],
    }


def _part(http, url: str, first: int, last: int) -> bytes:
    for attempt in range(ATTEMPTS):
        buf = io.BytesIO()
        try:
            res = http.download(url, buf, max_bytes=PART_BYTES, rate_per_minute=60, byte_range=(first, last))
        except TransientFetchError:
            if attempt == ATTEMPTS - 1:
                raise
            continue
        if res.status != 206 or len(buf.getvalue()) != last - first + 1:
            raise ValueError("the server did not return the requested part")
        return buf.getvalue()
    raise AssertionError("unreachable")


def fetch_scene(http, scene: dict, col: int, row: int, radius_km: float, directory: Path) -> str:
    """Only the tiles within the radius of the pixel, written at their original offsets: a valid GeoTIFF with holes
    where nothing was downloaded (about 30 of 300 MB). The least recently used files are removed."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{scene['id']}_{col}_{row}.tif"
    if path.exists():
        os.utime(path)
        return path.name
    header = _part(http, scene["url"], 0, HEADER_BYTES - 1)
    lay = tile_layout(header)
    r = int(radius_km * 1000 / abs(scene["transform"][0])) + 1
    across = -(-lay["width"] // lay["tile_w"])
    cols = range(max(0, col - r) // lay["tile_w"], min(lay["width"] - 1, col + r) // lay["tile_w"] + 1)
    rows = range(max(0, row - r) // lay["tile_h"], min(lay["height"] - 1, row + r) // lay["tile_h"] + 1)
    part = path.with_suffix(f".{uuid.uuid4().hex}.part")
    try:
        with part.open("wb") as fh:
            fh.write(header)
            for y in rows:
                tiles = [y * across + x for x in cols]
                first = min(lay["offsets"][t] for t in tiles)
                last = max(lay["offsets"][t] + lay["sizes"][t] for t in tiles) - 1
                fh.seek(first)
                fh.write(_part(http, scene["url"], first, last))
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    for left in directory.glob("*.part"):  # of a worker that was stopped
        if left.stat().st_mtime < time.time() - 3600:
            left.unlink(missing_ok=True)
    for old in sorted(directory.glob("*.tif"), key=lambda p: -p.stat().st_mtime)[KEEP_SCENES:]:
        old.unlink(missing_ok=True)
    return path.name


def _valid(matches) -> list[dict]:
    out = []
    for m in matches:
        fp = [[float(x), float(y)] for x, y in m["footprint"]]
        if len(fp) == 4 and all(-180 <= x <= 180 and -90 <= y <= 90 for x, y in fp):
            out.append({"footprint": fp, "inliers": int(m["inliers"]), "agreeing": int(m["agreeing"])})
    return out


def run(db: Session, search_id: uuid.UUID, http, client: httpx.Client | None = None) -> SatelliteSearch | None:
    s = db.get(SatelliteSearch, search_id)
    if s is None or s.status != "pending":
        return s
    cfg = get_settings()
    base = cfg.satloc_url.rstrip("/")
    try:
        image = _jpeg_bytes(db.scalar(select(AnalystImage.data).where(AnalystImage.id == s.analyst_image_id)) or b"")
        params: dict = {}
        if s.lat is not None and s.lon is not None:
            scene = pick_scene(http, s.lat, s.lon)
            s.scene, s.scene_date = scene["id"], scene["date"]
            col, row = pixel(db, scene, s.lat, s.lon)
            params = {
                "scene": fetch_scene(http, scene, col, row, s.radius_km or RADIUS_KM, Path(cfg.satloc_scenes_dir)),
                "lat": s.lat,
                "lon": s.lon,
                "radius_km": s.radius_km,
            }
        with client or httpx.Client(timeout=480) as c:
            r = c.post(f"{base}/{'region' if params else 'world'}", params=params, content=image)
            r.raise_for_status()
            s.matches = _valid(r.json()["matches"])
        s.status = "done"
    except Exception as exc:  # the analyst sees the reason; nothing is retried automatically
        log.warning("satellite search %s failed: %s", search_id, exc)
        s.status, s.error = "failed", str(exc)[:500]
    s.finished_at = datetime.now(UTC)
    db.commit()
    return s
