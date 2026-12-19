import uuid
from datetime import date, datetime

from geoalchemy2 import Geometry
from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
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
    ContradictionStatus,
    DataOrigin,
    EventStatus,
    GeocodeStatus,
    GeoScope,
    LocationPrecision,
    LocationRole,
    RelationshipType,
    ReviewStatus,
    VerificationStatus,
)

EMBEDDING_DIM = 1024  # bge-m3. Changing this requires a migration.


class Event(UUIDPk, Timestamps, Base):
    __tablename__ = "events"

    title: Mapped[str] = mapped_column(Text)  # original-language title of the canonical report
    title_tr: Mapped[str | None] = mapped_column(Text)
    title_en: Mapped[str | None] = mapped_column(Text)
    title_tr_version: Mapped[str | None] = mapped_column(String(120))  # how title_tr was made (services/titles.py)
    title_tr_previous: Mapped[str | None] = mapped_column(Text)  # what `cli titles` replaced (undo)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="SET NULL"), index=True)
    subcategory_id: Mapped[int | None] = mapped_column(ForeignKey("subcategories.id", ondelete="SET NULL"))
    status: Mapped[EventStatus] = mapped_column(
        str_enum(EventStatus, "event_status"), default=EventStatus.UNKNOWN, server_default="unknown"
    )

    # Dates: event_date is what the sources say happened; published_at is earliest report. Both may be NULL.
    event_date: Mapped[date | None] = mapped_column(Date, index=True)
    event_date_end: Mapped[date | None] = mapped_column(Date)
    event_date_precision: Mapped[str | None] = mapped_column(String(10))  # day | month | year
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id", ondelete="SET NULL"))
    geo_scope: Mapped[GeoScope | None] = mapped_column(str_enum(GeoScope, "geo_scope"))
    location_precision: Mapped[LocationPrecision] = mapped_column(
        str_enum(LocationPrecision, "location_precision"),
        default=LocationPrecision.UNKNOWN,
        server_default="unknown",
    )
    # Display geometry derived from countries/regions/explicit source locations; NULL if unknown.
    geom = mapped_column(Geometry("GEOMETRY", srid=4326, spatial_index=True), nullable=True)

    summary_tr: Mapped[str | None] = mapped_column(Text)
    summary_en: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    keywords: Mapped[list[str] | None] = mapped_column(ARRAY(Text))

    source_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    independent_source_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    verification_status: Mapped[VerificationStatus] = mapped_column(
        str_enum(VerificationStatus, "verification_status"),
        default=VerificationStatus.UNVERIFIED,
        server_default="unverified",
        index=True,
    )
    # Explainable assessment score (NOT a probability). Breakdown in verification_breakdown.
    source_assessment_score: Mapped[float | None] = mapped_column(Numeric(5, 2))
    verification_breakdown: Mapped[dict | None] = mapped_column(JSONB)
    ai_extraction_score: Mapped[float | None] = mapped_column(Numeric(5, 2))
    has_contradictions: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    review_status: Mapped[ReviewStatus] = mapped_column(
        str_enum(ReviewStatus, "review_status"), default=ReviewStatus.PENDING, server_default="pending", index=True
    )
    model_version: Mapped[str | None] = mapped_column(String(120))
    data_origin: Mapped[DataOrigin] = mapped_column(
        str_enum(DataOrigin, "data_origin"), default=DataOrigin.REAL, server_default="real", index=True
    )
    provenance: Mapped[dict | None] = mapped_column(JSONB)  # pipeline run ids, connector, etc.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="SET NULL")
    )

    # Irrelevant: kept, but left out of every view (services/visibility.py)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hidden_reason: Mapped[str | None] = mapped_column(String(200))

    search_tsv = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(title_tr, '') || ' ' || "
            "coalesce(title_en, '') || ' ' || coalesce(summary_tr, '') || ' ' || coalesce(summary_en, ''))",
            persisted=True,
        ),
    )

    countries: Mapped[list["EventCountry"]] = relationship(back_populates="event", lazy="selectin")
    sources: Mapped[list["EventSource"]] = relationship(back_populates="event", lazy="selectin")

    __table_args__ = (Index("ix_events_search_tsv", "search_tsv", postgresql_using="gin"),)


class EventSource(Base):
    __tablename__ = "event_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"))
    processed_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processed_documents.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id", ondelete="SET NULL"), index=True
    )
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_independent: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    syndicated_from: Mapped[str | None] = mapped_column(String(80))  # wire agency if republished
    match_score: Mapped[float | None] = mapped_column(Numeric(5, 4))
    match_details: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    event: Mapped[Event] = relationship(back_populates="sources")
    __table_args__ = (UniqueConstraint("event_id", "processed_document_id", name="uq_event_sources_event_doc"),)


