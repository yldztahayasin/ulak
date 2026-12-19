"""Video reports: detection in feeds and article pages, DVIDS search parsing, credential redaction."""

import json
import logging
from datetime import UTC, datetime

import httpx
import pytest

from app.core.config import Settings
from app.ingest.connectors import ConnectorConfigError, SourceSpec, dvids
from app.ingest.connectors.rss import parse_feed, video_info
from app.ingest.http import InMemoryRateLimiter, SafeHttpClient, redact_url
from app.services.media import page_video

LINK = "https://news.test/world/item-1"


def _rss(item_xml: str) -> bytes:
    return f"""<?xml version="1.0"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel><title>T</title>
<item><title>A</title><link>{LINK}</link>{item_xml}</item></channel></rss>""".encode()


def _video(item_xml: str):
    items, _ = parse_feed(_rss(item_xml), "https://news.test/feed")
    return items[0].metadata["video"]


def test_media_content_video():
    v = _video('<media:content url="https://cdn.test/v.mp4" type="video/mp4" medium="video" duration="95"/>')
    assert v["detected_by"] == "media_content" and v["url"] == LINK and v["duration_seconds"] == 95


def test_media_content_image_is_not_a_video():
    assert _video('<media:content url="https://cdn.test/a.jpg" type="image/jpeg" medium="image"/>') is None


def test_video_enclosure():
    v = _video('<enclosure url="https://cdn.test/v.mp4" type="video/mp4" length="100"/>')
    assert v["detected_by"] == "enclosure" and v["mime"] == "video/mp4"


def test_youtube_embed_in_description_becomes_watch_link():
    body = '&lt;p&gt;x&lt;/p&gt;&lt;iframe src="https://www.youtube-nocookie.com/embed/AbCdEfGhIj0"&gt;&lt;/iframe&gt;'
    v = _video(f"<description>{body}</description>")
    assert v == {"url": "https://www.youtube.com/watch?v=AbCdEfGhIj0", "detected_by": "embed", "provider": "youtube"}


def test_vimeo_and_video_tag():
    v = _video('<description>&lt;iframe src="https://player.vimeo.com/video/12345"&gt;</description>')
    assert v["url"] == "https://vimeo.com/12345" and v["provider"] == "vimeo"
    v = _video('<description>&lt;video src="/media/clip.mp4"&gt;&lt;/video&gt;</description>')
    assert v["detected_by"] == "embed" and v["url"] == LINK


def test_url_path_heuristic():
    class E(dict):
        pass

    assert video_info(E(), "https://site.test/video/2026/12/17/clip")["detected_by"] == "url_path"
    assert video_info(E(), "https://site.test/tr/videolar/abc")["detected_by"] == "url_path"
    assert video_info(E(), "https://site.test/news/videogame-review") is None
    assert video_info(E(), "https://site.test/world/video-killed-radio") is None


def test_plain_item_has_no_video():
    assert _video("<description>plain text</description>") is None


def test_page_video_meta():
    page = '<meta property="og:video" content="https://www.youtube.com/embed/AbCdEfGhIj0">'
    assert page_video(page, LINK) == {
        "url": "https://www.youtube.com/watch?v=AbCdEfGhIj0",
        "detected_by": "og_video",
        "provider": "youtube",
    }
    page = '<meta name="twitter:player" content="/player/77">'
    assert page_video(page, LINK)["url"] == LINK  # publisher player: the article page is the watch link
    assert page_video("<meta property='og:image' content='/a.jpg'>", LINK) is None


# ---------------------------------------------------------------- DVIDS

SAMPLE = {
    "page_info": {"total_results": 2, "results_per_page": 2},
    "results": [
        {
            "id": "video:999001",
            "type": "video",
            "title": "Live-fire exercise",
            "short_description": "Soldiers conduct a live-fire exercise.",
            "keywords": "live fire, artillery , ",
            "credit": "Sgt. Jane Doe",
            "unit_name": "1st Example Battalion",
            "city": "Example Range",
            "country": "Poland",
            "branch": "Army",
            "category": "B-Roll",
            "duration": 75,
            "date": "2026-12-15T00:00:00Z",
            "date_published": "2026-12-16T10:00:00Z",
            "thumbnail": "https://d1ldvf68ux039x.cloudfront.net/thumbs/frames/video/1/999001/960w_q95.jpg",
            "url": "https://www.dvidshub.net/video/999001/live-fire-exercise",
        },
        {"id": "news:1", "type": "news", "title": "x", "url": "https://www.dvidshub.net/news/1/x"},
        {"id": "video:2", "title": "foreign url", "url": "https://evil.test/video/2"},
    ],
}


