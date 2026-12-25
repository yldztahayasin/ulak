"""Phase 2 safety views: danger areas, trip check, watch zones.

What these give: COUNTS of reported events per province / district, recent event titles, and in-app notifications
when a new event is reported inside a user's own area of interest. What they never give: positions of forces,
launch / firing points, facility coordinates, or the exact point of a recent conflict event (CLAUDE.md
"Kesin sınırlar"). A recent conflict event is only ever matched or shown at province / district level.

Counts are not probabilities and not official travel advice; every response says so.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta

from geoalchemy2 import Geometry
from geoalchemy2.functions import ST_AsGeoJSON, ST_SimplifyPreserveTopology
from sqlalchemy import Select, and_, distinct, func, or_, select, text
from sqlalchemy.orm import Session

from app.api.v1.events import EventFilters
from app.domain.geocode import norm
from app.models import (
    Category,
    Event,
    EventLocation,
    GeoAdminArea,
    GeoPlace,
    GeoPlaceName,
    Notification,
    WatchZone,
    WatchZoneHit,
)
from app.services import geocoding, geodata

SAFETY_SLUGS = ("conflicts", "humanitarian_crises", "military_exercises")
WINDOWS = (7, 30, 90)
MAX_ZONES_PER_USER = 20
WATCH_LOOKBACK = timedelta(days=7)  # late-geocoded events are still caught
MAX_TITLES = 5
NOTE = (
    "Counts of reported events, not a probability or a risk score, and not official travel advice. "
    "Positions of forces and launch points are never shown; recent conflict events only at province/district level."
)


class SafetyError(ValueError):
    pass


def event_day():
    """When it happened if known, else when it was published."""
    return func.coalesce(Event.event_date, func.date(Event.published_at))


def _site():
    return or_(EventLocation.role.is_(None), EventLocation.role == "event_site")


def _category_ids(db: Session, slugs) -> dict[int, str]:
    return dict(db.execute(select(Category.id, Category.slug).where(Category.slug.in_(list(slugs)))).all())


def _area_col(level: int):
    return EventLocation.admin1_id if level == 1 else EventLocation.admin2_id


# --- danger layer ---------------------------------------------------------------------------------------------


def danger_areas(db: Session, level: int, days: int, today: date | None = None) -> dict:
    today = today or datetime.now(UTC).date()
    cats = _category_ids(db, SAFETY_SLUGS)
    col = _area_col(level)
    ev = EventFilters().apply(select(Event.id, Event.category_id, event_day().label("day"))).subquery()
    rows = db.execute(
        select(col, ev.c.category_id, func.count(distinct(ev.c.id)), func.max(ev.c.day))
        .join(ev, ev.c.id == EventLocation.event_id)
        .where(
            col.is_not(None),
            _site(),
            ev.c.category_id.in_(list(cats)),
            ev.c.day >= today - timedelta(days=days),
            ev.c.day <= today,
        )
        .group_by(col, ev.c.category_id)
    ).all()
    agg: dict[int, dict] = {}
    for area_id, cat_id, n, last in rows:
        a = agg.setdefault(area_id, {"events": 0, "by_category": {}, "last_date": None})
        a["by_category"][cats[cat_id]] = n
        a["events"] += n  # an event has one category, so per-category counts add up
        a["last_date"] = max(filter(None, [a["last_date"], last]), default=None)
    if not agg:
        return _fc(level, days, [])
    tol = 0.02 if level == 1 else 0.005
    shapes = db.execute(
        select(
            GeoAdminArea.id,
            GeoAdminArea.name,
            GeoAdminArea.country_iso2,
            ST_AsGeoJSON(ST_SimplifyPreserveTopology(GeoAdminArea.geom, tol), 4),
        ).where(GeoAdminArea.id.in_(list(agg)))
    ).all()
    feats = []
    for aid, name, cc, g in shapes:
        if not g:
            continue
        a = agg[aid]
        feats.append(
            {
                "type": "Feature",
                "id": aid,
                "geometry": json.loads(g),
                "properties": {
                    "area_id": aid,
                    "name": name,
                    "country_iso2": cc,
                    "events": a["events"],
                    "by_category": a["by_category"],
                    "last_date": a["last_date"].isoformat() if a["last_date"] else None,
                },
            }
        )
    feats.sort(key=lambda f: -f["properties"]["events"])
    return _fc(level, days, feats[:2000])


def _fc(level: int, days: int, feats: list) -> dict:
    return {
        "type": "FeatureCollection",
        "level": level,
        "days": days,
        "categories": list(SAFETY_SLUGS),
        "note": NOTE,
        "attribution": geodata.ATTRIBUTION,
        "features": feats,
    }


# --- gazetteer search -----------------------------------------------------------------------------------------


def search(db: Session, q: str, limit: int = 10) -> dict:
    key = norm(q)
    if len(key) < 2:
        return {"places": [], "areas": []}
    pattern = key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    a1 = GeoAdminArea.__table__.alias("a1")
    a2 = GeoAdminArea.__table__.alias("a2")
    place_ids = (
        select(GeoPlaceName.geonameid)
        .where(GeoPlaceName.name_norm.like(pattern, escape="\\"))
        .distinct()
        .limit(400)
        .subquery()
    )
    places = db.execute(
        select(
            GeoPlace.geonameid,
            GeoPlace.name,
            GeoPlace.country_iso2,
            GeoPlace.population,
            a1.c.id,
            a1.c.name,
            a2.c.id,
            a2.c.name,
        )
        .join(place_ids, place_ids.c.geonameid == GeoPlace.geonameid)
        .outerjoin(a1, a1.c.id == GeoPlace.admin1_id)
        .outerjoin(a2, a2.c.id == GeoPlace.admin2_id)
        .order_by(
            # the place's own name first ("ankar" -> Ankara before a city with an alternate name "Ankara...")
            GeoPlace.name.ilike(q.strip().replace("%", "").replace("_", "") + "%").desc(),
            GeoPlace.population.desc(),
        )
        .limit(limit),
        {"p": pattern},
    ).all()
    parent = GeoAdminArea.__table__.alias("parent")
    areas = db.execute(
        select(GeoAdminArea.id, GeoAdminArea.level, GeoAdminArea.name, GeoAdminArea.country_iso2, parent.c.name)
        .outerjoin(parent, parent.c.id == GeoAdminArea.parent_id)
        .where(
            or_(
                GeoAdminArea.name_norm.like(pattern, escape="\\"),
                GeoAdminArea.id.in_(
                    text("SELECT area_id FROM geo_admin_area_names WHERE name_norm LIKE :p ESCAPE '\\'")
                ),
            )
        )
        .order_by(GeoAdminArea.level, GeoAdminArea.name)
        .limit(limit),
        {"p": pattern},
    ).all()
    return {
        "places": [
            {
                "geonameid": gid,
                "name": name,
                "country_iso2": cc,
                "population": pop,
                "admin1": {"id": i1, "name": n1} if i1 else None,
                "admin2": {"id": i2, "name": n2} if i2 else None,
            }
            for gid, name, cc, pop, i1, n1, i2, n2 in places
        ],
        "areas": [
            {"id": aid, "level": lvl, "name": name, "country_iso2": cc, "parent": pname}
            for aid, lvl, name, cc, pname in areas
        ],
    }


# --- trip check -----------------------------------------------------------------------------------------------


def _counts(db: Session, col, area_ids: list[int], cats: dict[int, str], since: date, today: date) -> dict:
    ev = EventFilters().apply(select(Event.id, Event.category_id, event_day().label("day"))).subquery()
    rows = db.execute(
        select(col, ev.c.category_id, func.count(distinct(ev.c.id)))
        .join(ev, ev.c.id == EventLocation.event_id)
        .where(col.in_(area_ids), _site(), ev.c.day >= since, ev.c.day <= today)
        .group_by(col, ev.c.category_id)
    ).all()
    out: dict[int, dict] = {}
    for aid, cat_id, n in rows:
        o = out.setdefault(aid, {"total": 0, "safety": 0, "by_category": {}})
        o["total"] += n
        slug = cats.get(cat_id)
        if slug in SAFETY_SLUGS:
            o["safety"] += n
        if slug:
            o["by_category"][slug] = o["by_category"].get(slug, 0) + n
    return out


def area_summary(db: Session, area_id: int, days: int = 90, today: date | None = None) -> dict | None:
    area = db.get(GeoAdminArea, area_id)
    if area is None:
        return None
    today = today or datetime.now(UTC).date()
    cats = dict(db.execute(select(Category.id, Category.slug)).all())
    col = _area_col(area.level)
    windows = {}
    for w in WINDOWS:
        c = _counts(db, col, [area.id], cats, today - timedelta(days=w), today).get(area.id)
        windows[str(w)] = c or {"total": 0, "safety": 0, "by_category": {}}

    ev = (
        EventFilters()
        .apply(
            select(
                Event.id,
                Event.title,
                Event.title_tr,
                Event.title_en,
                Event.category_id,
                Event.verification_status,
                event_day().label("day"),
            )
        )
        .subquery()
    )
    recent = db.execute(
        select(ev, EventLocation.name)
        .join(EventLocation, EventLocation.event_id == ev.c.id)
        .where(col == area.id, _site(), ev.c.day >= today - timedelta(days=days), ev.c.day <= today)
        .order_by(ev.c.day.desc())
        .limit(40)
    ).all()
    seen: set = set()
    events = []
    for r in recent:
        if r.id in seen:
            continue
        seen.add(r.id)
        events.append(
            {
                "id": str(r.id),
                "title": r.title,
                "title_tr": r.title_tr,
                "title_en": r.title_en,
                "category": cats.get(r.category_id),
                "verification_status": str(r.verification_status),
                "date": r.day.isoformat() if r.day else None,
                "place_name": r.name,  # the name the source used; no coordinates here
            }
        )
        if len(events) >= 20:
            break

    neighbours = db.execute(
        select(GeoAdminArea.id, GeoAdminArea.name, GeoAdminArea.country_iso2)
        .where(
            GeoAdminArea.level == area.level,
            GeoAdminArea.id != area.id,
            func.ST_DWithin(
                GeoAdminArea.geom, select(GeoAdminArea.geom).where(GeoAdminArea.id == area.id).scalar_subquery(), 0.01
            ),
        )
        .limit(40)
    ).all()
    ncounts = _counts(db, col, [n.id for n in neighbours], cats, today - timedelta(days=days), today)
    parent = db.get(GeoAdminArea, area.parent_id) if area.parent_id else None
    return {
        "area": {
            "id": area.id,
            "level": area.level,
            "name": area.name,
            "country_iso2": area.country_iso2,
            "parent": {"id": parent.id, "name": parent.name} if parent else None,
        },
        "days": days,
        "windows": windows,
        "events": events,
        "neighbours": sorted(
            (
                {
                    "id": n.id,
                    "name": n.name,
                    "country_iso2": n.country_iso2,
                    **(ncounts.get(n.id) or {"total": 0, "safety": 0, "by_category": {}}),
                }
                for n in neighbours
            ),
            key=lambda x: (-x["safety"], -x["total"], x["name"]),
        ),
        "categories": list(SAFETY_SLUGS),
        "note": NOTE,
        "attribution": geodata.ATTRIBUTION,
    }


# --- watch zones ----------------------------------------------------------------------------------------------


def validate_zone(db: Session, user_id: uuid.UUID, area_id, place_id, radius_km, slugs, new: bool) -> None:
    if (area_id is None) == (place_id is None):
        raise SafetyError("give either a province/district or a place with a radius")
    if place_id is not None and not (radius_km and 1 <= radius_km <= 200):
        raise SafetyError("radius_km must be 1-200 for a place")
    if area_id is not None and radius_km is not None:
        raise SafetyError("radius_km only applies to a place")
    if area_id is not None and db.get(GeoAdminArea, area_id) is None:
        raise SafetyError("unknown area")
    if place_id is not None and db.get(GeoPlace, place_id) is None:
        raise SafetyError("unknown place")
    if slugs is not None:
        known = set(db.scalars(select(Category.slug)).all())
        if not slugs or not set(slugs) <= known:
            raise SafetyError("unknown category")
    if new:
        n = db.scalar(select(func.count()).select_from(WatchZone).where(WatchZone.user_id == user_id)) or 0
        if n >= MAX_ZONES_PER_USER:
            raise SafetyError(f"at most {MAX_ZONES_PER_USER} watch zones")


def _zone_shape(db: Session, area: GeoAdminArea | None, place: GeoPlace | None, radius_km: int | None):
    """The zone as the user drew it, for the map: the province/district outline or the circle around the place.
    It is the user's own chosen area, not an event location."""
    if area is not None:
        g = func.ST_SimplifyPreserveTopology(GeoAdminArea.geom, 0.01 if area.level == 1 else 0.003)
        row = db.execute(
            select(func.ST_AsGeoJSON(g, 4), func.ST_XMin(GeoAdminArea.geom), func.ST_YMin(GeoAdminArea.geom),
                   func.ST_XMax(GeoAdminArea.geom), func.ST_YMax(GeoAdminArea.geom)).where(GeoAdminArea.id == area.id)
        ).one_or_none()
    elif place is not None and radius_km:
        circle = func.ST_Buffer(func.Geography(GeoPlace.geom), radius_km * 1000, 32).cast(Geometry())
        row = db.execute(
            select(func.ST_AsGeoJSON(circle, 4), func.ST_XMin(circle), func.ST_YMin(circle),
                   func.ST_XMax(circle), func.ST_YMax(circle)).where(GeoPlace.geonameid == place.geonameid)
        ).one_or_none()
    else:
        return None, None
    if not row or not row[0]:
        return None, None
    return json.loads(row[0]), [round(float(v), 4) for v in row[1:]]


