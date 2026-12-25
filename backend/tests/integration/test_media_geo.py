"""Phase 3: image -> place-name suggestions (fake local vision model), screening, analyst approval."""

import hashlib
import io
import json
import re
import uuid

from PIL import Image
from sqlalchemy import select

from app.ai.providers import LLMResponse, ModelConfig
from app.api.v1.media_geo import get_enqueue
from app.domain.enums import GeocodeStatus, ImageStatus, LocationPrecision, LocationRole, MediaGeoStatus
from app.main import app
from app.models import DocumentImage, Event, EventLocation, EventSource, MediaGeoAnalysis, ProcessedDocument
from app.services import geocoding, media_geo
from tests.integration.test_verification import TEXT, _process, _source
from tests.unit.test_ai_unit import _x

COORD_KEY = re.compile(r'"(lat|lon|latitude|longitude|coordinates)"')


class FakeVision:
    def __init__(self, payload):
        self.config = ModelConfig("ollama", "fake-vl")
        self.payload = payload
        self.seen_images = 0

    def chat(self, messages, json_schema=None):
        self.seen_images += sum(len(m.images or []) for m in messages)
        text = self.payload if isinstance(self.payload, str) else json.dumps(self.payload)
        return LLMResponse(text=text, model="ollama:fake-vl", latency_ms=5)


def _result(flags=None, texts=("ROMA TERMINI",), cands=None):
    if cands is None:
        cands = [{"name": "Rome", "country_iso2": "IT", "basis": "visible_text", "evidence": "Roma Termini"}]
    f = {
        "military_forces_or_equipment": False,
        "launch_or_firing": False,
        "military_facility": False,
        "identifiable_people": False,
        "content_context": "civilian",
        "classification_uncertain": False,
        "classification_confidence": 0.9,
        "classification_reason": "reason text near Roma Termini",
        **(flags or {}),
    }
    return {
        "content": f,
        "visible_text": list(texts),
        "scene": "A railway station entrance with a crowd.",
        "analysis_summary": "A busy station entrance.",
        "headline_consistency": "insufficient_evidence",
        "consistency_reason": "The headline is not about a station.",
        "candidates": [{"confidence": 0.5, **c} for c in cands],
    }


def _event_with_image(db, slug, category="defense_agreements", sub="defense_agreements.bilateral"):
    x = _x(category=category, subcategory=sub, locations=[])
    out = _process(db, _source(db, slug), TEXT, f"https://mg.test/{slug}", x=x)
    raw_id = db.scalar(
        select(ProcessedDocument.raw_document_id)
        .join(EventSource, EventSource.processed_document_id == ProcessedDocument.id)
        .where(EventSource.event_id == out.event_id)
    )
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (120, 80, 40)).save(buf, "WEBP")
    data = buf.getvalue()
    db.add(
        DocumentImage(
            raw_document_id=raw_id,
            source_url=f"https://mg.test/{slug}.jpg",
            status=ImageStatus.OK,
            mime="image/webp",
            width=64,
            height=48,
            data=data,
            sha256=hashlib.sha256(data).hexdigest(),
        )
    )
    db.flush()
    return out.event_id, raw_id


def _ask(client, headers, event_id, raw_id):
    return client.post(f"/api/v1/events/{event_id}/media-geo/{raw_id}", headers=headers)


