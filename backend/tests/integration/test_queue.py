"""Admin-only AI queue: summary, list with position / video / event link, move-to-front."""

import uuid
from datetime import UTC, datetime

import httpx
import pytest

from app.ai import relevance
from app.api.v1 import queue
from app.domain.enums import ProcessingStatus
from app.main import app
from app.models import AuditLog, SystemSetting
from app.services import ingest, pipeline, priority
from app.services import relevance as relevance_service
from tests.integration.conftest import _user
from tests.integration.test_pipeline import _raw
from tests.integration.test_verification import TEXT, _process, _source


class FakeRedis:
    def __init__(self):
        self.data: dict[str, str] = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    def mget(self, keys):
        return [self.data.get(k) for k in keys]


@pytest.fixture()
def fake_redis():
    r = FakeRedis()
    app.dependency_overrides[queue.get_queue_redis] = lambda: r
    yield r
    app.dependency_overrides.pop(queue.get_queue_redis, None)


@pytest.fixture()
def sent(monkeypatch):
    calls = []

    class _T:
        id = "task-1"

    def fake_apply_async(args=None, kwargs=None, queue=None, **_):
        calls.append({"args": args, "kwargs": kwargs, "queue": queue})
        return _T()

    from app.workers import tasks

    monkeypatch.setattr(tasks.process_document, "apply_async", fake_apply_async)
    return calls


def _at(db, src, n, day):
    r = _raw(db, src, title=f"Pending {n}", url=f"https://q.test/{n}")
    r.published_at = datetime(2026, 12, day, tzinfo=UTC)
    db.flush()
    return r


def _headers(db, role):
    from app.core.security import create_token

    u = _user(db, f"{role}-q@test.local", role)
    return {"Authorization": f"Bearer {create_token(str(u.id), 'access', u.token_version)}"}


@pytest.mark.parametrize("role", ["viewer", "analyst", "reviewer"])
def test_queue_is_admin_only(db, client, fake_redis, role):
    h = _headers(db, role)
    assert client.get("/api/v1/queue/summary", headers=h).status_code == 403
    assert client.get("/api/v1/queue/documents", headers=h).status_code == 403
    assert client.post(f"/api/v1/queue/documents/{uuid.uuid4()}/prioritize", headers=h).status_code == 403
    assert client.get("/api/v1/queue/summary").status_code == 401


def test_summary_and_pending_list_in_worker_order(db, client, admin_headers, fake_redis):
    src = _source(db, "qsrc")
    old = _at(db, src, "old", 10)
    _at(db, src, "new", 15)
    ingest.store_video(
        db,
        old.id,
        {"url": "https://www.youtube.com/watch?v=AbCdEfGhIj0", "detected_by": "embed", "provider": "youtube"},
    )
    done = _process(db, _source(db, "qdone"), TEXT, "https://q.test/done")
    db.flush()

    s = client.get("/api/v1/queue/summary", headers=admin_headers).json()
    assert s["pending"] >= 2 and s["pending_with_video"] >= 1
    assert s["processed_last_hour"] >= 1 and s["processed_last_day"] >= s["processed_last_hour"]
    assert s["by_status"]["processed"] >= 1

    page = client.get("/api/v1/queue/documents", headers=admin_headers, params={"q": "Pending"}).json()
    items = {i["title"]: i for i in page["items"]}
    assert list(items)[:2] == ["Pending new", "Pending old"]  # newest published first, like dispatch_pending
    assert items["Pending new"]["position"] < items["Pending old"]["position"]
    assert items["Pending old"]["has_video"] and items["Pending old"]["video_provider"] == "youtube"
    assert items["Pending new"]["source_name"] == "QSRC" and items["Pending new"]["status"] == "pending"

    vids = client.get(
        "/api/v1/queue/documents", headers=admin_headers, params={"has_video": True, "q": "Pending"}
    ).json()
    assert [i["title"] for i in vids["items"]] == ["Pending old"]

    processed = client.get("/api/v1/queue/documents", headers=admin_headers, params={"status": "processed"}).json()
    row = next(i for i in processed["items"] if i["url"] == "https://q.test/done")
    assert row["event_id"] == done.event_id and row["position"] is None


