"""Uploaded documents are read in full for acts between states, present and past, with or without an event."""

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.ai import relations as ai
from app.domain.enums import DataOrigin, ProcessingStatus
from app.models import DocumentRelation, ProcessedDocument, RawDocument
from app.services import relations
from tests.integration.test_relations import ACT
from tests.integration.test_titles import _providers

NOW_QUOTE = "signed a defence industry cooperation agreement in Rome"
OLD_QUOTE = "In 1996 Türkiye and Italy agreed on joint naval training"
FILLER = "The committee met again and discussed the budget of the year. "


def _out(*acts):
    return json.dumps({"acts": list(acts)})


def _act(**kw):
    return {**ACT, "year": None, **kw}


OLD = _act(
    type="military_cooperation",
    system=None,
    timing="background",
    year=1996,
    quote=OLD_QUOTE,
    summary_tr="Türkiye ve İtalya ortak deniz eğitimi konusunda anlaştı.",
)


def _document(db, text, published, status=ProcessingStatus.IRRELEVANT):
    raw = RawDocument(
        url=f"upload:sha256:{hash(text)}",
        url_normalized=f"upload:sha256:{hash(text)}",
        title="Study on naval ties",
        raw_content=text,
        published_at=published,
        data_origin=DataOrigin.MANUAL,
        status=status,
    )
    db.add(raw)
    db.flush()
    pd = ProcessedDocument(
        raw_document_id=raw.id, clean_text=text, title=raw.title, language="en", data_origin=raw.data_origin
    )
    pd.status = status
    db.add(pd)
    db.flush()
    return raw


def test_parts_cover_the_text_without_gaps():
    text = FILLER * 300
    got = ai.parts(text)
    assert "".join(p for _, p in got) == text and all(text[at : at + len(p)] == p for at, p in got)
    assert all(len(p) <= ai.MAX_TEXT and p.endswith(".") for _, p in got[:-1])
    assert len(ai.parts(FILLER * 5000)) == ai.MAX_PARTS


def test_long_document_without_event_feeds_present_and_past(client, db, admin_headers):
    text = f"Türkiye and Italy {NOW_QUOTE}. " + FILLER * 120 + f"{OLD_QUOTE}. " + FILLER
    raw = _document(db, text, datetime.now(UTC) - timedelta(days=5))
    assert relations.waiting(db) == 1
    wrong_year = {**OLD, "year": 1987, "type": "agreement"}
    r = relations.refresh(db, _providers(_out(_act()), _out(OLD, OLD, wrong_year)))
    assert (r["reports"], r["relations"], r["dropped"]) == (1, 2, 2) and relations.waiting(db) == 0
    for rel in db.scalars(select(DocumentRelation)):
        assert text[rel.span_start : rel.span_end] == rel.quote  # offsets count from the start of the document

    (topic,) = client.get("/api/v1/countries/TR/acts", headers=admin_headers).json()["topics"]
    (act,) = topic["acts"]
    assert act["event_id"] is None and act["uploaded"] and act["title"] == "Study on naval ties"
    past = client.get("/api/v1/countries/TR/history?partner=IT", headers=admin_headers).json()
    (rec,) = past["records"]
    assert (rec["kind"], rec["year"], rec["document"]) == ("document_act", 1996, "Study on naval ties")
    (p,) = client.get("/api/v1/stats/patterns", headers=admin_headers).json()["patterns"]
    assert p["rule"] == "continuing" and p["past"]["documents"] == 1 and p["past"]["last_year"] == 1996
    docs = client.get("/api/v1/documents?origin=manual", headers=admin_headers).json()["items"]
    assert [d["acts"] for d in docs if d["id"] == str(raw.id)] == [2]


def test_old_or_undated_document_is_not_the_present(client, db, admin_headers):
    _document(db, f"Türkiye and Italy {NOW_QUOTE}. {FILLER}", datetime(2015, 3, 1, tzinfo=UTC))
    _document(db, f"Both {NOW_QUOTE}. {FILLER}", None)
    relations.refresh(db, _providers(_out(_act()), _out(_act())))
    assert sorted(db.scalars(select(DocumentRelation.act_year)), key=str) == [2015, None]
    assert client.get("/api/v1/stats/patterns", headers=admin_headers).json()["patterns"] == []


def test_document_still_in_the_pipeline_waits(db):
    _document(db, FILLER, None, status=ProcessingStatus.PENDING)
    assert relations.waiting(db) == 0
