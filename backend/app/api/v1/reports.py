"""Phase 9: reports (frozen snapshots, rendered on download) and report schedules. Reports are private to
their creator."""

import re
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.deps import DbSession, require_permission
from app.domain.enums import VerificationStatus
from app.models import Report, ReportSchedule, User
from app.reports import render as renderer
from app.services import notifications, reports

router = APIRouter(tags=["reports"])
Writer = Annotated[User, Depends(require_permission("reports:write"))]
ReportType = Literal["daily", "weekly", "monthly", "country", "custom"]
Format = Literal["pdf", "docx", "xlsx", "csv", "json", "geojson", "html"]


class ReportParams(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    country: list[str] | None = Field(default=None, max_length=20)
    category_id: list[int] | None = None
    verification_status: list[VerificationStatus] | None = None
    include_demo: bool = False
    has_video: bool | None = None  # true: only events with a video report
    language: Literal["tr", "en"] = "tr"

    @field_validator("country")
    @classmethod
    def _iso(cls, v):
        if v and not all(re.fullmatch(r"[A-Za-z]{2}", c) for c in v):
            raise ValueError("country must be ISO 3166-1 alpha-2 codes")
        return [c.upper() for c in v] if v else v


class ReportIn(BaseModel):
    report_type: ReportType
    title: str | None = Field(default=None, max_length=300)
    parameters: ReportParams = ReportParams()


class ScheduleIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    report_type: Literal["daily", "weekly", "monthly", "country"]
    frequency: Literal["daily", "weekly", "monthly"]
    parameters: ReportParams = ReportParams()
    is_active: bool = True

    @field_validator("parameters")
    @classmethod
    def _no_fixed_dates(cls, v: ReportParams):
        if v.date_from or v.date_to:
            raise ValueError("scheduled reports use a rolling period; date_from/date_to are not allowed")
        return v


def _brief(r: Report) -> dict:
    meta = (r.content or {}).get("meta", {})
    return {
        "id": str(r.id),
        "report_type": r.report_type,
        "title": r.title,
        "status": r.status,
        "error": r.error,
        "parameters": r.parameters,
        "created_at": r.created_at.isoformat(),
        "data_as_of": r.data_as_of.isoformat() if r.data_as_of else None,
        "events_total": meta.get("events_total"),
        "includes_demo": meta.get("includes_demo"),
        "formats": list(renderer.FORMATS) if r.status == "done" else [],
    }


def _own(db, report_id: uuid.UUID, user: User) -> Report:
    r = db.get(Report, report_id)
    if r is None or r.created_by != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return r


@router.post("/reports", status_code=status.HTTP_201_CREATED)
def create_report(body: ReportIn, db: DbSession, user: Writer) -> dict:
    params = body.parameters.model_dump(mode="json", exclude_none=True)
    if body.report_type == "country" and not params.get("country"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "country report requires parameters.country")
    rep = reports.generate(db, body.report_type, params, user.id, body.title)
    if rep.status != "done":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, rep.error or "report failed")
    return _brief(rep)


@router.get("/reports")
def list_reports(db: DbSession, user: Writer, limit: Annotated[int, Query(ge=1, le=100)] = 50) -> list[dict]:
    rows = db.scalars(
        select(Report).where(Report.created_by == user.id).order_by(Report.created_at.desc()).limit(limit)
    )
    return [_brief(r) for r in rows]


@router.get("/reports/{report_id}")
def get_report(report_id: uuid.UUID, db: DbSession, user: Writer) -> dict:
    r = _own(db, report_id, user)
    return {**_brief(r), "content": r.content}


@router.get("/reports/{report_id}/download")
def download_report(
    report_id: uuid.UUID, db: DbSession, user: Writer, format: Format = "pdf", lang: Literal["tr", "en"] | None = None
) -> Response:
    r = _own(db, report_id, user)
    if r.status != "done" or not r.content:
        raise HTTPException(status.HTTP_409_CONFLICT, "Report has no content")
    language = lang or (r.parameters or {}).get("language", "tr")
    data = renderer.render(r.content, format, language, r.title)
    stamp = (r.data_as_of or r.created_at).strftime("%Y%m%d-%H%M")
    filename = f"haberci-{r.report_type}-{stamp}.{format}"
    return Response(
        content=data,
        media_type=renderer.FORMATS[format],
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            # an HTML report opened directly must not run anything or load anything
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
        },
    )


# ---------------------------------------------------------------- schedules
def _sched(s: ReportSchedule) -> dict:
    return {
        "id": str(s.id),
        "name": s.name,
        "report_type": s.report_type,
        "frequency": s.frequency,
        "parameters": s.parameters,
        "is_active": s.is_active,
        "next_run_at": s.next_run_at.isoformat(),
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
        "last_report_id": str(s.last_report_id) if s.last_report_id else None,
    }


@router.get("/report-schedules")
def list_schedules(db: DbSession, user: Writer) -> list[dict]:
    rows = db.scalars(
        select(ReportSchedule).where(ReportSchedule.user_id == user.id).order_by(ReportSchedule.created_at)
    )
    return [_sched(s) for s in rows]


@router.post("/report-schedules", status_code=status.HTTP_201_CREATED)
def create_schedule(body: ScheduleIn, db: DbSession, user: Writer) -> dict:
    params = body.parameters.model_dump(mode="json", exclude_none=True)
    if body.report_type == "country" and not params.get("country"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "country report requires parameters.country")
    if db.scalar(select(ReportSchedule.id).where(ReportSchedule.user_id == user.id).limit(20).offset(19)):
        raise HTTPException(status.HTTP_409_CONFLICT, "At most 20 schedules per user")
    s = ReportSchedule(
        user_id=user.id,
        name=body.name,
        report_type=body.report_type,
        frequency=body.frequency,
        parameters=params,
        is_active=body.is_active,
        next_run_at=datetime.now(UTC),  # first run on the next scheduler tick
    )
    db.add(s)
    db.commit()
    return _sched(s)


class SchedulePatch(BaseModel):
    is_active: bool | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)


@router.patch("/report-schedules/{schedule_id}")
def update_schedule(schedule_id: uuid.UUID, body: SchedulePatch, db: DbSession, user: Writer) -> dict:
    s = db.get(ReportSchedule, schedule_id)
    if s is None or s.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Schedule not found")
    if body.is_active is not None:
        s.is_active = body.is_active
        if body.is_active and s.next_run_at < datetime.now(UTC):
            s.next_run_at = notifications.next_run(s.frequency, datetime.now(UTC))
    if body.name is not None:
        s.name = body.name
    db.commit()
    return _sched(s)


@router.delete("/report-schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(schedule_id: uuid.UUID, db: DbSession, user: Writer) -> Response:
    """Deletes only the schedule; reports it produced are kept."""
    s = db.get(ReportSchedule, schedule_id)
    if s is None or s.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Schedule not found")
    db.delete(s)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
