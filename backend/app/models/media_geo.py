import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPk, str_enum
from app.domain.enums import MediaGeoDecision, MediaGeoStatus


class MediaGeoAnalysis(UUIDPk, Base):
    """Place-name suggestions for one event image, from a local vision model (Phase 3).

    Suggestions only: candidates are gazetteer look-ups of NAMES the model saw evidence for; there are no model
    coordinates anywhere. A location is created only when an analyst approves a candidate. Photos showing forces,
    equipment or launches are refused (flags and reason kept, nothing else). Not part of data packages."""

    __tablename__ = "media_geo_analyses"
    __table_args__ = (
        Index("ix_media_geo_analyses_event_image", "event_id", "raw_document_id"),
        CheckConstraint("num_nonnulls(raw_document_id, analyst_image_id) = 1", name="one_image"),
        CheckConstraint("raw_document_id IS NULL OR event_id IS NOT NULL", name="news_image_has_event"),
    )
    # exactly one: a news image (document_images) or an image an analyst uploaded to the event
    raw_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_images.raw_document_id", ondelete="CASCADE")
    )
    analyst_image_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analyst_images.id", ondelete="CASCADE"), index=True
    )
    # null: an image located on its own page and not attached to an event (visible to requested_by only)
    event_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"))
    status: Mapped[MediaGeoStatus] = mapped_column(
        str_enum(MediaGeoStatus, "media_geo_status"), default=MediaGeoStatus.PENDING, server_default="pending"
    )
    model: Mapped[str | None] = mapped_column(String(80))
    prompt_version: Mapped[str | None] = mapped_column(String(30))
    flags: Mapped[dict | None] = mapped_column(JSONB)
    refused_reason: Mapped[str | None] = mapped_column(Text)
    visible_text: Mapped[list | None] = mapped_column(JSONB)
    scene: Mapped[str | None] = mapped_column(Text)
    candidates: Mapped[list | None] = mapped_column(JSONB)
    # OSV-5M: [{"country_iso2", "score"}] summed cell scores, top 3; only after screening passed
    country_hints: Mapped[list | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision: Mapped[MediaGeoDecision | None] = mapped_column(str_enum(MediaGeoDecision, "media_geo_decision"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_index: Mapped[int | None] = mapped_column(SmallInteger)
    location_id: Mapped[int | None] = mapped_column(ForeignKey("event_locations.id", ondelete="SET NULL"))


class AnalystImage(UUIDPk, Base):
    """An image an analyst attached to an event for place suggestions. Served re-encoded (WebP) with an EXIF summary
    extracted on upload. The original file is held only until content screening is over: then its GPS becomes a
    point candidate (screening passed) or is discarded unread (refused), and `original_data` is cleared.
    Not part of data packages."""

    __tablename__ = "analyst_images"
    # null: not attached to an event; private to uploaded_by and deleted after image_geo.KEEP_DAYS
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    filename: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))  # of the stored WebP
    original_sha256: Mapped[str] = mapped_column(String(64))  # of the uploaded file: matches a re-sent original
    exif: Mapped[dict | None] = mapped_column(JSONB)
    original_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)  # cleared after screening
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
