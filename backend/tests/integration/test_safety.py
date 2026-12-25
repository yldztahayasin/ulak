"""Phase 2 safety: danger areas, gazetteer search, trip check, watch zones (province/district level only)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models import Event, GeoAdminArea, Notification, WatchZone
from app.services import safety
from tests.integration.test_verification import TEXT, _process, _source
from tests.unit.test_ai_unit import _x


def _area(db, name):
    return db.scalar(select(GeoAdminArea.id).where(GeoAdminArea.name == name))


def _event(db, slug, category="conflicts", sub="conflicts.historical_regional", days_ago=2, published_days_ago=1):
    x = _x(
        category=category,
        subcategory=sub,
        locations=[{"name": "Rome", "country_iso2": "IT", "role": "event_site", "evidence": "agreement in Rome"}],
    )
    out = _process(db, _source(db, slug), TEXT, f"https://safety.test/{slug}", x=x)
    ev = db.get(Event, out.event_id)
    ev.event_date = (datetime.now(UTC) - timedelta(days=days_ago)).date()
    ev.published_at = datetime.now(UTC) - timedelta(days=published_days_ago)
    db.flush()
    return ev


def test_danger_layer_counts_safety_events_per_area(db, client, viewer_headers, gazetteer):  # noqa: F811
    ev = _event(db, "s_a")
    _event(db, "s_b", category="defense_agreements", sub="defense_agreements.bilateral")  # not a safety category
    fc = client.get("/api/v1/safety/danger?level=2&days=30", headers=viewer_headers).json()
    (f,) = fc["features"]
    assert f["properties"]["name"] == "Roma" and f["properties"]["events"] == 1
    assert f["properties"]["by_category"] == {"conflicts": 1}
    assert f["geometry"]["type"] in ("Polygon", "MultiPolygon")  # an area, never the event point
    assert "not a probability" in fc["note"]
    lvl1 = client.get("/api/v1/safety/danger?level=1&days=30", headers=viewer_headers).json()
    assert [x["properties"]["name"] for x in lvl1["features"]] == ["Lazio"]
    ev.event_date = (datetime.now(UTC) - timedelta(days=45)).date()
    db.flush()
    assert client.get("/api/v1/safety/danger?level=2&days=30", headers=viewer_headers).json()["features"] == []
    assert client.get("/api/v1/safety/danger?level=3", headers=viewer_headers).status_code == 422


def test_search_places_and_area_aliases(db, client, viewer_headers, gazetteer):  # noqa: F811
    r = client.get("/api/v1/safety/search?q=rom", headers=viewer_headers).json()
    assert [p["country_iso2"] for p in r["places"]][:2] == ["IT", "US"]  # most populous first
    assert r["places"][0]["admin2"]["name"] == "Roma"
    assert any(a["name"] == "Roma" and a["level"] == 2 for a in r["areas"])
    r = client.get("/api/v1/safety/search?q=Latium", headers=viewer_headers).json()  # GeoNames name of "Lazio"
    assert [a["name"] for a in r["areas"]][0] == "Lazio"  # level 1 first
    assert client.get("/api/v1/safety/search?q=r", headers=viewer_headers).status_code == 422


def test_trip_check_summary(db, client, viewer_headers, gazetteer):  # noqa: F811
    ev = _event(db, "s_c")
    lazio = _area(db, "Lazio")
    r = client.get(f"/api/v1/safety/areas/{lazio}?days=90", headers=viewer_headers).json()
    assert r["area"]["name"] == "Lazio" and r["windows"]["7"]["safety"] == 1
    assert r["windows"]["90"]["by_category"] == {"conflicts": 1}
    (e,) = r["events"]
    assert e["id"] == str(ev.id) and e["place_name"] == "Rome" and "lat" not in e
    assert isinstance(r["neighbours"], list)
    assert client.get("/api/v1/safety/areas/999999", headers=viewer_headers).status_code == 404


def test_watch_zone_area_notifies_once(db, client, viewer_headers, admin_headers, gazetteer):  # noqa: F811
    lazio = _area(db, "Lazio")
    z = client.post(
        "/api/v1/safety/watch-zones", json={"name": "Lazio", "area_id": lazio}, headers=viewer_headers
    ).json()
    assert z["kind"] == "area" and z["area"]["name"] == "Lazio"
    # the map draws the zone: its outline and a box to zoom to (around Rome)
    assert z["geometry"]["type"] in ("Polygon", "MultiPolygon")
    w, s_, e, n_ = z["bbox"]
    assert w < 12.5 < e and s_ < 41.9 < n_
    ev = _event(db, "s_d")
    assert safety.check_watch_zones(db) == 1
    assert safety.check_watch_zones(db) == 0  # already notified
    zone = db.get(WatchZone, z["id"])
    n = db.scalar(select(Notification).where(Notification.user_id == zone.user_id))
    assert n.kind == "watch_zone_match" and n.payload["events"][0]["id"] == str(ev.id)
    assert "lat" not in n.payload["events"][0]
    # other users neither see nor delete it
    assert client.get("/api/v1/safety/watch-zones", headers=admin_headers).json() == []
    assert client.delete(f"/api/v1/safety/watch-zones/{z['id']}", headers=admin_headers).status_code == 404
    assert client.get("/api/v1/safety/watch-zones", headers=viewer_headers).json()[0]["hits"] == 1


def test_watch_zone_radius_uses_district_for_recent_conflict(db, client, viewer_headers, gazetteer):  # noqa: F811
    near = client.post(
        "/api/v1/safety/watch-zones",
        json={"name": "Near Rome", "place_id": 3169070, "radius_km": 10},
        headers=viewer_headers,
    ).json()
    assert near["geometry"]["type"] == "Polygon"
    w, s_, e, n_ = near["bbox"]
    assert 0.2 < e - w < 0.3 and 0.15 < n_ - s_ < 0.2  # a 10 km circle at Rome's latitude
    far = client.post(
        "/api/v1/safety/watch-zones",
        json={"name": "Springfield", "place_id": 4250542, "radius_km": 50},
        headers=viewer_headers,
    ).json()
    ev = _event(db, "s_e")  # recent conflict: its point is withheld, matching goes through the district
    assert safety.zone_events(db, db.get(WatchZone, near["id"]), datetime.now(UTC) - timedelta(days=1))
    assert not safety.zone_events(db, db.get(WatchZone, far["id"]), datetime.now(UTC) - timedelta(days=1))
    ev.published_at = datetime.now(UTC) - timedelta(days=60)  # past the delay: the point itself is used
    db.flush()
    assert safety.zone_events(db, db.get(WatchZone, near["id"]), datetime.now(UTC) - timedelta(days=1))


def test_watch_zone_validation(db, client, viewer_headers, gazetteer):  # noqa: F811
    lazio = _area(db, "Lazio")
    bad = [
        {"name": "x", "area_id": lazio, "place_id": 3169070, "radius_km": 5},
        {"name": "x", "place_id": 3169070},
        {"name": "x", "area_id": lazio, "radius_km": 5},
        {"name": "x", "place_id": 3169070, "radius_km": 500},
        {"name": "x", "area_id": lazio, "category_slugs": ["nope"]},
        {"name": "x"},
    ]
    for body in bad:
        assert client.post("/api/v1/safety/watch-zones", json=body, headers=viewer_headers).status_code == 422, body
    z = client.post(
        "/api/v1/safety/watch-zones", json={"name": "Lazio", "area_id": lazio}, headers=viewer_headers
    ).json()
    r = client.patch(
        f"/api/v1/safety/watch-zones/{z['id']}", json={"is_active": False, "name": "L"}, headers=viewer_headers
    )
    assert r.status_code == 200 and r.json()["is_active"] is False and r.json()["name"] == "L"
    assert client.delete(f"/api/v1/safety/watch-zones/{z['id']}", headers=viewer_headers).status_code == 204


def test_search_prefers_own_name_over_alternate(db, client, viewer_headers, gazetteer):  # noqa: F811
    # "Rom" is an alternate name of Rome IT and a prefix of "Rome" US's own name: both own names match here,
    # so population decides; "kherson" matches only Kherson's own name
    r = client.get("/api/v1/safety/search?q=herson", headers=viewer_headers).json()  # alternate name only
    assert [p["name"] for p in r["places"]] == ["Kherson"]
