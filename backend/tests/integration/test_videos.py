"""Video reports: stored at ingest (link + metadata only), filterable per event, withdrawn when DVIDS unpublishes."""

import uuid

import httpx
from sqlalchemy import select

from app.core.config import Settings
from app.domain.enums import ImageStatus, VideoDetection, VideoStatus
from app.ingest.connectors import FetchedItem
from app.ingest.http import InMemoryRateLimiter, SafeHttpClient
from app.models import DocumentImage, DocumentVideo, RawDocument
from app.services import ingest, media
from tests.integration.test_images import _png
from tests.integration.test_ingest import fake, source  # noqa: F401  (fixtures)
from tests.integration.test_verification import TEXT, _process, _source


def _http(handler) -> SafeHttpClient:
    return SafeHttpClient(
        settings=Settings(stratos_mode="online"),
        resolver=lambda h: ["93.184.216.34"],
        rate_limiter=InMemoryRateLimiter(sleep=lambda s: None),
        transport=httpx.MockTransport(handler),
        sleep=lambda s: None,
    )


def test_ingest_stores_video_and_backfills(db, source, fake):  # noqa: F811
    fake.items = [FetchedItem(url="https://news.test/v1", title="A", content="a")]
    ingest.fetch_source(db, source, http=None)
    doc = db.scalar(select(RawDocument).where(RawDocument.url_normalized == "https://news.test/v1"))
    assert db.get(DocumentVideo, doc.id) is None
    video = {"url": "https://www.youtube.com/watch?v=AbCdEfGhIj0", "detected_by": "embed", "provider": "youtube"}
    fake.items = [FetchedItem(url="https://news.test/v1", title="A", content="a", metadata={"video": video})]
    ingest.fetch_source(db, source, http=None, force=True)
    v = db.get(DocumentVideo, doc.id)
    assert v.detected_by == VideoDetection.EMBED and v.provider == "youtube" and v.status == VideoStatus.ACTIVE
    # first detection wins; a later different detection does not overwrite it
    fake.items = [
        FetchedItem(
            url="https://news.test/v1", metadata={"video": {"url": "https://news.test/v1", "detected_by": "url_path"}}
        )
    ]
    ingest.fetch_source(db, source, http=None, force=True)
    db.refresh(v)
    assert v.detected_by == VideoDetection.EMBED


def _event_with_video(db, slug, url, **video):
    res = _process(db, _source(db, slug), TEXT, url)
    raw_id = uuid.UUID(res.raw_document_id)
    ingest.store_video(db, raw_id, {"url": url, "detected_by": "api", **video})
    db.flush()
    return res, raw_id


def test_has_video_filter_list_and_evidence(db, client, viewer_headers):
    res, raw_id = _event_with_video(db, "vid_src", "https://vid.test/1", provider="dvids", duration_seconds=75)
    other = _process(
        db, _source(db, "novid_src"), TEXT.replace("Rome", "Lima").replace("15 December", "3 April"), "https://n.test/1"
    )
    h = viewer_headers
    only = client.get("/api/v1/events?has_video=true&page_size=100", headers=h).json()
    ids = {i["id"] for i in only["items"]}
    assert str(res.event_id) in ids
    if other.event_id != res.event_id:
        assert str(other.event_id) not in ids
        without = client.get("/api/v1/events?has_video=false&page_size=100", headers=h).json()
        assert str(other.event_id) in {i["id"] for i in without["items"]}
    item = next(i for i in only["items"] if i["id"] == str(res.event_id))
    assert item["has_video"] is True
    assert client.get(f"/api/v1/events/{res.event_id}", headers=h).json()["has_video"] is True
    ev = client.get(f"/api/v1/events/{res.event_id}/evidence", headers=h).json()
    vids = [d["video"] for d in ev["documents"] if d["video"]]
    assert vids and vids[0]["url"] == "https://vid.test/1" and vids[0]["duration_seconds"] == 75
    # the map and timeline share the same filter
    kpi = client.get("/api/v1/stats/kpi?has_video=true", headers=h)
    assert kpi.status_code == 200


def test_recheck_dvids_removes_unpublished_assets(db, monkeypatch):
    monkeypatch.setenv("DVIDS_API_KEY", "key-SECRET")
    monkeypatch.setattr(media, "get_settings", lambda: Settings(stratos_mode="online"))
    keep, keep_raw = _event_with_video(
        db, "dv_keep", "https://www.dvidshub.net/video/1/a", provider="dvids", external_id="video:1"
    )
    gone, gone_raw = _event_with_video(
        db, "dv_gone", "https://www.dvidshub.net/video/2/b", provider="dvids", external_id="video:2"
    )
    db.add(
        DocumentImage(
            raw_document_id=gone_raw,
            source_url="https://cdn.test/t.jpg",
            status=ImageStatus.OK,
            data=media.reencode(_png()).data,
            sha256="x",
        )
    )
    db.flush()
    asked = []

    def handler(req: httpx.Request):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /api/\n")
        asked.append((req.url.path, req.url.params.get("id")))
        if req.url.path == "/asset" and req.url.params["id"] == "video:2":
            return httpx.Response(403, json={"errors": ["asset is not currently published"]})
        return httpx.Response(200, json={"results": {"id": req.url.params.get("id")}})

    counts = media.recheck_dvids(db, _http(handler))
    assert counts["removed"] == 1 and counts["ok"] >= 1
    assert db.get(DocumentVideo, gone_raw).status == VideoStatus.REMOVED
    img = db.get(DocumentImage, gone_raw)
    assert img.data is None and img.status == ImageStatus.REJECTED
    assert db.get(DocumentVideo, keep_raw).status == VideoStatus.ACTIVE
    assert ("/search", None) in asked  # a 403 is trusted only after the key was shown to work
    # checked recently -> not asked again
    asked.clear()
    media.recheck_dvids(db, _http(handler))
    assert ("/asset", "video:1") not in asked


