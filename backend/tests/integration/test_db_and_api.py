from datetime import UTC, date, datetime

from sqlalchemy import select, text

from app.domain.enums import DataOrigin, LocationPrecision
from app.models import Category, Country, Event, EventCountry, EventEmbedding


def test_extensions_and_tables(db):
    exts = set(db.scalars(text("SELECT extname FROM pg_extension")))
    assert {"postgis", "vector", "pg_trgm"} <= exts
    tables = set(db.scalars(text("SELECT table_name FROM information_schema.tables WHERE table_schema='public'")))
    required = {
        "users",
        "roles",
        "permissions",
        "countries",
        "regions",
        "organizations",
        "categories",
        "subcategories",
        "sources",
        "source_fetch_logs",
        "raw_documents",
        "processed_documents",
        "events",
        "event_sources",
        "event_countries",
        "event_organizations",
        "event_locations",
        "event_relationships",
        "event_claims",
        "event_embeddings",
        "verification_records",
        "contradictions",
        "translations",
        "ai_models",
        "ai_processing_logs",
        "reports",
        "notifications",
        "saved_filters",
        "user_preferences",
        "system_settings",
        "audit_logs",
    }
    assert required <= tables, required - tables


def test_seeds_loaded(db):
    assert db.scalar(select(Country).where(Country.iso2 == "TR")).name_tr == "Türkiye"
    assert db.scalar(select(Category).where(Category.slug == "defense_agreements")) is not None


def _event(
    db,
    title,
    *,
    origin=DataOrigin.REAL,
    countries=("TR",),
    d=date(2026, 5, 1),
    cat_slug="defense_agreements",
    geom=None,
):
    cat = db.scalar(select(Category).where(Category.slug == cat_slug))
    ev = Event(
        title=title,
        category_id=cat.id,
        data_origin=origin,
        event_date=d,
        published_at=datetime(d.year, d.month, d.day, tzinfo=UTC),
        geom=geom,
        location_precision=LocationPrecision.COUNTRY if geom is not None else LocationPrecision.UNKNOWN,
    )
    db.add(ev)
    db.flush()
    for c in countries:
        db.add(EventCountry(event_id=ev.id, country_iso2=c, role="party"))
    db.flush()
    return ev


def test_demo_data_excluded_by_default(client, db, viewer_headers):
    _event(db, "Gerçek anlaşma")
    _event(db, "Demo anlaşma", origin=DataOrigin.DEMO)
    titles = [e["title"] for e in client.get("/api/v1/events", headers=viewer_headers).json()["items"]]
    assert "Gerçek anlaşma" in titles and "Demo anlaşma" not in titles
    titles = [
        e["title"]
        for e in client.get("/api/v1/events", params={"include_demo": True}, headers=viewer_headers).json()["items"]
    ]
    assert "Demo anlaşma" in titles


def test_event_filters(client, db, viewer_headers):
    _event(db, "TR-IT savunma", countries=("TR", "IT"), d=date(2026, 3, 10))
    _event(db, "FR tatbikat", countries=("FR",), d=date(2026, 6, 1), cat_slug="military_exercises")
    r = client.get("/api/v1/events", params={"country": ["it"]}, headers=viewer_headers).json()
    assert [e["title"] for e in r["items"]] == ["TR-IT savunma"]
    r = client.get("/api/v1/events", params={"date_from": "2026-05-01"}, headers=viewer_headers).json()
    assert {e["title"] for e in r["items"]} == {"FR tatbikat"}
    cat_id = db.scalar(select(Category.id).where(Category.slug == "military_exercises"))
    r = client.get("/api/v1/events", params={"category_id": cat_id}, headers=viewer_headers).json()
    assert r["total"] == 1
    r = client.get("/api/v1/events", params={"q": "savunma"}, headers=viewer_headers).json()
    assert [e["title"] for e in r["items"]] == ["TR-IT savunma"]


def test_date_filter_falls_back_to_the_publication_date(client, db, viewer_headers):
    unknown = _event(db, "Tarihsiz")
    unknown.event_date, unknown.published_at = None, datetime(2026, 6, 5, tzinfo=UTC)
    old = _event(db, "Eski olay, yeni haber", d=date(2026, 1, 5))
    old.published_at = datetime(2026, 6, 5, tzinfo=UTC)
    db.flush()

    def titles(**params):
        r = client.get("/api/v1/events", params=params, headers=viewer_headers).json()
        return {e["title"] for e in r["items"]}

    june = {"date_from": "2026-06-01", "date_to": "2026-06-30"}
    assert titles(**june) == {"Tarihsiz"}  # a known event date wins over the publication date
    assert titles(**june, date_field="published_at") == {"Tarihsiz", "Eski olay, yeni haber"}
    assert titles(date_from="2026-07-01") == set()