class EventCountry(Base):
    __tablename__ = "event_countries"
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    country_iso2: Mapped[str] = mapped_column(
        ForeignKey("countries.iso2", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[str | None] = mapped_column(String(40))  # party, host, participant, observer, mentioned

    event: Mapped[Event] = relationship(back_populates="countries")


class EventOrganization(Base):
    __tablename__ = "event_organizations"
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[str | None] = mapped_column(String(40))


class EventLocation(Base):
    __tablename__ = "event_locations"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(300))  # as written in the source
    country_iso2: Mapped[str | None] = mapped_column(ForeignKey("countries.iso2", ondelete="SET NULL"))
    precision: Mapped[LocationPrecision] = mapped_column(str_enum(LocationPrecision, "location_precision"))
    geom = mapped_column(Geometry("GEOMETRY", srid=4326, spatial_index=True), nullable=True)
    geocoder: Mapped[str | None] = mapped_column(String(40))  # geonames | geoboundaries | country | analyst
    geocoder_ref: Mapped[str | None] = mapped_column(String(100))  # geonameid / shapeID
    evidence_claim_id: Mapped[int | None] = mapped_column(ForeignKey("event_claims.id", ondelete="SET NULL"))
    # NULL = extracted before roles existed (treated like event_site, but capped at admin1 for conflict events)
    role: Mapped[LocationRole | None] = mapped_column(str_enum(LocationRole, "location_role"))
    geocode_status: Mapped[GeocodeStatus | None] = mapped_column(str_enum(GeocodeStatus, "geocode_status"), index=True)
    geocode_note: Mapped[str | None] = mapped_column(Text)  # why: rule applied / alternatives when ambiguous
    admin1_id: Mapped[int | None] = mapped_column(ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), index=True)
    admin2_id: Mapped[int | None] = mapped_column(ForeignKey("geo_admin_areas.id", ondelete="SET NULL"), index=True)


class EventRelationship(Base):
    __tablename__ = "event_relationships"
    id: Mapped[int] = mapped_column(primary_key=True)
    from_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    to_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    relationship_type: Mapped[RelationshipType] = mapped_column(
        str_enum(RelationshipType, "relationship_type"), index=True
    )
    score: Mapped[float | None] = mapped_column(Numeric(5, 4))
    created_by: Mapped[str | None] = mapped_column(String(80))  # system | user:<id>
    details: Mapped[dict | None] = mapped_column(JSONB)  # match features / reasons / reviewer note
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint("from_event_id <> to_event_id", name="not_self"),)


class EventClaim(Base):
    """A single assertion with exact evidence span in processed_documents.clean_text."""

    __tablename__ = "event_claims"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    processed_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("processed_documents.id", ondelete="CASCADE"), index=True
    )
    claim_type: Mapped[str] = mapped_column(String(40))  # event_date, location, party, status, figure, statement
    field: Mapped[str | None] = mapped_column(String(60))
    value: Mapped[dict | None] = mapped_column(JSONB)
    text: Mapped[str] = mapped_column(Text)  # normalized claim statement
    quote: Mapped[str] = mapped_column(Text)  # verbatim evidence
    span_start: Mapped[int | None] = mapped_column(Integer)
    span_end: Mapped[int | None] = mapped_column(Integer)
    span_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    model_version: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EventEmbedding(Base):
    __tablename__ = "event_embeddings"
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(String(120))
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    text_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index(
            "ix_event_embeddings_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


class VerificationRecord(Base):
    __tablename__ = "verification_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    previous_status: Mapped[VerificationStatus | None] = mapped_column(
        str_enum(VerificationStatus, "previous_verification_status")
    )
    new_status: Mapped[VerificationStatus] = mapped_column(str_enum(VerificationStatus, "new_verification_status"))
    score: Mapped[float | None] = mapped_column(Numeric(5, 2))
    criteria: Mapped[dict | None] = mapped_column(JSONB)  # per-criterion contribution + explanation
    method: Mapped[str] = mapped_column(String(20))  # automatic | human
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Contradiction(Base):
    __tablename__ = "contradictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    claim_a_id: Mapped[int] = mapped_column(ForeignKey("event_claims.id", ondelete="CASCADE"))
    claim_b_id: Mapped[int] = mapped_column(ForeignKey("event_claims.id", ondelete="CASCADE"))
    field: Mapped[str | None] = mapped_column(String(60))
    description: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str | None] = mapped_column(String(10))  # low | medium | high
    status: Mapped[ContradictionStatus] = mapped_column(
        str_enum(ContradictionStatus, "contradiction_status"),
        default=ContradictionStatus.OPEN,
        server_default="open",
    )
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
