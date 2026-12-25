"""Image location page: private uploads without an event, attached to one before anything reaches the map."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.api.v1.media_geo import get_enqueue
from app.domain.enums import MediaGeoStatus
from app.main import app
from app.models import AnalystImage, Event, EventLocation, MediaGeoAnalysis, User
from app.services import image_geo, media_geo
from tests.integration.test_media_geo import FakeVision, _event_with_image, _result
from tests.unit.test_exif_unit import _jpeg

URL = "/api/v1/image-geo"


@pytest.fixture()
def queued():
    q: list = []
    app.dependency_overrides[get_enqueue] = lambda: q.append
    yield q
    app.dependency_overrides.pop(get_enqueue, None)


def _upload(client, headers):
    r = client.post(URL, files={"file": ("p.jpg", _jpeg(), "image/jpeg")}, data={"note": "n"}, headers=headers)
    assert r.status_code == 202, r.text
    return r.json()["id"]


def test_upload_gps_at_once_then_attach_and_approve(db, client, admin_headers, viewer_headers, gazetteer, queued):  # noqa: F811
    files = {"file": ("p.jpg", _jpeg(), "image/jpeg")}
    assert client.post(URL, files=files, headers=viewer_headers).status_code == 403
    assert client.get(URL, headers=viewer_headers).status_code == 403
    iid = _upload(client, admin_headers)
    (aid,) = queued

    # camera position before the model has run
    body = client.get(URL, headers=admin_headers).json()
    (img,) = [i for i in body["images"] if i["id"] == iid]
    assert img["analyses"][0]["status"] == "pending" and img["exif"]["has_gps"] and body["used_today"] >= 1
    assert round(img["analyses"][0]["candidates"][0]["gazetteer"]["camera_point"]["lat"]) == 42

    a = media_geo.run(db, aid, provider=FakeVision(_result()))
    assert a.status == MediaGeoStatus.DONE and a.event_id is None
    assert [c["basis"] for c in a.candidates] == ["exif_gps", "visible_text"]  # GPS once, not twice
    # nothing reaches the map without an event
    r = client.post(f"/api/v1/media-geo/{aid}/approve", json={"index": 0}, headers=admin_headers)
    assert r.status_code == 409

    event_id, _ = _event_with_image(db, "ig_attach")
    assert (
        client.post(f"{URL}/{iid}/attach", json={"event_id": str(uuid.uuid4())}, headers=admin_headers).status_code
        == 404
    )
    assert (
        client.post(f"{URL}/{iid}/attach", json={"event_id": str(event_id)}, headers=admin_headers).status_code == 200
    )
    assert iid not in client.get(URL, headers=admin_headers).text  # now an event image
    assert client.delete(f"{URL}/{iid}", headers=admin_headers).status_code == 404
    listing = client.get(f"/api/v1/events/{event_id}/media-geo", headers=viewer_headers).json()
    assert [u["id"] for u in listing["uploads"]] == [iid]
    r = client.post(f"/api/v1/media-geo/{aid}/approve", json={"index": 0}, headers=admin_headers)
    assert r.status_code == 200 and db.get(EventLocation, r.json()["location_id"]).event_id == uuid.UUID(str(event_id))


def test_images_are_private_to_the_uploader(db, client, admin_headers, viewer_headers, gazetteer, queued):  # noqa: F811
    iid = _upload(client, admin_headers)
    aid = queued[0]
    media_geo.run(db, aid, provider=FakeVision(_result()))
    other = db.scalar(select(User).where(User.id != db.get(AnalystImage, uuid.UUID(iid)).uploaded_by).limit(1))
    db.get(AnalystImage, uuid.UUID(iid)).uploaded_by = other.id
    db.get(MediaGeoAnalysis, aid).requested_by = other.id
    db.flush()
    event_id, _ = _event_with_image(db, "ig_private")
    assert iid not in client.get(URL, headers=admin_headers).text
    assert client.get(f"{URL}/{iid}/image", headers=admin_headers).status_code == 404
    assert client.post(f"{URL}/{iid}/retry", headers=admin_headers).status_code == 404
    assert (
        client.post(f"{URL}/{iid}/attach", json={"event_id": str(event_id)}, headers=admin_headers).status_code == 404
    )
    assert client.delete(f"{URL}/{iid}", headers=admin_headers).status_code == 404
    # the analysis id is no way around it either
    assert client.post(f"/api/v1/media-geo/{aid}/reject", headers=admin_headers).status_code == 404
    shadow = {"time_utc": "2026-12-21T11:10:00Z", "object_height": 1, "shadow_length": 2}
    assert client.post(f"/api/v1/media-geo/{aid}/shadow-check", json=shadow, headers=admin_headers).status_code == 404


def test_retry_delete_limit_and_purge(db, client, admin_headers, gazetteer, queued, monkeypatch):  # noqa: F811
    iid = _upload(client, admin_headers)
    assert client.get(f"{URL}/{iid}/image", headers=admin_headers).headers["content-type"] == "image/webp"
    assert client.post(f"{URL}/{iid}/retry", headers=admin_headers).status_code == 409  # still pending
    media_geo.run(db, queued[0], provider=FakeVision("not json"))
    assert client.post(f"{URL}/{iid}/retry", headers=admin_headers).status_code == 202
    b = media_geo.run(db, queued[1], provider=FakeVision(_result()))
    assert b.status == MediaGeoStatus.DONE and b.candidates[0]["basis"] == "exif_gps"

    monkeypatch.setattr(image_geo, "DAILY_LIMIT", 2)  # upload + retry
    r = client.post(URL, files={"file": ("p.jpg", _jpeg(), "image/jpeg")}, headers=admin_headers)
    assert r.status_code == 429
    assert client.delete(f"{URL}/{iid}", headers=admin_headers).status_code == 204
    assert db.scalar(select(MediaGeoAnalysis.id).where(MediaGeoAnalysis.analyst_image_id == uuid.UUID(iid))) is None
    r = client.post(URL, files={"file": ("p.jpg", _jpeg(), "image/jpeg")}, headers=admin_headers)
    assert r.status_code == 429  # deleting does not give the slot back
    monkeypatch.undo()

    old, fresh = uuid.UUID(_upload(client, admin_headers)), uuid.UUID(_upload(client, admin_headers))
    attached = uuid.UUID(_upload(client, admin_headers))
    event_id, _ = _event_with_image(db, "ig_purge")
    client.post(f"{URL}/{attached}/attach", json={"event_id": str(event_id)}, headers=admin_headers)
    for i in (old, attached):
        db.get(AnalystImage, i).created_at = datetime.now(UTC) - timedelta(days=image_geo.KEEP_DAYS, hours=1)
    db.flush()
    assert image_geo.purge(db) == 1
    left = set(db.scalars(select(AnalystImage.id).where(AnalystImage.id.in_([old, fresh, attached]))))
    assert left == {fresh, attached} and db.get(Event, event_id) is not None


def test_large_images_are_accepted_up_to_20_mb(client, admin_headers, queued):
    from io import BytesIO

    from PIL import Image

    out = BytesIO()
    Image.effect_noise((2600, 2600), 90).convert("RGB").save(out, "PNG")
    data = out.getvalue()
    assert 5_000_000 < len(data) < 20_000_000
    r = client.post(URL, files={"file": ("big.png", data, "image/png")}, headers=admin_headers)
    assert r.status_code == 202, r.text
    r = client.post(URL, files={"file": ("big.png", b"x" * 20_100_000, "image/png")}, headers=admin_headers)
    assert r.status_code == 413


def test_gps_of_a_photo_above_40_megapixels_is_read():
    """48 and 50 megapixel phones: the limit for downloaded news images must not hide the camera position."""
    from io import BytesIO

    from PIL import Image

    from app.services import media

    src = Image.open(BytesIO(_jpeg()))
    out = BytesIO()
    src.resize((8200, 6100)).save(out, "JPEG", exif=src.getexif())
    assert media.exif_summary(out.getvalue())["has_gps"]
    assert media.reencode(out.getvalue(), media.UPLOAD_MAX_BYTES, media.UPLOAD_MAX_PIXELS).width == media.MAX_SIDE
    with pytest.raises(media.ImageRejected):
        media.reencode(out.getvalue())  # downloaded images keep the lower limit


def test_phone_jpeg_with_extra_frames(db, client, admin_headers, gazetteer, queued):
    """MPO: what some phones save as .jpg. The first frame is the photo; its GPS counts."""
    from io import BytesIO

    from PIL import Image

    first, out = Image.open(BytesIO(_jpeg())), BytesIO()
    extra = Image.new("RGB", (100, 80), (200, 0, 0))
    first.save(out, "MPO", save_all=True, append_images=[extra], exif=first.getexif())
    assert Image.open(BytesIO(out.getvalue())).format == "MPO"
    r = client.post(URL, files={"file": ("phone.jpg", out.getvalue(), "image/jpeg")}, headers=admin_headers)
    assert r.status_code == 202, r.text
    ai = db.get(AnalystImage, uuid.UUID(r.json()["id"]))
    assert (ai.width, ai.height) == (400, 300) and ai.exif["has_gps"]
    (img,) = [i for i in client.get(URL, headers=admin_headers).json()["images"] if i["id"] == str(ai.id)]
    assert img["analyses"][0]["candidates"][0]["gazetteer"]["camera_point"]
