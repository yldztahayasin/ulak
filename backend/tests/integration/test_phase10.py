"""Phase 10: read auth, login throttling, metrics, data packages (real database)."""

import io
import json
import tarfile

import pytest
from sqlalchemy import func, select

from app.domain.enums import DataOrigin
from app.models import AuditLog, Event, EventClaim, EventSource, RawDocument
from app.services import datapack
from tests.integration.conftest import _user
from tests.integration.test_verification import SECOND, TEXT, _process, _source


def test_catalog_reads_need_login(client, viewer_headers):
    for path in ("/api/v1/categories", "/api/v1/countries", "/api/v1/countries/TR", "/api/v1/map/boundaries.geojson"):
        assert client.get(path).status_code == 401, path
        assert client.get(path, headers=viewer_headers).status_code == 200, path
    # the public settings endpoint stays open (mode/locale for the login screen)
    assert client.get("/api/v1/settings/public").status_code == 200


def test_login_throttled_after_repeated_failures(client, db):
    _user(db, "victim@test.local", "viewer")
    bad = {"email": "victim@test.local", "password": "wrong"}
    for _ in range(10):
        assert client.post("/api/v1/auth/login", json=bad).status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": "victim@test.local", "password": "Passw0rd!x"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0  # even the right password waits
    assert db.scalar(select(func.count()).where(AuditLog.action == "auth.login_throttled")) >= 1
    # other accounts are not locked by this e-mail counter
    _user(db, "other@test.local", "viewer")
    ok = client.post("/api/v1/auth/login", json={"email": "other@test.local", "password": "Passw0rd!x"})
    assert ok.status_code == 200 and ok.headers["cache-control"] == "no-store"


def test_success_resets_email_counter(client, db):
    _user(db, "user@test.local", "viewer")
    for _ in range(9):
        client.post("/api/v1/auth/login", json={"email": "user@test.local", "password": "x"})
    good = {"email": "user@test.local", "password": "Passw0rd!x"}
    assert client.post("/api/v1/auth/login", json=good).status_code == 200
    for _ in range(9):
        client.post("/api/v1/auth/login", json={"email": "user@test.local", "password": "x"})
    assert client.post("/api/v1/auth/login", json=good).status_code == 200


def test_metrics_read_pipeline_state(db):
    from app.services.metrics import PipelineCollector

    class FakeQueues:
        def llen(self, q):
            return 3 if q == "ai" else 0

    src = _source(db, "metric_src")
    _process(db, src, TEXT, "https://m.test/1")
    fams = {
        f.name: f for f in PipelineCollector(session_factory=lambda: _NoClose(db), redis_client=FakeQueues()).collect()
    }
    events = {tuple(s.labels.values()): s.value for s in fams["stratos_events"].samples}
    assert sum(events.values()) >= 1
    queues = {s.labels["queue"]: s.value for s in fams["stratos_celery_queue_length"].samples}
    assert queues["ai"] == 3
    up = {s.labels["source"]: s.value for s in fams["stratos_metrics_collector_up"].samples}
    assert up == {"database": 1.0, "redis": 1.0}


