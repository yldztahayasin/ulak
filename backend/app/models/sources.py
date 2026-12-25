import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk, str_enum
from app.domain.enums import (
    AccessMethod,
    DataOrigin,
    FetchStatus,
    ImageStatus,
    LocalVideoStatus,
    ProcessingStatus,
    SourceStatus,
    SourceType,
    VideoDetection,
    VideoStatus,
)


class Source(UUIDPk, Timestamps, Base):
    __tablename__ = "sources"
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000))  # homepage
    feed_url: Mapped[str | None] = mapped_column(String(1000))  # RSS/API endpoint
    source_type: Mapped[SourceType] = mapped_column(str_enum(SourceType, "source_type"))
    country_iso2: Mapped[str | None] = mapped_column(ForeignKey("countries.iso2", ondelete="SET NULL"))
    language: Mapped[str | None] = mapped_column(String(10))
    access_method: Mapped[AccessMethod] = mapped_column(str_enum(AccessMethod, "access_method"))
    connector: Mapped[str] = mapped_column(String(60))  # registry key: "rss", "gdelt_doc", ...
    config: Mapped[dict | None] = mapped_column(JSONB)  # connector-specific, non-secret
    requires_credentials: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    credential_env_var: Mapped[str | None] = mapped_column(String(80))  # name only, never the secret
    fetch_interval_minutes: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    respect_robots: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_primary_source: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    parent_agency: Mapped[str | None] = mapped_column(String(80))  # wire-service lineage for independence checks
    reliability_score: Mapped[float | None] = mapped_column(Numeric(4, 3))  # 0..1, explainable via reliability_notes
    reliability_notes: Mapped[dict | None] = mapped_column(JSONB)
    license: Mapped[str | None] = mapped_column(String(300))
    terms_url: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[SourceStatus] = mapped_column(
        str_enum(SourceStatus, "source_status"), default=SourceStatus.INACTIVE, server_default="inactive"
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    document_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    fetch_logs: Mapped[list["SourceFetchLog"]] = relationship(back_populates="source", lazy="noload")


class SourceFetchLog(Base):
    __tablename__ = "source_fetch_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[FetchStatus] = mapped_column(str_enum(FetchStatus, "fetch_status"))
    http_status: Mapped[int | None] = mapped_column(Integer)
    items_found: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    items_new: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    items_duplicate: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict | None] = mapped_column(JSONB)

    source: Mapped[Source] = relationship(back_populates="fetch_logs")


class RawDocument(UUIDPk, Base):
    """Exactly what was fetched. Untrusted. Never mutated after insert (except status and queue priority)."""

    __tablename__ = "raw_documents"
    __table_args__ = (UniqueConstraint("url_normalized", name="uq_raw_documents_url_normalized"),)
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id", ondelete="SET NULL"), index=True
    )
    fetch_log_id: Mapped[int | None] = mapped_column(ForeignKey("source_fetch_logs.id", ondelete="SET NULL"))
    url: Mapped[str] = mapped_column(Text)
    url_normalized: Mapped[str] = mapped_column(Text)
    external_id: Mapped[str | None] = mapped_column(String(300))
    title: Mapped[str | None] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(300))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    content_type: Mapped[str | None] = mapped_column(String(100))
    raw_content: Mapped[str | None] = mapped_column(Text)
    raw_metadata: Mapped[dict | None] = mapped_column(JSONB)
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)  # sha256 of normalized text
    language_hint: Mapped[str | None] = mapped_column(String(10))
    data_origin: Mapped[DataOrigin] = mapped_column(
        str_enum(DataOrigin, "data_origin"), default=DataOrigin.REAL, server_default="real", index=True
    )
    status: Mapped[ProcessingStatus] = mapped_column(
        str_enum(ProcessingStatus, "processing_status"),
        default=ProcessingStatus.PENDING,
        server_default="pending",
        index=True,
    )
    # Order of the AI queue only (services/priority.py): what the wording names, and the score from it
    priority_facts: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    priority_score: Mapped[float | None] = mapped_column(Float)
    # Semantic filter before the LLM (services/relevance.py); version set + score null = could not be scored
    relevance_score: Mapped[float | None] = mapped_column(Float)
    relevance_version: Mapped[str | None] = mapped_column(String(20))


