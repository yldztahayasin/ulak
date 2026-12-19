import math

import pytest
from sqlalchemy import select

from app.domain.enums import RelationshipType, SourceStatus, VerificationStatus
from app.models import Contradiction, Event, EventClaim, EventRelationship, EventSource, Source
from app.services import pipeline
from tests.integration.test_pipeline import TEXT, _factory, _raw, fake_embedder
from tests.unit.test_ai_unit import _x


def _source(db, slug, primary=False, parent=None):
    s = Source(
        slug=slug,
        name=slug.upper(),
        url=f"https://{slug}.test",
        source_type="news_agency",
        access_method="rss",
        connector="rss",
        status=SourceStatus.ACTIVE,
        is_primary_source=primary,
        parent_agency=parent,
    )
    db.add(s)
    db.flush()
    return s


SECOND = (
    "Officials confirmed on Tuesday that Türkiye and Italy signed a new pact in Rome on 15 December 2026, "
    "which covers joint production of SAMP/T air defence systems, announced by SSB after a ceremony."
)


def _process(db, src, body, url, x=None, embedder=fake_embedder):
    raw = _raw(db, src, body=body, url=url)
    out = pipeline.process_document(
        db, raw.id, providers_factory=_factory((x or _x()).model_dump_json()), embedder=embedder
    )
    return out


def test_independent_reports_merge_and_raise_assessment(db):
    a, b = _source(db, "outlet_a"), _source(db, "gov_b", primary=True)
    first = _process(db, a, TEXT, "https://a.test/1")
    ev = db.get(Event, first.event_id)
    single_score = float(ev.source_assessment_score)
    assert ev.verification_status == VerificationStatus.SINGLE_SOURCE

    second = _process(db, b, SECOND, "https://b.test/1")
    assert second.event_id == first.event_id  # attached to the existing event
    db.refresh(ev)
    assert ev.source_count == 2 and ev.independent_source_count == 2
    assert ev.verification_status == VerificationStatus.MULTIPLE_SOURCES
    assert float(ev.source_assessment_score) > single_score
    keys = {c["key"] for c in ev.verification_breakdown["criteria"]}
    assert {"independent_sources", "primary_source", "corroboration"} <= keys
    merged = db.scalar(select(Event).where(Event.merged_into_id == ev.id))
    assert merged is not None
    rel = db.scalar(select(EventRelationship).where(EventRelationship.from_event_id == merged.id))
    assert rel.relationship_type == RelationshipType.MERGED_INTO and rel.details["reasons"]


def test_same_agency_counts_once(db):
    en, tr = _source(db, "agency_en", parent="anadolu"), _source(db, "agency_tr", parent="anadolu")
    first = _process(db, en, TEXT, "https://aa.test/en")
    second = _process(db, tr, SECOND, "https://aa.test/tr")
    ev = db.get(Event, first.event_id)
    assert second.event_id == first.event_id
    assert ev.source_count == 2 and ev.independent_source_count == 1
    assert ev.verification_status == VerificationStatus.SINGLE_SOURCE
    flags = sorted(s.is_independent for s in db.scalars(select(EventSource).where(EventSource.event_id == ev.id)))
    assert flags == [False, True]


def test_date_contradiction_marks_disputed_and_can_be_dismissed(db, client, admin_headers):
    a, b = _source(db, "c_a"), _source(db, "c_b")
    first = _process(db, a, TEXT, "https://c.test/1")
    body = SECOND.replace("15 December 2026", "18 December 2026")
    x = _x(event_date={"year": 2026, "month": 12, "day": 18, "evidence": "in Rome on 18 December 2026"})
    second = _process(db, b, body, "https://c.test/2", x=x)
    assert second.event_id == first.event_id
    ev = db.get(Event, first.event_id)
    assert ev.verification_status == VerificationStatus.DISPUTED and ev.has_contradictions
    c = db.scalar(select(Contradiction).where(Contradiction.event_id == ev.id))
    assert c.field == "event_date" and c.severity == "medium"

    evidence = client.get(f"/api/v1/events/{ev.id}/evidence", headers=admin_headers).json()
    assert len(evidence["documents"]) == 2
    for d in evidence["documents"]:
        assert d["claims"] and all(c["span_verified"] and c["quote"] for c in d["claims"])
    assert evidence["locations"][0]["geocoded"] is False  # named place, no invented coordinates
    detail = client.get(f"/api/v1/events/{ev.id}/verification", headers=admin_headers).json()
    assert detail["contradictions"][0]["claim_a"]["quote"]
    queue = client.get("/api/v1/verification/queue", headers=admin_headers).json()
    item = next(i for i in queue["items"] if i["id"] == str(ev.id))
    assert "contradictions" in item["reasons"] and {c["country_iso2"] for c in item["countries"]} == {"TR", "IT"}

    r = client.patch(
        f"/api/v1/contradictions/{c.id}", json={"status": "dismissed", "note": "timezone"}, headers=admin_headers
    )
    assert r.status_code == 200 and r.json()["event_verification_status"] == "multiple_sources"