def test_recheck_dvids_bad_key_changes_nothing(db, monkeypatch):
    monkeypatch.setenv("DVIDS_API_KEY", "key-WRONG")
    monkeypatch.setattr(media, "get_settings", lambda: Settings(stratos_mode="online"))
    _, raw = _event_with_video(
        db, "dv_bad", "https://www.dvidshub.net/video/3/c", provider="dvids", external_id="video:3"
    )

    def handler(req: httpx.Request):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(403)

    counts = media.recheck_dvids(db, _http(handler))
    assert counts["removed"] == 0
    assert db.get(DocumentVideo, raw).status == VideoStatus.ACTIVE


def test_removed_video_has_no_link(db, client, viewer_headers):
    res, raw = _event_with_video(db, "dv_rm", "https://www.dvidshub.net/video/4/d", provider="dvids")
    db.get(DocumentVideo, raw).status = VideoStatus.REMOVED
    db.flush()
    ev = client.get(f"/api/v1/events/{res.event_id}/evidence", headers=viewer_headers).json()
    v = next(d["video"] for d in ev["documents"] if d["video"])
    assert v["status"] == "removed" and v["url"] is None
    only = client.get("/api/v1/events?has_video=true&page_size=100", headers=viewer_headers).json()
    assert str(res.event_id) not in {i["id"] for i in only["items"]}


# ---------------------------------------------------------------- playback


def _local_settings(tmp_path, **kw):
    return Settings(stratos_mode="online", media_video_dir=str(tmp_path), **kw)


MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2000


def test_fetch_local_copies_event_linked_dvids_video(db, monkeypatch, tmp_path):
    from app.domain.enums import LocalVideoStatus
    from app.services import videos

    monkeypatch.setenv("DVIDS_API_KEY", "key-SECRET")
    monkeypatch.setattr(videos, "get_settings", lambda: _local_settings(tmp_path))
    _, raw = _event_with_video(
        db, "dv_loc", "https://www.dvidshub.net/video/7/x", provider="dvids", external_id="video:7"
    )
    # a DVIDS video whose report is not part of any event is not copied
    loose = RawDocument(url="https://www.dvidshub.net/video/8/y", url_normalized="https://www.dvidshub.net/video/8/y")
    db.add(loose)
    db.flush()
    ingest.store_video(
        db, loose.id, {"url": loose.url, "detected_by": "api", "provider": "dvids", "external_id": "video:8"}
    )
    files = [
        {"src": "https://cdn.test/v7-800k.mp4", "type": "video/mp4", "height": 406, "width": 720, "size": len(MP4)},
    ]

    def handler(req: httpx.Request):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/asset":
            return httpx.Response(200, json={"results": {"id": req.url.params["id"], "files": files}})
        if str(req.url) == "https://cdn.test/v7-800k.mp4":
            return httpx.Response(200, content=MP4, headers={"content-type": "video/mp4"})
        return httpx.Response(404)

    counts = videos.fetch_local(db, _http(handler))
    assert counts["ok"] == 1
    v = db.get(DocumentVideo, raw)
    assert v.local_status == LocalVideoStatus.OK and v.local_size == len(MP4) and v.local_height == 406
    assert (tmp_path / f"{raw}.mp4").read_bytes() == MP4
    assert db.get(DocumentVideo, loose.id).local_status is None
    assert not list(tmp_path.glob("*.part"))


