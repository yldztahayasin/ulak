"""Phase 7: country profiles, country-pair relations and analysis aggregates.

Every statistic carries a `provenance` block: which dataset it comes from, how many records it is based on,
whether demo data is included and when it was generated. Event counts measure the volume of *collected
reporting* from the configured sources, not real-world frequency or importance.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DbSession, require_permission
from app.api.v1.events import EventFilters
from app.domain.enums import SourceStatus, VerificationStatus
from app.domain.relations import ORGANIZATIONS
from app.models import (
    Category,
    Country,
    CountryAssessment,
    Event,
    EventCountry,
    EventOrganization,
    EventSource,
    Organization,
    Source,
    User,
)
from app.schemas.events import EventListItem
from app.services import assessments, audit, history, indicators
from app.services import relations as relations_service

router = APIRouter(tags=["analysis"])
Reader = Annotated[User, Depends(require_permission("events:read"))]

COVERAGE_CAVEAT = "coverage_bias"  # UI explains: counts reflect collected reporting, not real-world frequency


def provenance(db, n: int, include_demo: bool, basis: str = "events") -> dict:
    return {
        "dataset": "stratos_events",
        "basis": basis,
        "record_count": n,
        "includes_demo": include_demo,
        "active_sources": db.scalar(select(func.count()).where(Source.status == SourceStatus.ACTIVE)) or 0,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "caveat": COVERAGE_CAVEAT,
    }


def _country_or_404(db, iso2: str) -> Country:
    c = db.get(Country, iso2.upper())
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Country not found")
    return c


def _indicators(c: Country) -> list[dict]:
    data = (c.profile or {}).get("indicators") or {}
    return [{"key": ind.key, **data[ind.key]} for ind in indicators.INDICATORS if ind.key in data]


def _event_stats(db, ids_sub, include_demo: bool, recent: int = 15) -> dict:
    """Aggregates over a subquery of event ids (already filtered)."""
    n = db.scalar(select(func.count()).select_from(ids_sub)) or 0
    by_cat = db.execute(
        select(Event.category_id, func.count()).where(Event.id.in_(select(ids_sub.c.id))).group_by(Event.category_id)
    ).all()
    by_ver = db.execute(
        select(Event.verification_status, func.count())
        .where(Event.id.in_(select(ids_sub.c.id)))
        .group_by(Event.verification_status)
    ).all()
    when = func.coalesce(Event.event_date, func.date(Event.published_at))
    month = func.date_trunc("month", when)
    monthly = db.execute(
        select(month, func.count())
        .where(Event.id.in_(select(ids_sub.c.id)), when.is_not(None))
        .group_by(month)
        .order_by(month)
    ).all()
    orgs = db.execute(
        select(Organization.name, Organization.acronym, func.count())
        .join(EventOrganization, EventOrganization.organization_id == Organization.id)
        .where(EventOrganization.event_id.in_(select(ids_sub.c.id)))
        .group_by(Organization.id)
        .order_by(func.count().desc())
        .limit(10)
    ).all()
    rows = db.scalars(
        select(Event)
        .where(Event.id.in_(select(ids_sub.c.id)))
        .order_by(Event.published_at.desc().nulls_last())
        .limit(recent)
    ).all()
    return {
        "total": n,
        "by_category": [{"category_id": c, "events": k} for c, k in by_cat],
        "by_verification": {v.value: k for v, k in by_ver},
        "monthly": [{"month": m.date().isoformat(), "events": k} for m, k in monthly],
        "organizations": [{"name": a, "acronym": b, "events": k} for a, b, k in orgs],
        "recent": [EventListItem.model_validate(e).model_dump(mode="json") for e in rows],
        "provenance": provenance(db, n, include_demo),
    }


def _ids_for(filters: EventFilters, *isos: str):
    stmt = filters.apply(select(Event.id))
    for iso in isos:
        stmt = stmt.where(Event.id.in_(select(EventCountry.event_id).where(EventCountry.country_iso2 == iso.upper())))
    return stmt.subquery()


@router.get("/countries/{iso2}/profile")
def country_profile(iso2: str, db: DbSession, user: Reader, filters: Annotated[EventFilters, Depends()]) -> dict:
    c = _country_or_404(db, iso2)
    ids = _ids_for(filters, c.iso2)
    partners = db.execute(
        select(EventCountry.country_iso2, func.count())
        .where(EventCountry.event_id.in_(select(ids.c.id)), EventCountry.country_iso2 != c.iso2)
        .group_by(EventCountry.country_iso2)
        .order_by(func.count().desc())
        .limit(15)
    ).all()
    stats = _event_stats(db, ids, filters.include_demo)
    stats["partners"] = [{"iso2": p, "events": k} for p, k in partners]
    return {
        "country": {
            "iso2": c.iso2,
            "iso3": c.iso3,
            "name_tr": c.name_tr,
            "name_en": c.name_en,
            "geo_source": c.geo_source,
        },
        "indicators": _indicators(c),
        "events": stats,
    }


@router.get("/countries/{iso2}/acts")
def country_acts(
    iso2: str, db: DbSession, user: Reader, partner: str | None = None, include_demo: bool = False
) -> dict:
    """What the country did with others according to the reports, one entry per matter. partner: ISO2, EU, NATO, UN."""
    c = _country_or_404(db, iso2)
    other = partner.upper() if partner else None
    if other and other not in ORGANIZATIONS:
        other = _country_or_404(db, other).iso2
    if other == c.iso2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Two different countries are required")
    out = relations_service.topics(db, c.iso2, other, include_demo)
    return {**out, "provenance": provenance(db, out["acts"], include_demo, basis="document_relations")}


@router.get("/countries/{iso2}/history")
def country_history(iso2: str, db: DbSession, user: Reader, partner: str | None = None) -> dict:
    """Past agreements and arms sale notices from open datasets; not news, and only for the years each one covers."""
    c = _country_or_404(db, iso2)
    other = _country_or_404(db, partner).iso2 if partner else None
    if other == c.iso2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Two different countries are required")
    return history.past(db, c.iso2, other)


@router.get("/stats/patterns")
def country_patterns(db: DbSession, user: Reader, country: str | None = None, include_demo: bool = False) -> dict:
    """Country pairs whose present reports stand out against the past records, with the counts behind each entry."""
    out = history.patterns(db, _country_or_404(db, country).iso2 if country else None, include_demo)
    expected = assessments.headlines(db)
    for p in out["patterns"]:
        p["expected"] = expected.get((p["a"], p["b"]))
    return out


def _pair_or_error(db, a: str, b: str) -> tuple[str, str]:
    x, y = _country_or_404(db, a).iso2, _country_or_404(db, b).iso2
    if x == y:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Two different countries are required")
    return x, y


@router.get("/relations/{a}/{b}/assessment")
def pair_assessment(a: str, b: str, db: DbSession, user: Reader) -> dict:
    """What the AI expects the two countries to do, with the numbered evidence. A judgement, not a fact."""
    return assessments.read(db, *_pair_or_error(db, a, b))


@router.post("/relations/{a}/{b}/assessment", status_code=status.HTTP_202_ACCEPTED)
def request_assessment(
    a: str, b: str, db: DbSession, user: Annotated[User, Depends(require_permission("assistant:use"))]
) -> dict:
    """Made on the AI worker (one or two model calls); the client polls the GET above."""
    from app.workers.tasks import assess_countries

    pair = _pair_or_error(db, a, b)
    if not assessments.read(db, *pair)["pending"]:
        assess_countries.delay(str(assessments.request(db, *pair, user.id).id))
    return assessments.read(db, *pair)


class AssessmentReview(BaseModel):
    review: Literal["confirmed", "rejected"]
    note: str | None = Field(default=None, max_length=1000)


@router.post("/assessments/{assessment_id}/review")
def review_assessment(
    assessment_id: uuid.UUID,
    body: AssessmentReview,
    db: DbSession,
    user: Annotated[User, Depends(require_permission("events:review"))],
) -> dict:
    row = db.get(CountryAssessment, assessment_id)
    if row is None or row.status != "done":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    row.review, row.review_note = body.review, (body.note or "").strip() or None
    row.reviewed_by, row.reviewed_at = user.id, datetime.now(UTC)
    audit.record(
        db,
        "assessment.review",
        user=user,
        entity_type="country_assessment",
        entity_id=row.id,
        diff={"review": body.review, "pair": [row.country_a, row.country_b]},
    )
    db.commit()
    return assessments.item(row)


@router.get("/relations/{a}/{b}")
def country_pair(a: str, b: str, db: DbSession, user: Reader, filters: Annotated[EventFilters, Depends()]) -> dict:
    ca, cb = _country_or_404(db, a), _country_or_404(db, b)
    if ca.iso2 == cb.iso2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Two different countries are required")
    ids = _ids_for(filters, ca.iso2, cb.iso2)
    roles = db.execute(
        select(EventCountry.country_iso2, EventCountry.role, func.count())
        .where(EventCountry.event_id.in_(select(ids.c.id)), EventCountry.country_iso2.in_((ca.iso2, cb.iso2)))
        .group_by(EventCountry.country_iso2, EventCountry.role)
    ).all()
    return {
        "a": {"iso2": ca.iso2, "name_tr": ca.name_tr, "name_en": ca.name_en, "indicators": _indicators(ca)},
        "b": {"iso2": cb.iso2, "name_tr": cb.name_tr, "name_en": cb.name_en, "indicators": _indicators(cb)},
        "shared": _event_stats(db, ids, filters.include_demo, recent=30),
        "roles": [{"iso2": i, "role": r, "events": k} for i, r, k in roles],
        "note": "co_occurrence",  # appearing in the same event; not a judgement of alliance or hostility
    }


@router.get("/stats/countries")
def country_ranking(db: DbSession, user: Reader, filters: Annotated[EventFilters, Depends()]) -> dict:
    ids = filters.apply(select(Event.id)).subquery()
    rows = db.execute(
        select(
            EventCountry.country_iso2,
            func.count(func.distinct(EventCountry.event_id)),
            func.count(func.distinct(EventCountry.event_id)).filter(Event.independent_source_count >= 2),
        )
        .join(Event, Event.id == EventCountry.event_id)
        .where(EventCountry.event_id.in_(select(ids.c.id)))
        .group_by(EventCountry.country_iso2)
        .order_by(func.count(func.distinct(EventCountry.event_id)).desc())
    ).all()
    n = db.scalar(select(func.count()).select_from(ids)) or 0
    return {
        "countries": [{"iso2": i, "events": k, "multi_source": m} for i, k, m in rows],
        "provenance": provenance(db, n, filters.include_demo),
    }


@router.get("/stats/overview")
def overview(db: DbSession, user: Reader, filters: Annotated[EventFilters, Depends()]) -> dict:
    ids = filters.apply(select(Event.id)).subquery()
    n = db.scalar(select(func.count()).select_from(ids)) or 0
    matrix = db.execute(
        select(Event.category_id, Event.verification_status, func.count())
        .where(Event.id.in_(select(ids.c.id)))
        .group_by(Event.category_id, Event.verification_status)
    ).all()
    sources = db.execute(
        select(
            Source.id,
            Source.name,
            Source.parent_agency,
            Source.is_primary_source,
            func.count(func.distinct(EventSource.event_id)),
            func.count(func.distinct(EventSource.event_id)).filter(EventSource.is_independent.is_(True)),
        )
        .join(EventSource, EventSource.source_id == Source.id)
        .where(EventSource.event_id.in_(select(ids.c.id)))
        .group_by(Source.id)
        .order_by(func.count(func.distinct(EventSource.event_id)).desc())
    ).all()
    status_rows = db.execute(
        select(Event.status, func.count()).where(Event.id.in_(select(ids.c.id))).group_by(Event.status)
    ).all()
    dated = db.scalar(select(func.count()).where(Event.id.in_(select(ids.c.id)), Event.event_date.is_not(None))) or 0
    with_country = db.scalar(
        select(func.count(func.distinct(EventCountry.event_id))).where(EventCountry.event_id.in_(select(ids.c.id)))
    )
    cats = {c.id: c.slug for c in db.scalars(select(Category))}
    return {
        "category_verification": [
            {"category_id": c, "category": cats.get(c), "verification_status": v.value, "events": k}
            for c, v, k in matrix
        ],
        "sources": [
            {
                "source_id": sid,
                "name": name,
                "parent_agency": agency,
                "is_primary": prim,
                "events": k,
                "as_independent": ind,
            }
            for sid, name, agency, prim, k, ind in sources
        ],
        "event_status": {s.value: k for s, k in status_rows},
        "data_quality": {
            "events": n,
            "with_event_date": dated,
            "with_country": with_country or 0,
            "multi_source": db.scalar(
                select(func.count()).where(Event.id.in_(select(ids.c.id)), Event.independent_source_count >= 2)
            )
            or 0,
            "disputed": db.scalar(
                select(func.count()).where(
                    Event.id.in_(select(ids.c.id)), Event.verification_status == VerificationStatus.DISPUTED
                )
            )
            or 0,
        },
        "provenance": provenance(db, n, filters.include_demo),
    }


@router.post("/countries/indicators/refresh", status_code=status.HTTP_202_ACCEPTED)
def refresh_indicators(user: Annotated[User, Depends(require_permission("settings:write"))]) -> dict:
    from app.workers.tasks import refresh_country_indicators

    task = refresh_country_indicators.delay()
    return {"task_id": task.id}