class ProcessedDocument(UUIDPk, Timestamps, Base):
    __tablename__ = "processed_documents"
    raw_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("raw_documents.id", ondelete="CASCADE"), unique=True
    )
    clean_text: Mapped[str] = mapped_column(Text)  # spans in event_claims index into this text
    title: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(10), index=True)
    language_confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    is_relevant: Mapped[bool | None] = mapped_column(Boolean)
    relevance_score: Mapped[float | None] = mapped_column(Numeric(4, 3))
    summary_tr: Mapped[str | None] = mapped_column(Text)
    summary_en: Mapped[str | None] = mapped_column(Text)
    keywords: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    simhash: Mapped[int | None] = mapped_column(BigInteger, index=True)
    extraction: Mapped[dict | None] = mapped_column(JSONB)  # validated LLM output (Pydantic dump)
    model_version: Mapped[str | None] = mapped_column(String(120))
    relations_version: Mapped[str | None] = mapped_column(String(40))  # NULL: acts between states not extracted yet
    status: Mapped[ProcessingStatus] = mapped_column(
        str_enum(ProcessingStatus, "processing_status"), default=ProcessingStatus.PENDING, server_default="pending"
    )
    data_origin: Mapped[DataOrigin] = mapped_column(
        str_enum(DataOrigin, "data_origin"), default=DataOrigin.REAL, server_default="real", index=True
    )
    search_tsv = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(clean_text, ''))", persisted=True),
    )

    raw_document: Mapped[RawDocument] = relationship(lazy="joined")

    __table_args__ = (Index("ix_processed_documents_search_tsv", "search_tsv", postgresql_using="gin"),)


