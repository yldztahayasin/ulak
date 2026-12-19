"""Phase 9: scheduled reports and saved-filter subscriptions -> in-app notifications.

Only the in-app channel exists. E-mail / webhook would send data to external systems; they are not implemented
and the API refuses them, so nothing leaves the platform without an explicit, configured integration.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.events import EventFilters
from app.domain.enums import VerificationStatus
from app.models import Event, Notification, ReportSchedule, SavedFilter
from app.services import reports

log = logging.getLogger(__name__)

FREQUENCIES = {"daily": timedelta(days=1), "weekly": timedelta(days=7), "monthly": timedelta(days=30)}
SUPPORTED_CHANNELS = {"in_app"}
MAX_TITLES = 5


def next_run(frequency: str, after: datetime) -> datetime:
    return after + FREQUENCIES[frequency]


def run_due_schedules(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    due = db.scalars(
        select(ReportSchedule)
        .where(ReportSchedule.is_active.is_(True), ReportSchedule.next_run_at <= now)
        .with_for_update(skip_locked=True)
    ).all()
    for s in due:
        rep = reports.generate(db, s.report_type, dict(s.parameters or {}), s.user_id)
        s.last_run_at, s.last_report_id = now, rep.id
        # catch up without generating a backlog of reports after downtime
        nxt = s.next_run_at
        while nxt <= now:
            nxt = next_run(s.frequency, nxt)
        s.next_run_at = nxt
        db.add(
            Notification(
                user_id=s.user_id,
                kind="report_ready" if rep.status == "done" else "report_failed",
                title=rep.title,
                body=s.name,
                payload={"report_id": str(rep.id), "schedule_id": str(s.id), "status": rep.status},
            )
        )
        db.commit()
    return len(due)


def _filters(d: dict) -> EventFilters:
    from datetime import date

    return EventFilters(
        date_from=date.fromisoformat(d["date_from"]) if d.get("date_from") else None,
        date_to=date.fromisoformat(d["date_to"]) if d.get("date_to") else None,
        category_id=d.get("category_id") or None,
        country=d.get("country") or None,
        verification_status=[VerificationStatus(v) for v in d.get("verification_status") or []] or None,
        q=d.get("q") or None,
        include_demo=bool(d.get("include_demo")),
        has_video=True if d.get("has_video") else None,
    )


def check_subscriptions(db: Session, now: datetime | None = None) -> int:
    """One notification per subscription per run, listing up to 5 new matching events."""
    now = now or datetime.now(UTC)
    sent = 0
    for sf in db.scalars(select(SavedFilter).where(SavedFilter.is_subscription.is_(True))).all():
        since = sf.last_notified_at or sf.created_at
        new = _filters(sf.filters or {}).apply(select(Event)).where(Event.created_at > since, Event.created_at <= now)
        count = db.scalar(select(func.count()).select_from(new.subquery())) or 0
        if count:
            top = db.scalars(new.order_by(Event.created_at.desc()).limit(MAX_TITLES)).all()
            db.add(
                Notification(
                    user_id=sf.user_id,
                    kind="subscription_match",
                    title=sf.name,
                    body=None,
                    payload={
                        "saved_filter_id": str(sf.id),
                        "count": count,
                        "events": [
                            {"id": str(e.id), "title": e.title, "title_tr": e.title_tr, "title_en": e.title_en}
                            for e in top
                        ],
                    },
                )
            )
            sent += 1
        sf.last_notified_at = now
        db.commit()
    return sent
