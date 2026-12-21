import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.domain.enums import DataOrigin, ProcessingStatus, ReviewStatus, SourceStatus, VerificationStatus
from app.models import (
    AIModel,
    AIProcessingLog,
    Event,
    EventClaim,
    EventEmbedding,
    EventLocation,
    EventSource,
    ProcessedDocument,
    RawDocument,
    Source,
    Translation,
)
from app.services import pipeline
from tests.unit.test_ai_unit import ScriptedProvider, _x

TEXT = (
    "Türkiye and Italy signed a defence industry cooperation agreement in Rome on 15 December 2026. "
    "The deal, announced by SSB, covers joint production of SAMP/T air defence systems."
)


@pytest.fixture()
def src(db):
    s = Source(
        slug="pipe_src",
        name="Pipe",
        url="https://pipe.test",
        source_type="government",
        access_method="rss",
        connector="rss",
        status=SourceStatus.ACTIVE,
        is_primary_source=True,
    )
    db.add(s)
    db.flush()
    return s


def _raw(db, src, title="Türkiye and Italy sign deal", body=TEXT, origin=DataOrigin.REAL, url="https://pipe.test/a"):
    r = RawDocument(
        source_id=src.id,
        url=url,
        url_normalized=url,
        title=title,
        raw_content=body,
        published_at=datetime(2026, 12, 16, tzinfo=UTC),
        data_origin=origin,
        language_hint="en",
    )
    db.add(r)
    db.flush()
    return r


def _factory(*outputs, title_tr=None):
    def f(db):
        row = db.scalar(select(AIModel).where(AIModel.name == "ollama-chat-default"))
        responses = list(outputs)
        if title_tr is not None:
            response = json.dumps({"title_tr": title_tr}, ensure_ascii=False)
            responses.extend([response, response])
        return [(row, ScriptedProvider(responses, model=row.model))]

    return f


def fake_embedder(db, texts):
    return "test:emb", [[0.1] * 1024 for _ in texts]


def test_relevant_document_creates_traceable_event(db, src):
    raw = _raw(db, src)
    out = pipeline.process_document(
        db,
        raw.id,
        providers_factory=_factory("{bad json", _x().model_dump_json(), title_tr="Türkiye ve İtalya anlaşma imzaladı"),
        embedder=fake_embedder,
    )
    assert out.status == ProcessingStatus.PROCESSED and out.event_id
    ev = db.get(Event, out.event_id)
    assert {c.country_iso2 for c in ev.countries} == {"TR", "IT"}
    assert ev.event_date.isoformat() == "2026-12-15" and ev.event_date_precision == "day"
    assert ev.verification_status == VerificationStatus.PRIMARY_SOURCE_SUPPORTED  # primary source, single doc
    assert ev.geom is None  # never fabricated; country-level geometry comes from the boundary dataset later
    assert ev.data_origin == DataOrigin.REAL and ev.sources[0].url == raw.url

    pd = db.scalar(select(ProcessedDocument).where(ProcessedDocument.raw_document_id == raw.id))
    claims = db.scalars(select(EventClaim).where(EventClaim.event_id == ev.id)).all()
    assert claims and all(pd.clean_text[c.span_start : c.span_end] == c.quote for c in claims)
    unsupported = {u["field"] for u in pd.extraction["unsupported"]}
    assert {"country", "claim"} <= unsupported  # US + invented figure dropped
    locs = db.scalars(select(EventLocation).where(EventLocation.event_id == ev.id)).all()
    assert [loc.name for loc in locs] == ["Rome"] and locs[0].geom is None

    logs = db.scalars(select(AIProcessingLog).where(AIProcessingLog.processed_document_id == pd.id)).all()
    extraction_logs = sorted((entry for entry in logs if entry.task != "title"), key=lambda entry: entry.attempt)
    title_logs = sorted((entry for entry in logs if entry.task == "title"), key=lambda entry: entry.attempt)
    assert [entry.status for entry in extraction_logs] == ["invalid_json", "ok"]
    assert [entry.status for entry in title_logs] == ["ok"]
    assert ev.title_tr == "Türkiye ve İtalya anlaşma imzaladı"
    assert db.get(EventEmbedding, ev.id) is not None
    assert db.scalars(select(Translation).where(Translation.processed_document_id == pd.id)).all()
    assert raw.status == ProcessingStatus.PROCESSED


def test_irrelevant_document(db, src):
    raw = _raw(db, src, title="Exam results announced", body="The exam results were announced today for students.")
    x = _x(
        is_relevant=False,
        category=None,
        subcategory=None,
        countries=[],
        organizations=[],
        locations=[],
        claims=[],
        event_date=None,
    )
    out = pipeline.process_document(db, raw.id, providers_factory=_factory(x.model_dump_json()), embedder=fake_embedder)
    assert out.status == ProcessingStatus.IRRELEVANT and out.event_id is None
    assert db.scalar(select(Event).where(Event.title == "Exam results announced")) is None


def test_insufficient_text_skips_llm(db, src):
    raw = _raw(db, src, title=None, body=None, url="https://pipe.test/empty")
    calls = []
    out = pipeline.process_document(
        db, raw.id, providers_factory=lambda d: calls.append(1) or [], embedder=fake_embedder
    )
    assert out.status == ProcessingStatus.INSUFFICIENT_TEXT and calls == []


def test_all_attempts_invalid_marks_failed(db, src):
    raw = _raw(db, src, url="https://pipe.test/f")
    out = pipeline.process_document(db, raw.id, providers_factory=_factory("x", "y", "z"), embedder=fake_embedder)
    assert out.status == ProcessingStatus.FAILED and raw.status == ProcessingStatus.FAILED


