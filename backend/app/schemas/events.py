import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from app.domain.enums import (
    DataOrigin,
    EventStatus,
    GeoScope,
    LocationPrecision,
    ReviewStatus,
    VerificationStatus,
)
from app.schemas.common import ORMModel


class EventCountryOut(ORMModel):
    country_iso2: str
    role: str | None


class EventSourceOut(ORMModel):
    url: str
    title: str | None
    source_id: uuid.UUID | None
    published_at: datetime | None
    is_primary: bool
    is_independent: bool
    syndicated_from: str | None


class EventListItem(ORMModel):
    id: uuid.UUID
    title: str
    title_tr: str | None
    title_en: str | None
    category_id: int | None
    subcategory_id: int | None
    status: EventStatus
    event_date: date | None
    event_date_precision: str | None = None  # day | month | year: a year-only date is stored as 1 January
    published_at: datetime | None
    location_precision: LocationPrecision
    source_count: int
    independent_source_count: int
    verification_status: VerificationStatus
    review_status: ReviewStatus
    data_origin: DataOrigin
    source_assessment_score: float | None = None
    has_contradictions: bool = False
    countries: list[EventCountryOut]
    created_at: datetime
    updated_at: datetime
    hidden_at: datetime | None = None
    image_document_id: uuid.UUID | None = Field(
        default=None, description="Lead image: GET /events/{id}/images/{image_document_id} (same-origin WebP)"
    )
    has_video: bool = Field(default=False, description="At least one source report carries a video (link only)")


class EventDetail(EventListItem):
    event_date_end: date | None
    geo_scope: GeoScope | None
    summary_tr: str | None
    summary_en: str | None
    description: str | None
    keywords: list[str] | None
    verification_breakdown: dict | None
    ai_extraction_score: float | None
    model_version: str | None
    provenance: dict | None
    version: int
    sources: list[EventSourceOut]
    geometry: dict | None = Field(default=None, description="GeoJSON geometry; null if location unknown")


class EventReviewUpdate(BaseModel):
    review_status: ReviewStatus | None = None
    status: EventStatus | None = None
    category_id: int | None = None
    subcategory_id: int | None = None
    title_tr: str | None = None
    title_en: str | None = None
    summary_tr: str | None = None
    summary_en: str | None = None
    hidden: bool | None = None
    note: str | None = Field(default=None, max_length=2000)