def test_parse_search_keeps_no_unit_location_or_person():
    items = dvids.parse_search(SAMPLE)
    assert len(items) == 2  # foreign URL dropped
    it = items[0]
    assert it.external_id == "video:999001" and it.published_at == datetime(2026, 12, 16, 10, tzinfo=UTC)
    assert it.metadata["tags"] == ["live fire", "artillery"]
    assert it.metadata["video"]["credit"] == "DVIDS · Army" and it.metadata["video"]["duration_seconds"] == 75
    assert it.metadata["image_url"].startswith("https://d1ldvf68ux039x.cloudfront.net/")
    blob = json.dumps({"c": it.content, "m": it.metadata, "a": it.author})
    for leaked in ("Jane Doe", "Example Battalion", "Example Range"):
        assert leaked not in blob
    assert "Country: Poland" in it.content
    assert items[1].metadata["video"] is None  # news asset: no video


def test_parse_search_error_payload():
    with pytest.raises(ConnectorConfigError):
        dvids.parse_search({"errors": ["Bad Request - No API key was provided"]})


def test_search_params():
    p = dvids.search_params({"categories": ["Combat Operations"]}, "key-1", datetime(2026, 12, 17, tzinfo=UTC))
    d = dict(p)
    assert d["type"] == "video" and d["from_publishdate"] == "2026-12-14T00:00:00Z" and d["max_results"] == "50"
    assert ("category[]", "Combat Operations") in p and ("categories_exclude[]", "PSA") in p


def _client(handler):
    return SafeHttpClient(
        settings=Settings(stratos_mode="online"),
        resolver=lambda h: ["93.184.216.34"],
        rate_limiter=InMemoryRateLimiter(sleep=lambda s: None),
        transport=httpx.MockTransport(handler),
        sleep=lambda s: None,
    )


SPEC = SourceSpec("dvids_video", "https://www.dvidshub.net", None, {}, "en", True, 10)


def test_connector_without_key(monkeypatch):
    monkeypatch.delenv("DVIDS_API_KEY", raising=False)
    with pytest.raises(ConnectorConfigError, match="DVIDS_API_KEY"):
        dvids.DVIDSConnector().fetch(SPEC, _client(lambda r: httpx.Response(500)))


def test_connector_fetch_and_key_never_in_errors_or_logs(monkeypatch, caplog):
    monkeypatch.setenv("DVIDS_API_KEY", "key-SECRET123")
    seen = []

    def ok(req):
        seen.append(req.url)
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /api/\n")
        return httpx.Response(200, json=SAMPLE)

    res = dvids.DVIDSConnector().fetch(SPEC, _client(ok))
    assert len(res.items) == 2 and res.details == {"total_results": 2}
    assert seen[-1].params["api_key"] == "key-SECRET123" and seen[-1].params["type"] == "video"
    assert "SECRET" not in json.dumps(res.details)

    def denied(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(403)

    caplog.set_level(logging.INFO)
    with pytest.raises(ConnectorConfigError) as exc:
        dvids.DVIDSConnector().fetch(SPEC, _client(denied))
    assert "SECRET" not in str(exc.value) and "SECRET" not in str(exc.value.__cause__)
    assert "SECRET" not in caplog.text


def test_redact_url():
    assert redact_url("https://a.test/s?q=1&api_key=k-1&token=t") == "https://a.test/s?q=1&api_key=***&token=***"
    assert redact_url("https://a.test/s") == "https://a.test/s"


def test_pick_file_prefers_720p_under_bitrate_cap():
    from app.services.videos import pick_file

    files = [
        {"src": "https://cdn.test/a-300k.mp4", "type": "video/mp4", "height": 274, "size": 18_000_000, "bitrate": 300},
        {"src": "https://cdn.test/a-800k.mp4", "type": "video/mp4", "height": 406, "size": 43_000_000, "bitrate": 800},
        {
            "src": "https://cdn.test/a-1500k.mp4",
            "type": "video/mp4",
            "height": 406,
            "size": 77_000_000,
            "bitrate": 1500,
        },
        {
            "src": "https://cdn.test/a-3000k.mp4",
            "type": "video/mp4",
            "height": 720,
            "size": 152_000_000,
            "bitrate": 3000,
        },
        {"src": "http://cdn.test/plain.mp4", "type": "video/mp4", "height": 720, "size": 10, "bitrate": 900},
        {"src": "https://cdn.test/a.webm", "type": "video/webm", "height": 720, "size": 10, "bitrate": 900},
    ]
    assert pick_file(files, 80 * 1024 * 1024)["src"].endswith("a-1500k.mp4")
    assert pick_file(files, 50 * 1024 * 1024)["src"].endswith("a-800k.mp4")
    assert pick_file(files, 1_000) is None
    assert pick_file([], 10**9) is None


def test_media_token_is_not_an_access_token():
    import jwt

    from app.core.security import create_token, decode_token

    t = create_token("u1", "media", 0, doc="d1")
    assert decode_token(t, "media")["doc"] == "d1"
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(t, "access")
