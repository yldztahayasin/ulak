import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DbSession, Pagination, require_permission
from app.models import AIModel, AIProcessingLog, ProcessedDocument, RawDocument, Translation, User
from app.schemas.common import ORMModel, Page
from app.services import audit

router = APIRouter(prefix="/ai", tags=["ai"])
Admin = Annotated[User, Depends(require_permission("ai:admin"))]
Reader = Annotated[User, Depends(require_permission("sources:read"))]


class AIModelOut(ORMModel):
    id: int
    name: str
    provider: str
    model: str
    purpose: str
    base_url: str | None
    max_tokens: int | None
    temperature: float | None
    timeout_seconds: int | None
    batch_size: int | None
    concurrency: int | None
    daily_limit: int | None
    fallback_model_id: int | None
    is_active: bool
    is_default: bool
    is_local: bool
    # API keys are never stored in the DB nor returned


class AIModelUpdate(BaseModel):
    model: str | None = Field(default=None, max_length=120)
    base_url: str | None = Field(default=None, max_length=500)
    max_tokens: int | None = Field(default=None, ge=64, le=32768)
    temperature: float | None = Field(default=None, ge=0, le=2)
    timeout_seconds: int | None = Field(default=None, ge=5, le=1800)
    batch_size: int | None = Field(default=None, ge=1, le=256)
    concurrency: int | None = Field(default=None, ge=1, le=16)
    daily_limit: int | None = Field(default=None, ge=0)
    fallback_model_id: int | None = None
    is_active: bool | None = None
    is_default: bool | None = None


class AIModelCreate(BaseModel):
    name: str = Field(max_length=120, pattern=r"^[a-z0-9_.:-]+$")
    provider: str = Field(pattern=r"^(ollama|openai|anthropic|openai_compatible|hf_local)$")
    model: str = Field(max_length=120)
    purpose: str = Field(pattern=r"^(chat|embedding|translation|ner)$")
    base_url: str | None = None
    max_tokens: int | None = 2048
    temperature: float | None = 0.1
    timeout_seconds: int | None = 180
    daily_limit: int | None = None


class AILogOut(ORMModel):
    id: int
    processed_document_id: uuid.UUID | None
    event_id: uuid.UUID | None
    model_version: str | None
    task: str
    prompt_version: str | None
    attempt: int
    status: str
    validation_errors: dict | None
    unsupported_fields: list | None
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int | None
    created_at: datetime


@router.get("/models", response_model=list[AIModelOut])
def list_models(db: DbSession, _: Admin) -> list[AIModel]:
    return list(db.scalars(select(AIModel).order_by(AIModel.purpose, AIModel.id)))


@router.post("/models", response_model=AIModelOut, status_code=status.HTTP_201_CREATED)
def create_model(body: AIModelCreate, db: DbSession, user: Admin) -> AIModel:
    if db.scalar(select(AIModel).where(AIModel.name == body.name)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Name exists")
    row = AIModel(**body.model_dump(), is_active=False, is_local=body.provider in ("ollama", "hf_local"))
    db.add(row)
    db.flush()
    audit.record(
        db, "ai_model.create", user=user, entity_type="ai_model", entity_id=row.id, diff=body.model_dump(mode="json")
    )
    db.commit()
    return row


@router.patch("/models/{model_id}", response_model=AIModelOut)
def update_model(model_id: int, body: AIModelUpdate, db: DbSession, user: Admin) -> AIModel:
    row = db.get(AIModel, model_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Model not found")
    if body.fallback_model_id is not None and body.fallback_model_id == model_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A model cannot be its own fallback")
    diff = audit.apply_update(row, body)
    if body.is_default:  # one default per purpose
        for other in db.scalars(select(AIModel).where(AIModel.purpose == row.purpose, AIModel.id != row.id)):
            other.is_default = False
    if diff:
        audit.record(db, "ai_model.update", user=user, entity_type="ai_model", entity_id=row.id, diff=diff)
    db.commit()
    db.refresh(row)
    return row


@router.post("/process/{document_id}", status_code=status.HTTP_202_ACCEPTED)
def process_document(document_id: uuid.UUID, db: DbSession, user: Admin, force: bool = False) -> dict:
    from app.workers.tasks import process_document as task

    if db.get(RawDocument, document_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    t = task.delay(str(document_id), force=force)
    audit.record(db, "ai.process", user=user, entity_type="raw_document", entity_id=document_id, diff={"force": force})
    db.commit()
    return {"task_id": t.id}


@router.get("/logs", response_model=Page[AILogOut])
def list_logs(
    db: DbSession,
    _: Admin,
    page: Annotated[Pagination, Depends()],
    status_: Annotated[str | None, Query(alias="status")] = None,
) -> Page[AILogOut]:
    stmt = select(AIProcessingLog)
    if status_:
        stmt = stmt.where(AIProcessingLog.status == status_)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(AIProcessingLog.id.desc()).offset(page.offset).limit(page.page_size))
    return Page(items=[AILogOut.model_validate(r) for r in rows], total=total, page=page.page, page_size=page.page_size)


@router.get("/stats")
def pipeline_stats(db: DbSession, _: Reader) -> dict:
    by_status = dict(db.execute(select(RawDocument.status, func.count()).group_by(RawDocument.status)).all())
    by_log = dict(db.execute(select(AIProcessingLog.status, func.count()).group_by(AIProcessingLog.status)).all())
    lat = db.scalar(select(func.avg(AIProcessingLog.latency_ms)).where(AIProcessingLog.status == "ok"))
    return {
        "documents": {k.value: v for k, v in by_status.items()},
        "llm_attempts": by_log,
        "avg_latency_ms": round(float(lat), 1) if lat else None,
    }


@router.get("/documents/{document_id}")
def document_analysis(document_id: uuid.UUID, db: DbSession, _: Reader) -> dict:
    """Original text, translations and AI output kept in separate fields."""
    pd = db.scalar(select(ProcessedDocument).where(ProcessedDocument.raw_document_id == document_id))
    if pd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not processed")
    translations = db.scalars(select(Translation).where(Translation.processed_document_id == pd.id)).all()
    return {
        "processed_document_id": str(pd.id),
        "status": pd.status.value,
        "language": pd.language,
        "language_confidence": float(pd.language_confidence) if pd.language_confidence is not None else None,
        "original_text": pd.clean_text,
        "translations": [
            {
                "field": t.field,
                "target_language": t.target_language,
                "text": t.text,
                "entity_check_passed": t.entity_check_passed,
            }
            for t in translations
        ],
        "ai_summary": {"tr": pd.summary_tr, "en": pd.summary_en, "label": "AI-generated summary"},
        "is_relevant": pd.is_relevant,
        "model_version": pd.model_version,
        "extraction": pd.extraction,
    }
