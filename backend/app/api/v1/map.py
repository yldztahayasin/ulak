"""Map, timeline and KPI aggregates (Phase 6).

Events have no fabricated coordinates. Map data is aggregated at COUNTRY level using the boundary dataset's
label point as display anchor (location_precision is reported). Conflict-category events newer than the
`map.conflict_delay_days` setting are withheld from map layers (not from lists), so the map never becomes a
near-live operational picture.
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from geoalchemy2.functions import ST_X, ST_Y, ST_AsGeoJSON, ST_SimplifyPreserveTopology
from sqlalchemy import Select, and_, func, or_, select

from app.api.deps import DbSession, require_permission
from app.api.v1.events import EventFilters
from app.domain.enums import VerificationStatus
from app.models import Category, Country, Event, EventCountry, EventLocation, GeoAdminArea, User
from app.services import geocoding, geodata

router = APIRouter(tags=["map"])
Reader = Annotated[User, Depends(require_permission("events:read"))]

CONFLICT_SLUG = "conflicts"
# "New" badge: the event reached us within this window and the report itself is recent
# (an old article processed late from the queue is not news).
NEW_WINDOW_HOURS = 24
NEW_MAX_REPORT_AGE_HOURS = 48
_boundary_cache: dict[str, tuple[str, bytes]] = {}


def conflict_delay_days(db) -> int:
    return geocoding.conflict_delay_days(db)


def map_scope(db, stmt: Select) -> Select:
    """Withhold recent conflict events from map layers."""
    days = conflict_delay_days(db)
    if not days:
        return stmt
    cutoff = datetime.now(UTC) - timedelta(days=days)
    conflict_id = db.scalar(select(Category.id).where(Category.slug == CONFLICT_SLUG))
    if conflict_id is None:
        return stmt
    return stmt.where(
        or_(
            Event.category_id.is_(None),
            Event.category_id != conflict_id,
            and_(Event.published_at.is_not(None), Event.published_at < cutoff),
        )
    )


def is_new_expr():
    now = datetime.now(UTC)
    return and_(
        Event.created_at >= now - timedelta(hours=NEW_WINDOW_HOURS),
        func.coalesce(Event.published_at, Event.created_at) >= now - timedelta(hours=NEW_MAX_REPORT_AGE_HOURS),
    ).label("is_new")


@router.get("/map/boundaries.geojson")
def boundaries(
    request: Request,
    db: DbSession,
    user: Reader,
    detail: Literal["low", "medium"] = "low",
) -> Response:
    """Country polygons (Natural Earth, de facto boundaries; representative only). Cached + ETag."""
    if detail not in _boundary_cache:
        tol = 0.08 if detail == "low" else 0.02
        rows = db.execute(
            select(
                Country.iso2,
                Country.name_tr,
                Country.name_en,
                ST_AsGeoJSON(ST_SimplifyPreserveTopology(Country.boundary, tol), 3),
                ST_X(Country.centroid),
                ST_Y(Country.centroid),
            ).where(Country.boundary.is_not(None))
        ).all()
        fc = {
            "type": "FeatureCollection",
            "attribution": "Natural Earth (public domain). Boundaries are representative, not an official position.",
            "features": [
                {
                    "type": "Feature",
                    "id": iso,
                    "properties": {"iso2": iso, "name_tr": ntr, "name_en": nen, "label": [x, y]},
                    "geometry": json.loads(g),
                }
                for iso, ntr, nen, g, x, y in rows
                if g
            ],
        }
        body = json.dumps(fc, separators=(",", ":")).encode()
        _boundary_cache[detail] = (hashlib.sha256(body).hexdigest()[:32], body)
    etag, body = _boundary_cache[detail]
    headers = {"ETag": f'"{etag}"', "Cache-Control": "private, max-age=86400"}
    if request.headers.get("if-none-match") == f'"{etag}"':
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/geo+json", headers=headers)


@router.get("/map/countries")
def country_aggregates(db: DbSession, user: Reader, filters: Annotated[EventFilters, Depends()]) -> dict:
    """Per-country event counts for the current filters (country-level precision)."""
    ev = map_scope(
        db, filters.apply(select(Event.id, Event.verification_status, Event.category_id, is_new_expr()))
    ).subquery()
    rows = db.execute(
        select(
            EventCountry.country_iso2,
            func.count(func.distinct(ev.c.id)),
            func.count(func.distinct(ev.c.id)).filter(
                ev.c.verification_status.in_(
                    (
                        VerificationStatus.MULTIPLE_SOURCES,
                        VerificationStatus.PRIMARY_SOURCE_SUPPORTED,
                        VerificationStatus.HUMAN_REVIEWED,
                    )
                )
            ),
            func.count(func.distinct(ev.c.id)).filter(ev.c.verification_status == VerificationStatus.DISPUTED),
            func.count(func.distinct(ev.c.id)).filter(ev.c.is_new),
        )
        .join(ev, ev.c.id == EventCountry.event_id)
        .group_by(EventCountry.country_iso2)
    ).all()
    cats = db.execute(
        select(EventCountry.country_iso2, ev.c.category_id, func.count())
        .join(ev, ev.c.id == EventCountry.event_id)
        .group_by(EventCountry.country_iso2, ev.c.category_id)
    ).all()
    by_cat: dict[str, dict] = {}
    for iso, cid, n in cats:
        by_cat.setdefault(iso, {})[str(cid) if cid is not None else "none"] = n
    return {
        "precision": "country",
        "conflict_delay_days": conflict_delay_days(db),
        "new_window_hours": NEW_WINDOW_HOURS,
        "countries": [
            {
                "iso2": iso,
                "events": n,
                "corroborated": c,
                "disputed": d,
                "new_events": new,
                "by_category": by_cat.get(iso, {}),
            }
            for iso, n, c, d, new in rows
        ],
    }


@router.get("/map/relations")
def country_relations(
    db: DbSession, user: Reader, filters: Annotated[EventFilters, Depends()], min_events: int = 1
) -> dict:
    """Country pairs that appear together in events (co-occurrence, not an alliance/hostility judgement)."""
    ev = map_scope(db, filters.apply(select(Event.id))).subquery()
    a, b = EventCountry.__table__.alias("a"), EventCountry.__table__.alias("b")
    rows = db.execute(
        select(a.c.country_iso2, b.c.country_iso2, func.count(func.distinct(a.c.event_id)))
        .join(b, and_(a.c.event_id == b.c.event_id, a.c.country_iso2 < b.c.country_iso2))
        .join(ev, ev.c.id == a.c.event_id)
        .group_by(a.c.country_iso2, b.c.country_iso2)
        .having(func.count(func.distinct(a.c.event_id)) >= min_events)
        .order_by(func.count(func.distinct(a.c.event_id)).desc())
        .limit(300)
    ).all()
    return {"relations": [{"a": x, "b": y, "events": n} for x, y, n in rows]}


@router.get("/stats/timeline")
def timeline(
    db: DbSession,
    user: Reader,
    filters: Annotated[EventFilters, Depends()],
    interval: Literal["day", "week", "month"] = "day",
) -> dict:
    """Event counts per period by category. Uses event_date when known, otherwise first publication date."""
    when = func.coalesce(Event.event_date, func.date(Event.published_at))
    bucket = func.date_trunc(interval, when).label("bucket")
    stmt = filters.apply(select(bucket, Event.category_id, func.count().label("n")))
    rows = db.execute(stmt.where(when.is_not(None)).group_by(bucket, Event.category_id).order_by(bucket)).all()
    series: dict[str, dict[str, int]] = {}
    for bk, cid, n in rows:
        series.setdefault(bk.date().isoformat(), {})[str(cid) if cid is not None else "none"] = n
    return {"interval": interval, "date_basis": "event_date, else published_at", "buckets": series}


@router.get("/stats/kpi")
def kpi(db: DbSession, user: Reader, filters: Annotated[EventFilters, Depends()]) -> dict:
    ev = filters.apply(select(Event)).subquery()
    row = db.execute(
        select(
            func.count(),
            func.count().filter(ev.c.independent_source_count >= 2),
            func.count().filter(ev.c.verification_status == VerificationStatus.DISPUTED),
            func.count().filter(ev.c.has_contradictions.is_(True)),
            func.count().filter(ev.c.review_status == "pending"),
            func.coalesce(func.sum(ev.c.source_count), 0),
        )
    ).one()
    countries = db.scalar(
        select(func.count(func.distinct(EventCountry.country_iso2))).where(EventCountry.event_id.in_(select(ev.c.id)))
    )
    return {
        "events": row[0],
        "multi_source_events": row[1],
        "disputed": row[2],
        "with_contradictions": row[3],
        "pending_review": row[4],
        "reports": row[5],
        "countries": countries or 0,
    }


@router.get("/map/locations")
def event_locations(db: DbSession, user: Reader, filters: Annotated[EventFilters, Depends()]) -> dict:
    """Populated-place points of event sites (GeoNames coordinate of the named city/town — not the exact spot).

    Same scope as every map layer: recent conflict events are withheld. Reported origins and areas have no
    coordinates and never appear here.
    """
    cols = (Event.id, Event.title, Event.title_tr, Event.title_en, Event.category_id, is_new_expr())
    ev = map_scope(db, filters.apply(select(*cols))).subquery()
    rows = db.execute(
        select(
            EventLocation.id,
            EventLocation.name,
            EventLocation.precision,
            func.ST_Y(EventLocation.geom),
            func.ST_X(EventLocation.geom),
            ev.c.id,
            ev.c.title,
            ev.c.title_tr,
            ev.c.title_en,
            ev.c.category_id,
            ev.c.is_new,
        )
        .join(ev, ev.c.id == EventLocation.event_id)
        .where(EventLocation.geom.is_not(None), or_(EventLocation.role.is_(None), EventLocation.role == "event_site"))
        .limit(5000)
    ).all()
    return {
        "type": "FeatureCollection",
        "precision_note": "city: coordinate of the named populated place (GeoNames), not the exact spot",
        "attribution": geodata.ATTRIBUTION,
        "features": [
            {
                "type": "Feature",
                "id": lid,
                "geometry": {"type": "Point", "coordinates": [round(x, 4), round(y, 4)]},
                "properties": {
                    "event_id": str(eid),
                    "name": name,
                    "precision": prec,
                    "title": t,
                    "title_tr": ttr,
                    "title_en": ten,
                    "category_id": cid,
                    "is_new": new,
                },
            }
            for lid, name, prec, y, x, eid, t, ttr, ten, cid, new in rows
        ],
    }


@router.get("/map/areas")
def event_areas(
    db: DbSession,
    user: Reader,
    filters: Annotated[EventFilters, Depends()],
    level: Annotated[int, Query(ge=1, le=2)] = 1,
) -> dict:
    """Event counts per province (1) or district (2), with the area outline (geoBoundaries, simplified)."""
    ev = map_scope(db, filters.apply(select(Event.id))).subquery()
    col = EventLocation.admin1_id if level == 1 else EventLocation.admin2_id
    counts = (
        select(col.label("area_id"), func.count(func.distinct(EventLocation.event_id)).label("events"))
        .join(ev, ev.c.id == EventLocation.event_id)
        .where(col.is_not(None), or_(EventLocation.role.is_(None), EventLocation.role == "event_site"))
        .group_by(col)
        .subquery()
    )
    tol = 0.02 if level == 1 else 0.005
    rows = db.execute(
        select(
            GeoAdminArea.id,
            GeoAdminArea.name,
            GeoAdminArea.country_iso2,
            counts.c.events,
            ST_AsGeoJSON(ST_SimplifyPreserveTopology(GeoAdminArea.geom, tol), 4),
        )
        .join(counts, counts.c.area_id == GeoAdminArea.id)
        .order_by(counts.c.events.desc())
        .limit(1000)
    ).all()
    return {
        "type": "FeatureCollection",
        "level": level,
        "attribution": geodata.ATTRIBUTION,
        "features": [
            {
                "type": "Feature",
                "id": aid,
                "geometry": json.loads(g),
                "properties": {"area_id": aid, "name": name, "country_iso2": cc, "events": n},
            }
            for aid, name, cc, n, g in rows
            if g
        ],
    }