def zone_view(db: Session, z: WatchZone) -> dict:
    area = db.get(GeoAdminArea, z.area_id) if z.area_id else None
    place = db.get(GeoPlace, z.place_id) if z.place_id else None
    hits = db.scalar(select(func.count()).select_from(WatchZoneHit).where(WatchZoneHit.zone_id == z.id)) or 0
    geometry, bbox = _zone_shape(db, area, place, z.radius_km)
    return {
        "id": str(z.id),
        "name": z.name,
        "kind": "area" if area else "radius",
        "area": {"id": area.id, "level": area.level, "name": area.name, "country_iso2": area.country_iso2}
        if area
        else None,
        "place": {"geonameid": place.geonameid, "name": place.name, "country_iso2": place.country_iso2}
        if place
        else None,
        "radius_km": z.radius_km,
        "category_slugs": z.category_slugs,
        "is_active": z.is_active,
        "created_at": z.created_at.isoformat() if z.created_at else None,
        "last_checked_at": z.last_checked_at.isoformat() if z.last_checked_at else None,
        "hits": hits,
        "geometry": geometry,
        "bbox": bbox,
    }


def _recent_conflict(db: Session):
    """SQL condition: the event is a conflict event still inside the conflict delay (point withheld)."""
    days = geocoding.conflict_delay_days(db)
    conflict_ids = [i for i, _ in _category_ids(db, geocoding.CONFLICT_SLUGS).items()]
    if not days or not conflict_ids:
        return text("false")
    cutoff = datetime.now(UTC) - timedelta(days=days)
    return and_(Event.category_id.in_(conflict_ids), or_(Event.published_at.is_(None), Event.published_at >= cutoff))


