"""AI area summary on the safety page: request, make with checks, serve with event links, outdated, errors."""

import json
import uuid

from sqlalchemy import select

from app.models import AIProcessingLog, AreaSummary
from app.services import area_summaries
from tests.integration.test_safety import _area, _event
from tests.integration.test_titles import _providers


def _answer(*sentences) -> str:
    return json.dumps({"sentences": [{"text": t, "refs": r} for t, r in sentences]})


def test_area_summary_is_made_checked_and_served(db, client, viewer_headers, gazetteer, monkeypatch):  # noqa: F811
    ev = _event(db, "as_a")
    lazio = _area(db, "Lazio")
    url = f"/api/v1/safety/areas/{lazio}/summary"
    sent = []
    monkeypatch.setattr("app.workers.tasks.summarize_area.delay", sent.append)
    assert client.get(url).status_code == 401 and client.post(url).status_code == 401
    assert client.get(url, headers=viewer_headers).json() == {
        "pending": False,
        "error": None,
        "summary": None,
        "outdated": False,
    }
    assert client.post(url, headers=viewer_headers).json()["pending"] is True
    client.post(url, headers=viewer_headers)  # already being made: not asked twice
    assert len(sent) == 1

    row = db.get(AreaSummary, uuid.UUID(sent[0]))
    assert row.status == "queued" and row.days == 90
    answer = _answer(
        ("Son 90 günde 1 olay bildirildi; 1 tanesi güvenlikle ilgili.", ["C"]),
        ("Haber Roma'da geçen bir olayı anlatıyor.", ["E1"]),
        ("Bölge şu anda tehlikeli, gitmeyin.", ["E1"]),  # judges and advises: dropped
    )
    assert area_summaries.make(db, row, _providers(answer)) == "done"
    body = client.get(url, headers=viewer_headers).json()
    assert body["pending"] is False and body["outdated"] is False and body["error"] is None
    s = body["summary"]
    assert [x["refs"] for x in s["sentences"]] == [["C"], ["E1"]]
    assert s["sentences"][1]["event_ids"] == [str(ev.id)]  # the link back to the listed event
    assert s["sentences"][0]["event_ids"] == []
    log = db.scalar(select(AIProcessingLog).where(AIProcessingLog.task == "area_summary"))
    assert log.prompt_version == "area-sum-v2"
    assert [d["reason"] for d in log.unsupported_fields] == ["judges safety, advises or predicts"]
    assert not any("lat" in e or "lon" in e for e in row.evidence)  # names and headlines only

    _event(db, "as_b")  # a new report in the area: the summary no longer matches the list
    assert client.get(url, headers=viewer_headers).json()["outdated"] is True


def test_area_summary_failures(db, client, viewer_headers, gazetteer):  # noqa: F811
    assert client.get("/api/v1/safety/areas/999999/summary", headers=viewer_headers).status_code == 404
    assert client.post("/api/v1/safety/areas/999999/summary", headers=viewer_headers).status_code == 404

    lazio = _area(db, "Lazio")
    row = area_summaries.request(db, lazio, None)
    assert area_summaries.make(db, row, _providers()) == "failed" and row.error == "no_events"  # no model call

    _event(db, "as_c")
    row = area_summaries.request(db, lazio, None)
    bad = _answer(("Bölge güvenli değil.", ["E1"]))
    assert area_summaries.make(db, row, _providers(bad, "not json")) == "failed"  # retried once, then given up
    assert row.error == "unsupported_answer"
    assert area_summaries.read(db, lazio)["error"] == "unsupported_answer"
