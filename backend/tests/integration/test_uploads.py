"""POST /documents/upload: permissions, storage, duplicates, limits, then the normal AI pipeline."""

import io

from docx import Document
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_token
from app.domain.enums import DataOrigin, ProcessingStatus
from app.models import AuditLog, Event, RawDocument
from app.services import pipeline
from tests.integration.conftest import _user
from tests.integration.test_pipeline import TEXT, _factory, fake_embedder
from tests.unit.test_ai_unit import _x

URL = "/api/v1/documents/upload"


def _hdr(db, email, role):
    u = _user(db, email, role)
    return {"Authorization": f"Bearer {create_token(str(u.id), 'access', u.token_version)}"}


def _docx(text=TEXT) -> bytes:
    d = Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_permissions(client, db, viewer_headers):
    files = {"file": ("a.txt", b"Some text " * 50, "text/plain")}
    assert client.post(URL, files=files).status_code == 401
    assert client.post(URL, files=files, headers=viewer_headers).status_code == 403  # viewer: no upload
    analyst = _hdr(db, "analyst@test.local", "analyst")
    assert client.post(URL, files=files, headers=analyst).status_code == 201


def test_upload_then_pipeline_creates_manual_event(client, db, admin_headers):
    r = client.post(
        URL,
        files={"file": ("../../rapor.docx", _docx(), "application/octet-stream")},  # name/type from client ignored
        data={"title": "Türkiye and Italy sign deal", "language": "EN", "note": "from a briefing"},
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "docx" and body["data_origin"] == "manual" and body["status"] == "pending"
    assert body["url"].startswith("upload:sha256:")
    raw = db.get(RawDocument, body["id"])
    assert raw.raw_metadata["upload"]["filename"] == "rapor.docx"
    assert raw.raw_metadata["upload"]["note"] == "from a briefing" and raw.language_hint == "en"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "document.upload")) is not None

    # the same pending-document query the beat dispatcher uses picks it up
    assert raw.id in pipeline.pending_documents(db, 1000)
    out = pipeline.process_document(
        db, raw.id, providers_factory=_factory(_x().model_dump_json()), embedder=fake_embedder
    )
    ev = db.get(Event, out.event_id)
    assert ev is not None and ev.data_origin == DataOrigin.MANUAL
    db.refresh(raw)
    assert raw.status != ProcessingStatus.PENDING
    # manual documents are listed by origin
    lst = client.get("/api/v1/documents", params={"origin": "manual"}, headers=admin_headers).json()
    assert [i["id"] for i in lst["items"]] == [body["id"]]


def test_duplicate_file_and_url(client, db, admin_headers):
    f = {"file": ("a.txt", ("Report title\n\n" + TEXT).encode(), "text/plain")}
    first = client.post(URL, files=f, headers=admin_headers)
    assert first.status_code == 201
    again = client.post(URL, files=f, headers=admin_headers)
    assert again.status_code == 409 and again.json()["detail"]["existing_id"] == first.json()["id"]

    a = client.post(
        URL,
        files={"file": ("b.txt", b"Other text " * 40, "text/plain")},
        data={"original_url": "https://www.example.org/news/1?utm_source=x"},
        headers=admin_headers,
    )
    assert a.status_code == 201 and a.json()["url"] == "https://www.example.org/news/1?utm_source=x"
    b = client.post(
        URL,
        files={"file": ("c.txt", b"Third text " * 40, "text/plain")},
        data={"original_url": "http://example.org/news/1"},
        headers=admin_headers,
    )
    assert b.status_code == 409  # same normalized URL


def test_rejections(client, db, admin_headers, monkeypatch):
    bad = client.post(
        URL, files={"file": ("x.pdf", b"\x89PNG\r\n\x1a\n\x00\x00", "application/pdf")}, headers=admin_headers
    )
    assert bad.status_code == 422 and "Desteklenmeyen" in bad.json()["detail"]["message"]
    assert (
        client.post(
            URL,
            files={"file": ("a.txt", b"t " * 100, "text/plain")},
            data={"original_url": "javascript:alert(1)"},
            headers=admin_headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            URL, files={"file": ("a.txt", b"t " * 100, "text/plain")}, data={"language": "tur"}, headers=admin_headers
        ).status_code
        == 422
    )
    assert (
        client.post(
            URL,
            files={"file": ("a.txt", b"t " * 100, "text/plain")},
            data={"source_id": "00000000-0000-0000-0000-000000000000"},
            headers=admin_headers,
        ).status_code
        == 404
    )
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 1000)
    big = client.post(URL, files={"file": ("a.txt", b"x" * 5000, "text/plain")}, headers=admin_headers)
    assert big.status_code == 413
    assert db.scalar(select(RawDocument).where(RawDocument.data_origin == DataOrigin.MANUAL)) is None


def test_uploaded_document_joins_the_crawled_event(client, db, admin_headers):
    from app.models import Source
    from app.services import verification
    from tests.integration.test_verification import SECOND, _process, _source

    outlet = _source(db, "upl_outlet")
    first = _process(db, outlet, TEXT, "https://outlet.test/1")
    official = _source(db, "upl_official", primary=True)
    official.url = "https://ministry.test"
    db.flush()
    r = client.post(
        URL,
        files={"file": ("a.txt", SECOND.encode(), "text/plain")},
        data={"title": "Official text of the pact", "original_url": "https://press.ministry.test/pact"},
        headers=admin_headers,
    )
    assert r.status_code == 201 and r.json()["source_id"] == str(official.id)  # recognised by its site
    raw = db.get(RawDocument, r.json()["id"])
    out = pipeline.process_document(
        db, raw.id, providers_factory=_factory(_x().model_dump_json()), embedder=fake_embedder
    )
    assert out.event_id == first.event_id
    ev = db.get(Event, first.event_id)
    db.refresh(ev)
    assert ev.source_count == 2 and ev.data_origin == DataOrigin.REAL

    es = next(s for s in ev.sources if s.source_id == official.id)
    new = verification.split_event(db, ev, [es.id], actor="test")
    assert new.data_origin == DataOrigin.MANUAL and ev.data_origin == DataOrigin.REAL

    # two sources on one host: ambiguous, the uploader has to choose
    db.add(
        Source(
            slug="upl_twin",
            name="Twin",
            url="https://ministry.test/en",
            source_type=official.source_type,
            access_method=official.access_method,
            connector="rss",
        )
    )
    db.flush()
    from app.services.uploads import source_for_url

    assert source_for_url(db, "https://press.ministry.test/x") is None
    assert source_for_url(db, "https://notministry.test/x") is None