def test_suggest_then_approve_creates_gazetteer_location(db, client, admin_headers, viewer_headers, gazetteer):  # noqa: F811
    queued: list = []
    app.dependency_overrides[get_enqueue] = lambda: queued.append
    try:
        event_id, raw_id = _event_with_image(db, "mg_a")
        assert _ask(client, viewer_headers, event_id, raw_id).status_code == 403  # viewers only read
        r = _ask(client, admin_headers, event_id, raw_id)
        assert r.status_code == 202 and r.json()["status"] == "pending"
        assert _ask(client, admin_headers, event_id, raw_id).status_code == 409  # already queued
        assert _ask(client, admin_headers, event_id, uuid.uuid4()).status_code == 404
    finally:
        app.dependency_overrides.pop(get_enqueue, None)
    (aid,) = queued
    fake = FakeVision(_result())
    a = media_geo.run(db, aid, provider=fake)
    assert fake.seen_images == 1 and a.status == MediaGeoStatus.DONE
    listing = client.get(f"/api/v1/events/{event_id}/media-geo", headers=viewer_headers)
    (c,) = listing.json()["images"][0]["analyses"][0]["candidates"]
    assert c["gazetteer"]["city_point"] == {"lat": 41.8919, "lon": 12.5113}  # the gazetteer's point of Rome
    assert "city_point" not in a.candidates[0]["gazetteer"]  # served only, not stored
    assert c["basis"] == "visible_text" and c["status"] == "resolved" and c["precision"] == "city"
    assert c["gazetteer"]["name"] == "Rome" and c["gazetteer"]["admin2"]["name"] == "Roma"

    assert client.post(f"/api/v1/media-geo/{aid}/approve", json={"index": 0}, headers=viewer_headers).status_code == 403
    r = client.post(f"/api/v1/media-geo/{aid}/approve", json={"index": 0}, headers=admin_headers)
    assert r.status_code == 200 and r.json()["decision"] == "approved"
    loc = db.get(EventLocation, r.json()["location_id"])
    assert loc.role == LocationRole.EVENT_SITE and loc.geocoder == "media_geo+analyst" and loc.geom is not None
    assert loc.geocode_status == GeocodeStatus.RESOLVED and "Roma Termini" in loc.geocode_note
    assert client.post(f"/api/v1/media-geo/{aid}/approve", json={"index": 0}, headers=admin_headers).status_code == 409

    # automatic re-geocoding never overrides the analyst
    geocoding.geocode_event(db, db.get(Event, event_id))
    assert db.get(EventLocation, loc.id).geocoder == "media_geo+analyst"
    views = client.get(f"/api/v1/events/{event_id}/evidence", headers=viewer_headers).json()["locations"]
    assert any(v["name"] == "Rome" and v["role"] == "event_site" for v in views)


def test_city_point_only_with_photo_evidence(db, client, admin_headers, gazetteer):  # noqa: F811
    event_id, raw_id = _event_with_image(db, "mg_point")

    def served(basis, texts=("ROMA TERMINI",)):
        a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
        db.add(a)
        db.flush()
        cand = {"name": "Rome", "country_iso2": "IT", "basis": basis, "evidence": "Roma Termini"}
        media_geo.run(db, a.id, provider=FakeVision(_result(texts=texts, cands=[cand])))
        r = client.get(f"/api/v1/events/{event_id}/media-geo", headers=admin_headers)
        (v,) = [v for v in r.json()["images"][0]["analyses"] if v["id"] == str(a.id)]
        return v["candidates"][0]

    assert "city_point" in served("landmark")["gazetteer"]
    assert "city_point" not in served("article_context")["gazetteer"]
    c = served("visible_text", texts=())
    assert c["basis"] == "unverified" and "city_point" not in c["gazetteer"]


def test_forces_in_photo_not_refused(db, gazetteer):
    event_id, raw_id = _event_with_image(db, "mg_b", category="conflicts", sub="conflicts.historical_regional")
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(a)
    db.flush()
    media_geo.run(db, a.id, provider=FakeVision(_result(flags={"military_forces_or_equipment": True})))
    assert a.status == MediaGeoStatus.DONE
    # adaylar üretilmiş olmalı, reddedilmemiş
    assert a.candidates is not None


def test_military_facility_not_capped(db, client, admin_headers, gazetteer):  # noqa: F811
    event_id, raw_id = _event_with_image(db, "mg_c")
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(a)
    db.flush()
    media_geo.run(db, a.id, provider=FakeVision(_result(flags={"military_facility": True})))
    (c,) = a.candidates
    assert c["precision"] == LocationPrecision.CITY.value and c["gazetteer"]["keep_point"] is True
    r = client.post(f"/api/v1/media-geo/{a.id}/approve", json={"index": 0}, headers=admin_headers)
    loc = db.get(EventLocation, r.json()["location_id"])
    assert loc.geom is not None and loc.precision == LocationPrecision.CITY


def test_unverified_basis_bad_output_and_reject(db, client, admin_headers, gazetteer):  # noqa: F811
    event_id, raw_id = _event_with_image(db, "mg_d")
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(a)
    db.flush()
    cands = [{"name": "Kherson", "country_iso2": "UA", "basis": "visible_text", "evidence": "Kherson"}]
    media_geo.run(db, a.id, provider=FakeVision(_result(texts=("Uscita",), cands=cands)))
    assert a.candidates[0]["basis"] == "unverified"
    assert client.post(f"/api/v1/media-geo/{a.id}/reject", headers=admin_headers).json()["decision"] == "rejected"

    b = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(b)
    db.flush()
    media_geo.run(db, b.id, provider=FakeVision('{"content": "nope"}'))
    assert b.status == MediaGeoStatus.FAILED and b.error


