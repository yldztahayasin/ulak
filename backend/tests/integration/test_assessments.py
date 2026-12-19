"""AI assessment of two countries: evidence, checks on the answer, storing, reading, review."""

import json
import uuid

from sqlalchemy import select

from app.models import AIProcessingLog, AuditLog, CountryAssessment
from app.services import assessments, relations
from tests.integration.test_pipeline import src  # noqa: F401  (a fixture)
from tests.integration.test_relations import ACT, _out, _report
from tests.integration.test_titles import _providers

URL = "/api/v1/relations/TR/IT/assessment"


def _answer(**kw) -> str:
    good = {"text": "Türkiye anlaşmanın uygulanmasını isteyecek.", "refs": ["G1"]}
    more = {"country": "TR", "likelihood": "likely", "reason": "Anlaşma imzalandı.", "signs": ["Resmî açıklama"]}
    return json.dumps(
        {
            "summary": {"text": "İki ülke savunma alanında yakınlaşıyor.", "refs": ["G1"]},
            "aims": [{**good, "country": "IT"}],
            "outlook": [
                {**good, **more},
                {**good, **more, "text": "Türkiye 48 füze satın alacak."},
                {**good, **more, "refs": ["G9"]},
            ],
            "counter": {"text": "Anlaşma onaylanmazsa süreç durabilir.", "refs": ["G1"]},
            "gaps": ["Anlaşmanın kapsamı bilinmiyor."],
            "confidence": "high",
            "confidence_reason": "Tek haber var.",
        }
        | kw
    )


def test_assessment_is_made_checked_served_and_reviewed(client, db, src, viewer_headers, admin_headers, monkeypatch):  # noqa: F811
    _report(db, src)
    relations.refresh(db, _providers(_out(ACT)))
    sent = []
    monkeypatch.setattr("app.workers.tasks.assess_countries.delay", sent.append)
    assert client.get(URL).status_code == 401 and client.post(URL).status_code == 401
    assert client.post("/api/v1/relations/TR/TR/assessment", headers=viewer_headers).status_code == 422
    assert client.post(URL, headers=viewer_headers).json()["pending"] is True
    client.post("/api/v1/relations/it/tr/assessment", headers=viewer_headers)  # the same pair: not asked twice
    assert len(sent) == 1

    row = db.get(CountryAssessment, uuid.UUID(sent[0]))
    assert assessments.make(db, row, _providers(_answer())) == "done"
    body = client.get(URL, headers=viewer_headers).json()
    assert body["pending"] is False and body["outdated"] is False
    c = body["assessment"]["content"]
    (kept,) = c["outlook"]  # an invented number and an unknown reference are left out
    assert kept["likelihood"] == "possible" and c["confidence"] == "low"  # one source allows no more
    assert body["assessment"]["evidence"][0]["n"] == "G1"
    assert not any("2017" in e["text"] for e in body["assessment"]["evidence"])  # the Russia-only dataset
    log = db.scalar(select(AIProcessingLog).where(AIProcessingLog.task == "assessment"))
    assert {d["reason"] for d in log.unsupported_fields} == {"number not in the evidence", "unknown evidence"}

    (p,) = client.get("/api/v1/stats/patterns", headers=viewer_headers).json()["patterns"]
    assert p["expected"]["text"] == kept["text"]

    review = f"/api/v1/assessments/{row.id}/review"
    assert client.post(review, json={"review": "rejected"}, headers=viewer_headers).status_code == 403
    done = client.post(review, json={"review": "rejected", "note": "zayıf"}, headers=admin_headers).json()
    assert (done["review"], done["review_note"]) == ("rejected", "zayıf")
    assert db.scalar(select(AuditLog).where(AuditLog.action == "assessment.review")) is not None
    (p,) = client.get("/api/v1/stats/patterns", headers=viewer_headers).json()["patterns"]
    assert p["expected"] is None  # a rejected assessment is not advertised


def test_failures_are_told_and_keep_the_earlier_assessment(db, src):  # noqa: F811
    row = assessments.request(db, "TR", "IT", None)
    assert assessments.make(db, row, _providers()) == "failed" and row.error == "no_present_acts"
    _report(db, src)
    relations.refresh(db, _providers(_out(ACT)))
    row = assessments.request(db, "TR", "IT", None)
    assert assessments.make(db, row, lambda db: []) == "failed" and row.error == "daily_limit"
    assessments.make(db, assessments.request(db, "IT", "TR", None), _providers(_answer()))
    bad = _answer(summary={"text": "Fırlatma noktası sınırın yakınında.", "refs": ["G1"]})
    row = assessments.request(db, "TR", "IT", None)
    assert assessments.make(db, row, _providers(bad, "not json")) == "failed"
    got = assessments.read(db, "TR", "IT")
    assert got["error"] == "unsupported_answer" and got["assessment"]["content"]["summary"]


def test_refresh_leaves_single_source_pairs_to_people(db, src):  # noqa: F811
    _report(db, src)
    relations.refresh(db, _providers(_out(ACT)))
    assert assessments.refresh(db, _providers()) == {"made": 0, "unchanged": 0, "stopped": None}
