from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from app.ingest.http import SafeHttpClient


@dataclass(frozen=True)
class SourceSpec:
    """What a connector needs to know about a source (decoupled from the ORM)."""

    slug: str
    url: str
    feed_url: str | None
    config: dict[str, Any]
    language: str | None
    respect_robots: bool
    rate_limit_per_minute: int


@dataclass
class FetchedItem:
    url: str
    title: str | None = None
    content: str | None = None  # untrusted; may contain HTML
    content_type: str | None = None
    published_at: datetime | None = None
    author: str | None = None
    external_id: str | None = None
    language_hint: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ConnectorResult:
    items: list[FetchedItem]
    http_status: int | None = None
    details: dict[str, Any] = field(default_factory=dict)


class Connector(Protocol):
    key: str

    def fetch(self, source: SourceSpec, http: SafeHttpClient) -> ConnectorResult: ...


class ConnectorConfigError(Exception):
    pass