def test_prioritize_sends_to_priority_queue_once(db, client, admin_headers, fake_redis, sent):
    doc = _at(db, _source(db, "qprio"), "p", 12)
    r = client.post(f"/api/v1/queue/documents/{doc.id}/prioritize", headers=admin_headers)
    assert r.status_code == 202
    assert sent == [{"args": [str(doc.id)], "kwargs": None, "queue": "priority"}]
    # dispatch_pending will not enqueue it again while it waits
    assert fake_redis.data[f"stratos:queued:doc:{doc.id}"] and fake_redis.data[f"stratos:priority:doc:{doc.id}"]
    assert db.query(AuditLog).filter(AuditLog.action == "queue.prioritize").count() == 1

    item = next(
        i
        for i in client.get("/api/v1/queue/documents", headers=admin_headers, params={"q": "Pending p"}).json()["items"]
    )
    assert item["prioritized"] and item["sent_to_worker"]

    again = client.post(f"/api/v1/queue/documents/{doc.id}/prioritize", headers=admin_headers)
    assert again.status_code == 409 and len(sent) == 1


def test_prioritize_rejects_finished_and_unknown(db, client, admin_headers, fake_redis, sent):
    doc = _at(db, _source(db, "qfin"), "fin", 12)
    doc.status = ProcessingStatus.IRRELEVANT
    db.flush()
    assert client.post(f"/api/v1/queue/documents/{doc.id}/prioritize", headers=admin_headers).status_code == 409
    assert client.post(f"/api/v1/queue/documents/{uuid.uuid4()}/prioritize", headers=admin_headers).status_code == 404
    assert sent == []


def test_capacity_admin_only_and_shape(db, client, admin_headers, viewer_headers, monkeypatch):
    from datetime import UTC, datetime

    from app.services import capacity
    from tests.unit.test_capacity import HashRedis

    r = HashRedis()
    capacity.record("stratos.ai.process_document", 30.0, now=datetime.now(UTC), r=r)
    monkeypatch.setattr(capacity, "_redis", lambda: r)
    monkeypatch.setattr(capacity, "ollama_models", lambda client=None: [{"name": "qwen3:8b", "vram_mb": 6100}])
    assert client.get("/api/v1/queue/capacity", headers=viewer_headers).status_code == 403
    res = client.get("/api/v1/queue/capacity?hours=6", headers=admin_headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["series"]) == 6 and body["timed_hours"] == 1 and body["seconds_per_report"] == 30.0
    assert body["status"] in ("ok", "tight", "over") and body["ollama_models"][0]["vram_mb"] == 6100
    u = body["usage"]
    assert {"by_task", "input_tokens", "output_tokens", "api_cost", "electricity_cost", "currency"} <= u.keys()
    assert u["electricity_set"] is False  # seeds leave power / price empty: no invented cost
    if u["what_if"]:  # present once seeds ran: hosted-API list prices with date and source
        assert u["what_if"]["as_of"] and u["what_if"]["sources"] and u["what_if"]["rows"]


def test_documents_without_model_call_are_settled_before_dispatch(db):
    src = _source(db, "q_settle")
    src.config = {"prefilter": "strategic"}
    sport = _at(db, src, "football", 20)
    sport.title, sport.raw_content = "Football cup final tonight", "The home team plays the cup final tonight. " * 5
    army = _at(db, src, "army", 20)
    army.title, army.raw_content = "Army receives new missile system", "The army receives a new missile system. " * 5
    short = _at(db, src, "short", 20)
    short.title, short.raw_content = "Hi", ""
    db.flush()
    pipeline.settle_cheap(db, None)
    assert sport.status == ProcessingStatus.IRRELEVANT and short.status == ProcessingStatus.INSUFFICIENT_TEXT
    assert army.status == ProcessingStatus.PENDING  # needs the model: left for the worker


