"""Phase 8: knowledge graph over stored records (countries, organizations, events).

Edges come only from records already extracted with evidence (event_countries / event_organizations) or from
human/system event relationships. Co-occurrence edges mean "appear in the same event record", nothing more.
No inference, no external data. The page draws a simplified view
(strongest links, events opened topic by topic) and says how much of the whole is shown.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import String, and_, func, or_, select

from app.api.deps import DbSession, require_permission
from app.api.v1.analysis import provenance
from app.api.v1.events import EventFilters
from app.domain.enums import DataOrigin, RelationshipType
from app.models import Country, Event, EventCountry, EventOrganization, EventRelationship, Organization, User

router = APIRouter(tags=["graph"])
Reader = Annotated[User, Depends(require_permission("events:read"))]

MAX_EVENTS = 200  # the page groups them by topic and opens ten at a time
OVERVIEW_NODES = 40
# Edges shown between events; candidates/split markers are review artefacts, not knowledge.
EVENT_LINKS = (RelationshipType.RELATED, RelationshipType.FOLLOW_UP, RelationshipType.SUPERSEDES)


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, dict] = {}
        self.edges: dict[tuple[str, str, str], dict] = {}

    def node(self, key: str, **data) -> str:
        n = self.nodes.setdefault(key, {"id": key, "weight": 0, **data})
        n["weight"] += 1
        return key

    def edge(self, a: str, b: str, kind: str, **data) -> None:
        k = (min(a, b), max(a, b), kind) if kind == "co_occurrence" else (a, b, kind)
        e = self.edges.setdefault(k, {"source": k[0], "target": k[1], "type": kind, "weight": 0, **data})
        e["weight"] += 1

    def out(self) -> dict:
        return {"nodes": list(self.nodes.values()), "edges": list(self.edges.values())}


def _country_names(db) -> dict[str, Country]:
    return {c.iso2: c for c in db.scalars(select(Country))}


def _event_node(g: Graph, e: Event) -> str:
    return g.node(
        f"event:{e.id}",
        type="event",
        label=e.title,
        label_tr=e.title_tr,
        label_en=e.title_en,
        category_id=e.category_id,
        verification_status=e.verification_status.value,
        date=(e.event_date or (e.published_at.date() if e.published_at else None)),
        data_origin=e.data_origin.value,
    )


def _expand_events(db, g: Graph, event_ids: list[uuid.UUID], countries: dict[str, Country]) -> None:
    if not event_ids:
        return
    events = {e.id: e for e in db.scalars(select(Event).where(Event.id.in_(event_ids)))}
    for e in events.values():
        _event_node(g, e)
    for ec in db.scalars(select(EventCountry).where(EventCountry.event_id.in_(event_ids))):
        c = countries.get(ec.country_iso2)
        key = g.node(
            f"country:{ec.country_iso2}",
            type="country",
            label=c.name_en if c else ec.country_iso2,
            label_tr=c.name_tr if c else None,
        )
        g.edge(f"event:{ec.event_id}", key, "involves", role=ec.role)
    rows = db.execute(
        select(EventOrganization.event_id, EventOrganization.role, Organization)
        .join(Organization, Organization.id == EventOrganization.organization_id)
        .where(EventOrganization.event_id.in_(event_ids))
    ).all()
    for eid, role, o in rows:
        key = g.node(f"org:{o.id}", type="organization", label=o.name, acronym=o.acronym, org_type=o.org_type)
        g.edge(f"event:{eid}", key, "mentions", role=role)
    rels = db.scalars(
        select(EventRelationship).where(
            EventRelationship.relationship_type.in_(EVENT_LINKS),
            EventRelationship.from_event_id.in_(event_ids),
            EventRelationship.to_event_id.in_(event_ids),
        )
    )
    for r in rels:
        g.edge(f"event:{r.from_event_id}", f"event:{r.to_event_id}", r.relationship_type.value)


def _scoped_ids(filters: EventFilters):
    return filters.apply(select(Event.id))


@router.get("/graph")
def graph(
    db: DbSession,
    user: Reader,
    filters: Annotated[EventFilters, Depends()],
    center: Annotated[
        str | None, Query(pattern=r"^(country:[A-Za-z]{2}|org:[0-9a-f-]{36}|event:[0-9a-f-]{36})$")
    ] = None,
    limit: Annotated[int, Query(ge=5, le=MAX_EVENTS)] = 25,
) -> dict:
    countries = _country_names(db)
    g = Graph()
    scoped = _scoped_ids(filters)

    if center is None:
        return _overview(db, g, scoped, countries, filters)

    kind, ident = center.split(":", 1)
    if kind == "country":
        iso = ident.upper()
        if iso not in countries:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Country not found")
        ids_q = scoped.where(Event.id.in_(select(EventCountry.event_id).where(EventCountry.country_iso2 == iso)))
    elif kind == "org":
        if db.get(Organization, uuid.UUID(ident)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
        ids_q = scoped.where(
            Event.id.in_(
                select(EventOrganization.event_id).where(EventOrganization.organization_id == uuid.UUID(ident))
            )
        )
    else:
        eid = uuid.UUID(ident)
        ev = db.get(Event, eid)
        if ev is None or ev.merged_into_id is not None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found")
        linked = (
            select(EventRelationship.to_event_id)
            .where(EventRelationship.from_event_id == eid, EventRelationship.relationship_type.in_(EVENT_LINKS))
            .union(
                select(EventRelationship.from_event_id).where(
                    EventRelationship.to_event_id == eid, EventRelationship.relationship_type.in_(EVENT_LINKS)
                )
            )
        )
        ids_q = select(Event.id).where(
            Event.merged_into_id.is_(None), or_(Event.id == eid, Event.id.in_(linked) & Event.hidden_at.is_(None))
        )
        if not filters.include_demo:
            ids_q = ids_q.where(or_(Event.id == eid, Event.data_origin != DataOrigin.DEMO))

    total = db.scalar(select(func.count()).select_from(ids_q.subquery())) or 0
    ids = list(db.scalars(ids_q.order_by(Event.published_at.desc().nulls_last()).limit(limit)))
    _expand_events(db, g, ids, countries)
    if center in g.nodes:
        g.nodes[center]["center"] = True
    return {
        **g.out(),
        "center": center,
        "truncated": total > len(ids),
        "events_total": total,
        "provenance": provenance(db, total, filters.include_demo),
    }


def _overview(db, g: Graph, scoped, countries: dict[str, Country], filters: EventFilters) -> dict:
    """Most frequent countries/organizations and how often they share an event record.

    Counting happens in PostgreSQL (Phase 10): at 100k events pulling every event-country row into
    Python took ~0.7 s; only the top nodes and their pair counts leave the database now.
    """
    sub = scoped.subquery()
    in_scope = select(sub.c.id)
    ents = (
        select(EventCountry.event_id.label("event_id"), ("country:" + EventCountry.country_iso2).label("k"))
        .where(EventCountry.event_id.in_(in_scope))
        .union_all(
            select(
                EventOrganization.event_id,
                ("org:" + func.cast(EventOrganization.organization_id, String)).label("k"),
            ).where(EventOrganization.event_id.in_(in_scope))
        )
        .cte("ents")
    )
    n = db.scalar(select(func.count(func.distinct(ents.c.event_id)))) or 0
    # (event, key) pairs are unique (composite primary keys), so count(*) = events per key.
    # Few hundred keys at most (countries + organizations): rank them in Python.
    weights = db.execute(select(ents.c.k, func.count()).group_by(ents.c.k)).all()
    top = sorted(weights, key=lambda r: (-r[1], r[0]))[:OVERVIEW_NODES]
    distinct_keys = len(weights)
    freq = {k: w for k, w in top}
    keep = set(freq)

    org_ids = [uuid.UUID(k[4:]) for k in keep if k.startswith("org:")]
    orgs = {
        str(o.id): o for o in (db.scalars(select(Organization).where(Organization.id.in_(org_ids))) if org_ids else [])
    }
    for k in keep:
        if k.startswith("country:"):
            iso = k[8:]
            c = countries.get(iso)
            meta = {"type": "country", "label": c.name_en if c else iso, "label_tr": c.name_tr if c else None}
        else:
            o = orgs.get(k[4:])
            meta = {"type": "organization", "label": o.name if o else k, "acronym": o.acronym if o else None}
        g.nodes[k] = {"id": k, "weight": freq[k], **meta}

    if keep:
        a, b = ents.alias("a"), ents.alias("b")
        pair_w = func.count()
        pairs = db.execute(
            select(a.c.k, b.c.k, pair_w)
            .join(b, and_(a.c.event_id == b.c.event_id, a.c.k.collate("C") < b.c.k.collate("C")))
            .where(a.c.k.in_(keep), b.c.k.in_(keep))
            .group_by(a.c.k, b.c.k)
        ).all()
        for ka, kb, w in pairs:
            g.edges[(ka, kb, "co_occurrence")] = {"source": ka, "target": kb, "type": "co_occurrence", "weight": w}
    return {
        **g.out(),
        "center": None,
        "truncated": distinct_keys > len(keep),
        "events_total": n,
        "provenance": provenance(db, n, filters.include_demo),
    }


@router.get("/organizations")
def search_organizations(
    db: DbSession,
    user: Reader,
    q: Annotated[str, Query(min_length=2, max_length=100)],
    limit: Annotated[int, Query(ge=1, le=50)] = 15,
) -> list[dict]:
    like = f"%{q.lower()}%"
    cnt = (
        select(func.count())
        .select_from(EventOrganization)
        .where(EventOrganization.organization_id == Organization.id)
        .scalar_subquery()
    )
    rows = db.execute(
        select(Organization, cnt.label("events"))
        .where(or_(func.lower(Organization.name).like(like), func.lower(Organization.acronym).like(like)))
        .order_by(cnt.desc(), Organization.name)
        .limit(limit)
    ).all()
    return [
        {"id": str(o.id), "name": o.name, "acronym": o.acronym, "org_type": o.org_type, "events": n} for o, n in rows
    ]