def test_generic_words_country_aliases_and_duplicates(db, gazetteer):  # noqa: F811
    event_id, raw_id = _event_with_image(db, "mg_e")
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(a)
    db.flush()
    cands = [
        {"name": "Airport", "country_iso2": None, "basis": "landmark", "evidence": "runway"},
        {"name": "Turkey", "country_iso2": None, "basis": "landmark", "evidence": "flag"},
        {"name": "Turkey", "country_iso2": None, "basis": "article_context", "evidence": "headline"},
    ]
    media_geo.run(db, a.id, provider=FakeVision(_result(cands=cands)))
    assert [c["name"] for c in a.candidates] == ["Airport", "Turkey"]
    assert a.candidates[0]["status"] == "not_found" and a.candidates[0]["gazetteer"] is None
    assert a.candidates[1]["status"] == "country_only" and a.candidates[1]["gazetteer"] is None


def test_exif_gps_becomes_point_candidate_only_after_screening(
    db, client, admin_headers, viewer_headers, gazetteer, monkeypatch
):  # noqa: F811
    event_id, raw_id = _event_with_image(db, "mg_f")
    db.get(DocumentImage, raw_id).exif = {"has_gps": True, "taken_at": None}
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(a)
    db.flush()
    media_geo.run(db, a.id, provider=FakeVision(_result(cands=[])), gps_reader=lambda d, i: (41.89, 12.51))
    (c,) = a.candidates
    assert c["basis"] == "exif_gps" and c["status"] == "resolved" and c["precision"] == "point"
    assert c["gazetteer"]["kind"] == "exif_point" and c["gazetteer"]["keep_point"] is True
    # before approval only reviewers see the point, also while the event's map points are withheld
    url = f"/api/v1/events/{event_id}/media-geo"
    served = client.get(url, headers=admin_headers).json()["images"][0]["analyses"][0]["candidates"][0]["gazetteer"]
    assert served["camera_point"] == {"lat": 41.89, "lon": 12.51} and "point" not in served
    listing = client.get(url, headers=viewer_headers)
    assert "41.89" not in listing.text and 'point": [' not in listing.text
    with monkeypatch.context() as m:
        m.setattr(geocoding, "point_withheld", lambda d, e: True)  # recent conflict event
        assert "41.89" in client.get(url, headers=admin_headers).text
        assert "41.89" not in client.get(url, headers=viewer_headers).text
    r = client.post(f"/api/v1/media-geo/{a.id}/approve", json={"index": 0}, headers=admin_headers)
    loc = db.get(EventLocation, r.json()["location_id"])
    assert loc.geom is not None and loc.precision == LocationPrecision.POINT and loc.admin2_id is not None

    # launch_or_firing in photo: no longer refused, GPS is read as usual
    b = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(b)
    db.flush()
    media_geo.run(
        db, b.id, provider=FakeVision(_result(flags={"launch_or_firing": True})), gps_reader=lambda d, i: (41.89, 12.51)
    )
    assert b.status == MediaGeoStatus.DONE and b.candidates is not None


def test_exif_gps_military_facility_not_capped(db, gazetteer):  # noqa: F811
    event_id, raw_id = _event_with_image(db, "mg_f2")
    db.get(DocumentImage, raw_id).exif = {"has_gps": True, "taken_at": None}
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(a)
    db.flush()
    vision = FakeVision(_result(cands=[], flags={"military_facility": True}))
    media_geo.run(db, a.id, provider=vision, gps_reader=lambda d, i: (41.89, 12.51))
    (c,) = a.candidates
    assert c["precision"] == "point" and c["gazetteer"]["kind"] == "exif_point" and c["gazetteer"]["keep_point"] is True
    # point stays server-side until approval (API strips it), but it exists in the stored candidate
    assert "41.89" in json.dumps(a.candidates)