def test_semantic_filter_scores_and_settles_pending_documents(db):
    """One text the embedding model cannot encode must not stop the others; an outage must not drop anything."""
    src = _source(db, "q_semantic")
    docs = {}
    for i, name in enumerate(("sport", "army", "broken")):
        docs[name] = _at(db, src, name, 21 + i)
        docs[name].title, docs[name].raw_content = f"SEM {name}", f"Plain sentence about {name}. " * 8
    db.flush()
    request = httpx.Request("POST", "http://embed.test")

    def down(_db, texts):
        raise httpx.ConnectError("down", request=request)

    assert relevance_service.score_pending(db, down) == 0 and docs["sport"].relevance_version is None

    def embed(_db, texts):
        if any("broken" in t for t in texts):
            raise httpx.HTTPStatusError("NaN", request=request, response=httpx.Response(500, request=request))
        return "ollama:bge-m3", [relevance._COEF if "army" in t else [-c for c in relevance._COEF] for t in texts]

    assert relevance_service.score_pending(db, embed, None) >= 3
    for d in docs.values():
        db.refresh(d)
    assert docs["broken"].relevance_score is None and docs["broken"].relevance_version == relevance.VERSION
    pipeline.settle_cheap(db, None)
    assert docs["sport"].status == ProcessingStatus.IRRELEVANT
    assert docs["army"].status == docs["broken"].status == ProcessingStatus.PENDING


def _named(db, src, title, day):
    r = _raw(db, src, title=title, body="Plain text. " * 10, url=f"https://q.test/{uuid.uuid4()}")
    r.published_at = datetime(2030, 1, day, tzinfo=UTC)
    db.flush()
    return r


def test_country_priority_orders_the_queue_and_is_admin_only(db, client, admin_headers, viewer_headers, fake_redis):
    src = _source(db, "q_country")
    tr = _named(db, src, "QP Türkiye tests a new missile", 1)
    gr = _named(db, src, "QP Greece buys new missiles", 2)
    local = _named(db, src, "QP Greece: traffic accident", 3)
    other = _named(db, src, "QP Peru buys new missiles", 4)
    url = "/api/v1/queue/priority"
    assert client.get(url, headers=viewer_headers).status_code == 403
    cfg = client.get(url, headers=admin_headers).json()["defaults"]
    assert client.put(url, json=cfg, headers=viewer_headers).status_code == 403

    def titles():
        r = client.get("/api/v1/queue/documents", headers=admin_headers, params={"q": "QP "}).json()["items"]
        return [i["title"] for i in r], r

    cfg["impact_max"] = 0
    res = client.put(url, json=cfg, headers=admin_headers)
    assert res.status_code == 200, res.text
    assert res.json()["pending_by_group"]["turkiye"] >= 1
    order, items = titles()
    assert order == [tr.title, gr.title, local.title, other.title]
    assert items[0]["priority_country"] == "TR" and items[0]["priority_group"] == "turkiye"
    assert items[0]["position"] < items[1]["position"]

    # the administrator moves another country to the top: applies at once
    cfg["groups"].append({"key": "mine", "name": "Peru", "weight": 100, "countries": ["pe"]})
    cfg["groups"][0]["weight"] = 10
    assert client.put(url, json=cfg, headers=admin_headers).status_code == 200
    assert titles()[0][0] == other.title
    assert db.query(AuditLog).filter(AuditLog.action == "queue.priority_update").count() == 2

    # a share of every batch goes to the newest reports, whatever the country
    cfg["newest_share"] = 100
    client.put(url, json=cfg, headers=admin_headers)
    assert pipeline.pending_documents(db, 4) == [other.id, local.id, gr.id, tr.id]
    cfg["enabled"] = False
    client.put(url, json=cfg, headers=admin_headers)
    assert titles()[0] == [other.title, local.title, gr.title, tr.title]


def test_automatic_weight_is_scaled_among_countries_without_a_group(db, monkeypatch):
    monkeypatch.setattr(priority, "event_counts", lambda db: {"US": 500, "CA": 8, "JP": 1})
    w = priority.weights(db, priority.DEFAULT)
    assert w["US"] == (70.0, "partners") and w["CA"] == (45.0, "impact") and 0 < w["JP"][0] < 45


def test_country_priority_rejects_bad_input_and_survives_a_broken_setting(db, client, admin_headers):
    url = "/api/v1/queue/priority"
    cfg = client.get(url, headers=admin_headers).json()["defaults"]
    for patch in (
        {"impact_max": 500},
        {"groups": [cfg["groups"][0], cfg["groups"][0]]},
        {"groups": [{"key": "x", "name": "X", "weight": 5, "countries": ["QQ"]}]},
    ):
        assert client.put(url, json={**cfg, **patch}, headers=admin_headers).status_code == 422
    assert client.put(url, json=cfg, headers=admin_headers).status_code == 200
    db.get(SystemSetting, priority.KEY).value = {"groups": "broken"}  # e.g. through PATCH /settings
    db.flush()
    assert priority.load(db) == priority.DEFAULT
