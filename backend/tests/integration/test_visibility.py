"""Irrelevant events are hidden from every view, never deleted, and can be shown again."""

import uuid

import pytest
from sqlalchemy import select

from app.domain.enums import ReviewStatus
from app.models import Event, RawDocument
from app.services import pipeline, visibility
from tests.integration.test_pipeline import _factory, _raw, fake_embedder, src  # noqa: F401
from tests.unit.test_ai_unit import _x


@pytest.fixture()
def make(db, src):  # noqa: F811
    def f(score):
        raw = _raw(db, src, url=f"https://pipe.test/{uuid.uuid4()}")
        raw.relevance_score = score
        out = pipeline.process_document(
            db, raw.id, providers_factory=_factory(_x().model_dump_json()), embedder=fake_embedder, force=True
        )
        return db.get(Event, out.event_id), raw

    return f


def _listed(client, headers, **params):
    r = client.get("/api/v1/events", params={"page_size": 100, **params}, headers=headers)
    assert r.status_code == 200
    return {e["id"] for e in r.json()["items"]}


def test_bulk_hide_and_undo(db, client, admin_headers, make):
    ev, raw = make(0.05)
    assert str(ev.id) in _listed(client, admin_headers)
    raw.relevance_score = 0.3
    db.flush()
    assert ev not in visibility.low_relevance(db, 0.2)
    raw.relevance_score = None
    db.flush()
    assert ev not in visibility.low_relevance(db, 0.2)  # unscored: not decided
    raw.relevance_score = 0.05
    db.flush()
    assert ev in visibility.hide_low_relevance(db, 0.2)
    assert str(ev.id) not in _listed(client, admin_headers)
    assert str(ev.id) in _listed(client, admin_headers, hidden=True)
    params = {"reason": "unreviewed", "page_size": 100}
    queue = client.get("/api/v1/verification/queue", params=params, headers=admin_headers)
    assert str(ev.id) not in {e["id"] for e in queue.json()["items"]}
    assert client.get(f"/api/v1/events/{ev.id}", headers=admin_headers).json()["hidden_at"]
    assert not pipeline.touched_by_person(db, ev)  # an automatic decision
    assert visibility.show_auto_hidden(db) >= 1
    assert str(ev.id) in _listed(client, admin_headers)


def test_reviewed_event_is_not_hidden_in_bulk(db, make):
    ev, _ = make(0.05)
    ev.review_status = ReviewStatus.APPROVED
    db.flush()
    assert ev not in visibility.low_relevance(db, 0.2)


def test_person_hides_and_shows(db, client, admin_headers, viewer_headers, make):
    ev, _ = make(0.9)
    url = f"/api/v1/events/{ev.id}"
    assert client.patch(url, json={"hidden": True}, headers=viewer_headers).status_code == 403
    assert client.patch(url, json={"hidden": True, "note": "spor"}, headers=admin_headers).json()["hidden_at"]
    assert visibility.show_auto_hidden(db) == 0 and ev.hidden_reason == "spor"
    assert client.patch(url, json={"hidden": False}, headers=admin_headers).json()["hidden_at"] is None
    assert str(ev.id) in _listed(client, admin_headers)


def test_new_report_is_not_merged_into_a_hidden_event(db, make):
    ev, _ = make(0.05)
    visibility.hide(ev, "relevance<0.2")
    db.flush()
    other, _ = make(0.9)
    assert other.id != ev.id and other.hidden_at is None


def test_processed_again_and_irrelevant_hides_the_event(db, make):
    ev, raw = make(0.9)
    out = pipeline.process_document(
        db,
        raw.id,
        providers_factory=_factory(_x(is_relevant=False).model_dump_json()),
        embedder=fake_embedder,
        force=True,
    )
    assert out.status.value == "irrelevant"
    assert db.scalar(select(Event.hidden_at).where(Event.id == ev.id)) is not None
    assert db.get(RawDocument, raw.id) is not None
