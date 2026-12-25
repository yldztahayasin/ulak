"""Satellite image search of the image location page: private, optional, never touches events."""

import json
import os
import struct
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.api.v1.image_geo import get_satellite_enqueue
from app.core.config import get_settings
from app.ingest.http import TransientFetchError
from app.main import app
from app.models import GeoPlace, SatelliteSearch
from app.services import satellite
from app.services.media_geo import MediaGeoError
from tests.integration.test_image_geo import URL, _upload, queued  # noqa: F401
from tests.unit.test_exif_unit import _jpeg

COG = "https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/33/T/TG/2026/12"
FOOTPRINT = [[12.4, 42.0], [12.5, 42.0], [12.5, 41.9], [12.4, 41.9]]


def _tiff() -> bytes:
    """Classic TIFF directory: 4096x4096 pixels in 1024-pixel tiles of 100,000 bytes, data after the header."""
    offsets = [70_000 + 100_000 * i for i in range(16)]
    entries = [(256, 4096), (257, 4096), (322, 1024), (323, 1024), (324, 1000), (325, 2000)]
    out = bytearray(70_000 + 100_000 * 16)
    struct.pack_into("<2sHIH", out, 0, b"II", 42, 8, len(entries))
    for i, (tag, value) in enumerate(entries):
        struct.pack_into("<HHII", out, 10 + 12 * i, tag, 4, 16 if tag in (324, 325) else 1, value)
    struct.pack_into("<16I", out, 1000, *offsets)
    struct.pack_into("<16I", out, 2000, *[100_000] * 16)
    for i, o in enumerate(offsets):
        out[o : o + 100_000] = bytes([i + 1]) * 100_000
    return bytes(out)


FILE = _tiff()
SCENE = {"id": "SCENE", "url": f"{COG}/x/TCI.tif", "epsg": 32633, "transform": [10, 0, 199980, 0, -10, 4700040]}


def _feature(sid, day, cloud=1, nodata=0, url=None):
    return {
        "id": sid,
        "properties": {
            "datetime": f"{day}T10:00:00Z",
            "eo:cloud_cover": cloud,
            "s2:nodata_pixel_percentage": nodata,
            "proj:code": "EPSG:32633",
        },
        "assets": {
            "visual": {"href": url or f"{COG}/{sid}/TCI.tif", "proj:transform": [10, 0, 199980, 0, -10, 4700040]}
        },
    }


class FakeHttp:
    def __init__(self, features):
        self.features, self.downloads, self.stalls = features, [], 0

    def get(self, url, **kw):
        assert url == satellite.STAC
        return SimpleNamespace(text=json.dumps({"features": self.features}))

    def download(self, url, sink, *, max_bytes, byte_range, **kw):
        self.downloads.append(byte_range)
        if self.stalls:
            self.stalls -= 1
            raise TransientFetchError("stalled")
        sink.write(FILE[byte_range[0] : byte_range[1] + 1])
        return SimpleNamespace(status=206)


@pytest.fixture()
def satloc(monkeypatch, tmp_path):
    s = get_settings()
    monkeypatch.setattr(s, "satloc_url", "http://satloc:8000")
    monkeypatch.setattr(s, "satloc_scenes_dir", str(tmp_path / "scenes"))
    ids: list = []
    app.dependency_overrides[get_satellite_enqueue] = lambda: ids.append
    yield ids
    app.dependency_overrides.pop(get_satellite_enqueue, None)


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _mine(client, headers, iid):
    return next(i for i in client.get(URL, headers=headers).json()["images"] if i["id"] == iid)


def test_region_search(db, client, admin_headers, viewer_headers, gazetteer, queued, satloc, tmp_path):  # noqa: F811
    iid = _upload(client, admin_headers)
    gid, name = db.execute(select(GeoPlace.geonameid, GeoPlace.name).order_by(GeoPlace.population.desc())).first()
    found = client.get(f"{URL}/places", params={"q": name[:4]}, headers=admin_headers).json()["items"]
    assert gid in [p["id"] for p in found]
    assert client.get(f"{URL}/places", params={"q": name}, headers=viewer_headers).status_code == 403
    assert client.post(f"{URL}/{iid}/satellite", json={}, headers=viewer_headers).status_code == 403
    missing = client.post(f"{URL}/{iid}/satellite", json={"geonameid": 1}, headers=admin_headers)
    assert missing.status_code == 404

    r = client.post(f"{URL}/{iid}/satellite", json={"geonameid": gid}, headers=admin_headers)
    assert r.status_code == 202 and r.json()["place"] == name
    again = client.post(f"{URL}/{iid}/satellite", json={"geonameid": gid}, headers=admin_headers)
    assert again.status_code == 409  # one at a time

    def handler(req):
        assert req.url.path == "/region" and req.url.params["scene"].startswith("S2A_NEW_")
        assert float(req.url.params["radius_km"]) == satellite.RADIUS_KM and req.content[:2] == b"\xff\xd8"
        return httpx.Response(200, json={"matches": [{"footprint": FOOTPRINT, "inliers": 80, "agreeing": 2}]})

    http = FakeHttp([_feature("S2A_OLD", "2026-11-01"), _feature("S2A_NEW", "2026-12-12")])
    s = satellite.run(db, satloc[0], http, client=_client(handler))
    assert (s.status, s.scene, s.scene_date) == ("done", "S2A_NEW", date(2026, 12, 12))
    assert [p.suffix for p in (tmp_path / "scenes").iterdir()] == [".tif"]
    v = _mine(client, admin_headers, iid)["satellite"]
    assert v["matches"][0]["footprint"] == FOOTPRINT and v["scene_date"] == "2026-12-12"

    client.delete(f"{URL}/{iid}", headers=admin_headers)
    db.expire_all()
    assert db.scalar(select(SatelliteSearch.id).where(SatelliteSearch.id == satloc[0])) is None


