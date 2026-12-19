"""Phase 9: report content builder.

A report is a frozen, structured snapshot (reports.content) built from the database at generation time.
All output formats are rendered from that snapshot, so a PDF and an XLSX of the same report always agree and a
report never changes after it was generated. Demo data is excluded unless explicitly requested and is labelled.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.events import EventFilters
from app.domain.enums import SourceStatus, VerificationStatus
from app.models import Category, Country, Event, EventCountry, EventSource, Report, Source

REPORT_TYPES = ("daily", "weekly", "monthly", "country", "custom")
PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30, "country": 30}
MAX_EVENTS = 200
SCHEMA_VERSION = 1


def resolve_period(report_type: str, params: dict, today: date | None = None) -> tuple[date, date]:
    today = today or datetime.now(UTC).date()
    if params.get("date_from") or params.get("date_to"):
        d_from = date.fromisoformat(params["date_from"]) if params.get("date_from") else today - timedelta(days=30)
        d_to = date.fromisoformat(params["date_to"]) if params.get("date_to") else today
        if d_from > d_to:
            raise ValueError("date_from must not be after date_to")
        return d_from, d_to
    return today - timedelta(days=PERIOD_DAYS.get(report_type, 30)), today


def _filters(params: dict, d_from: date, d_to: date) -> EventFilters:
    return EventFilters(
        date_from=d_from,
        date_to=d_to,
        date_field="published_at",  # most events have no explicit event date; period = reporting period
        category_id=params.get("category_id") or None,
        country=params.get("country") or None,
        verification_status=[VerificationStatus(v) for v in params.get("verification_status") or []] or None,
        include_demo=bool(params.get("include_demo")),
        has_video=True if params.get("has_video") else None,
    )


def build_content(db: Session, report_type: str, params: dict, today: date | None = None) -> dict:
    if report_type not in REPORT_TYPES:
        raise ValueError(f"unknown report type {report_type}")
    if report_type == "country" and not params.get("country"):
        raise ValueError("country report requires a country")
    d_from, d_to = resolve_period(report_type, params, today)
    f = _filters(params, d_from, d_to)
    ids = f.apply(select(Event.id)).subquery()
    in_scope = Event.id.in_(select(ids.c.id))

    cats = {c.id: c for c in db.scalars(select(Category))}
    countries = {c.iso2: c for c in db.scalars(select(Country))}
    points = {
        iso: [round(x, 4), round(y, 4)]
        for iso, x, y in db.execute(
            select(Country.iso2, func.ST_X(Country.centroid), func.ST_Y(Country.centroid)).where(
                Country.centroid.is_not(None)
            )
        )
    }

    row = db.execute(
        select(
            func.count(),
            func.count().filter(Event.independent_source_count >= 2),
            func.count().filter(Event.verification_status == VerificationStatus.DISPUTED),
            func.count().filter(Event.has_contradictions.is_(True)),
            func.count().filter(Event.verification_status == VerificationStatus.SINGLE_SOURCE),
            func.count().filter(Event.data_origin == "demo"),
        ).where(in_scope)
    ).one()
    by_ver = dict(
        db.execute(
            select(Event.verification_status, func.count()).where(in_scope).group_by(Event.verification_status)
        ).all()
    )
    by_cat = db.execute(
        select(Event.category_id, func.count())
        .where(in_scope)
        .group_by(Event.category_id)
        .order_by(func.count().desc())
    ).all()
    by_country = db.execute(
        select(
            EventCountry.country_iso2,
            func.count(func.distinct(EventCountry.event_id)),
            func.count(func.distinct(EventCountry.event_id)).filter(Event.independent_source_count >= 2),
        )
        .join(Event, Event.id == EventCountry.event_id)
        .where(in_scope)
        .group_by(EventCountry.country_iso2)
        .order_by(func.count(func.distinct(EventCountry.event_id)).desc())
    ).all()

    events = db.scalars(
        select(Event)
        .where(in_scope)
        .order_by(Event.source_assessment_score.desc().nulls_last(), Event.published_at.desc().nulls_last())
        .limit(MAX_EVENTS)
    ).all()
    ev_ids = [e.id for e in events]
    ev_countries: dict = {}
    for ec in db.scalars(select(EventCountry).where(EventCountry.event_id.in_(ev_ids))):
        ev_countries.setdefault(ec.event_id, []).append({"iso2": ec.country_iso2, "role": ec.role})
    ev_sources: dict = {}
    for es, sname in db.execute(
        select(EventSource, Source.name)
        .outerjoin(Source, Source.id == EventSource.source_id)
        .where(EventSource.event_id.in_(ev_ids))
        .order_by(EventSource.published_at)
    ).all():
        ev_sources.setdefault(es.event_id, []).append(
            {
                "source": sname,
                "title": es.title,
                "url": es.url,
                "published_at": es.published_at.isoformat() if es.published_at else None,
                "independent": es.is_independent,
                "syndicated_from": es.syndicated_from,
            }
        )

    def cat(cid):
        c = cats.get(cid)
        return {
            "id": cid,
            "slug": c.slug if c else None,
            "name_tr": c.name_tr if c else None,
            "name_en": c.name_en if c else None,
        }

    def country(iso):
        c = countries.get(iso)
        return {
            "iso2": iso,
            "name_tr": c.name_tr if c else iso,
            "name_en": c.name_en if c else iso,
            "label_point": points.get(iso),  # country display point, not an event location
        }

    active_sources = db.scalar(select(func.count()).where(Source.status == SourceStatus.ACTIVE)) or 0
    now = datetime.now(UTC)
    return {
        "schema_version": SCHEMA_VERSION,
        "meta": {
            "report_type": report_type,
            "period": {"from": d_from.isoformat(), "to": d_to.isoformat(), "date_basis": "published_at"},
            "filters": {k: v for k, v in params.items() if v not in (None, [], "")},
            "generated_at": now.isoformat(timespec="seconds"),
            "includes_demo": bool(params.get("include_demo")),
            "demo_events": row[5],
            "active_sources": active_sources,
            "events_total": row[0],
            "events_listed": len(events),
            "truncated": row[0] > len(events),
        },
        "kpi": {
            "events": row[0],
            "countries": len(by_country),
            "multi_source": row[1],
            "single_source": row[4],
            "disputed": row[2],
            "with_contradictions": row[3],
        },
        "verification": {k.value: v for k, v in by_ver.items()},
        "by_category": [{**cat(c), "events": n} for c, n in by_cat],
        "by_country": [{**country(i), "events": n, "multi_source": m} for i, n, m in by_country],
        "events": [
            {
                "id": str(e.id),
                "title": e.title,
                "title_tr": e.title_tr,
                "title_en": e.title_en,
                "summary_tr": e.summary_tr,
                "summary_en": e.summary_en,
                "event_date": e.event_date.isoformat() if e.event_date else None,
                "published_at": e.published_at.isoformat() if e.published_at else None,
                "category": cat(e.category_id),
                "status": e.status.value,
                "countries": [{**country(c["iso2"]), "role": c["role"]} for c in ev_countries.get(e.id, [])],
                "verification_status": e.verification_status.value,
                "assessment_score": float(e.source_assessment_score) if e.source_assessment_score is not None else None,
                "source_count": e.source_count,
                "independent_source_count": e.independent_source_count,
                "has_contradictions": e.has_contradictions,
                "location_precision": e.location_precision.value,
                "data_origin": e.data_origin.value,
                "sources": ev_sources.get(e.id, []),
            }
            for e in events
        ],
        "disclaimers": [
            "coverage_bias",
            "score_not_probability",
            "single_source_note",
            "ai_generated",
            "location_precision",
        ],
    }


def default_title(report_type: str, params: dict, d_from: date, d_to: date, lang: str = "tr") -> str:
    names = {
        "tr": {
            "daily": "Günlük rapor",
            "weekly": "Haftalık rapor",
            "monthly": "Aylık rapor",
            "country": "Ülke raporu",
            "custom": "Özel rapor",
        },
        "en": {
            "daily": "Daily report",
            "weekly": "Weekly report",
            "monthly": "Monthly report",
            "country": "Country report",
            "custom": "Custom report",
        },
    }[lang if lang in ("tr", "en") else "tr"]
    suffix = f" — {', '.join(params['country'])}" if params.get("country") else ""
    return f"{names[report_type]}{suffix} ({d_from.isoformat()} – {d_to.isoformat()})"


def generate(
    db: Session, report_type: str, params: dict, user_id: uuid.UUID | None, title: str | None = None
) -> Report:
    """Create a report row; on error the row is kept with status=failed and the reason."""
    lang = params.get("language", "tr")
    rep = Report(report_type=report_type, title=title or "", parameters=params, status="running", created_by=user_id)
    db.add(rep)
    db.flush()
    try:
        content = build_content(db, report_type, params)
        p = content["meta"]["period"]
        rep.title = title or default_title(
            report_type, params, date.fromisoformat(p["from"]), date.fromisoformat(p["to"]), lang
        )
        rep.content, rep.status = content, "done"
        rep.data_as_of = datetime.fromisoformat(content["meta"]["generated_at"])
    except ValueError as exc:
        rep.status, rep.error = "failed", str(exc)[:500]
        rep.title = rep.title or report_type
    db.commit()
    return rep