class _NoClose:
    """Wrap the test session so the collector's `with` block does not close it."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, *exc):
        return False


# ---------------------------------------------------------------- data packages


@pytest.fixture()
def two_events(db):
    a, b = _source(db, "dp_a"), _source(db, "dp_b", primary=True)
    first = _process(db, a, TEXT, "https://dp-a.test/1")
    _process(db, b, SECOND, "https://dp-b.test/1")
    db.flush()
    return db.get(Event, first.event_id)


def _counts(db, event_id):
    return (
        db.scalar(select(func.count()).select_from(EventSource).where(EventSource.event_id == event_id)),
        db.scalar(select(func.count()).select_from(EventClaim).where(EventClaim.event_id == event_id)),
    )


def test_datapack_roundtrip_local_wins(db, two_events, tmp_path):
    ev = two_events
    before = _counts(db, ev.id)
    assert before[0] == 2 and before[1] >= 1
    pkg = tmp_path / "p.tar.gz"
    manifest = datapack.export_package(db, pkg)
    assert manifest["files"]["events"]["rows"] >= 1 and "users" not in manifest["files"]
    with tarfile.open(pkg) as tar:
        names = set(tar.getnames())
    assert "manifest.json" in names and not any("user" in n or "audit" in n for n in names)

    # same database: everything already exists -> nothing inserted, nothing changed
    rep = datapack.import_package(db, pkg)
    assert rep.tables["events"].inserted == 0 and rep.tables["events"].matched_existing >= 1
    assert rep.tables["raw_documents"].inserted == 0

    # lose the events locally, import again -> restored with their evidence, marked as imported
    ids = list(db.scalars(select(Event.id)))
    db.query(Event).filter(Event.id.in_(ids)).delete(synchronize_session=False)
    db.flush()
    rep = datapack.import_package(db, pkg)
    assert rep.tables["events"].inserted == len(ids)
    restored = db.get(Event, ev.id)
    db.refresh(restored)
    assert restored.data_origin == DataOrigin.IMPORTED
    assert _counts(db, ev.id) == before
    assert rep.tables["event_sources"].inserted >= before[0]
    # raw documents were matched by normalized URL, not duplicated
    assert db.scalar(select(func.count()).select_from(RawDocument).where(RawDocument.url.like("https://dp-%"))) == 2
    db.flush()  # the CLI commits here
    assert db.scalar(select(func.count()).where(AuditLog.action == "datapack.import")) == 2

    # a second import of the same package is a no-op
    again = datapack.import_package(db, pkg)
    assert again.tables["events"].inserted == 0 and again.tables["event_claims"].inserted == 0


def test_datapack_dry_run_changes_nothing(db, two_events, tmp_path):
    pkg = tmp_path / "p.tar.gz"
    datapack.export_package(db, pkg)
    db.query(Event).delete(synchronize_session=False)
    db.flush()
    rep = datapack.import_package(db, pkg, dry_run=True)
    assert rep.tables["events"].inserted >= 1
    assert db.scalar(select(func.count()).select_from(Event)) == 0


def _rewrite(src, dst, mutate):
    with tarfile.open(src) as tin, tarfile.open(dst, "w:gz") as tout:
        for m in tin:
            data = tin.extractfile(m).read()
            name, data = mutate(m.name, data)
            if name is None:
                continue
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tout.addfile(info, io.BytesIO(data))


def test_datapack_rejects_tampering(db, two_events, tmp_path, monkeypatch):
    pkg = tmp_path / "p.tar.gz"
    datapack.export_package(db, pkg)

    bad = tmp_path / "bad1.tar.gz"
    _rewrite(pkg, bad, lambda n, d: (n, d.replace(b"dp-a.test", b"evil.test") if n == "data/raw_documents.csv" else d))
    with pytest.raises(datapack.DatapackError, match="checksum"):
        datapack.import_package(db, bad)

    bad = tmp_path / "bad2.tar.gz"
    _rewrite(pkg, bad, lambda n, d: ("../../etc/x" if n == "manifest.json" else n, d))
    with pytest.raises(datapack.DatapackError, match="unexpected archive member"):
        datapack.import_package(db, bad)

    def old_rev(n, d):
        if n != "manifest.json":
            return n, d
        m = json.loads(d)
        m["alembic_revision"] = "0001_initial_schema"
        return n, json.dumps(m).encode()

    bad = tmp_path / "bad3.tar.gz"
    _rewrite(pkg, bad, old_rev)
    with pytest.raises(datapack.DatapackError, match="schema revision"):
        datapack.import_package(db, bad)

    # signing key set -> unsigned package refused, signed one accepted
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "datapack_signing_key", "k" * 32)
    with pytest.raises(datapack.DatapackError, match="not signed"):
        datapack.import_package(db, pkg)
    signed = tmp_path / "signed.tar.gz"
    datapack.export_package(db, signed)
    assert datapack.import_package(db, signed, dry_run=True).tables["events"].inserted == 0
    resigned = tmp_path / "resigned.tar.gz"
    _rewrite(signed, resigned, lambda n, d: (n, b"0" * 64 if n == "manifest.sig" else d))
    with pytest.raises(datapack.DatapackError, match="signature"):
        datapack.import_package(db, resigned)


def test_datapack_excludes_demo(db, two_events, tmp_path):
    two_events.data_origin = DataOrigin.DEMO
    db.flush()
    pkg = tmp_path / "p.tar.gz"
    m = datapack.export_package(db, pkg)
    total = db.scalar(select(func.count()).select_from(Event))
    assert m["files"]["events"]["rows"] == total - 1
    assert m["files"]["event_claims"]["rows"] < db.scalar(select(func.count()).select_from(EventClaim))
