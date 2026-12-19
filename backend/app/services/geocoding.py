"""Geocode event locations against the local gazetteer (no external service, no invented coordinates).

Candidates come from GeoNames populated places and geoBoundaries admin areas by exact normalized name;
`app.domain.geocode.decide` picks one or leaves the location at country level. Role limits (CLAUDE.md):
  - force_position rows are never created (pipeline) and are deleted here if found;
  - reported_origin: admin1 at most, no coordinates;
  - legacy rows without a role in conflict events: admin1 at most (they may be launch/firing places).
"""

from __future__ import annotations

import logging
from dataclasses import replace

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.domain.enums import GeocodeStatus, LocationPrecision, LocationRole
from app.domain.geocode import (
    COMMON_COUNTRY_ALIASES,
    PREFIX_ARTICLES,
    Candidate,
    Decision,
    coarser,
    decide,
    norm,
    parse_name,
)
from app.models import Category, Country, Event, EventCountry, EventLocation

log = logging.getLogger(__name__)

CONFLICT_SLUGS = {"conflicts"}
_PRECISION_ORDER = [
    LocationPrecision.UNKNOWN,
    LocationPrecision.GLOBAL,
    LocationPrecision.REGION,
    LocationPrecision.COUNTRY,
    LocationPrecision.ADMIN1,
    LocationPrecision.ADMIN2,
    LocationPrecision.CITY,
    LocationPrecision.POINT,
]


class CountryNames:
    def __init__(self, rows):
        self.by_norm: dict[str, str] = {}
        self.names: dict[str, set[str]] = {}
        for iso2, tr, en, aliases in rows:
            ns = {norm(x) for x in (tr, en, *(aliases or []), *COMMON_COUNTRY_ALIASES.get(iso2, ())) if x}
            self.names[iso2] = ns
            for n in ns:
                self.by_norm.setdefault(n, iso2)


def country_names(db: Session) -> CountryNames:
    rows = db.execute(select(Country.iso2, Country.name_tr, Country.name_en, Country.aliases)).all()
    return CountryNames(rows)


def _place_candidates(db: Session, key: str, cn: CountryNames) -> list[Candidate]:
    rows = db.execute(
        text(
            """
            SELECT p.geonameid, p.name, p.country_iso2, ST_Y(p.geom), ST_X(p.geom), p.population, p.feature_code,
                   p.admin1_id, p.admin2_id, p.admin1_name, p.admin2_name, a1.name, a2.name
            FROM geo_place_names n
            JOIN geo_places p ON p.geonameid = n.geonameid
            LEFT JOIN geo_admin_areas a1 ON a1.id = p.admin1_id
            LEFT JOIN geo_admin_areas a2 ON a2.id = p.admin2_id
            WHERE n.name_norm = :k
            ORDER BY p.population DESC
            LIMIT 60
            """
        ),
        {"k": key},
    ).all()
    out = []
    for gid, name, cc, lat, lon, pop, fc, a1, a2, a1n, a2n, a1b, a2b in rows:
        admin_names = {norm(x) for x in (a1n, a2n, a1b, a2b) if x} | cn.names.get(cc, set())
        out.append(Candidate("place", str(gid), name, cc, lat, lon, pop or 0, fc, a1, a2, tuple(sorted(admin_names))))
    return out


def _admin_candidates(db: Session, key: str, cn: CountryNames) -> list[Candidate]:
    rows = db.execute(
        text(
            """
            SELECT a.id, a.level, a.shape_id, a.name, a.country_iso2, p.name
            FROM geo_admin_areas a LEFT JOIN geo_admin_areas p ON p.id = a.parent_id
            WHERE a.name_norm = :k
               OR a.id IN (SELECT area_id FROM geo_admin_area_names WHERE name_norm = :k)
            LIMIT 30
            """
        ),
        {"k": key},
    ).all()
    out = []
    for aid, level, shape_id, name, cc, parent in rows:
        names = ({norm(parent)} if parent else set()) | cn.names.get(cc, set())
        out.append(
            Candidate(
                f"admin{level}",
                shape_id,
                name,
                cc,
                admin1_id=aid if level == 1 else None,
                admin2_id=aid if level == 2 else None,
                admin_names=tuple(sorted(names)),
            )
        )
    return out


def _parent_admin1(db: Session, admin2_id: int | None) -> int | None:
    if admin2_id is None:
        return None
    return db.scalar(text("SELECT parent_id FROM geo_admin_areas WHERE id = :i"), {"i": admin2_id})


