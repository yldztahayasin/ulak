"""Gazetteer import + geocoding of event locations: roles, ambiguity, conflict delay, map layers."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from app.domain.enums import GeocodeStatus, LocationPrecision, LocationRole
from app.models import Event, EventClaim, EventLocation
from app.services import geocoding, geodata
from tests.integration.test_verification import TEXT, _process, _source
from tests.unit.test_ai_unit import _x


def _city(gid, name, alts, lat, lon, code, cc, a1, a2, pop):
    cols = [str(gid), name, name, alts, str(lat), str(lon), "P", code, cc, "", a1, a2, "", "", str(pop), "", "", "", ""]
    return "\t".join(cols)


def _box(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def _fc(features):
    return {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"shapeName": n, "shapeID": sid, "shapeGroup": g}, "geometry": geom}
            for n, sid, g, geom in features
        ],
    }


@pytest.fixture()
def gazetteer_files(tmp_path):
    rows = [
        _city(3169070, "Rome", "Roma,Rom,ROM", 41.8919, 12.5113, "PPLC", "IT", "07", "RM", 2318895),
        _city(4219762, "Rome", "", 34.257, -85.1647, "PPL", "US", "GA", "115", 36303),
        _city(4250542, "Springfield", "", 39.8017, -89.6437, "PPLA", "US", "IL", "167", 114394),
        _city(4409896, "Springfield", "", 37.2153, -93.2982, "PPLA2", "US", "MO", "077", 169176),
        _city(706448, "Kherson", "Herson,Херсон", 46.6354, 32.6169, "PPLA", "UA", "14", "", 279131),
    ]
    (tmp_path / "cities500.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (tmp_path / "admin1CodesASCII.txt").write_text(
        "IT.07\tLatium\tLatium\t3174976\nUS.GA\tGeorgia\tGeorgia\t4197000\nUS.IL\tIllinois\tIllinois\t4896861\n"
        "US.MO\tMissouri\tMissouri\t4398678\nUA.14\tKherson\tKherson\t706442\n",
        encoding="utf-8",
    )
    (tmp_path / "admin2Codes.txt").write_text("IT.07.RM\tRoma\tRoma\t3169069\n", encoding="utf-8")
    adm1 = _fc(
        [
            ("Lazio", "ITA-ADM1-1", "ITA", _box(11.4, 40.8, 14.0, 42.9)),
            ("Kherson Oblast", "UKR-ADM1-1", "UKR", _box(31.5, 45.9, 35.0, 47.6)),
        ]
    )
    adm2 = _fc([("Roma", "ITA-ADM2-1", "ITA", _box(11.9, 41.4, 13.2, 42.3))])
    (tmp_path / "geoBoundariesCGAZ_ADM1.geojson").write_text(json.dumps(adm1), encoding="utf-8")
    (tmp_path / "geoBoundariesCGAZ_ADM2.geojson").write_text(json.dumps(adm2), encoding="utf-8")
    return tmp_path


@pytest.fixture()
def gazetteer(db, gazetteer_files):
    report = geodata.import_all(db, gazetteer_files)
    db.flush()
    return report


def _loc(db, event_id):
    return db.scalars(select(EventLocation).where(EventLocation.event_id == event_id)).all()


def test_import_links_places_and_districts(db, gazetteer, gazetteer_files):
    assert gazetteer["adm1"] == 2 and gazetteer["adm2"] == 1 and gazetteer["places"] == 5
    assert gazetteer["names"] >= 8  # name + ascii + alternates ("ROM" code-like alternate skipped)
    assert gazetteer["places_in_district"] == 1
    with pytest.raises(geodata.GeodataError):
        geodata.import_all(db, gazetteer_files)  # already loaded: needs --replace


def test_pipeline_geocodes_event_site_to_city_point(db, client, viewer_headers, gazetteer):
    x = _x(locations=[{"name": "Rome", "country_iso2": "IT", "role": "event_site", "evidence": "agreement in Rome"}])
    out = _process(db, _source(db, "geo_a"), TEXT, "https://geo.test/1", x=x)
    (loc,) = _loc(db, out.event_id)
    assert loc.geocode_status == GeocodeStatus.RESOLVED and loc.precision == LocationPrecision.CITY
    assert loc.geocoder == "geonames" and loc.geocoder_ref == "3169070" and loc.role == LocationRole.EVENT_SITE
    ev = db.get(Event, out.event_id)
    assert ev.location_precision == LocationPrecision.CITY

    body = client.get(f"/api/v1/events/{out.event_id}/evidence", headers=viewer_headers).json()
    (view,) = body["locations"]
    assert view["lat"] == pytest.approx(41.8919) and view["lon"] == pytest.approx(12.5113)
    assert view["admin1"]["name"] == "Lazio" and view["admin2"]["name"] == "Roma" and not view["withheld"]
    assert "GeoNames" in body["location_attribution"] and "geoBoundaries" in body["location_attribution"]

    pts = client.get("/api/v1/map/locations", headers=viewer_headers).json()
    (pt,) = [f for f in pts["features"] if f["properties"]["event_id"] == out.event_id]
    assert isinstance(pt["properties"]["is_new"], bool)
    areas = client.get("/api/v1/map/areas", headers=viewer_headers, params={"level": 2}).json()
    assert any(f["properties"]["name"] == "Roma" and f["properties"]["events"] >= 1 for f in areas["features"])


def test_force_position_is_never_stored(db, gazetteer):
    x = _x(
        locations=[{"name": "Rome", "country_iso2": "IT", "role": "force_position", "evidence": "agreement in Rome"}]
    )
    out = _process(db, _source(db, "geo_b"), TEXT, "https://geo.test/2", x=x)
    assert _loc(db, out.event_id) == []
    claims = db.scalars(select(EventClaim).where(EventClaim.event_id == out.event_id, EventClaim.field == "locations"))
    assert list(claims) == []


def test_reported_origin_has_no_coordinates(db, gazetteer):
    x = _x(
        locations=[{"name": "Rome", "country_iso2": "IT", "role": "reported_origin", "evidence": "agreement in Rome"}]
    )
    out = _process(db, _source(db, "geo_c"), TEXT, "https://geo.test/3", x=x)
    (loc,) = _loc(db, out.event_id)
    assert loc.geom is None and loc.admin2_id is None and loc.admin1_id is not None
    assert loc.precision == LocationPrecision.ADMIN1


def test_recent_conflict_event_withholds_point(db, client, viewer_headers, gazetteer):
    x = _x(
        category="conflicts",
        subcategory="conflicts.historical_regional",
        locations=[{"name": "Rome", "country_iso2": "IT", "role": "event_site", "evidence": "agreement in Rome"}],
    )
    out = _process(db, _source(db, "geo_d"), TEXT, "https://geo.test/4", x=x)
    ev = db.get(Event, out.event_id)
    ev.published_at = datetime.now(UTC) - timedelta(days=1)
    db.flush()
    (loc,) = _loc(db, out.event_id)
    assert loc.geom is not None  # stored; withheld when served
    (view,) = client.get(f"/api/v1/events/{out.event_id}/evidence", headers=viewer_headers).json()["locations"]
    assert view["withheld"] and view["lat"] is None and view["lon"] is None
    assert view["precision"] == "admin2" and view["admin2"]["name"] == "Roma"
    pts = client.get("/api/v1/map/locations", headers=viewer_headers).json()
    assert all(f["properties"]["event_id"] != out.event_id for f in pts["features"])

    ev.published_at = datetime.now(UTC) - timedelta(days=60)  # past the conflict delay
    db.flush()
    (view,) = client.get(f"/api/v1/events/{out.event_id}/evidence", headers=viewer_headers).json()["locations"]
    assert not view["withheld"] and view["lat"] == pytest.approx(41.8919)


def test_legacy_location_in_conflict_is_capped(db, gazetteer):
    x = _x(category="conflicts", subcategory="conflicts.historical_regional")  # Rome, no role (old extraction)
    out = _process(db, _source(db, "geo_e"), TEXT, "https://geo.test/5", x=x)
    (loc,) = _loc(db, out.event_id)
    assert loc.role is None and loc.geom is None and loc.precision == LocationPrecision.ADMIN1


def test_pending_before_gazetteer_then_backfilled(db, gazetteer_files):
    out = _process(db, _source(db, "geo_f"), TEXT, "https://geo.test/6")
    (loc,) = _loc(db, out.event_id)
    assert loc.geocode_status == GeocodeStatus.PENDING and loc.geom is None
    geodata.import_all(db, gazetteer_files)
    report = geocoding.geocode_pending(db, all_rows=True)
    db.refresh(loc)
    assert report["events"] >= 1 and loc.geocode_status == GeocodeStatus.RESOLVED and loc.geom is not None


def test_ambiguous_name_stays_at_country_level(db, gazetteer):
    text_ = TEXT + " Officials met in Springfield."
    x = _x(locations=[{"name": "Springfield", "country_iso2": "US", "evidence": "met in Springfield"}])
    out = _process(db, _source(db, "geo_g"), text_, "https://geo.test/7", x=x)
    (loc,) = _loc(db, out.event_id)
    assert loc.geocode_status == GeocodeStatus.AMBIGUOUS and loc.geom is None
    assert loc.precision == LocationPrecision.COUNTRY and "4250542" in loc.geocode_note


def test_boundaries_only_resolves_areas_without_points(db, gazetteer_files):
    report = geodata.import_all(db, gazetteer_files, boundaries_only=True)
    assert report == {"adm1": 2, "adm2": 1}
    text_ = TEXT + " Exercises continue in Lazio."
    x = _x(locations=[{"name": "Lazio", "country_iso2": "IT", "role": "event_site", "evidence": "continue in Lazio"}])
    out = _process(db, _source(db, "geo_h"), text_, "https://geo.test/8", x=x)
    (loc,) = _loc(db, out.event_id)
    assert loc.precision == LocationPrecision.ADMIN1 and loc.geom is None and loc.geocoder == "geoboundaries"


def test_direction_word_inside_a_name_is_kept(db, gazetteer_files):
    geodata.import_all(db, gazetteer_files)
    db.execute(text("UPDATE geo_admin_areas SET name='West Lazio', name_norm='west lazio' WHERE name='Lazio'"))
    x = _x(locations=[{"name": "West Lazio", "country_iso2": "IT", "role": "event_site", "evidence": "in West Lazio"}])
    out = _process(db, _source(db, "geo_w"), TEXT + " Talks were held in West Lazio.", "https://geo.test/9", x=x)
    (loc,) = _loc(db, out.event_id)
    assert loc.precision == LocationPrecision.ADMIN1 and "directional" not in (loc.geocode_note or "")


def test_area_aliases_from_geonames_admin_names(db, gazetteer_files):
    report = geodata.import_all(db, gazetteer_files)
    assert report["area_aliases"] >= 1
    names = {r[0] for r in db.execute(text("SELECT name_norm FROM geo_admin_area_names")).all()}
    assert "latium" in names  # GeoNames admin1 name of Rome; CGAZ calls the area "Lazio"
    x = _x(locations=[{"name": "Latium", "country_iso2": "IT", "role": "event_site", "evidence": "held in Latium"}])
    out = _process(db, _source(db, "geo_al"), TEXT + " Talks were held in Latium.", "https://geo.test/10", x=x)
    (loc,) = _loc(db, out.event_id)
    assert loc.precision == LocationPrecision.ADMIN1 and loc.admin1_id is not None
