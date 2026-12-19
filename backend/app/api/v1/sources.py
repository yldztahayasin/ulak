import os
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import DbSession, Pagination, require_permission
from app.domain.enums import SourceStatus
from app.models import Source, SourceFetchLog, User
from app.schemas.catalog import FetchLogOut, SourceCreate, SourceOut, SourceUpdate
from app.schemas.common import Page
from app.services import audit

router = APIRouter(prefix="/sources", tags=["sources"])
Reader = Annotated[User, Depends(require_permission("sources:read"))]
Editor = Annotated[User, Depends(require_permission("sources:write"))]


def _effective_status(src: Source, requested: SourceStatus) -> SourceStatus:
    """A source needing credentials cannot be activated while its env var is empty."""
    if requested == SourceStatus.ACTIVE and src.requires_credentials:
        if not src.credential_env_var or not os.environ.get(src.credential_env_var):
            return SourceStatus.MISSING_CREDENTIALS
    return requested


@router.get("", response_model=Page[SourceOut])
def list_sources(
    db: DbSession,
    _: Reader,
    page: Annotated[Pagination, Depends()],
    status_: Annotated[SourceStatus | None, Query(alias="status")] = None,
) -> Page[SourceOut]:
    stmt = select(Source)
    if status_:
        stmt = stmt.where(Source.status == status_)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Source.name).offset(page.offset).limit(page.page_size))
    return Page(
        items=[SourceOut.model_validate(r) for r in rows], total=total, page=page.page, page_size=page.page_size
    )


@router.post("", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(body: SourceCreate, db: DbSession, user: Editor) -> Source:
    if db.scalar(select(Source).where(Source.slug == body.slug)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Slug already exists")
    src = Source(**body.model_dump(mode="json"), status=SourceStatus.INACTIVE)
    db.add(src)
    db.flush()
    audit.record(
        db, "source.create", user=user, entity_type="source", entity_id=src.id, diff=body.model_dump(mode="json")
    )
    db.commit()
    db.refresh(src)
    return src


@router.get("/{source_id}", response_model=SourceOut)
def get_source(source_id: uuid.UUID, db: DbSession, _: Reader) -> Source:
    src = db.get(Source, source_id)
    if src is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    return src


@router.patch("/{source_id}", response_model=SourceOut)
def update_source(source_id: uuid.UUID, body: SourceUpdate, db: DbSession, user: Editor) -> Source:
    src = db.get(Source, source_id)
    if src is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    if body.status is not None:
        body = body.model_copy(update={"status": _effective_status(src, body.status)})
    diff = audit.apply_update(src, body)
    if diff:
        audit.record(db, "source.update", user=user, entity_type="source", entity_id=src.id, diff=diff)
    db.commit()
    db.refresh(src)
    return src


@router.post("/{source_id}/fetch", status_code=status.HTTP_202_ACCEPTED)
def trigger_fetch(source_id: uuid.UUID, db: DbSession, user: Editor, force: bool = False) -> dict:
    """Queue an immediate fetch. `force=true` also fetches a source that is not active (admin test run)."""
    from app.core.config import get_settings
    from app.workers.tasks import fetch_source

    if get_settings().is_offline:
        raise HTTPException(status.HTTP_409_CONFLICT, "Offline mode: external fetching is disabled")
    src = db.get(Source, source_id)
    if src is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    if src.status == SourceStatus.MISSING_CREDENTIALS:
        raise HTTPException(status.HTTP_409_CONFLICT, "Source is missing credentials")
    task = fetch_source.delay(str(src.id), force=force)
    audit.record(db, "source.fetch", user=user, entity_type="source", entity_id=src.id, diff={"force": force})
    db.commit()
    return {"task_id": task.id, "source_id": str(src.id)}


@router.get("/{source_id}/logs", response_model=list[FetchLogOut])
def source_logs(source_id: uuid.UUID, db: DbSession, _: Reader, limit: int = 50) -> list[SourceFetchLog]:
    stmt = (
        select(SourceFetchLog)
        .where(SourceFetchLog.source_id == source_id)
        .order_by(SourceFetchLog.started_at.desc())
        .limit(min(limit, 500))
    )
    return list(db.scalars(stmt))