def test_analyst_upload_gps_automatic_after_screening(db, client, admin_headers, viewer_headers, gazetteer):  # noqa: F811
    from app.models import AnalystImage
    from tests.unit.test_exif_unit import _jpeg

    event_id, _ = _event_with_image(db, "mg_g")
    original = _jpeg()  # GPS in Rome, Photoshop, 2026-12-10
    queued: list = []
    app.dependency_overrides[get_enqueue] = lambda: queued.append
    try:
        url = f"/api/v1/events/{event_id}/media-geo-uploads"
        files = {"file": ("p.jpg", original, "image/jpeg")}
        assert client.post(url, files=files, headers=viewer_headers).status_code == 403
        bad = client.post(url, files={"file": ("x.jpg", b"not an image", "image/jpeg")}, headers=admin_headers)
        assert bad.status_code == 422
        r = client.post(url, files=files, data={"note": "from a colleague"}, headers=admin_headers)
        assert r.status_code == 202 and r.json()["analyst_image_id"], r.text
    finally:
        app.dependency_overrides.pop(get_enqueue, None)
    (aid,) = queued
    a = db.get(MediaGeoAnalysis, aid)
    ai = db.get(AnalystImage, a.analyst_image_id)
    assert ai.original_data == original  # held until screening is over
    # EXIF extracted on upload, no user step
    listing = client.get(f"/api/v1/events/{event_id}/media-geo", headers=viewer_headers)
    (up,) = listing.json()["uploads"]
    assert up["exif"]["has_gps"] and up["exif"]["edited"] and up["note"] == "from a colleague"
    assert not any(c.get("basis") == "exif_gps" for c in up["analyses"][0]["candidates"] or [])  # not before screening

    media_geo.run(db, aid, provider=FakeVision(_result(cands=[])))
    assert a.status == MediaGeoStatus.DONE
    (c,) = a.candidates
    assert c["basis"] == "exif_gps" and c["precision"] == "point" and c["name"] == "Roma"
    db.refresh(ai)
    assert ai.original_data is None  # screening over: original dropped
    listing = client.get(f"/api/v1/events/{event_id}/media-geo", headers=viewer_headers)
    assert "41.8" not in listing.text
    img = client.get(f"/api/v1/events/{event_id}/media-geo-uploads/{up['id']}", headers=viewer_headers)
    assert img.headers["content-type"] == "image/webp"


def test_analyst_upload_forces_reads_gps(db, client, admin_headers, gazetteer):  # noqa: F811
    from app.models import AnalystImage, User
    from tests.unit.test_exif_unit import _jpeg

    event_id, _ = _event_with_image(db, "mg_h")
    original = _jpeg()
    user = db.scalar(select(User).where(User.email.like("%admin%")).limit(1))
    a = media_geo.upload(db, event_id, original, user)
    media_geo.run(db, a.id, provider=FakeVision(_result(flags={"military_forces_or_equipment": True})))
    assert a.status == MediaGeoStatus.DONE
    assert any(c.get("basis") == "exif_gps" for c in (a.candidates or []))
    ai = db.get(AnalystImage, a.analyst_image_id)
    db.refresh(ai)
    assert ai.original_data is None  # analiz bitti: orijinal silindi


def test_shadow_check_verdicts_without_coordinates(db, client, admin_headers, viewer_headers, gazetteer):  # noqa: F811
    import math
    from datetime import UTC, datetime

    from app.domain.sun import sun_elevation

    event_id, raw_id = _event_with_image(db, "mg_sh")
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(a)
    db.flush()
    media_geo.run(db, a.id, provider=FakeVision(_result()))
    t = datetime(2026, 12, 21, 11, 10, tzinfo=UTC)
    elev = sun_elevation(41.9, 12.5, t)  # Rome around solar noon
    body = {"time_utc": t.isoformat(), "object_height": 1.0, "shadow_length": 1 / math.tan(math.radians(elev))}
    url = f"/api/v1/media-geo/{a.id}/shadow-check"
    assert client.post(url, json=body, headers=viewer_headers).status_code == 403
    r = client.post(url, json=body, headers=admin_headers)
    assert r.status_code == 200, r.text
    assert not COORD_KEY.search(r.text)
    out = r.json()
    assert out["candidates"][0]["verdict"] == "consistent" and out["measured_deg"] == round(elev, 1)
    # a much steeper sun at the same time cannot be Rome in December
    r = client.post(url, json={**body, "shadow_length": 0.2}, headers=admin_headers)
    assert r.json()["candidates"][0]["verdict"] == "inconsistent"
    # naive time rejected; refused analyses are not checked
    assert client.post(url, json={**body, "time_utc": "2026-12-21T11:10:00"}, headers=admin_headers).status_code == 422
    # launch_or_firing no longer refused: shadow-check runs
    b = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(b)
    db.flush()
    media_geo.run(db, b.id, provider=FakeVision(_result(flags={"launch_or_firing": True})))
    assert client.post(f"/api/v1/media-geo/{b.id}/shadow-check", json=body, headers=admin_headers).status_code == 200


def test_headline_echo_does_not_become_visible_text(db, gazetteer):  # noqa: F811
    event_id, raw_id = _event_with_image(db, "mg_echo")
    title = db.scalar(select(ProcessedDocument.title).where(ProcessedDocument.raw_document_id == raw_id))
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(a)
    db.flush()
    cands = [{"name": "Rome", "country_iso2": "IT", "basis": "visible_text", "evidence": title}]
    media_geo.run(db, a.id, provider=FakeVision(_result(texts=(title,), cands=cands)))
    assert a.visible_text == [] and a.candidates[0]["basis"] == "unverified"


