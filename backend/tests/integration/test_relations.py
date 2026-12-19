"""Acts between states: extraction per report, daily share, grouped reading."""

import json
from datetime import date

from sqlalchemy import select

from app.ai.providers import ProviderUnavailableError
from app.models import AIModel, AIProcessingLog, DocumentRelation, Event, ProcessedDocument
from app.services import pipeline, relations, visibility
from tests.integration.test_pipeline import _raw, fake_embedder, src  # noqa: F401  (src is a fixture)
from tests.integration.test_titles import GOOD, _providers
from tests.unit.test_ai_unit import _x

ACT = {
    "a": "TR",
    "b": "IT",
    "type": "agreement",
    "stage": "signed_or_decided",
    "basis": "fact",
    "speaker": None,
    "timing": "current",
    "summary_tr": "Türkiye ve İtalya savunma anlaşması imzaladı.",
    "system": "SAMP/T",
    "quote": "signed a defence industry cooperation agreement in Rome",
}


def _out(*acts):
    return json.dumps({"acts": list(acts)})


def _report(db, src, url="https://pipe.test/r"):  # noqa: F811
    raw = _raw(db, src, url=url)
    out = pipeline.process_document(
        db, raw.id, providers_factory=_providers(_x().model_dump_json(), GOOD), embedder=fake_embedder
    )
    return db.get(Event, out.event_id)


def test_acts_are_stored_with_proof_and_served(client, db, src, viewer_headers):  # noqa: F811
    ev = _report(db, src)
    assert relations.waiting(db) == 1
    bad = _out(ACT, {**ACT, "b": "US", "quote": "the United States agreed to pay"})
    r = relations.refresh(db, _providers(bad, bad))
    assert (r["reports"], r["relations"], r["dropped"]) == (1, 1, 1) and relations.waiting(db) == 0
    rel, text = db.execute(select(DocumentRelation, ProcessedDocument.clean_text).join(ProcessedDocument)).one()
    assert text[rel.span_start : rel.span_end] == rel.quote == ACT["quote"]
    log = db.scalar(select(AIProcessingLog).where(AIProcessingLog.task == "relations"))
    assert log.unsupported_fields[0]["reason"] == "quote not in the report"

    body = client.get("/api/v1/countries/it/acts", headers=viewer_headers).json()
    (topic,) = body["topics"]
    assert topic["partner"] == "TR" and topic["reports"] == 1 and topic["acts"][0]["event_id"] == str(ev.id)
    assert client.get("/api/v1/countries/IT/acts?partner=EU", headers=viewer_headers).json()["topics"] == []
    assert client.get("/api/v1/countries/IT/acts?partner=IT", headers=viewer_headers).status_code == 422
    assert client.get("/api/v1/countries/IT/acts").status_code == 401
    ev.event_date, ev.event_date_precision = date(2026, 1, 1), "year"
    db.flush()
    (topic,) = client.get("/api/v1/countries/IT/acts", headers=viewer_headers).json()["topics"]
    assert topic["last"] == "2026-12-16"  # only the year is known: the day of the report
    visibility.hide(ev, "test")
    db.flush()
    assert client.get("/api/v1/countries/IT/acts", headers=viewer_headers).json()["topics"] == []


def test_unreachable_model_stops_and_invalid_answer_is_marked(db, src):  # noqa: F811
    _report(db, src)
    assert "off" in relations.refresh(db, _providers(ProviderUnavailableError("off campus")))["stopped"]
    assert relations.waiting(db) == 1
    assert relations.refresh(db, _providers("{broken"))["failed"] == 1
    assert relations.waiting(db) == 0 and db.scalar(select(DocumentRelation)) is None


def test_part_of_the_daily_limit_is_left_for_new_reports(db, src):  # noqa: F811
    _report(db, src)
    db.scalar(select(AIModel).where(AIModel.is_default.is_(True), AIModel.purpose == "chat")).daily_limit = 2
    db.flush()
    assert relations.refresh(db, _providers(_out(ACT)))["stopped"] == "daily share used"
    assert relations.waiting(db) == 1


def test_translated_quote_gets_one_more_chance(db, src):  # noqa: F811
    _report(db, src)
    translated = _out({**ACT, "quote": "Roma'da savunma sanayii iş birliği anlaşması imzaladı"})
    r = relations.refresh(db, _providers(translated, _out(ACT)))
    assert (r["relations"], r["dropped"], r["failed"]) == (1, 0, 0)
    logs = db.scalars(select(AIProcessingLog).where(AIProcessingLog.task == "relations")).all()
    assert sorted(entry.attempt for entry in logs) == [1, 2]  # both count towards the daily limit
