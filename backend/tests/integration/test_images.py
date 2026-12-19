"""Lead images: queued at ingest, downloaded via SafeHttpClient, served same-origin per event."""

import io

import httpx
from PIL import Image
from sqlalchemy import select

from app.core.config import Settings
from app.domain.enums import ImageStatus
from app.ingest.connectors import FetchedItem
from app.ingest.http import InMemoryRateLimiter, SafeHttpClient
from app.models import DocumentImage, EventSource, ProcessedDocument, RawDocument
from app.services import ingest, media
from tests.integration.test_ingest import fake, source  # noqa: F401  (fixtures)
from tests.integration.test_verification import TEXT, _process, _source


def _png(size=(300, 200)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(b, "PNG")
    return b.getvalue()


def _http(routes: dict[str, httpx.Response]) -> SafeHttpClient:
    def handler(req: httpx.Request):
        return routes.get(str(req.url), httpx.Response(404))

    return SafeHttpClient(
        settings=Settings(stratos_mode="online"),
        resolver=lambda h: ["93.184.216.34"],
        rate_limiter=InMemoryRateLimiter(sleep=lambda s: None),
        transport=httpx.MockTransport(handler),
        sleep=lambda s: None,
    )


def test_ingest_queues_images_and_backfills_known_items(db, source, fake):  # noqa: F811
    fake.items = [FetchedItem(url="https://news.test/img1", title="A", content="a")]
    ingest.fetch_source(db, source, http=None)
    doc = db.scalar(select(RawDocument).where(RawDocument.url_normalized == "https://news.test/img1"))
    assert db.get(DocumentImage, doc.id) is None
    fake.items = [
        FetchedItem(
            url="https://news.test/img1", title="A", content="a", metadata={"image_url": "https://cdn.test/1.png"}
        )
    ]
    ingest.fetch_source(db, source, http=None, force=True)
    img = db.get(DocumentImage, doc.id)
    assert img.status == ImageStatus.PENDING and img.source_url == "https://cdn.test/1.png"
    assert doc.raw_metadata.get("image_url") is None  # raw document untouched


def test_fetch_pending_outcomes(db, monkeypatch):
    src = _source(db, "img_src")
    docs = []
    for i in range(4):
        r = RawDocument(source_id=src.id, url=f"https://i.test/{i}", url_normalized=f"https://i.test/{i}", title="t")
        db.add(r)
        docs.append(r)
    db.flush()
    urls = [
        "https://cdn.test/ok.png",
        "https://cdn.test/page.html",
        "https://cdn.test/gone.png",
        "https://blocked.test/x.png",
    ]
    for d, u in zip(docs, urls, strict=True):
        db.add(DocumentImage(raw_document_id=d.id, source_url=u))
    db.flush()
    routes = {
        "https://cdn.test/robots.txt": httpx.Response(404),
        "https://blocked.test/robots.txt": httpx.Response(200, text="User-agent: *\nDisallow: /\n"),
        urls[0]: httpx.Response(200, content=_png(), headers={"content-type": "image/png"}),
        urls[1]: httpx.Response(200, text="<html>", headers={"content-type": "text/html"}),
    }
    monkeypatch.setattr(media, "get_settings", lambda: Settings(stratos_mode="online"))
    counts = media.fetch_pending(db, _http(routes), batch=10)
    status = {d.id: db.get(DocumentImage, d.id) for d in docs}
    assert [status[d.id].status for d in docs] == [
        ImageStatus.OK,
        ImageStatus.REJECTED,
        ImageStatus.REJECTED,
        ImageStatus.BLOCKED,
    ]
    assert counts["ok"] == 1 and status[docs[0].id].data[8:12] == b"WEBP"
    # offline: nothing is attempted
    monkeypatch.setattr(media, "get_settings", lambda: Settings(stratos_mode="offline"))
    assert sum(media.fetch_pending(db, _http(routes)).values()) == 0


def test_event_image_endpoint(db, client, viewer_headers):
    a = _source(db, "img_ev")
    res = _process(db, a, TEXT, "https://img-ev.test/1")
    raw_id = db.scalar(
        select(ProcessedDocument.raw_document_id)
        .join(EventSource, EventSource.processed_document_id == ProcessedDocument.id)
        .where(EventSource.event_id == res.event_id)
    )
    data = media.reencode(_png()).data
    db.add(
        DocumentImage(
            raw_document_id=raw_id, source_url="https://cdn.test/a.png", status=ImageStatus.OK, data=data, sha256="x"
        )
    )
    db.flush()
    url = f"/api/v1/events/{res.event_id}/images/{raw_id}"
    assert client.get(url).status_code == 401
    r = client.get(url, headers=viewer_headers)
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp" and r.content == data
    assert "private" in r.headers["cache-control"]
    other = _process(
        db,
        _source(db, "img_ev2"),
        TEXT.replace("Rome", "Paris").replace("15 December", "1 March"),
        "https://img-ev.test/2",
    )
    if other.event_id != res.event_id:
        assert client.get(f"/api/v1/events/{other.event_id}/images/{raw_id}", headers=viewer_headers).status_code == 404
    detail = client.get(f"/api/v1/events/{res.event_id}", headers=viewer_headers).json()
    assert detail["image_document_id"] == str(raw_id)
    ev = client.get(f"/api/v1/events/{res.event_id}/evidence", headers=viewer_headers).json()
    assert str(raw_id) in {d["image_document_id"] for d in ev["documents"]}
    page = client.get("/api/v1/events?page_size=100", headers=viewer_headers).json()
    assert any(i["image_document_id"] == str(raw_id) for i in page["items"])


def test_page_images_only_for_opted_in_event_reports(db, monkeypatch):
    aa = _source(db, "aa_like")
    aa.config = {"page_image": True}
    plain = _source(db, "plain_src")
    linked = _process(db, aa, TEXT, "https://aa-like.test/news/1")
    _process(db, plain, TEXT.replace("Rome", "Oslo"), "https://plain.test/1")
    refused = _process(db, aa, TEXT.replace("15 December 2026", "2 March 2025"), "https://aa-like.test/news/2")
    unlinked = RawDocument(
        source_id=aa.id, url="https://aa-like.test/news/3", url_normalized="https://aa-like.test/news/3"
    )
    db.add(unlinked)
    db.flush()
    page = '<html><head><meta property="og:image" content="/img/lead.jpg"></head></html>'
    calls: list[str] = []

    def handler(req: httpx.Request):
        calls.append(str(req.url))
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if str(req.url) == "https://aa-like.test/news/1":
            return httpx.Response(200, text=page, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(403)

    http = SafeHttpClient(
        settings=Settings(stratos_mode="online"),
        resolver=lambda h: ["93.184.216.34"],
        rate_limiter=InMemoryRateLimiter(sleep=lambda s: None),
        transport=httpx.MockTransport(handler),
        sleep=lambda s: None,
    )
    monkeypatch.setattr(media, "get_settings", lambda: Settings(stratos_mode="online"))
    counts = media.discover_page_images(db, http, batch=50)
    assert counts["queued"] == 1 and counts["blocked"] >= 1

    def raw_of(res):
        import uuid

        return uuid.UUID(res.raw_document_id)

    ok = db.get(DocumentImage, raw_of(linked))
    assert ok.status == ImageStatus.PENDING and ok.source_url == "https://aa-like.test/img/lead.jpg"
    no = db.get(DocumentImage, raw_of(refused))
    assert no.status == ImageStatus.REJECTED and no.error == "page: HTTP 403"
    assert db.get(DocumentImage, unlinked.id) is None  # not part of any event -> no request
    assert not any("plain.test" in c for c in calls)  # source not opted in
    before = len(calls)
    media.discover_page_images(db, http, batch=50)
    assert len(calls) == before  # refused pages are not asked again


def test_seed_adds_new_config_keys_without_overwriting(db):
    from app.models import Source
    from seeds.run import seed_sources

    seed_sources(db)
    db.flush()
    aa = db.scalar(select(Source).where(Source.slug == "aa_tr"))
    assert aa.config["page_image"] is True
    aa.config = {"page_image": False, "max_items": 50}  # admin decision
    db.flush()
    seed_sources(db)
    db.flush()
    assert aa.config == {"page_image": False, "max_items": 50}
    rand = db.scalar(select(Source).where(Source.slug == "rand_news"))
    assert not (rand.config or {}).get("page_image")  # RAND pages answer 403 to automated clients