def geocode_location(
    db: Session,
    loc: EventLocation,
    *,
    cn: CountryNames,
    event_countries: set[str],
    conflict: bool,
) -> Decision:
    parsed = parse_name(loc.name)
    if parsed.directional:
        # "West Bengal", "North Carolina", "South Sudan": the direction word is part of the name
        words = norm(loc.name.split(",")[0]).split()
        while len(words) > 1 and words[0] in PREFIX_ARTICLES:
            words = words[1:]
        whole = replace(parsed, key=" ".join(words), directional=False)
        if whole.key in cn.by_norm or _place_candidates(db, whole.key, cn) or _admin_candidates(db, whole.key, cn):
            parsed = whole
    as_country = cn.by_norm.get(parsed.key) if not parsed.qualifiers else None
    hint = loc.country_iso2 or as_country
    cands: list[Candidate] = []
    if parsed.key and not as_country and not parsed.sublocal:
        cands = _place_candidates(db, parsed.key, cn) + _admin_candidates(db, parsed.key, cn)
        if not hint:
            in_event = {c.country_iso2 for c in cands} & event_countries
            if len(in_event) == 1:
                hint = next(iter(in_event))
    d = decide(parsed, cands, country_hint=hint, is_country_name=bool(as_country), role=loc.role)
    if loc.role is None and conflict and d.candidate is not None:
        d.keep_point = False
        d.precision = coarser(d.precision, LocationPrecision.ADMIN1)
        d.reason += "; conflict event, role unknown → admin1 at most"
    _apply(db, loc, d, hint)
    return d


def _apply(db: Session, loc: EventLocation, d: Decision, hint: str | None) -> None:
    c = d.candidate
    loc.geocode_status = GeocodeStatus(d.status) if d.status != "dropped" else None
    loc.precision = d.precision
    loc.geocode_note = (d.reason + (" | " + ", ".join(d.alternatives) if d.alternatives else ""))[:1000] or None
    loc.geom = None
    loc.admin1_id = loc.admin2_id = None
    loc.geocoder = loc.geocoder_ref = None
    if loc.country_iso2 is None and hint:
        loc.country_iso2 = hint
    if c is None:
        if d.status == "country_only":
            loc.geocoder = "country"
        return
    if loc.country_iso2 is None:
        loc.country_iso2 = c.country_iso2
    if c.kind == "place":
        loc.geocoder, loc.geocoder_ref = "geonames", c.ref
        loc.admin1_id, loc.admin2_id = c.admin1_id, c.admin2_id
        if d.keep_point and c.lat is not None and c.lon is not None:
            loc.geom = func.ST_SetSRID(func.ST_MakePoint(c.lon, c.lat), 4326)
    else:
        loc.geocoder, loc.geocoder_ref = "geoboundaries", c.ref
        loc.admin1_id = c.admin1_id if c.kind == "admin1" else _parent_admin1(db, c.admin2_id)
        loc.admin2_id = c.admin2_id
    if d.precision in (LocationPrecision.ADMIN1, LocationPrecision.COUNTRY):
        loc.admin2_id = None  # capped (reported origin / unknown role in conflict): no district either
    if d.precision == LocationPrecision.COUNTRY:
        loc.admin1_id = None


def _is_conflict(db: Session, ev: Event) -> bool:
    if ev.category_id is None:
        return False
    return db.scalar(select(Category.slug).where(Category.id == ev.category_id)) in CONFLICT_SLUGS


def geocode_event(db: Session, ev: Event, cn: CountryNames | None = None) -> dict[str, int]:
    from app.services import geodata

    counts: dict[str, int] = {}
    locs = db.scalars(select(EventLocation).where(EventLocation.event_id == ev.id)).all()
    if not locs:
        return counts
    if not geodata.loaded(db):
        for loc in locs:
            loc.geocode_status = GeocodeStatus.PENDING
        return {"pending": len(locs)}
    cn = cn or country_names(db)
    event_countries = set(db.scalars(select(EventCountry.country_iso2).where(EventCountry.event_id == ev.id)))
    conflict = _is_conflict(db, ev)
    best = LocationPrecision.COUNTRY if event_countries else LocationPrecision.UNKNOWN
    for loc in locs:
        if loc.role == LocationRole.FORCE_POSITION:
            # (TR) İkinci güvenlik katmanı: pipeline bunu zaten oluşturmaz; yine de varsa silinir.
            db.delete(loc)  # never kept (should not exist: the pipeline does not create these)
            counts["dropped"] = counts.get("dropped", 0) + 1
            continue
        if loc.geocoder and loc.geocoder.endswith("+analyst"):
            # a person approved this one (e.g. from an image): never re-decided automatically
            if loc.geocode_status == GeocodeStatus.PENDING:
                loc.geocode_status = GeocodeStatus.RESOLVED
            counts["analyst"] = counts.get("analyst", 0) + 1
            if loc.role in (None, LocationRole.EVENT_SITE) and _PRECISION_ORDER.index(
                loc.precision
            ) > _PRECISION_ORDER.index(best):
                best = loc.precision
            continue
        d = geocode_location(db, loc, cn=cn, event_countries=event_countries, conflict=conflict)
        counts[d.status] = counts.get(d.status, 0) + 1
        if loc.role in (None, LocationRole.EVENT_SITE) and d.candidate is not None:
            if _PRECISION_ORDER.index(d.precision) > _PRECISION_ORDER.index(best):
                best = d.precision
    ev.location_precision = best
    db.flush()
    return counts


