import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select

from app.api.deps import DbSession, Pagination, require_permission
from app.core.config import get_settings
from app.domain.enums import DataOrigin, ProcessingStatus
from app.models import RawDocument, User
from app.schemas.common import ORMModel, Page
from app.services import relations

router = APIRouter(prefix="/documents", tags=["documents"])
Reader = Annotated[User, Depends(require_permission("sources:read"))]
Uploader = Annotated[User, Depends(require_permission("documents:upload"))]


class DocumentListItem(ORMModel):
    id: uuid.UUID
    source_id: uuid.UUID | None
    url: str
    title: str | None
    published_at: datetime | None
    fetched_at: datetime
    language_hint: str | None
    status: ProcessingStatus
    data_origin: DataOrigin
    acts: int | None = None  # acts between states found in it; null = not examined yet


class DocumentDetail(DocumentListItem):
    url_normalized: str
    author: str | None
    content_type: str | None
    raw_content: str | None  # UNTRUSTED (may contain HTML): clients must render as plain text
    raw_metadata: dict | None
    content_hash: str | None
    external_id: str | None


@router.get("", response_model=Page[DocumentListItem])
def list_documents(
    db: DbSession,
    _: Reader,
    page: Annotated[Pagination, Depends()],
    source_id: uuid.UUID | None = None,
    status_: Annotated[ProcessingStatus | None, Query(alias="status")] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    include_demo: bool = False,
    origin: DataOrigin | None = None,
) -> Page[DocumentListItem]:
    stmt = select(RawDocument)
    if origin:
        stmt = stmt.where(RawDocument.data_origin == origin)
    if not include_demo:
        stmt = stmt.where(RawDocument.data_origin != DataOrigin.DEMO)
    if source_id:
        stmt = stmt.where(RawDocument.source_id == source_id)
    if status_:
        stmt = stmt.where(RawDocument.status == status_)
    if date_from:
        stmt = stmt.where(func.date(RawDocument.published_at) >= date_from)
    if date_to:
        stmt = stmt.where(func.date(RawDocument.published_at) <= date_to)
    if q:
        stmt = stmt.where(RawDocument.title.ilike(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(RawDocument.published_at.desc().nulls_last(), RawDocument.fetched_at.desc())
        .offset(page.offset)
        .limit(page.page_size)
    )
    items = [DocumentListItem.model_validate(r) for r in rows]
    acts = relations.acts_found(db, [i.id for i in items])
    for i in items:
        i.acts = acts.get(i.id)
    return Page(items=items, total=total, page=page.page, page_size=page.page_size)


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, db: DbSession, _: Reader) -> RawDocument:
    doc = db.get(RawDocument, document_id)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return doc


class UploadOut(DocumentListItem):
    chars: int
    kind: str
    content_duplicate_of: str | None
    message: str


@router.post("/upload", response_model=UploadOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    db: DbSession,
    user: Uploader,
    file: Annotated[UploadFile, File(description="PDF, DOCX, TXT or HTML")],
    title: Annotated[str | None, Form(max_length=500)] = None,
    language: Annotated[str | None, Form(max_length=2)] = None,
    published_at: Annotated[datetime | None, Form()] = None,
    source_id: Annotated[uuid.UUID | None, Form()] = None,
    original_url: Annotated[str | None, Form(max_length=2000)] = None,
    note: Annotated[str | None, Form(max_length=1000)] = None,
) -> UploadOut:
    """Upload one document. Only its extracted text is kept (the file itself is not stored); it then
    goes through the same AI pipeline as crawled documents (picked up within ~2 minutes) and is
    marked data_origin='manual'. The file's type is decided by its content, not its name."""
    from app.services.uploads import UploadError, store_upload

    limit = get_settings().upload_max_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"File larger than {limit // 1_000_000} MB")
    try:
        res = store_upload(
            db,
            user,
            data,
            filename=file.filename,
            title=title,
            language=(language or "").lower() or None,
            published_at=published_at,
            source_id=source_id,
            original_url=(original_url or "").strip() or None,
            note=note,
        )
    except UploadError as exc:  # raised before anything is written
        detail: dict = {"message": str(exc)}
        if exc.existing_id:
            detail["existing_id"] = str(exc.existing_id)
        raise HTTPException(exc.status, detail) from None
    db.commit()
    db.refresh(res.document)
    return UploadOut(
        **DocumentListItem.model_validate(res.document).model_dump(),
        chars=res.chars,
        kind=res.kind,
        content_duplicate_of=res.content_duplicate_of,
        message="queued for AI processing",
    )