def test_fetch_local_rejects_non_mp4_and_evicts_oldest(db, monkeypatch, tmp_path):
    from app.domain.enums import LocalVideoStatus
    from app.services import videos

    monkeypatch.setenv("DVIDS_API_KEY", "key-SECRET")
    monkeypatch.setattr(
        videos, "get_settings", lambda: _local_settings(tmp_path, media_video_max_total_gb=3000 / 1024**3)
    )
    _, old = _event_with_video(
        db, "dv_old", "https://www.dvidshub.net/video/9/a", provider="dvids", external_id="video:9"
    )
    v_old = db.get(DocumentVideo, old)
    (tmp_path / f"{old}.mp4").write_bytes(MP4)
    v_old.local_status, v_old.local_size = LocalVideoStatus.OK, len(MP4)
    _, new = _event_with_video(
        db, "dv_new", "https://www.dvidshub.net/video/10/b", provider="dvids", external_id="video:10"
    )
    _, bad = _event_with_video(
        db, "dv_bad2", "https://www.dvidshub.net/video/11/c", provider="dvids", external_id="video:11"
    )
    db.flush()

    def handler(req: httpx.Request):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/asset":
            vid = req.url.params["id"]
            return httpx.Response(
                200,
                json={
                    "results": {
                        "files": [{"src": f"https://cdn.test/{vid}.mp4", "type": "video/mp4", "size": len(MP4)}]
                    }
                },
            )
        if "video:11" in str(req.url) or "video%3A11" in str(req.url):
            return httpx.Response(200, content=b"<html>not a video</html>" + b"x" * 100)
        return httpx.Response(200, content=MP4)

    videos.fetch_local(db, _http(handler), batch=10)
    assert db.get(DocumentVideo, new).local_status == LocalVideoStatus.OK
    assert db.get(DocumentVideo, bad).local_status == LocalVideoStatus.REJECTED
    assert not (tmp_path / f"{bad}.mp4").exists()
    db.refresh(v_old)
    assert v_old.local_status == LocalVideoStatus.EVICTED and not (tmp_path / f"{old}.mp4").exists()


def test_play_local_video_with_media_token(db, client, viewer_headers, monkeypatch, tmp_path):
    from app.domain.enums import LocalVideoStatus
    from app.services import videos

    monkeypatch.setattr(videos, "get_settings", lambda: _local_settings(tmp_path))
    res, raw = _event_with_video(db, "dv_play", "https://www.dvidshub.net/video/12/d", provider="dvids")
    v = db.get(DocumentVideo, raw)
    v.local_status, v.local_size, v.local_height = LocalVideoStatus.OK, len(MP4), 406
    (tmp_path / f"{raw}.mp4").write_bytes(MP4)
    db.flush()
    ev = client.get(f"/api/v1/events/{res.event_id}/evidence", headers=viewer_headers).json()
    vid = next(d["video"] for d in ev["documents"] if d["video"])
    assert vid["local"]["height"] == 406 and vid["embed"] is None
    play = f"/api/v1/events/{res.event_id}/videos/{raw}/play"
    assert client.get(play).status_code == 401
    url = client.get(play, headers=viewer_headers).json()["url"]
    assert url.startswith(f"/api/v1/media/videos/{raw}?token=")
    r = client.get(url)  # no Authorization header: the <video> element cannot send one
    assert r.status_code == 200 and r.content == MP4 and r.headers["content-type"] == "video/mp4"
    part = client.get(url, headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == MP4[:10]
    assert client.get(f"/api/v1/media/videos/{raw}?token=bogus").status_code == 401
    # a token for one file does not open another
    other = uuid.uuid4()
    assert client.get(url.replace(str(raw), str(other))).status_code == 401
    # an access token is not a media token
    access = viewer_headers["Authorization"].split()[1]
    assert client.get(f"/api/v1/media/videos/{raw}?token={access}").status_code == 401
    # withdrawn at the source -> gone
    v.status = VideoStatus.REMOVED
    db.flush()
    assert client.get(url).status_code == 404


def test_embed_ids_for_youtube_and_vimeo_only(db, client, viewer_headers):
    res, _ = _event_with_video(
        db, "yt_src", "https://www.youtube.com/watch?v=AbCdEfGhIj0", provider="youtube", detected_by="embed"
    )
    ev = client.get(f"/api/v1/events/{res.event_id}/evidence", headers=viewer_headers).json()
    vid = next(d["video"] for d in ev["documents"] if d["video"])
    assert vid["embed"] == {"provider": "youtube", "id": "AbCdEfGhIj0"} and vid["local"] is None
    res2, _ = _event_with_video(db, "pub_src", "https://pub.test/video/1", provider=None, detected_by="url_path")
    ev2 = client.get(f"/api/v1/events/{res2.event_id}/evidence", headers=viewer_headers).json()
    pub = [d["video"] for d in ev2["documents"] if d["video"] and d["video"]["url"] == "https://pub.test/video/1"]
    assert pub and pub[0]["embed"] is None


def test_recheck_removal_deletes_local_copy(db, monkeypatch, tmp_path):
    from app.domain.enums import LocalVideoStatus
    from app.services import videos

    monkeypatch.setenv("DVIDS_API_KEY", "key-SECRET")
    monkeypatch.setattr(media, "get_settings", lambda: Settings(stratos_mode="online"))
    monkeypatch.setattr(videos, "get_settings", lambda: _local_settings(tmp_path))
    _, raw = _event_with_video(
        db, "dv_rm2", "https://www.dvidshub.net/video/13/e", provider="dvids", external_id="video:13"
    )
    v = db.get(DocumentVideo, raw)
    v.local_status = LocalVideoStatus.OK
    (tmp_path / f"{raw}.mp4").write_bytes(MP4)
    db.flush()

    def handler(req: httpx.Request):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/asset":
            return httpx.Response(404)
        return httpx.Response(200, json={"results": []})

    media.recheck_dvids(db, _http(handler))
    assert v.local_status == LocalVideoStatus.REMOVED and not (tmp_path / f"{raw}.mp4").exists()
