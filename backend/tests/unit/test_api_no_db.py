from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_liveness():
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert r.headers["x-content-type-options"] == "nosniff"


def test_openapi_lists_core_modules():
    paths = client.get("/openapi.json").json()["paths"]
    for p in [
        "/api/v1/health/ready",
        "/api/v1/auth/login",
        "/api/v1/categories",
        "/api/v1/countries",
        "/api/v1/sources",
        "/api/v1/events",
        "/api/v1/settings",
    ]:
        assert p in paths, p


def test_protected_endpoints_require_auth():
    assert client.get("/api/v1/sources").status_code == 401
    assert client.post("/api/v1/categories", json={}).status_code in (401, 422)
    assert client.get("/api/v1/settings").status_code == 401
