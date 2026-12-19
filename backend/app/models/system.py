import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Timestamps, UUIDPk


class AIModel(Timestamps, Base):
    """Configured LLM / embedding models. API keys are NOT stored here (env only)."""

    __tablename__ = "ai_models"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)  # display/registry name
    provider: Mapped[str] = mapped_column(String(40))  # ollama | openai | anthropic | openai_compatible | hf_local
    model: Mapped[str] = mapped_column(String(120))
    purpose: Mapped[str] = mapped_column(String(20))  # chat | embedding | translation | ner
    base_url: Mapped[str | None] = mapped_column(String(500))
    max_tokens: Mapped[int | None] = mapped_column(Integer)
    temperature: Mapped[float | None] = mapped_column(Numeric(3, 2))
    timeout_seconds: Mapped[int | None] = mapped_column(Integer)
    batch_size: Mapped[int | None] = mapped_column(Integer)
    concurrency: Mapped[int | None] = mapped_column(Integer)
    daily_limit: Mapped[int | None] = mapped_column(Integer)
    fallback_model_id: Mapped[int | None] = mapped_column(ForeignKey("ai_models.id", ondelete="SET NULL"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_local: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class AIProcessingLog(Base):
    __tablename__ = "ai_processing_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    processed_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processed_documents.id", ondelete="SET NULL"), index=True
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="SET NULL"), index=True
    )
    ai_model_id: Mapped[int | None] = mapped_column(ForeignKey("ai_models.id", ondelete="SET NULL"))
    model_version: Mapped[str | None] = mapped_column(String(120))
    task: Mapped[str] = mapped_column(String(40))  # relevance | extraction | translation | summary | embedding
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    attempt: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    status: Mapped[str] = mapped_column(String(20))  # ok | invalid_json | schema_error | unsupported | error
    validation_errors: Mapped[dict | None] = mapped_column(JSONB)
    unsupported_fields: Mapped[list | None] = mapped_column(JSONB)  # fields nulled for missing evidence
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    output: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class Report(UUIDPk, Timestamps, Base):
    __tablename__ = "reports"
    report_type: Mapped[str] = mapped_column(String(40))  # daily | weekly | monthly | country | custom ...
    title: Mapped[str] = mapped_column(String(300))
    parameters: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    content: Mapped[dict | None] = mapped_column(JSONB)  # structured report body
    data_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    schedule_cron: Mapped[str | None] = mapped_column(String(60))
    error: Mapped[str | None] = mapped_column(Text)


class ReportSchedule(UUIDPk, Timestamps, Base):
    """Phase 9: recurring report for one user. Results are new rows in `reports` + an in-app notification."""

    __tablename__ = "report_schedules"
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    report_type: Mapped[str] = mapped_column(String(40))
    parameters: Mapped[dict | None] = mapped_column(JSONB)
    frequency: Mapped[str] = mapped_column(String(20))  # daily | weekly | monthly
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_report_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reports.id", ondelete="SET NULL")
    )


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSONB)
    description: Mapped[str | None] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # exposable to UI
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