def conflict_delay_days(db: Session) -> int:
    from app.models import SystemSetting

    row = db.get(SystemSetting, "map.conflict_delay_days")
    try:
        return max(0, int(row.value)) if row and row.value is not None else 30
    except (TypeError, ValueError):
        return 30


# ÇATIŞMA GECİKMESİ (TR): çatışma kategorisindeki olaylarda tam nokta, map.conflict_delay_days (varsayılan 30 gün)
# dolana kadar API'den verilmez; en fazla il/ilçe döner. Süre Ayarlar'dan (system_settings) değiştirilebilir.
def point_withheld(db: Session, ev: Event) -> bool:
    """Recent conflict events: exact points are not served until the conflict delay has passed."""
    from datetime import UTC, datetime, timedelta

    days = conflict_delay_days(db)
    if not days or not _is_conflict(db, ev):
        return False
    return ev.published_at is None or ev.published_at >= datetime.now(UTC) - timedelta(days=days)


def location_view(db: Session, ev: Event, locs: list[EventLocation]) -> list[dict]:
    """Locations as served to users: recent conflict events get admin2 precision at most and no coordinates."""
    from app.models import GeoAdminArea

    withheld = point_withheld(db, ev)
    ids = {i for loc in locs for i in (loc.admin1_id, loc.admin2_id) if i}
    names = (
        dict(db.execute(select(GeoAdminArea.id, GeoAdminArea.name).where(GeoAdminArea.id.in_(ids))).all())
        if ids
        else {}
    )
    coords = {}
    with_geom = [loc.id for loc in locs if loc.geom is not None]
    if with_geom and not withheld:
        coords = {
            i: (y, x)
            for i, y, x in db.execute(
                select(EventLocation.id, func.ST_Y(EventLocation.geom), func.ST_X(EventLocation.geom)).where(
                    EventLocation.id.in_(with_geom)
                )
            )
        }
    out = []
    for loc in locs:
        precision = loc.precision
        if withheld and loc.geom is not None:
            precision = coarser(precision, LocationPrecision.ADMIN2)
        lat, lon = coords.get(loc.id, (None, None))
        out.append(
            {
                "name": loc.name,
                "country_iso2": loc.country_iso2,
                "role": loc.role,
                "precision": precision,
                "geocoded": lat is not None,
                "lat": round(lat, 4) if lat is not None else None,
                "lon": round(lon, 4) if lon is not None else None,
                "admin1": {"id": loc.admin1_id, "name": names.get(loc.admin1_id)} if loc.admin1_id else None,
                "admin2": {"id": loc.admin2_id, "name": names.get(loc.admin2_id)} if loc.admin2_id else None,
                "status": loc.geocode_status,
                "note": loc.geocode_note,
                "source": loc.geocoder,
                "withheld": withheld and loc.geom is not None,
            }
        )
    return out


def geocode_pending(db: Session, limit: int = 500, all_rows: bool = False) -> dict[str, int]:
    """Backfill: events with locations that were never geocoded (or all, after a gazetteer re-import)."""
    q = select(EventLocation.event_id).distinct()
    if not all_rows:
        q = q.where((EventLocation.geocode_status.is_(None)) | (EventLocation.geocode_status == GeocodeStatus.PENDING))
    ids = list(db.scalars(q if all_rows else q.limit(limit)))
    cn = country_names(db)
    total: dict[str, int] = {"events": 0}
    for eid in ids:
        ev = db.get(Event, eid)
        if ev is None:
            continue
        for k, v in geocode_event(db, ev, cn).items():
            total[k] = total.get(k, 0) + v
        total["events"] += 1
    db.commit()
    return total
