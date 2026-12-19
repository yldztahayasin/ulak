import httpx

from app.domain.enums import DataOrigin
from app.ingest.http import InMemoryRateLimiter, SafeHttpClient
from app.models import Country
from app.services import indicators
from tests.integration.test_db_and_api import _event


def test_country_profile_stats_partners_and_provenance(client, db, viewer_headers):
    _event(db, "TR-IT 1", countries=("TR", "IT"))
    _event(db, "TR-IT 2", countries=("TR", "IT"))
    _event(db, "TR-FR", countries=("TR", "FR"))
    _event(db, "Demo TR", countries=("TR", "DE"), origin=DataOrigin.DEMO)
    r = client.get("/api/v1/countries/tr/profile", headers=viewer_headers)
    assert r.status_code == 200
    body = r.json()
    ev = body["events"]
    assert body["country"]["iso2"] == "TR" and ev["total"] == 3
    assert ev["partners"][0] == {"iso2": "IT", "events": 2}
    assert "DE" not in {p["iso2"] for p in ev["partners"]}  # demo excluded
    assert ev["provenance"]["record_count"] == 3 and ev["provenance"]["includes_demo"] is False
    assert ev["provenance"]["caveat"] == "coverage_bias"
    demo = client.get("/api/v1/countries/TR/profile", params={"include_demo": True}, headers=viewer_headers).json()
    assert demo["events"]["total"] == 4 and demo["events"]["provenance"]["includes_demo"] is True
    assert client.get("/api/v1/countries/QQ/profile", headers=viewer_headers).status_code == 404


def test_country_pair_and_rankings(client, db, viewer_headers):
    _event(db, "TR-IT 1", countries=("TR", "IT"))
    _event(db, "TR only", countries=("TR",))
    pair = client.get("/api/v1/relations/TR/IT", headers=viewer_headers).json()
    assert pair["shared"]["total"] == 1 and pair["note"] == "co_occurrence"
    assert client.get("/api/v1/relations/TR/TR", headers=viewer_headers).status_code == 422
    rank = client.get("/api/v1/stats/countries", headers=viewer_headers).json()
    assert rank["countries"][0]["iso2"] == "TR" and rank["countries"][0]["events"] == 2
    ov = client.get("/api/v1/stats/overview", headers=viewer_headers).json()
    assert ov["data_quality"]["events"] == 2 and ov["data_quality"]["with_country"] == 2
    assert ov["provenance"]["dataset"] == "stratos_events"


def test_analysis_requires_auth_and_refresh_requires_admin(client, viewer_headers):
    assert client.get("/api/v1/countries/TR/profile").status_code == 401
    assert client.get("/api/v1/stats/overview").status_code == 401
    assert client.post("/api/v1/countries/indicators/refresh", headers=viewer_headers).status_code == 403


def test_indicator_refresh_stores_provenance_and_skips_aggregates(db, monkeypatch):
    tr = db.get(Country, "TR")
    tr.iso3 = tr.iso3 or "TUR"
    db.flush()

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path.startswith("/v2/indicator/"):
            return httpx.Response(200, json=[{}, [{"name": "Test indicator", "sourceOrganization": "SIPRI"}]])
        if "SP.POP.TOTL" in req.url.path:
            return httpx.Response(503)  # one failing indicator must not block the others
        rows = [
            {"countryiso3code": "TUR", "date": "2024", "value": 1.5},
            {"countryiso3code": "AFE", "date": "2024", "value": 9.9},  # regional aggregate: ignored
            {"countryiso3code": "TUR", "date": "2023", "value": None},
        ]
        return httpx.Response(200, json=[{"pages": 1}, rows])

    client = SafeHttpClient(
        transport=httpx.MockTransport(handler),
        resolver=lambda host: ["93.184.216.34"],
        rate_limiter=InMemoryRateLimiter(sleep=lambda s: None),
        max_retries=0,
    )
    counts = indicators.refresh(db, client)
    assert counts["population"].startswith("error")
    assert counts["military_expenditure_gdp"] == 1
    db.refresh(tr)
    item = tr.profile["indicators"]["military_expenditure_gdp"]
    assert item["value"] == 1.5 and item["year"] == 2024 and item["source_org"] == "SIPRI"
    assert item["license"] == "CC BY 4.0" and item["retrieved_at"]
    assert "population" not in tr.profile["indicators"]
