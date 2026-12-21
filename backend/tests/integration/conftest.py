"""Integration tests against an explicitly configured PostGIS/pgvector test database.

The schema is created with Alembic (so migrations themselves are tested).
Each test runs inside a transaction that is rolled back afterwards.
Only an explicitly configured local stratos_test database is permitted.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.security import create_token, hash_password
from app.db.session import get_db
from app.main import app
from app.models import Role, User
from app.services import geodata
from seeds.run import run as run_seeds

BACKEND = Path(__file__).parents[2]

ALLOWED_TEST_DATABASE = "stratos_test"
ALLOWED_TEST_HOSTS = {"localhost", "127.0.0.1"}
ALLOWED_TEST_PORTS = {55432, 55532}


def _test_url() -> str:
    """Require an explicit and validated integration test database URL."""

    url = os.environ.get("TEST_DATABASE_URL")

    if not url:
        raise RuntimeError("TEST_DATABASE_URL must be explicitly configured.")

    parsed = make_url(url)

    if (
        parsed.drivername != "postgresql+psycopg"
        or parsed.database != ALLOWED_TEST_DATABASE
        or parsed.host not in ALLOWED_TEST_HOSTS
        or parsed.port not in ALLOWED_TEST_PORTS
        or parsed.query
    ):
        raise RuntimeError(
            "Unsafe integration test database configuration. Only a local stratos_test database is permitted."
        )

    return url


@pytest.fixture(scope="session")
def engine():
    url = _test_url()
    eng = create_engine(url)

    try:
        with eng.connect() as c:
            actual_database = c.execute(text("SELECT current_database()")).scalar_one()

            if actual_database != ALLOWED_TEST_DATABASE:
                raise RuntimeError("Connected database is not the permitted test database.")

        # Validate the actual database again before destructive operations.
        with eng.begin() as c:
            actual_database = c.execute(text("SELECT current_database()")).scalar_one()

            if actual_database != ALLOWED_TEST_DATABASE:
                raise RuntimeError("Refusing to reset a non-test database.")

            c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

            for ext in ("postgis", "vector", "pg_trgm", "unaccent"):
                c.execute(text(f"CREATE EXTENSION IF NOT EXISTS {ext}"))

        env = {
            **os.environ,
            "ALEMBIC_DATABASE_URL": url,
            "DATABASE_URL": url,
        }

        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND,
            env=env,
            check=True,
        )

        with Session(eng) as s:
            run_seeds(s)

        yield eng

    finally:
        eng.dispose()


@pytest.fixture()
def db(engine):
    conn = engine.connect()
    trans = conn.begin()

    session = Session(
        bind=conn,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
        autoflush=False,
    )

    try:
        yield session
    finally:
        try:
            session.close()
        finally:
            try:
                trans.rollback()
            finally:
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

    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _user(db: Session, email: str, role: str) -> User:
    from sqlalchemy import select

    u = User(
        email=email,
        password_hash=hash_password("Passw0rd!x"),
        roles=[db.scalar(select(Role).where(Role.name == role))],
    )

    db.add(u)
    db.flush()

    return u


@pytest.fixture()
def admin_headers(db):
    u = _user(db, "admin@test.local", "admin")

    return {"Authorization": (f"Bearer {create_token(str(u.id), 'access', u.token_version)}")}


@pytest.fixture()
def viewer_headers(db):
    u = _user(db, "viewer@test.local", "viewer")

    return {"Authorization": (f"Bearer {create_token(str(u.id), 'access', u.token_version)}")}


def _city(gid, name, alts, lat, lon, code, cc, a1, a2, pop):
    cols = [
        str(gid),
        name,
        name,
        alts,
        str(lat),
        str(lon),
        "P",
        code,
        cc,
        "",
        a1,
        a2,
        "",
        "",
        str(pop),
        "",
        "",
        "",
        "",
    ]

    return "\t".join(cols)


def _box(x0, y0, x1, y1):
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [x0, y0],
                [x1, y0],
                [x1, y1],
                [x0, y1],
                [x0, y0],
            ]
        ],
    }


def _fc(features):
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "shapeName": n,
                    "shapeID": sid,
                    "shapeGroup": g,
                },
                "geometry": geom,
            }
            for n, sid, g, geom in features
        ],
    }


@pytest.fixture()
def gazetteer_files(tmp_path):
    rows = [
        _city(
            3169070,
            "Rome",
            "Roma,Rom,ROM",
            41.8919,
            12.5113,
            "PPLC",
            "IT",
            "07",
            "RM",
            2318895,
        ),
        _city(
            4219762,
            "Rome",
            "",
            34.257,
            -85.1647,
            "PPL",
            "US",
            "GA",
            "115",
            36303,
        ),
        _city(
            4250542,
            "Springfield",
            "",
            39.8017,
            -89.6437,
            "PPLA",
            "US",
            "IL",
            "167",
            114394,
        ),
        _city(
            4409896,
            "Springfield",
            "",
            37.2153,
            -93.2982,
            "PPLA2",
            "US",
            "MO",
            "077",
            169176,
        ),
        _city(
            706448,
            "Kherson",
            "Herson,Херсон",
            46.6354,
            32.6169,
            "PPLA",
            "UA",
            "14",
            "",
            279131,
        ),
    ]

    (tmp_path / "cities500.txt").write_text(
        "\n".join(rows) + "\n",
        encoding="utf-8",
    )

    (tmp_path / "admin1CodesASCII.txt").write_text(
        "IT.07\tLatium\tLatium\t3174976\n"
        "US.GA\tGeorgia\tGeorgia\t4197000\n"
        "US.IL\tIllinois\tIllinois\t4896861\n"
        "US.MO\tMissouri\tMissouri\t4398678\n"
        "UA.14\tKherson\tKherson\t706442\n",
        encoding="utf-8",
    )

    (tmp_path / "admin2Codes.txt").write_text(
        "IT.07.RM\tRoma\tRoma\t3169069\n",
        encoding="utf-8",
    )

    adm1 = _fc(
        [
            (
                "Lazio",
                "ITA-ADM1-1",
                "ITA",
                _box(11.4, 40.8, 14.0, 42.9),
            ),
            (
                "Kherson Oblast",
                "UKR-ADM1-1",
                "UKR",
                _box(31.5, 45.9, 35.0, 47.6),
            ),
        ]
    )

    adm2 = _fc(
        [
            (
                "Roma",
                "ITA-ADM2-1",
                "ITA",
                _box(11.9, 41.4, 13.2, 42.3),
            )
        ]
    )

    (tmp_path / "geoBoundariesCGAZ_ADM1.geojson").write_text(
        json.dumps(adm1),
        encoding="utf-8",
    )

    (tmp_path / "geoBoundariesCGAZ_ADM2.geojson").write_text(
        json.dumps(adm2),
        encoding="utf-8",
    )

    return tmp_path


@pytest.fixture()
def gazetteer(db, gazetteer_files):
    report = geodata.import_all(db, gazetteer_files)
    db.flush()
    return report