class DocumentRelation(UUIDPk, Base):
    """One act between two states as stated in one report (services/relations.py). Belongs to the report, not to the
    event, so merging, splitting and hiding events need no change here."""

    __tablename__ = "document_relations"
    __table_args__ = (UniqueConstraint("processed_document_id", "position", name="uq_document_relations_doc_position"),)
    processed_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processed_documents.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)
    actor_a: Mapped[str] = mapped_column(String(8), index=True)  # ISO2, EU, NATO or UN; the acting side
    actor_b: Mapped[str] = mapped_column(String(8), index=True)
    relation_type: Mapped[str] = mapped_column(String(40))  # domain/relations.py TYPES
    stage: Mapped[str] = mapped_column(String(40))  # STAGES
    basis: Mapped[str] = mapped_column(String(20))  # fact | official_claim | media_report
    claimed_by: Mapped[str | None] = mapped_column(String(200))
    system: Mapped[str | None] = mapped_column(String(200))
    summary_tr: Mapped[str | None] = mapped_column(Text)  # AI sentence; the quote is the evidence
    act_year: Mapped[int | None] = mapped_column(Integer)  # past acts of uploaded documents; null = present
    quote: Mapped[str] = mapped_column(Text)  # verbatim part of processed_documents.clean_text
    span_start: Mapped[int] = mapped_column(Integer)
    span_end: Mapped[int] = mapped_column(Integer)
    model_version: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class HistoryRecord(UUIDPk, Base):
    """A past agreement or arms sale notice from an open dataset (domain/history.py DATASETS). Never mixed with news;
    not part of data packages: the DCAD terms forbid passing the file on, and the importers rebuild the table."""

    __tablename__ = "history_records"
    __table_args__ = (
        UniqueConstraint("dataset", "external_id", "country_b", name="uq_history_records_dataset_external"),
    )
    dataset: Mapped[str] = mapped_column(String(40))
    external_id: Mapped[str] = mapped_column(String(80))
    country_a: Mapped[str] = mapped_column(String(2), index=True)  # ISO2; the seller in an arms sale notice
    country_b: Mapped[str] = mapped_column(String(2), index=True)
    year: Mapped[int] = mapped_column(Integer)
    day: Mapped[date | None] = mapped_column(Date)
    subtype: Mapped[str | None] = mapped_column(String(40))
    certainty: Mapped[str] = mapped_column(String(20))  # document | press | press_weak
    title: Mapped[str | None] = mapped_column(Text)
    value_usd: Mapped[int | None] = mapped_column(BigInteger)
    url: Mapped[str | None] = mapped_column(Text)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CountryAssessment(UUIDPk, Base):
    """What the AI expects two countries to do (services/assessments.py). A row per run; never overwritten."""

    __tablename__ = "country_assessments"
    __table_args__ = (Index("ix_country_assessments_pair", "country_a", "country_b", "created_at"),)
    country_a: Mapped[str] = mapped_column(String(2))  # ISO2, sorted
    country_b: Mapped[str] = mapped_column(String(2))
    status: Mapped[str] = mapped_column(String(20))  # queued | running | done | failed
    content: Mapped[dict | None] = mapped_column(JSONB)  # checked answer (ai/assessments.py check)
    evidence: Mapped[list | None] = mapped_column(JSONB)  # the numbered evidence as it was given to the model
    evidence_hash: Mapped[str | None] = mapped_column(String(64))
    confidence: Mapped[str | None] = mapped_column(String(10))
    model_version: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    error: Mapped[str | None] = mapped_column(String(60))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review: Mapped[str | None] = mapped_column(String(20))  # confirmed | rejected, by a person
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AreaSummary(UUIDPk, Base):
    """AI summary of the reports in one province/district (services/area_summaries.py). A row per run; the latest
    finished one is shown. Derived from public reports only; `requested_by` is the only personal field."""

    __tablename__ = "area_summaries"
    __table_args__ = (Index("ix_area_summaries_area", "area_id", "days", "created_at"),)
    area_id: Mapped[int] = mapped_column(ForeignKey("geo_admin_areas.id", ondelete="CASCADE"))
    days: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))  # queued | running | done | failed
    content: Mapped[dict | None] = mapped_column(JSONB)  # {"sentences": [{"text", "refs"}]} after ai/area_summary.check
    evidence: Mapped[list | None] = mapped_column(JSONB)  # the numbered evidence as given to the model
    evidence_hash: Mapped[str | None] = mapped_column(String(64))
    model_version: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    error: Mapped[str | None] = mapped_column(String(60))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Translation(UUIDPk, Base):
    """Machine/human translations kept separate from original text."""

    __tablename__ = "translations"
    __table_args__ = (
        UniqueConstraint("processed_document_id", "field", "target_language", name="uq_translations_doc_field_lang"),
    )
    processed_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processed_documents.id", ondelete="CASCADE"), index=True
    )
    field: Mapped[str] = mapped_column(String(40))  # title | clean_text
    source_language: Mapped[str | None] = mapped_column(String(10))
    target_language: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(Text)
    protected_entities: Mapped[list[str] | None] = mapped_column(ARRAY(Text))  # names that must survive verbatim
    entity_check_passed: Mapped[bool | None] = mapped_column(Boolean)
    model_version: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentImage(Base):
    """Lead image of a fetched article, as named by the feed (media:content / thumbnail / enclosure /
    first <img>). Downloaded by the worker through SafeHttpClient (robots.txt, rate limit, size limit),
    decoded and re-encoded to WebP (metadata stripped), and served from our own origin so the browser
    never contacts third parties. Copyright stays with the publisher: shown with attribution and link.
    Not part of data packages."""

    __tablename__ = "document_images"
    raw_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("raw_documents.id", ondelete="CASCADE"), primary_key=True
    )
    source_url: Mapped[str] = mapped_column(Text)
    status: Mapped[ImageStatus] = mapped_column(
        str_enum(ImageStatus, "image_status"), default=ImageStatus.PENDING, server_default="pending", index=True
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    mime: Mapped[str | None] = mapped_column(String(40))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    sha256: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    # EXIF summary read at download (capture time, camera, software, has_gps). Never coordinates.
    exif: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentVideo(Base):
    """A report that carries a video. Only metadata and the external link are kept: the video itself is never
    downloaded, stored or embedded (no third-party player; CSP forbids other origins). The thumbnail, if any,
    goes through document_images like any lead image. `credit` is an organisation-level attribution
    (publisher / service branch), never an individual's name. Not part of data packages."""

    __tablename__ = "document_videos"
    raw_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("raw_documents.id", ondelete="CASCADE"), primary_key=True
    )
    url: Mapped[str] = mapped_column(Text)  # page / watch URL at the publisher (opened via safeHref)
    provider: Mapped[str | None] = mapped_column(String(40))  # youtube, vimeo, dvids, ... or None (publisher site)
    detected_by: Mapped[VideoDetection] = mapped_column(str_enum(VideoDetection, "video_detection"))
    mime: Mapped[str | None] = mapped_column(String(60))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    external_id: Mapped[str | None] = mapped_column(String(120))  # provider asset id (DVIDS "video:123")
    license: Mapped[str | None] = mapped_column(String(80))
    credit: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[VideoStatus] = mapped_column(
        str_enum(VideoStatus, "video_status"), default=VideoStatus.ACTIVE, server_default="active", index=True
    )
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # last check at the provider
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Local copy (public-domain providers only, i.e. DVIDS): file under MEDIA_VIDEO_DIR named <raw_document_id>.mp4
    local_status: Mapped[LocalVideoStatus | None] = mapped_column(
        str_enum(LocalVideoStatus, "local_video_status"), index=True
    )
    local_size: Mapped[int | None] = mapped_column(BigInteger)
    local_sha256: Mapped[str | None] = mapped_column(String(64))
    local_width: Mapped[int | None] = mapped_column(Integer)
    local_height: Mapped[int | None] = mapped_column(Integer)
    local_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    local_error: Mapped[str | None] = mapped_column(Text)
    local_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
