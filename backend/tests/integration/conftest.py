"""Integration tests against a real PostGIS/pgvector database (TEST_DATABASE_URL, default: stratos_test).

The schema is created with Alembic (so migrations themselves are tested). Each test runs inside a
transaction that is rolled back afterwards.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_token, hash_password
from app.db.session import get_db
from app.main import app
from app.models import Role, User
from seeds.run import run as run_seeds

BACKEND = Path(__file__).parents[2]


def _test_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    # pydantic-settings does not export .env to os.environ; derive from DATABASE_URL
    base = get_settings().database_url
    return base.rsplit("/", 1)[0] + "/stratos_test"


@pytest.fixture(scope="session")
def engine():
    url = _test_url()
    eng = create_engine(url)
    try:
        with eng.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"test database unavailable: {exc}")
    with eng.begin() as c:  # clean slate
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        for ext in ("postgis", "vector", "pg_trgm", "unaccent"):
            c.execute(text(f"CREATE EXTENSION IF NOT EXISTS {ext}"))
    env = {**os.environ, "ALEMBIC_DATABASE_URL": url}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
    with Session(eng) as s:
        run_seeds(s)
    yield eng
    eng.dispose()


@pytest.fixture()
def db(engine):
    conn = engine.connect()
    trans = conn.begin()
    session = Session(
        bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False, autoflush=False
    )  # as app.db.session
    yield session
    session.close()
    trans.rollback()
    conn.close()


class FakeRedis:
    """Just enough of redis for LoginThrottle: tests stay independent of the live Redis counters."""

    def __init__(self):
        self.data: dict[str, int] = {}

    def get(self, k):
        return self.data.get(k)

    def ttl(self, k):
        return 900 if k in self.data else -2

    def incr(self, k):
        self.data[k] = self.data.get(k, 0) + 1

    def expire(self, *a, **kw):
        pass

    def delete(self, k):
        self.data.pop(k, None)

    def pipeline(self):
        return self

    def execute(self):
        pass


@pytest.fixture()
def throttle():
    from app.services.login_throttle import LoginThrottle

    return LoginThrottle(client=FakeRedis())


@pytest.fixture()
def client(db, throttle):
    from app.services.login_throttle import get_login_throttle

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_login_throttle] = lambda: throttle
    yield TestClient(app)
    app.dependency_overrides.clear()


def _user(db: Session, email: str, role: str) -> User:
    from sqlalchemy import select

    u = User(
        email=email, password_hash=hash_password("Passw0rd!x"), roles=[db.scalar(select(Role).where(Role.name == role))]
    )
    db.add(u)
    db.flush()
    return u


@pytest.fixture()
def admin_headers(db):
    u = _user(db, "admin@test.local", "admin")
    return {"Authorization": f"Bearer {create_token(str(u.id), 'access', u.token_version)}"}


@pytest.fixture()
def viewer_headers(db):
    u = _user(db, "viewer@test.local", "viewer")
    return {"Authorization": f"Bearer {create_token(str(u.id), 'access', u.token_version)}"}
