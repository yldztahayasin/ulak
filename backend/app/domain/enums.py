"""Single source of truth for domain enumerations. No framework imports here."""

from enum import StrEnum


class EventStatus(StrEnum):
    ANNOUNCED = "announced"
    PLANNED = "planned"
    SIGNED = "signed"
    ONGOING = "ongoing"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    DISPUTED = "disputed"
    UNKNOWN = "unknown"


class VerificationStatus(StrEnum):
    UNVERIFIED = "unverified"
    SINGLE_SOURCE = "single_source"
    MULTIPLE_SOURCES = "multiple_sources"
    PRIMARY_SOURCE_SUPPORTED = "primary_source_supported"
    HUMAN_REVIEWED = "human_reviewed"
    DISPUTED = "disputed"
    RETRACTED = "retracted"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class DataOrigin(StrEnum):
    """Strict separation of real vs. demo data. Demo is excluded by default everywhere."""

    REAL = "real"
    DEMO = "demo"
    MANUAL = "manual"
    IMPORTED = "imported"


class LocationPrecision(StrEnum):
    """How precisely an event is located. We never fabricate coordinates finer than the source supports."""

    GLOBAL = "global"
    REGION = "region"
    COUNTRY = "country"
    ADMIN1 = "admin1"
    ADMIN2 = "admin2"  # district (geoBoundaries ADM2)
    CITY = "city"  # GeoNames populated place: the place's coordinate, not the exact spot of the event
    POINT = "point"  # exact spot — analyst-confirmed only
    UNKNOWN = "unknown"


# KONUM ROLLERİ (TR): bir yerin olaya göre rolü, neyin saklanabileceğini belirler.
#   event_site      -> olay yeri (vurulan yer, hasar, tatbikat alanı, zirve): tam hassasiyet
#   mentioned       -> haberde geçen yer: tam hassasiyet
#   reported_origin -> "saldırı X'ten yapıldı" iddiası: en fazla ülke/il, koordinat yok
#   force_position  -> birlik/araç/gemi/hava savunması konumu, atış noktası: HİÇ SAKLANMAZ
class LocationRole(StrEnum):
    """What a place is to the event. Limits what may be stored (CLAUDE.md "Kesin sınırlar")."""

    EVENT_SITE = "event_site"  # where it happened: impact/damage site, exercise area, summit venue
    MENTIONED = "mentioned"  # named in the report, not the event's location
    REPORTED_ORIGIN = "reported_origin"  # claimed origin of an attack: country/admin1 only, never coordinates
    FORCE_POSITION = "force_position"  # position of units/vehicles/ships/air defence, launch/firing point: dropped


class GeocodeStatus(StrEnum):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    NOT_FOUND = "not_found"
    COUNTRY_ONLY = "country_only"
    SUBLOCAL = "sublocal"  # neighbourhood/village/facility: below what the gazetteer can place
    PENDING = "pending"  # gazetteer not loaded yet


class GeoScope(StrEnum):
    LOCAL = "local"
    NATIONAL = "national"
    BILATERAL = "bilateral"
    MULTILATERAL = "multilateral"
    REGIONAL = "regional"
    GLOBAL = "global"


class SourceType(StrEnum):
    NEWS_AGENCY = "news_agency"
    NEWS_OUTLET = "news_outlet"
    GOVERNMENT = "government"
    INTERNATIONAL_ORG = "international_org"
    THINK_TANK = "think_tank"
    DATASET = "dataset"
    USER_RSS = "user_rss"
    OTHER = "other"


class AccessMethod(StrEnum):
    REST_API = "rest_api"
    RSS = "rss"
    SCRAPE = "scrape"
    JSON = "json"
    XML = "xml"
    CSV = "csv"
    MANUAL_UPLOAD = "manual_upload"


class SourceStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    MISSING_CREDENTIALS = "missing_credentials"
    ERROR = "error"


class FetchStatus(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"


class ProcessingStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    IRRELEVANT = "irrelevant"
    FAILED = "failed"
    DUPLICATE = "duplicate"
    INSUFFICIENT_TEXT = "insufficient_text"  # e.g. GDELT rows without title/body


class ImageStatus(StrEnum):
    PENDING = "pending"
    OK = "ok"
    FAILED = "failed"  # download / decode error (may be retried later)
    BLOCKED = "blocked"  # robots.txt disallows, or private/blocked address
    REJECTED = "rejected"  # not an image, too large, too small (tracking pixel)


class MediaGeoStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    REFUSED = "refused"  # automatic run on a flagged photo (or before media-geo-v5): nothing kept
    FAILED = "failed"


class MediaGeoDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class VideoStatus(StrEnum):
    ACTIVE = "active"
    REMOVED = "removed"  # withdrawn at the source (e.g. DVIDS unpublished it): link + thumbnail are no longer shown


class LocalVideoStatus(StrEnum):
    """Local copy of a public-domain video (DVIDS), played from our own origin."""

    PENDING = "pending"
    OK = "ok"
    FAILED = "failed"  # transient, retried
    REJECTED = "rejected"  # no suitable file (too large, not MP4) or refused (403, robots)
    EVICTED = "evicted"  # deleted to stay under MEDIA_VIDEO_MAX_TOTAL_GB
    REMOVED = "removed"  # deleted because the source withdrew it


class VideoDetection(StrEnum):
    """How a report was recognised as carrying a video. url_path is a heuristic and labelled as such."""

    MEDIA_CONTENT = "media_content"  # RSS media:content medium=video / type video/*
    ENCLOSURE = "enclosure"  # RSS enclosure type video/*
    MEDIA_PLAYER = "media_player"  # RSS media:player
    EMBED = "embed"  # YouTube/Vimeo iframe or <video> in the item HTML
    OG_VIDEO = "og_video"  # article page declares og:video / twitter:player
    URL_PATH = "url_path"  # article URL lives under a /video/ section (heuristic)
    API = "api"  # media API that only lists videos (DVIDS)


class RelationshipType(StrEnum):
    SAME_EVENT_CANDIDATE = "same_event_candidate"
    FOLLOW_UP = "follow_up"
    RELATED = "related"
    SUPERSEDES = "supersedes"
    SPLIT_FROM = "split_from"
    MERGED_INTO = "merged_into"


class ContradictionStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"