def test_world_search_not_found_and_failure(db, client, admin_headers, queued, satloc):  # noqa: F811
    iid = _upload(client, admin_headers)
    assert client.post(f"{URL}/{iid}/satellite", json={}, headers=admin_headers).status_code == 202
    http = FakeHttp([])

    def nothing(req):
        assert req.url.path == "/world"
        return httpx.Response(200, json={"matches": []})

    assert satellite.run(db, satloc[0], http, client=_client(nothing)).matches == []
    assert not http.downloads  # the archive is local
    assert client.post(f"{URL}/{iid}/satellite", json={}, headers=admin_headers).status_code == 202
    s = satellite.run(db, satloc[1], http, client=_client(lambda r: httpx.Response(503)))
    assert s.status == "failed" and "503" in s.error
    assert _mine(client, admin_headers, iid)["satellite"]["status"] == "failed"  # the newest one


def test_satellite_upload_skips_the_vision_model(db, client, admin_headers, queued, satloc):  # noqa: F811
    files = {"file": ("s.jpg", _jpeg(), "image/jpeg")}
    r = client.post(URL, files=files, data={"kind": "satellite"}, headers=admin_headers)
    assert r.status_code == 202 and queued == []
    iid = r.json()["id"]
    assert _mine(client, admin_headers, iid)["analyses"] == []
    assert client.post(f"{URL}/{iid}/satellite", json={}, headers=admin_headers).status_code == 202
    # wrong choice: it can still be analysed as a photo
    assert client.post(f"{URL}/{iid}/retry", headers=admin_headers).status_code == 202
    assert len(queued) == 1 and len(_mine(client, admin_headers, iid)["analyses"]) == 1
    bad = client.post(URL, files=files, data={"kind": "x"}, headers=admin_headers)
    assert bad.status_code == 422


def test_off_unless_configured(client, admin_headers, queued, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "satloc_url", "")
    iid = _upload(client, admin_headers)
    assert client.get(URL, headers=admin_headers).json()["satellite_enabled"] is False
    assert client.post(f"{URL}/{iid}/satellite", json={}, headers=admin_headers).status_code == 503


def test_scene_choice():
    today = date(2026, 12, 21)
    ok = _feature("S2A_OK", "2026-12-01")
    bad = [
        _feature("S2A_CLOUDY", "2026-12-20", cloud=60),
        _feature("S2A_PARTIAL", "2026-12-19", nodata=40),
        _feature("S2A_ELSEWHERE", "2026-12-18", url="https://example.org/TCI.tif"),
        _feature("../../etc", "2026-12-17"),
    ]
    assert satellite.pick_scene(FakeHttp([*bad, ok]), 41.9, 12.5, today)["id"] == "S2A_OK"
    with pytest.raises(MediaGeoError):
        satellite.pick_scene(FakeHttp(bad), 41.9, 12.5, today)


def test_only_the_tiles_around_the_place_are_downloaded(tmp_path):
    http = FakeHttp([])
    http.stalls = 2  # a stalled connection is tried again
    name = satellite.fetch_scene(http, SCENE, 1500, 1500, 2, tmp_path)  # 201 pixels around tile (1, 1)
    data = (tmp_path / name).read_bytes()
    assert http.downloads[-1] == (570_000, 669_999) and len(http.downloads) == 4
    assert data[:65_536] == FILE[:65_536] and data[570_000:670_000] == bytes([6]) * 100_000
    satellite.fetch_scene(http, SCENE, 1500, 1500, 2, tmp_path)
    assert len(http.downloads) == 4  # reused
    satellite.fetch_scene(http, SCENE, 5, 1020, 2, tmp_path)  # at the edge, across two rows
    assert http.downloads[-2:] == [(70_000, 169_999), (470_000, 569_999)]

    http.stalls = 99
    with pytest.raises(TransientFetchError):
        satellite.fetch_scene(http, SCENE, 9, 9, 2, tmp_path)
    assert len(list(tmp_path.iterdir())) == 2  # no half file left


def test_old_scenes_are_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(satellite, "KEEP_SCENES", 2)
    for i in range(3):
        name = satellite.fetch_scene(FakeHttp([]), SCENE, 100 + i, 100, 1, tmp_path)
        os.utime(tmp_path / name, (1000 + i, 1000 + i))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["SCENE_101_100.tif", "SCENE_102_100.tif"]


def test_bad_footprints_are_dropped():
    far = [[200, 0]] * 4
    rows = [{"footprint": f, "inliers": 50, "agreeing": 1} for f in (FOOTPRINT, far, FOOTPRINT[:3])]
    assert len(satellite._valid(rows)) == 1
