"""User administration + self-service password change."""

from sqlalchemy import select

from app.core.security import create_token
from app.domain.passwords import password_problems
from app.models import AuditLog, User
from tests.integration.conftest import _user

GOOD = "correct horse battery staple"


def _h(u: User) -> dict:
    return {"Authorization": f"Bearer {create_token(str(u.id), 'access', u.token_version)}"}


def test_password_policy():
    assert password_problems(GOOD) == []
    assert password_problems("short")
    assert password_problems("analyst.one@x.test", "analyst.one@x.test")
    assert password_problems("password1234")
    assert password_problems("a" * 20)


def test_only_admins_manage_users(client, viewer_headers):
    assert client.get("/api/v1/users").status_code == 401
    assert client.get("/api/v1/users", headers=viewer_headers).status_code == 403
    assert client.post("/api/v1/users", json={}, headers=viewer_headers).status_code in (403, 422)


def test_create_update_deactivate(client, db, admin_headers):
    body = {"email": "New.Analyst@Test.local", "full_name": "N A", "password": GOOD, "roles": ["analyst"]}
    r = client.post("/api/v1/users", json=body, headers=admin_headers)
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["email"] == "new.analyst@test.local" and u["roles"] == ["analyst"] and "password" not in r.text
    assert client.post("/api/v1/users", json=body, headers=admin_headers).status_code == 409
    weak = {**body, "email": "w@test.local", "password": "short"}
    assert client.post("/api/v1/users", json=weak, headers=admin_headers).status_code == 422
    bad_role = {**body, "email": "r@test.local", "roles": ["superuser"]}
    assert client.post("/api/v1/users", json=bad_role, headers=admin_headers).status_code == 422

    # login works, then a role change revokes the session
    tokens = client.post("/api/v1/auth/login", json={"email": "new.analyst@test.local", "password": GOOD}).json()
    me = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert "reports:write" in client.get("/api/v1/auth/me", headers=me).json()["permissions"]
    r = client.patch(f"/api/v1/users/{u['id']}", json={"roles": ["viewer"]}, headers=admin_headers)
    assert r.json()["roles"] == ["viewer"]
    assert client.get("/api/v1/auth/me", headers=me).status_code == 401

    r = client.patch(f"/api/v1/users/{u['id']}", json={"is_active": False}, headers=admin_headers)
    assert r.json()["is_active"] is False
    assert (
        client.post("/api/v1/auth/login", json={"email": "new.analyst@test.local", "password": GOOD}).status_code == 401
    )
    actions = set(db.scalars(select(AuditLog.action).where(AuditLog.entity_id == u["id"])))
    assert {"user.create", "user.update"} <= actions
    assert GOOD not in str(list(db.scalars(select(AuditLog.diff))))


def test_admin_cannot_lock_themselves_out(client, db):
    me = _user(db, "solo.admin@test.local", "admin")
    h = _h(me)
    # other active admins may exist from seeds; deactivate them for this check (rolled back after the test)
    for other in db.scalars(select(User).where(User.id != me.id)):
        other.is_active = False
    db.flush()
    assert client.patch(f"/api/v1/users/{me.id}", json={"is_active": False}, headers=h).status_code == 409
    assert client.patch(f"/api/v1/users/{me.id}", json={"roles": ["viewer"]}, headers=h).status_code == 409
    second = _user(db, "second.admin@test.local", "admin")
    # demoting another admin is fine while one active admin (me) remains
    assert client.patch(f"/api/v1/users/{second.id}", json={"roles": ["viewer"]}, headers=h).status_code == 200


def test_admin_password_reset_and_self_change(client, db, admin_headers):
    u = _user(db, "forgot@test.local", "viewer")
    assert (
        client.post(f"/api/v1/users/{u.id}/password", json={"password": "x"}, headers=admin_headers).status_code == 422
    )
    r = client.post(f"/api/v1/users/{u.id}/password", json={"password": GOOD}, headers=admin_headers)
    assert r.status_code == 204
    tok = client.post("/api/v1/auth/login", json={"email": "forgot@test.local", "password": GOOD}).json()
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    new = "another long passphrase 42"
    assert (
        client.post(
            "/api/v1/auth/password", json={"current_password": "wrong", "new_password": new}, headers=h
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/auth/password", json={"current_password": GOOD, "new_password": GOOD}, headers=h
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/auth/password", json={"current_password": GOOD, "new_password": new}, headers=h
        ).status_code
        == 204
    )
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401  # session ended
    assert client.post("/api/v1/auth/login", json={"email": "forgot@test.local", "password": new}).status_code == 200


def test_roles_listing(client, admin_headers):
    roles = {r["name"]: r for r in client.get("/api/v1/roles", headers=admin_headers).json()}
    assert {"admin", "analyst", "reviewer", "viewer"} <= roles.keys()
    assert "documents:upload" in roles["analyst"]["permissions"]
    assert "users:admin" not in roles["analyst"]["permissions"]
