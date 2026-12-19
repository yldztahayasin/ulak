from datetime import UTC, date, datetime, timedelta

from tests.integration.test_db_and_api import _event


def test_boundaries_geojson_cached_with_etag(client, db, viewer_headers):
    r = client.get("/api/v1/map/boundaries.geojson", headers=viewer_headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/geo+json")
    fc = r.json()
    tr = next(f for f in fc["features"] if f["id"] == "TR")
    assert tr["geometry"]["type"] == "MultiPolygon" and tr["properties"]["name_tr"] == "Türkiye"
    lon, lat = tr["properties"]["label"]
    assert 26 < lon < 45 and 36 < lat < 42
    assert "representative" in fc["attribution"]
    again = client.get("/api/v1/map/boundaries.geojson", headers={**viewer_headers, "If-None-Match": r.headers["etag"]})
    assert again.status_code == 304


def test_country_aggregates_relations_and_demo_exclusion(client, db, viewer_headers):
    _event(db, "TR-IT anlaşma", countries=("TR", "IT"))
    _event(db, "TR-IT ikinci", countries=("TR", "IT"))
    _event(db, "Demo", countries=("TR", "FR"), origin="demo")
    agg = client.get("/api/v1/map/countries", headers=viewer_headers).json()
    counts = {c["iso2"]: c["events"] for c in agg["countries"]}
    assert counts["TR"] == 2 and counts["IT"] == 2 and "FR" not in counts
    assert agg["precision"] == "country"
    rel = client.get("/api/v1/map/relations", headers=viewer_headers).json()["relations"]
    assert {"a": "IT", "b": "TR", "events": 2} in rel
    demo = client.get("/api/v1/map/countries", params={"include_demo": True}, headers=viewer_headers).json()
    assert {c["iso2"] for c in demo["countries"]} >= {"FR"}


def test_recent_conflicts_withheld_from_map_only(client, db, viewer_headers):
    recent = datetime.now(UTC).date() - timedelta(days=2)
    old = datetime.now(UTC).date() - timedelta(days=90)
    _event(db, "Yeni çatışma", countries=("SD",), d=recent, cat_slug="conflicts")
    _event(db, "Eski çatışma", countries=("YE",), d=old, cat_slug="conflicts")
    agg = client.get("/api/v1/map/countries", headers=viewer_headers).json()
    isos = {c["iso2"] for c in agg["countries"]}
    assert "YE" in isos and "SD" not in isos and agg["conflict_delay_days"] == 30
    listed = client.get("/api/v1/events", params={"country": ["SD"]}, headers=viewer_headers).json()
    assert listed["total"] == 1  # still visible in lists with its source links


def test_timeline_and_kpi(client, db, viewer_headers):
    _event(db, "A", d=date(2026, 3, 1))
    _event(db, "B", d=date(2026, 3, 1))
    _event(db, "C", d=date(2026, 3, 20))
    tl = client.get("/api/v1/stats/timeline", params={"interval": "month"}, headers=viewer_headers).json()
    assert sum(tl["buckets"]["2026-03-01"].values()) == 3
    k = client.get(
        "/api/v1/stats/kpi", params={"date_from": "2026-03-01", "date_to": "2026-03-31"}, headers=viewer_headers
    ).json()
    assert k["events"] == 3 and k["countries"] == 1


def test_new_events_flagged_per_country(client, db, viewer_headers):
    now = datetime.now(UTC)
    fresh = _event(db, "Yeni", countries=("TR",))
    fresh.created_at, fresh.published_at = now - timedelta(hours=1), now - timedelta(hours=2)
    seen = _event(db, "Dünden eski", countries=("TR", "IT"))
    seen.created_at, seen.published_at = now - timedelta(hours=25), now - timedelta(hours=26)
    late = _event(db, "Eski haber, geç işlendi", countries=("FR",))
    late.created_at, late.published_at = now - timedelta(hours=1), now - timedelta(days=10)
    hidden = _event(db, "Yeni çatışma", countries=("SD",), cat_slug="conflicts")
    hidden.created_at, hidden.published_at = now, now
    db.flush()
    agg = client.get("/api/v1/map/countries", headers=viewer_headers).json()
    assert {c["iso2"]: c["new_events"] for c in agg["countries"]} == {"TR": 1, "IT": 0, "FR": 0}
    assert agg["new_window_hours"] == 24