def test_country_hints_only_after_screening(db, client, admin_headers, gazetteer):  # noqa: F811
    calls: list[bytes] = []

    def hints(jpeg: bytes):
        calls.append(jpeg)
        return [{"country_iso2": "IT", "score": 0.41}]

    event_id, raw_id = _event_with_image(db, "mg_osv")
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    b = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add_all([a, b])
    db.flush()
    media_geo.run(db, a.id, provider=FakeVision(_result(flags={"military_forces_or_equipment": True})), hints=hints)
    assert a.status == MediaGeoStatus.DONE and a.country_hints == [{"country_iso2": "IT", "score": 0.41}] and calls
    media_geo.run(db, b.id, provider=FakeVision(_result()), hints=hints)
    assert b.country_hints == [{"country_iso2": "IT", "score": 0.41}] and calls[0][:2] == b"\xff\xd8"  # JPEG
    listing = client.get(f"/api/v1/events/{event_id}/media-geo", headers=admin_headers)
    served = [x["country_hints"] for x in listing.json()["images"][0]["analyses"]]
    assert any(served) and not COORD_KEY.search(json.dumps(served))  # a hint is a country, never a coordinate


def test_shadow_check_province_candidate(db, client, admin_headers, gazetteer):  # noqa: F811
    """Province candidates carry a geoBoundaries shapeID as ref (not a numeric id): no 500."""
    from datetime import UTC, datetime

    event_id, raw_id = _event_with_image(db, "mg_sh_adm")
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
    db.add(a)
    db.flush()
    cands = [{"name": "Lazio", "country_iso2": "IT", "basis": "visible_text", "evidence": "REGIONE LAZIO"}]
    media_geo.run(db, a.id, provider=FakeVision(_result(texts=("REGIONE LAZIO",), cands=cands)))
    (c,) = a.candidates
    assert c["status"] == "resolved" and c["gazetteer"]["kind"] != "place" and not str(c["gazetteer"]["ref"]).isdigit()
    body = {"time_utc": datetime(2026, 12, 21, 11, 10, tzinfo=UTC).isoformat(), "object_height": 1, "shadow_length": 2}
    r = client.post(f"/api/v1/media-geo/{a.id}/shadow-check", json=body, headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["candidates"][0]["verdict"] in ("consistent", "inconsistent")


def test_auto_dispatch_once_per_event_and_daily_limit(db, monkeypatch, gazetteer):  # noqa: F811
    event_id, raw_id = _event_with_image(db, "mg_auto")
    queued: list = []
    monkeypatch.setattr(media_geo, "AUTO_DAILY_LIMIT", 0)
    assert media_geo.dispatch_auto(db, queued.append) == 0 and not queued
    monkeypatch.setattr(media_geo, "AUTO_DAILY_LIMIT", 100)
    media_geo.dispatch_auto(db, queued.append)
    (a,) = db.scalars(select(MediaGeoAnalysis).where(MediaGeoAnalysis.event_id == event_id)).all()
    assert a.id in queued and a.raw_document_id == raw_id and a.requested_by is None
    media_geo.dispatch_auto(db, queued.append)
    assert queued.count(a.id) == 1
    media_geo.run(db, a.id, provider=FakeVision(_result()), automatic=True)
    assert a.status == MediaGeoStatus.DONE and a.candidates and a.decision is None
    assert not db.scalars(select(EventLocation).where(EventLocation.event_id == event_id)).all()  # only a suggestion


def test_auto_run_flagged_photos_not_refused(db, gazetteer):  # noqa: F811
    event_id, raw_id = _event_with_image(db, "mg_auto_flags")
    db.get(DocumentImage, raw_id).exif = {"has_gps": True}
    for flag in media_geo.SCREENING_FLAGS:
        a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_id)
        db.add(a)
        db.flush()
        media_geo.run(
            db,
            a.id,
            provider=FakeVision(_result(flags={flag: True})),
            gps_reader=lambda d, i: (41.89, 12.51),
            automatic=True,
        )
        assert a.status == MediaGeoStatus.DONE
        assert a.candidates is not None


def test_auto_suggestions_are_not_scheduled():
    from app.workers.celery_app import celery_app

    assert "stratos.ai.media_geo_auto" not in {e["task"] for e in celery_app.conf.beat_schedule.values()}