def test_bbox_filter_uses_country_boundaries(client, db, viewer_headers):
    tr = _event(db, "Ankara bölgesi", countries=("TR",))
    _event(db, "Brezilya olayı", countries=("BR",))
    _event(db, "Ülkesiz olay", countries=())  # no country -> never placed on the map, never fabricated
    r = client.get("/api/v1/events", params={"bbox": "26,36,45,42"}, headers=viewer_headers).json()
    assert [e["title"] for e in r["items"]] == ["Ankara bölgesi"]
    detail = client.get(f"/api/v1/events/{tr.id}", headers=viewer_headers).json()
    assert detail["geometry"] is None and detail["location_precision"] == "unknown"
    bad = client.get("/api/v1/events", params={"bbox": "1,2,3"}, headers=viewer_headers)
    assert bad.status_code == 422


def test_event_endpoints_require_auth(client, db):
    assert client.get("/api/v1/events").status_code == 401
    assert client.get("/api/v1/map/countries").status_code == 401


def test_vector_column_roundtrip(db):
    ev = _event(db, "Embedding test")
    db.add(EventEmbedding(event_id=ev.id, model="bge-m3", embedding=[0.01] * 1024))
    db.flush()
    dist = db.scalar(
        select(EventEmbedding.embedding.cosine_distance([0.01] * 1024)).where(EventEmbedding.event_id == ev.id)
    )
    assert abs(dist) < 1e-6


def test_category_admin_requires_permission(client, viewer_headers, admin_headers):
    body = {"slug": "test_cat", "name_tr": "Test", "name_en": "Test"}
    assert client.post("/api/v1/categories", json=body, headers=viewer_headers).status_code == 403
    r = client.post("/api/v1/categories", json=body, headers=admin_headers)
    assert r.status_code == 201
    cid = r.json()["id"]
    r = client.patch(f"/api/v1/categories/{cid}", json={"is_active": False}, headers=admin_headers)
    assert r.json()["is_active"] is False
    assert client.get("/api/v1/categories").status_code == 401  # AUTH_REQUIRED_FOR_READ
    slugs = [c["slug"] for c in client.get("/api/v1/categories", headers=viewer_headers).json()]
    assert "test_cat" not in slugs
    slugs = [
        c["slug"]
        for c in client.get("/api/v1/categories", params={"include_inactive": True}, headers=viewer_headers).json()
    ]
    assert "test_cat" in slugs


def test_source_requiring_credentials_cannot_activate(client, db, admin_headers, monkeypatch):
    from app.models import Source

    monkeypatch.delenv("ACLED_API_KEY", raising=False)
    r = client.post(
        "/api/v1/sources",
        headers=admin_headers,
        json={
            "slug": "acled_test",
            "name": "ACLED",
            "url": "https://acleddata.com",
            "source_type": "dataset",
            "access_method": "rest_api",
            "connector": "acled",
        },
    )
    assert r.status_code == 201 and r.json()["status"] == "inactive"
    src = db.scalar(select(Source).where(Source.slug == "acled_test"))
    src.requires_credentials, src.credential_env_var = True, "ACLED_API_KEY"
    db.flush()
    r = client.patch(f"/api/v1/sources/{src.id}", headers=admin_headers, json={"status": "active"})
    assert r.json()["status"] == "missing_credentials"
    monkeypatch.setenv("ACLED_API_KEY", "dummy")
    r = client.patch(f"/api/v1/sources/{src.id}", headers=admin_headers, json={"status": "active"})
    assert r.json()["status"] == "active"


def test_auth_login_refresh_me(client, db):
    from app.core.security import hash_password
    from app.models import Role, User

    db.add(
        User(
            email="a@b.test",
            password_hash=hash_password("Passw0rd!x"),
            roles=[db.scalar(select(Role).where(Role.name == "analyst"))],
        )
    )
    db.flush()
    assert client.post("/api/v1/auth/login", json={"email": "a@b.test", "password": "nope"}).status_code == 401
    tokens = client.post("/api/v1/auth/login", json={"email": "a@b.test", "password": "Passw0rd!x"}).json()
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}).json()
    assert me["roles"] == ["analyst"]
    # refresh token cannot be used as access token
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"}).status_code == 401
    )
    new = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert new.status_code == 200
