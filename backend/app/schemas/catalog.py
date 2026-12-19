import uuid
from datetime import datetime

from pydantic import AnyHttpUrl, BaseModel, Field

from app.domain.enums import AccessMethod, SourceStatus, SourceType
from app.schemas.common import ORMModel


# ---- categories ----
class SubcategoryOut(ORMModel):
    id: int
    slug: str
    name_tr: str
    name_en: str
    sort_order: int
    is_active: bool


class CategoryOut(ORMModel):
    id: int
    slug: str
    name_tr: str
    name_en: str
    description_tr: str | None
    description_en: str | None
    color: str | None
    icon: str | None
    sort_order: int
    is_active: bool
    subcategories: list[SubcategoryOut]


SLUG = r"^[a-z0-9_]+$"


class CategoryCreate(BaseModel):
    slug: str = Field(pattern=SLUG, max_length=80)
    name_tr: str = Field(min_length=1, max_length=150)
    name_en: str = Field(min_length=1, max_length=150)
    description_tr: str | None = None
    description_en: str | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")
    icon: str | None = Field(default=None, max_length=40)
    sort_order: int = 0


class CategoryUpdate(BaseModel):
    name_tr: str | None = Field(default=None, min_length=1, max_length=150)
    name_en: str | None = Field(default=None, min_length=1, max_length=150)
    description_tr: str | None = None
    description_en: str | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")
    icon: str | None = Field(default=None, max_length=40)
    sort_order: int | None = None
    is_active: bool | None = None


class SubcategoryCreate(BaseModel):
    slug: str = Field(pattern=SLUG, max_length=80)
    name_tr: str = Field(min_length=1, max_length=150)
    name_en: str = Field(min_length=1, max_length=150)
    sort_order: int = 0


class SubcategoryUpdate(BaseModel):
    name_tr: str | None = Field(default=None, min_length=1, max_length=150)
    name_en: str | None = Field(default=None, min_length=1, max_length=150)
    sort_order: int | None = None
    is_active: bool | None = None


# ---- countries ----
class CountryOut(ORMModel):
    iso2: str
    iso3: str | None
    name_tr: str
    name_en: str
    region_id: int | None
    geo_source: str | None


# ---- sources ----
class SourceOut(ORMModel):
    id: uuid.UUID
    slug: str
    name: str
    url: str
    feed_url: str | None
    source_type: SourceType
    country_iso2: str | None
    language: str | None
    access_method: AccessMethod
    connector: str
    fetch_interval_minutes: int
    rate_limit_per_minute: int
    respect_robots: bool
    is_primary_source: bool
    parent_agency: str | None
    reliability_score: float | None
    reliability_notes: dict | None
    license: str | None
    terms_url: str | None
    requires_credentials: bool
    credential_env_var: str | None
    status: SourceStatus
    last_success_at: datetime | None
    last_attempt_at: datetime | None
    last_error: str | None
    document_count: int


class SourceCreate(BaseModel):
    slug: str = Field(pattern=SLUG, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    url: AnyHttpUrl
    feed_url: AnyHttpUrl | None = None
    source_type: SourceType = SourceType.USER_RSS
    country_iso2: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    language: str | None = Field(default=None, max_length=10)
    access_method: AccessMethod = AccessMethod.RSS
    connector: str = Field(default="rss", max_length=60)
    config: dict | None = None
    fetch_interval_minutes: int = Field(default=60, ge=5, le=60 * 24 * 7)
    rate_limit_per_minute: int = Field(default=10, ge=1, le=600)
    is_primary_source: bool = False
    parent_agency: str | None = None
    license: str | None = None
    terms_url: AnyHttpUrl | None = None


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    feed_url: AnyHttpUrl | None = None
    country_iso2: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    language: str | None = Field(default=None, max_length=10)
    config: dict | None = None
    fetch_interval_minutes: int | None = Field(default=None, ge=5, le=60 * 24 * 7)
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=600)
    is_primary_source: bool | None = None
    parent_agency: str | None = None
    license: str | None = None
    terms_url: AnyHttpUrl | None = None
    status: SourceStatus | None = None


class FetchLogOut(ORMModel):
    id: int
    started_at: datetime
    finished_at: datetime | None
    status: str
    http_status: int | None
    items_found: int
    items_new: int
    items_duplicate: int
    error: str | None
