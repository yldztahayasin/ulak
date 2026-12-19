"""Gazetteer reference data: GeoNames populated places + geoBoundaries CGAZ admin areas.

Files live in GEODATA_DIR (compose: ./geodata -> /geodata):
  cities500.zip (or cities500.txt), admin1CodesASCII.txt, admin2Codes.txt   — GeoNames, CC BY 4.0.
      download.geonames.org disallows robots (robots.txt "Disallow: /"), so these are downloaded by a person,
      never by Haberci.
  geoBoundariesCGAZ_ADM1.geojson, geoBoundariesCGAZ_ADM2.geojson           — geoBoundaries, CC BY 4.0.
      `fetch_boundaries` downloads them through SafeHttpClient (robots.txt allows it).

Import replaces the gazetteer as a whole; event locations are then re-geocoded (`services.geocoding`).
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domain.geocode import norm
from app.ingest.http import SafeHttpClient

log = logging.getLogger(__name__)

GEODATA_DIR = Path(os.environ.get("GEODATA_DIR", "/geodata"))
CGAZ_URL = "https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData/CGAZ/geoBoundariesCGAZ_ADM{level}.geojson"
MAX_BOUNDARY_BYTES = 3 * 1024**3
ATTRIBUTION = (
    "Gazetteer: GeoNames (geonames.org, CC BY 4.0); admin boundaries: geoBoundaries CGAZ "
    "(Runfola et al. 2020, geoboundaries.org, CC BY 4.0). Boundaries are representative, not an official position."
)
_CODE_LIKE = re.compile(r"^[A-Z0-9]{2,4}$")  # IATA/ICAO/postal-like alternate names: not place names


class GeodataError(RuntimeError):
    pass


def fetch_boundaries(http: SafeHttpClient, directory: Path = GEODATA_DIR, levels=(1, 2)) -> dict[str, int]:
    out = {}
    directory.mkdir(parents=True, exist_ok=True)
    for level in levels:
        dst = directory / f"geoBoundariesCGAZ_ADM{level}.geojson"
        part = dst.with_suffix(".part")
        with part.open("wb") as fh:
            http.download(CGAZ_URL.format(level=level), fh, max_bytes=MAX_BOUNDARY_BYTES, rate_per_minute=6)
        os.replace(part, dst)
        out[dst.name] = dst.stat().st_size
    return out


def _cities_lines(directory: Path) -> Iterator[str]:
    txt, zipped = directory / "cities500.txt", directory / "cities500.zip"
    if txt.exists():
        with txt.open(encoding="utf-8") as fh:
            yield from fh
    elif zipped.exists():
        with zipfile.ZipFile(zipped) as zf, zf.open("cities500.txt") as raw:
            yield from io.TextIOWrapper(raw, encoding="utf-8")
    else:
        raise GeodataError(f"cities500.zip / cities500.txt not found in {directory}")


def _codes(path: Path) -> dict[str, str]:
    if not path.exists():
        raise GeodataError(f"{path.name} not found in {path.parent}")
    out = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            cols = line.rstrip("\n").split("\t")
            if len(cols) >= 2:
                out[cols[0]] = cols[1]
    return out


def place_names(name: str, ascii_name: str, alternates: str) -> set[str]:
    names = {name, ascii_name}
    names.update(a for a in alternates.split(",") if a and not _CODE_LIKE.match(a) and "://" not in a)
    return {n for n in (norm(x)[:200] for x in names) if len(n) >= 2 and not n.isdigit()}


def _copy(db: Session, sql: str, rows: Iterator[tuple]) -> int:
    raw = db.connection().connection.driver_connection  # psycopg 3
    n = 0
    with raw.cursor() as cur, cur.copy(sql) as cp:
        for row in rows:
            cp.write_row(row)
            n += 1
    return n


def import_boundaries(db: Session, directory: Path = GEODATA_DIR) -> dict[str, int]:
    iso3_to_iso2 = dict(db.execute(text("SELECT iso3, iso2 FROM countries WHERE iso3 IS NOT NULL")).all())
    counts = {}
    for level in (1, 2):
        path = directory / f"geoBoundariesCGAZ_ADM{level}.geojson"
        if not path.exists():
            raise GeodataError(
                f"{path.name} not found in {directory} (run: python -m app.cli geodata fetch-boundaries)"
            )
        t = time.monotonic()
        with path.open(encoding="utf-8") as fh:
            fc = json.load(fh)

        def rows(features=fc.get("features", []), level=level):
            for f in features:
                p, g = f.get("properties") or {}, f.get("geometry")
                shape_id, name = p.get("shapeID"), (p.get("shapeName") or "").strip()
                if not g or not shape_id or not name:
                    continue
                iso3 = (p.get("shapeGroup") or "")[:3] or None
                yield (level, shape_id, name[:200], norm(name)[:200], iso3, iso3_to_iso2.get(iso3), json.dumps(g))

        db.execute(
            text("CREATE TEMP TABLE IF NOT EXISTS _gb (lvl int, sid text, nm text, nn text, i3 text, i2 text, g text)")
        )
        db.execute(text("TRUNCATE _gb"))
        _copy(db, "COPY _gb FROM STDIN", rows())
        del fc
        counts[f"adm{level}"] = db.execute(
            text(
                """
                INSERT INTO geo_admin_areas (level, shape_id, name, name_norm, country_iso3, country_iso2, geom)
                SELECT lvl, sid, nm, nn, i3, i2,
                       ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(g), 4326)), 3))
                FROM _gb
                ON CONFLICT (shape_id) DO NOTHING
                """
            )
        ).rowcount
        log.info("imported ADM%s: %s areas in %.0fs", level, counts[f"adm{level}"], time.monotonic() - t)
    db.execute(text("UPDATE geo_admin_areas SET label_point = ST_PointOnSurface(geom) WHERE geom IS NOT NULL"))
    db.execute(text("ANALYZE geo_admin_areas"))
    # district -> province (same country; the district's interior point lies in exactly one province)
    db.execute(
        text(
            """
            UPDATE geo_admin_areas c SET parent_id = p.id
            FROM geo_admin_areas p
            WHERE c.level = 2 AND p.level = 1
              AND p.country_iso3 IS NOT DISTINCT FROM c.country_iso3
              AND ST_Contains(p.geom, c.label_point)
            """
        )
    )
    return counts


def import_places(db: Session, directory: Path = GEODATA_DIR) -> dict[str, int]:
    admin1 = _codes(directory / "admin1CodesASCII.txt")
    admin2 = _codes(directory / "admin2Codes.txt")
    names: list[tuple[str, int]] = []

    def rows():
        for line in _cities_lines(directory):
            c = line.rstrip("\n").split("\t")
            if len(c) < 19 or c[6] != "P":
                continue
            gid, cc = int(c[0]), c[8] or None
            a1 = f"{cc}.{c[10]}" if cc and c[10] else None
            a2 = f"{a1}.{c[11]}" if a1 and c[11] else None
            for n in place_names(c[1], c[2], c[3]):
                names.append((n, gid))
            yield (
                gid,
                c[1][:200],
                cc,
                c[7] or None,
                int(c[14] or 0),
                c[10] or None,
                admin1.get(a1) if a1 else None,
                admin2.get(a2) if a2 else None,
                float(c[4]),
                float(c[5]),
            )

    db.execute(
        text(
            "CREATE TEMP TABLE IF NOT EXISTS _gp (gid int, nm text, cc text, fc text, pop bigint, a1 text, "
            "a1n text, a2n text, lat float8, lon float8)"
        )
    )
    db.execute(text("TRUNCATE _gp"))
    n = _copy(db, "COPY _gp FROM STDIN", rows())
    db.execute(
        text(
            """
            INSERT INTO geo_places (geonameid, name, country_iso2, feature_code, population, admin1_code,
                                    admin1_name, admin2_name, geom)
            SELECT gid, nm, cc, fc, pop, a1, a1n, a2n, ST_SetSRID(ST_MakePoint(lon, lat), 4326) FROM _gp
            ON CONFLICT (geonameid) DO NOTHING
            """
        )
    )
    db.execute(text("CREATE TEMP TABLE IF NOT EXISTS _gn (nn text, gid int)"))
    db.execute(text("TRUNCATE _gn"))
    _copy(db, "COPY _gn FROM STDIN", iter(names))
    m = db.execute(
        text(
            "INSERT INTO geo_place_names (name_norm, geonameid) SELECT DISTINCT nn, gid FROM _gn ON CONFLICT DO NOTHING"
        )
    ).rowcount
    db.execute(text("ANALYZE geo_places"))
    db.execute(text("ANALYZE geo_place_names"))
    return {"places": n, "names": m}


def link_places_to_areas(db: Session) -> int:
    """Which province / district each populated place lies in (point-in-polygon)."""
    db.execute(
        text(
            """
            UPDATE geo_places p SET admin1_id = a.id
            FROM geo_admin_areas a WHERE a.level = 1 AND ST_Contains(a.geom, p.geom)
            """
        )
    )
    return db.execute(
        text(
            """
            UPDATE geo_places p SET admin2_id = a.id
            FROM geo_admin_areas a WHERE a.level = 2 AND ST_Contains(a.geom, p.geom)
            """
        )
    ).rowcount


def link_admin_aliases(db: Session, forward: float = 0.5, reverse: float = 0.66) -> int:
    """Give CGAZ provinces / districts the GeoNames names of the admin units they correspond to.

    CGAZ stores local names ("Sardegna") and its levels differ by country (Italy ADM1 = macro-region,
    ADM2 = region). A GeoNames unit (admin1 or admin2) names a CGAZ area only when they are the same piece of
    land: most of the unit's places lie in the area (``forward``) AND most of the area's places belong to the
    unit (``reverse``). Same country only. Otherwise "Sicily" would name the "Isole" macro-region."""
    db.execute(text("DELETE FROM geo_admin_area_names"))
    pairs: set[tuple[str, int]] = set()
    for area_col in ("admin1_id", "admin2_id"):
        totals = dict(
            db.execute(
                text(
                    f"""
                    SELECT p.{area_col}, count(*) FROM geo_places p JOIN geo_admin_areas a ON a.id = p.{area_col}
                    WHERE a.country_iso2 = p.country_iso2 GROUP BY 1
                    """  # noqa: S608 - fixed column names
                )
            ).all()
        )
        for name_col, unit in (("admin1_name", "p.admin1_code"), ("admin2_name", "p.admin1_code, p.admin2_name")):
            rows = db.execute(
                text(
                    f"""
                    SELECT p.country_iso2, {unit}, p.{name_col}, p.{area_col}, count(*)
                    FROM geo_places p JOIN geo_admin_areas a ON a.id = p.{area_col}
                    WHERE p.{name_col} IS NOT NULL AND a.country_iso2 = p.country_iso2
                    GROUP BY 1, 2, 3, 4{", 5" if name_col == "admin2_name" else ""}
                    """  # noqa: S608 - fixed column names
                )
            ).all()
            groups: dict[tuple, list[tuple[int, int]]] = {}
            for *key, area, n in rows:
                groups.setdefault(tuple(key), []).append((area, n))
            for key, hits in groups.items():
                area, n = max(hits, key=lambda h: h[1])
                if n >= forward * sum(h[1] for h in hits) and n >= reverse * totals.get(area, n):
                    name = norm(key[-1])[:200]
                    if len(name) >= 2:
                        pairs.add((name, area))
    db.execute(text("CREATE TEMP TABLE IF NOT EXISTS _ga (nn text, area int)"))
    db.execute(text("TRUNCATE _ga"))
    _copy(db, "COPY _ga FROM STDIN", iter(pairs))
    n = db.execute(
        text(
            """
            INSERT INTO geo_admin_area_names (name_norm, area_id)
            SELECT DISTINCT g.nn, g.area FROM _ga g JOIN geo_admin_areas a ON a.id = g.area
            WHERE a.name_norm <> g.nn ON CONFLICT DO NOTHING
            """
        )
    ).rowcount
    db.execute(text("ANALYZE geo_admin_area_names"))
    return n


def import_all(
    db: Session, directory: Path = GEODATA_DIR, replace: bool = False, boundaries_only: bool = False
) -> dict:
    existing = db.scalar(text("SELECT count(*) FROM geo_places")) + db.scalar(
        text("SELECT count(*) FROM geo_admin_areas")
    )
    if existing and not replace:
        raise GeodataError("gazetteer already loaded; use --replace to load it again")
    # check every input before deleting anything
    if not boundaries_only:
        _codes(directory / "admin1CodesASCII.txt")
        _codes(directory / "admin2Codes.txt")
        next(_cities_lines(directory), None)
    for level in (1, 2):
        if not (directory / f"geoBoundariesCGAZ_ADM{level}.geojson").exists():
            raise GeodataError(f"geoBoundariesCGAZ_ADM{level}.geojson not found in {directory}")
    if existing:
        db.execute(text("UPDATE event_locations SET admin1_id = NULL, admin2_id = NULL"))
        db.execute(text("DELETE FROM geo_admin_area_names"))
        db.execute(text("DELETE FROM geo_place_names"))
        db.execute(text("DELETE FROM geo_places"))
        db.execute(text("DELETE FROM geo_admin_areas"))
    report = import_boundaries(db, directory)
    if not boundaries_only:
        report.update(import_places(db, directory))
        report["places_in_district"] = link_places_to_areas(db)
        report["area_aliases"] = link_admin_aliases(db)
    db.execute(text("UPDATE event_locations SET geocode_status = 'pending'"))
    return report


def loaded(db: Session) -> bool:
    return bool(db.scalar(text("SELECT EXISTS (SELECT 1 FROM geo_places) OR EXISTS (SELECT 1 FROM geo_admin_areas)")))
