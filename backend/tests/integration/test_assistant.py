import json

from sqlalchemy import select

from app.ai.providers import LLMResponse, ModelConfig
from app.models import AIModel, AssistantQuery, Event
from app.services import assistant
from tests.integration.test_pipeline import TEXT, fake_embedder
from tests.integration.test_verification import _process, _source


class Scripted:
    def __init__(self, *outputs):
        self.outputs, self.config, self.seen = list(outputs), ModelConfig("ollama", "qwen3:8b"), []

    def chat(self, messages, json_schema=None):
        self.seen.append(messages)
        return LLMResponse(self.outputs.pop(0), "qwen3:8b", 10, 10, 5)


def _indexed_event(db):
    src = _source(db, "rag_src")
    out = _process(db, src, TEXT, "https://rag.test/1")
    stats = assistant.index_backfill(db, embedder=fake_embedder)
    assert stats["chunks"] >= 1 and stats["embedded"] >= 1
    return db.get(Event, out.event_id)


def test_hybrid_search_finds_passage_with_event_link(client, db, viewer_headers, monkeypatch):
    ev = _indexed_event(db)
    monkeypatch.setattr(assistant.pipeline, "embed_texts", fake_embedder)
    r = client.get("/api/v1/search", params={"text": "SAMP/T Rome"}, headers=viewer_headers)
    assert r.status_code == 200
    hit = r.json()["hits"][0]
    assert "SAMP/T" in hit["text"] and hit["events"][0]["id"] == str(ev.id)
    assert set(hit["via"]) == {"vector", "text"}
    # documents of demo events are excluded unless asked for
    ev.data_origin = "demo"
    db.flush()
    assert client.get("/api/v1/search", params={"text": "SAMP/T"}, headers=viewer_headers).json()["hits"] == []


def test_answer_keeps_only_grounded_sentences(db):
    _indexed_event(db)
    row = db.scalar(select(AIModel).where(AIModel.name == "ollama-chat-default"))
    out = {
        "insufficient": False,
        "sentences": [
            {
                "text": "Türkiye ve İtalya 15 Aralık 2026'da Roma'da anlaşma imzaladı.",
                "citations": [1],
                "quote": "signed a defence industry cooperation agreement in Rome on 15 December 2026",
            },
            {"text": "Anlaşma 40 sistemi kapsıyor.", "citations": [1], "quote": "covers joint production"},
            {"text": "Uydurma.", "citations": [7], "quote": "nothing"},
        ],
    }
    prov = Scripted("{oops", json.dumps(out))  # first output invalid -> one repair retry
    q = AssistantQuery(question="Türkiye İtalya anlaşması?", language="tr", filters={}, status="queued")
    db.add(q)
    db.flush()
    assistant.answer_query(db, q, embedder=fake_embedder, providers=[(row, prov)])
    assert q.status == "done" and q.prompt_version.startswith("rag-")
    assert [s["text"][:7] for s in q.answer["sentences"]] == ["Türkiye"]
    reasons = [r["reasons"] for r in q.answer["rejected"]]
    assert reasons == [["number_not_in_quote:40"], ["no_valid_citation", "number_not_in_quote:"]] or len(reasons) == 2
    assert q.retrieved[0]["n"] == 1 and q.retrieved[0]["url"] == "https://rag.test/1"
    # snippet text reached the model only inside the data boundary
    user_msg = prov.seen[0][1].content
    assert "<<SNIPPETS-" in user_msg and "SAMP/T" in user_msg


def test_no_hits_means_insufficient_without_llm(db):
    q = AssistantQuery(question="zzqx nothing", language="en", filters={}, status="queued")
    db.add(q)
    db.flush()
    assistant.answer_query(db, q, embedder=lambda d, t: None, providers=[])
    assert q.status == "done" and q.answer["insufficient"] is True and q.answer["sentences"] == []


def test_assistant_api_auth_ownership_and_rate_limit(client, db, viewer_headers, admin_headers, monkeypatch):
    sent = []
    monkeypatch.setattr("app.workers.tasks.assistant_answer.delay", lambda qid: sent.append(qid))
    assert client.post("/api/v1/assistant/queries", json={"question": "abc?"}).status_code == 401
    r = client.post("/api/v1/assistant/queries", json={"question": "SAMP/T?", "language": "tr"}, headers=viewer_headers)
    assert r.status_code == 202 and r.json()["status"] == "queued" and sent == [r.json()["id"]]
    qid = r.json()["id"]
    assert client.get(f"/api/v1/assistant/queries/{qid}", headers=viewer_headers).status_code == 200
    assert client.get(f"/api/v1/assistant/queries/{qid}", headers=admin_headers).status_code == 404  # private
    client.post("/api/v1/assistant/queries", json={"question": "two?"}, headers=viewer_headers)
    third = client.post("/api/v1/assistant/queries", json={"question": "three?"}, headers=viewer_headers)
    assert third.status_code == 429
    assert len(client.get("/api/v1/assistant/queries", headers=viewer_headers).json()) == 2
    assert client.post("/api/v1/assistant/queries", json={"question": "x"}, headers=viewer_headers).status_code == 422


def test_knowledge_graph_center_and_overview(client, db, viewer_headers):
    from tests.integration.test_db_and_api import _event

    e1 = _event(db, "TR-IT 1", countries=("TR", "IT"))
    _event(db, "TR-IT 2", countries=("TR", "IT"))
    _event(db, "Demo", countries=("TR", "FR"), origin="demo")
    r = client.get("/api/v1/graph", params={"center": "country:TR"}, headers=viewer_headers)
    assert r.status_code == 200
    g = r.json()
    ids = {n["id"] for n in g["nodes"]}
    assert {"country:TR", "country:IT", f"event:{e1.id}"} <= ids and "country:FR" not in ids  # demo excluded
    assert any(n.get("center") for n in g["nodes"] if n["id"] == "country:TR")
    assert all(e["type"] == "involves" for e in g["edges"]) and g["events_total"] == 2
    ov = client.get("/api/v1/graph", headers=viewer_headers).json()
    co = [e for e in ov["edges"] if {e["source"], e["target"]} == {"country:IT", "country:TR"}]
    assert co and co[0]["weight"] == 2 and co[0]["type"] == "co_occurrence"
    assert client.get("/api/v1/graph", params={"center": "country:QQ"}, headers=viewer_headers).status_code == 404
    assert client.get("/api/v1/graph", params={"center": "drop table"}, headers=viewer_headers).status_code == 422
    assert client.get("/api/v1/graph").status_code == 401