def test_no_provider_leaves_pending(db, src):
    raw = _raw(db, src, url="https://pipe.test/p")
    out = pipeline.process_document(db, raw.id, providers_factory=lambda d: [], embedder=fake_embedder)
    assert out.status == ProcessingStatus.PENDING and raw.status == ProcessingStatus.PENDING


def test_hallucinated_summary_is_dropped(db, src):
    raw = _raw(db, src, url="https://pipe.test/h")
    x = _x(summary_en="Defense Minister Crosetto signed a 2 billion euro deal.", summary_tr="2 milyar avroluk anlaşma.")
    out = pipeline.process_document(db, raw.id, providers_factory=_factory(x.model_dump_json()), embedder=fake_embedder)
    ev = db.get(Event, out.event_id)
    assert ev.summary_en is None and ev.summary_tr is None


def test_demo_origin_propagates(db, src):
    raw = _raw(db, src, origin=DataOrigin.DEMO, url="https://pipe.test/demo")
    out = pipeline.process_document(
        db, raw.id, providers_factory=_factory(_x().model_dump_json()), embedder=fake_embedder
    )
    assert db.get(Event, out.event_id).data_origin == DataOrigin.DEMO


def test_ai_api_endpoints(client, db, src, admin_headers, viewer_headers):
    raw = _raw(db, src, url="https://pipe.test/api")
    pipeline.process_document(db, raw.id, providers_factory=_factory(_x().model_dump_json()), embedder=fake_embedder)
    models = client.get("/api/v1/ai/models", headers=admin_headers).json()
    assert any(m["purpose"] == "embedding" for m in models)
    assert "api_key" not in json.dumps(models).lower()
    assert client.get("/api/v1/ai/models", headers=viewer_headers).status_code == 403
    mid = next(m["id"] for m in models if m["name"] == "ollama-chat-default")
    assert (
        client.patch(f"/api/v1/ai/models/{mid}", json={"fallback_model_id": mid}, headers=admin_headers).status_code
        == 422
    )
    r = client.patch(f"/api/v1/ai/models/{mid}", json={"temperature": 0.0}, headers=admin_headers)
    assert r.json()["temperature"] == 0.0
    analysis = client.get(f"/api/v1/ai/documents/{raw.id}", headers=viewer_headers).json()
    assert analysis["original_text"] and analysis["ai_summary"]["label"] == "AI-generated summary"
    logs = client.get("/api/v1/ai/logs", headers=admin_headers).json()
    assert logs["total"] >= 1
    stats = client.get("/api/v1/ai/stats", headers=viewer_headers).json()
    assert "documents" in stats


def test_keyword_prefilter_skips_llm_for_opted_in_source(db, src):
    def no_llm(db_):
        raise AssertionError("LLM must not be called for pre-filtered documents")

    src.config = {"prefilter": "strategic"}
    sport = "Galatasaray won the derby 2-1 on Sunday evening; fans celebrated in the streets until late at night."
    raw = _raw(db, src, title="Derby result", body=sport, url="https://pipe.test/sport")
    out = pipeline.process_document(db, raw.id, providers_factory=no_llm, embedder=fake_embedder)
    assert out.status == ProcessingStatus.IRRELEVANT and out.reason == "prefilter"
    pd = db.scalar(select(ProcessedDocument).where(ProcessedDocument.raw_document_id == raw.id))
    assert "prefilter" in pd.extraction["reason"]
    # strategic vocabulary still goes to the LLM
    raw2 = _raw(db, src, url="https://pipe.test/deal")
    ok = pipeline.process_document(
        db, raw2.id, providers_factory=_factory(_x().model_dump_json()), embedder=fake_embedder
    )
    assert ok.status == ProcessingStatus.PROCESSED


def _again(db, raw, **kw):
    return pipeline.process_document(
        db, raw.id, providers_factory=_factory(_x(**kw).model_dump_json()), embedder=fake_embedder, force=True
    )


def test_processing_again_refreshes_the_same_event(db, src):
    raw = _raw(db, src, url="https://pipe.test/again")
    first = pipeline.process_document(
        db, raw.id, providers_factory=_factory(_x().model_dump_json()), embedder=fake_embedder
    )
    pd = db.scalar(select(ProcessedDocument).where(ProcessedDocument.raw_document_id == raw.id))

    def rows():
        db.expire_all()
        ev = db.get(Event, first.event_id)
        n = [
            db.scalar(select(func.count()).select_from(m).where(m.processed_document_id == pd.id))
            for m in (EventSource, EventClaim, Translation)
        ]
        places = db.scalar(select(func.count()).where(EventLocation.event_id == ev.id))
        return n, {c.country_iso2 for c in ev.countries}, places, ev.source_count

    before = rows()
    assert before[0][2] > 0  # has a translated title: the row that used to collide
    for _ in range(2):
        out = _again(db, raw)
        assert out.status == ProcessingStatus.PROCESSED and out.event_id == first.event_id
        assert rows() == before


def test_processing_again_never_overwrites_a_reviewed_event(db, src):
    raw = _raw(db, src, url="https://pipe.test/reviewed")
    out = pipeline.process_document(
        db, raw.id, providers_factory=_factory(_x().model_dump_json()), embedder=fake_embedder
    )
    ev = db.get(Event, out.event_id)
    ev.title_tr, ev.review_status = "Elle düzeltildi", ReviewStatus.APPROVED
    db.flush()

    def no_llm(_db):
        raise AssertionError("no model call for a reviewed event")

    again = pipeline.process_document(db, raw.id, providers_factory=no_llm, embedder=fake_embedder, force=True)
    assert again.event_id == out.event_id and "person" in again.reason
    db.expire_all()
    assert db.get(Event, out.event_id).title_tr == "Elle düzeltildi"