def zone_events(db: Session, z: WatchZone, since: datetime) -> list[tuple]:
    slugs = z.category_slugs or list(SAFETY_SLUGS)
    cat_ids = list(_category_ids(db, slugs))
    if not cat_ids:
        return []
    base = (
        EventFilters()
        .apply(select(Event.id, Event.title, Event.title_tr, Event.title_en, EventLocation.name))
        .join(EventLocation, EventLocation.event_id == Event.id)
        .where(
            _site(),
            Event.category_id.in_(cat_ids),
            Event.created_at >= since,
            ~Event.id.in_(select(WatchZoneHit.event_id).where(WatchZoneHit.zone_id == z.id)),
        )
    )
    if z.area_id is not None:
        stmt: Select = base.where(or_(EventLocation.admin1_id == z.area_id, EventLocation.admin2_id == z.area_id))
    else:
        centre = select(GeoPlace.geom).where(GeoPlace.geonameid == z.place_id).scalar_subquery()
        metres = z.radius_km * 1000
        circle = func.ST_Buffer(func.Geography(centre), metres)
        recent = _recent_conflict(db)
        by_point = and_(
            EventLocation.geom.is_not(None),
            ~recent,
            func.ST_DWithin(func.Geography(EventLocation.geom), func.Geography(centre), metres),
        )
        # no usable point (area precision, or a recent conflict event): the province/district must touch the circle
        by_area = and_(
            or_(EventLocation.geom.is_(None), recent),
            func.coalesce(EventLocation.admin2_id, EventLocation.admin1_id).in_(
                select(GeoAdminArea.id).where(func.ST_Intersects(GeoAdminArea.geom, func.geometry(circle)))
            ),
        )
        stmt = base.where(or_(by_point, by_area))
    seen: dict = {}
    for eid, title, ttr, ten, place in db.execute(stmt.order_by(Event.created_at.desc()).limit(200)).all():
        seen.setdefault(eid, (eid, title, ttr, ten, place))
    return list(seen.values())


def check_watch_zones(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    sent = 0
    for z in db.scalars(select(WatchZone).where(WatchZone.is_active.is_(True))).all():
        since = max(z.created_at, now - WATCH_LOOKBACK)
        found = zone_events(db, z, since)
        for eid, *_ in found:
            db.add(WatchZoneHit(zone_id=z.id, event_id=eid))
        if found:
            db.add(
                Notification(
                    user_id=z.user_id,
                    kind="watch_zone_match",
                    title=z.name,
                    body=None,
                    payload={
                        "watch_zone_id": str(z.id),
                        "count": len(found),
                        "events": [
                            {"id": str(eid), "title": t, "title_tr": ttr, "title_en": ten, "place_name": place}
                            for eid, t, ttr, ten, place in found[:MAX_TITLES]
                        ],
                    },
                )
            )
            sent += 1
        z.last_checked_at = now
        db.commit()
    return sent
