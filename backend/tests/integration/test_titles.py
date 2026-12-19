"""Turkish titles: own wording of Turkish reports, separate translation of the others, undo."""

import json

import pytest
from sqlalchemy import select

from app.ai.providers import ProviderUnavailableError
from app.ai.titles import TITLE_VERSION, build_messages, left_in_english, translate_title
from app.models import AIModel, AIProcessingLog, Event, ProcessedDocument, Translation
from app.services import pipeline, titles
from tests.integration.test_pipeline import _raw, fake_embedder, src  # noqa: F401  (src is a fixture)
from tests.unit.test_ai_unit import ScriptedProvider, _x

GOOD = json.dumps({"title_tr": "Türkiye ile İtalya anlaşma imzaladı"})


def _providers(*outputs, is_default=True):
    prov = None

    def f(db):
        nonlocal prov
        row = db.scalar(select(AIModel).where(AIModel.is_default.is_(is_default), AIModel.purpose == "chat"))
        prov = prov or ScriptedProvider(list(outputs), model=row.model)
        return [(row, prov)]

    return f


def _event(db, src, *title_outputs, url="https://pipe.test/t", **raw):  # noqa: F811
    doc = _raw(db, src, url=url, **raw)
    out = pipeline.process_document(
        db, doc.id, providers_factory=_providers(_x().model_dump_json(), *title_outputs), embedder=fake_embedder
    )
    return db.get(Event, out.event_id)


def test_new_event_gets_a_separately_translated_title(db, src):  # noqa: F811
    ev = _event(db, src, GOOD)
    assert ev.title_tr == "Türkiye ile İtalya anlaşma imzaladı" and ev.title_tr_version.startswith(f"{TITLE_VERSION}:")
    row = db.scalar(select(Translation).where(Translation.target_language == "tr", Translation.text == ev.title_tr))
    assert row.model_version == ev.title_tr_version
    log = db.scalar(select(AIProcessingLog).where(AIProcessingLog.event_id == ev.id, AIProcessingLog.task == "title"))
    assert log.status == "ok" and log.ai_model_id


def test_unreachable_model_keeps_the_extraction_title_and_is_tried_again(db, src):  # noqa: F811
    ev = _event(db, src, ProviderUnavailableError("off campus"))
    assert ev.title_tr == "Türkiye ve İtalya anlaşma imzaladı" and ev.title_tr_version is None
    assert titles.waiting(db) == 1
    assert titles.refresh(db, _providers(ProviderUnavailableError("still")))["postponed"] == 1
    assert titles.refresh(db, _providers(GOOD))["translated"] == 1
    assert titles.waiting(db) == 0 and ev.title_tr_previous == "Türkiye ve İtalya anlaşma imzaladı"
    assert titles.undo(db) == 1 and ev.title_tr == "Türkiye ve İtalya anlaşma imzaladı"
    assert titles.waiting(db) == 0 and titles.undo(db) == 0  # restored titles are not replaced again


def test_fallback_model_never_translates_titles(db, src):  # noqa: F811
    assert titles.default_model(_providers(is_default=False)(db)) is None


def test_turkish_headline_is_used_as_written(db, src):  # noqa: F811
    ev = _event(db, src, ProviderUnavailableError("x"))
    pd = db.scalar(select(ProcessedDocument).where(ProcessedDocument.title == ev.title))
    pd.language = "tr"
    db.flush()
    assert titles.refresh(db, lambda _db: [])["original"] == 1  # no model needed
    assert ev.title_tr == ev.title and ev.title_tr_version == "original"


def test_rejected_translation_keeps_the_old_title(db, src):  # noqa: F811
    bad = json.dumps({"title_tr": "Türkiye 99 uçak aldı"})
    ev = _event(db, src, bad, bad)
    assert ev.title_tr == "Türkiye ve İtalya anlaşma imzaladı" and ev.title_tr_version == titles.REJECTED
    assert titles.waiting(db) == 0


def test_title_edited_by_a_person_is_final(client, db, src, admin_headers):  # noqa: F811
    ev = _event(db, src, ProviderUnavailableError("x"))
    r = client.patch(f"/api/v1/events/{ev.id}", json={"title_tr": "Elle yazıldı"}, headers=admin_headers)
    assert r.status_code == 200
    db.expire_all()
    assert titles.waiting(db) == 0 and db.get(Event, ev.id).title_tr_version == "person"


def test_retry_tells_the_model_what_was_wrong():
    p = ScriptedProvider(["{broken", GOOD])
    result = translate_title(p, "Türkiye and Italy sign deal", None)
    assert result.title and [a.status for a in result.attempts] == ["invalid_json", "ok"]
    assert "Rejected" in p.calls[1][-1].content


def test_half_english_and_missing_country_are_sent_back():
    assert left_in_english("Firkateyn 'Formion': Hellenic Navy's video on the delivery of the third Belharra")
    assert not left_in_english("Türkiye, 'Made in EU' ve \"Return of the King\" için on ülkeyle görüştü")
    half, no_country, good = (
        json.dumps({"title_tr": t})
        for t in (
            "Siber attack of the bakanlık",
            "Dışişleri Bakanlığı sistemleri kapattı",
            "ABD Dışişleri sistemleri kapattı",
        )
    )
    head = "State Department Pulls Systems Offline"
    assert translate_title(ScriptedProvider([no_country, good]), head, None).title.startswith("ABD")
    assert translate_title(ScriptedProvider([half, half]), head, None).title is None
    # a name alone never throws a correct translation away
    assert translate_title(ScriptedProvider([no_country, no_country]), head, None).title.startswith("Dışişleri")


@pytest.mark.parametrize("headline", ["Συνάντηση με τον Άιζενκοτ", "Айзенкот в Киеве", "Eisenkot to meet Trump"])
def test_known_names_are_given_in_their_turkish_spelling(headline):
    assert "NAMES: Eisenkot" in build_messages(headline, None)[-1].content
    assert "NAMES" not in build_messages("Exercise starts", None)[-1].content