def test_split_restores_separate_events(db, client, admin_headers, viewer_headers):
    a, b = _source(db, "s_a"), _source(db, "s_b")
    first = _process(db, a, TEXT, "https://s.test/1")
    _process(db, b, SECOND, "https://s.test/2")
    ev = db.get(Event, first.event_id)
    moving = db.scalar(select(EventSource).where(EventSource.event_id == ev.id, EventSource.source_id == b.id))
    assert (
        client.post(
            f"/api/v1/events/{ev.id}/split", json={"event_source_ids": [moving.id]}, headers=viewer_headers
        ).status_code
        == 403
    )
    r = client.post(f"/api/v1/events/{ev.id}/split", json={"event_source_ids": [moving.id]}, headers=admin_headers)
    assert r.status_code == 200, r.text
    new = db.get(Event, r.json()["new_event_id"])
    db.refresh(ev)
    assert ev.source_count == 1 and new.source_count == 1
    claims = db.scalars(select(EventClaim).where(EventClaim.event_id == new.id)).all()
    assert claims and {c.processed_document_id for c in claims} == {moving.processed_document_id}
    assert {c.country_iso2 for c in new.countries} == {"TR", "IT"}
    from app.services import verification as svc

    assert new.provenance["matched"] is True
    survivor, _ = svc.match_event(db, new)  # even if re-run, the human split is respected
    assert survivor.id == new.id and new.merged_into_id is None
    bad = client.post(f"/api/v1/events/{ev.id}/split", json={"event_source_ids": [moving.id]}, headers=admin_headers)
    assert bad.status_code == 422


def _vec(cos):
    return [cos, math.sqrt(1 - cos * cos)] + [0.0] * 1022


@pytest.mark.parametrize("decision", ["accept", "reject"])
def test_uncertain_match_becomes_review_candidate(db, client, admin_headers, decision):
    a, b = _source(db, f"u_a_{decision}"), _source(db, f"u_b_{decision}")
    vectors = iter([_vec(1.0), _vec(0.66)])

    def emb(db_, texts):
        return "test:emb", [next(vectors) for _ in texts]

    x2 = _x(
        title_en="Italy and Türkiye agreement",
        summary_en=None,
        summary_tr=None,
        organizations=[],
        locations=[],
        claims=[{"claim_type": "agreement", "text": "pact signed", "evidence": "signed a new pact"}],
    )
    body2 = "Türkiye and Italy signed a new pact, officials said on Tuesday after long talks in the capital."
    first = _process(db, a, TEXT, f"https://u.test/{decision}1", embedder=emb)
    second = _process(db, b, body2, f"https://u.test/{decision}2", x=x2, embedder=emb)
    assert second.event_id != first.event_id
    cands = client.get("/api/v1/verification/candidates", headers=admin_headers).json()["items"]
    cand = next(c for c in cands if {c["event_a"]["id"], c["event_b"]["id"]} == {first.event_id, second.event_id})
    assert "no shared anchor" in " ".join(cand["details"]["reasons"])

    r = client.post(
        f"/api/v1/verification/candidates/{cand['id']}/{decision}", json={"note": "checked"}, headers=admin_headers
    )
    assert r.status_code == 200, r.text
    if decision == "accept":
        assert r.json()["event_id"] == first.event_id  # older record kept
        assert db.get(Event, second.event_id).merged_into_id is not None
    else:
        rel = db.get(EventRelationship, cand["id"])
        assert rel.relationship_type == RelationshipType.RELATED
        assert db.get(Event, second.event_id).merged_into_id is None


def test_manual_merge_refuses_demo_real_mix(db, client, admin_headers):
    from app.domain.enums import DataOrigin

    a = _source(db, "m_a")
    real = _process(db, a, TEXT, "https://m.test/1")
    raw = _raw(db, a, origin=DataOrigin.DEMO, url="https://m.test/demo")
    demo = pipeline.process_document(
        db, raw.id, providers_factory=_factory(_x().model_dump_json()), embedder=fake_embedder
    )
    assert demo.event_id != real.event_id
    r = client.post(
        f"/api/v1/events/{demo.event_id}/merge", json={"target_event_id": real.event_id}, headers=admin_headers
    )
    assert r.status_code == 409
