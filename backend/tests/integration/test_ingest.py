from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.domain.enums import FetchStatus, SourceStatus
from app.ingest import connectors
from app.ingest.connectors import ConnectorResult, FetchedItem
from app.ingest.http import HTTPStatusError
from app.models import RawDocument, Source, SourceFetchLog
from app.services import ingest


class FakeConnector:
    key = "fake"

    def __init__(self):
        self.items: list[FetchedItem] = []
        self.error: Exception | None = None

    def fetch(self, source, http):
        if self.error:
            raise self.error
        return ConnectorResult(items=list(self.items), http_status=200)


@pytest.fixture()
def fake(monkeypatch):
    c = FakeConnector()
    monkeypatch.setitem(connectors.REGISTRY, "fake", c)
    return c


@pytest.fixture()
def source(db):
    s = Source(
        slug="fake_src",
        name="Fake",
        url="https://fake.test",
        source_type="news_outlet",
        access_method="rss",
        connector="fake",
        status=SourceStatus.ACTIVE,
        fetch_interval_minutes=30,
    )
    db.add(s)
    db.flush()
    return s


def test_fetch_stores_new_and_skips_duplicates(db, source, fake):
    fake.items = [
        FetchedItem(url="https://www.news.test/a?utm_source=rss", title="A", content="<p>alpha</p>"),
        FetchedItem(url="https://news.test/a", title="A dup in same batch"),
        FetchedItem(url="https://news.test/b", title="B", content="beta"),
        FetchedItem(url="javascript:alert(1)", title="bad"),
    ]
    out = ingest.fetch_source(db, source, http=None)
    assert (out.status, out.items_found, out.items_new, out.items_duplicate) == (FetchStatus.PARTIAL, 4, 2, 1)
    assert source.document_count == 2 and source.last_success_at and source.last_error is None

    fake.items = [FetchedItem(url="http://news.test/b/", title="B again"), FetchedItem(url="https://news.test/c")]
    out = ingest.fetch_source(db, source, http=None)
    assert (out.items_new, out.items_duplicate) == (1, 1)
    docs = db.scalars(select(RawDocument).where(RawDocument.source_id == source.id)).all()
    assert {d.url_normalized for d in docs} == {"https://news.test/a", "https://news.test/b", "https://news.test/c"}
    assert all(d.data_origin.value == "real" and d.status.value == "pending" for d in docs)


def test_same_text_different_url_is_kept_and_flagged(db, source, fake):
    fake.items = [FetchedItem(url="https://agency.test/x", title="Wire story", content="Same text")]
    ingest.fetch_source(db, source, http=None)
    fake.items = [FetchedItem(url="https://outlet.test/y", title="wire story", content="same   TEXT")]
    out = ingest.fetch_source(db, source, http=None)
    assert out.items_new == 1
    doc = db.scalar(select(RawDocument).where(RawDocument.url_normalized == "https://outlet.test/y"))
    assert "content_duplicate_of" in doc.raw_metadata


def test_failures_are_logged_not_raised(db, source, fake):
    fake.error = HTTPStatusError(503, "https://fake.test/feed")
    out = ingest.fetch_source(db, source, http=None)
    assert out.status == FetchStatus.FAILED and out.retryable
    log = db.get(SourceFetchLog, out.log_id)
    assert log.http_status == 503 and "503" in log.error
    assert source.last_error and source.status == SourceStatus.ACTIVE


def test_inactive_source_skipped_unless_forced(db, source, fake):
    source.status = SourceStatus.INACTIVE
    fake.items = [FetchedItem(url="https://news.test/z")]
    assert ingest.fetch_source(db, source, http=None).status == FetchStatus.SKIPPED
    assert ingest.fetch_source(db, source, http=None, force=True).items_new == 1


def test_unknown_connector_recorded(db, source):
    source.connector = "not_built_yet"
    out = ingest.fetch_source(db, source, http=None)
    assert out.status == FetchStatus.FAILED and "not implemented" in out.error


def test_due_sources(db, source):
    now = datetime.now(UTC)
    source.last_attempt_at = now - timedelta(minutes=10)
    db.flush()
    assert source not in ingest.due_sources(db, now)
    assert source in ingest.due_sources(db, now + timedelta(minutes=25))


def test_documents_api(client, db, source, fake, admin_headers):
    fake.items = [FetchedItem(url="https://news.test/doc1", title="Savunma haberi", content="<script>x</script>")]
    ingest.fetch_source(db, source, http=None)
    assert client.get("/api/v1/documents").status_code == 401
    page = client.get("/api/v1/documents", params={"source_id": str(source.id)}, headers=admin_headers).json()
    assert page["total"] == 1
    detail = client.get(f"/api/v1/documents/{page['items'][0]['id']}", headers=admin_headers).json()
    assert detail["raw_content"] == "<script>x</script>"  # returned verbatim as data; UI must render as text


def test_seeded_sources_are_consistent(db):
    rows = db.scalars(select(Source)).all()
    assert len(rows) >= 20
    implemented = set(connectors.REGISTRY)
    for s in rows:
        if s.status == SourceStatus.ACTIVE:
            assert s.connector in implemented, s.slug
        if s.requires_credentials:
            assert s.credential_env_var and s.status != SourceStatus.ACTIVE
