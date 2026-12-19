import csv
import io
import json
import zipfile
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.models import Event, Notification, Report, ReportSchedule, SavedFilter, User
from app.reports import render
from app.services import notifications, reports
from tests.integration.test_db_and_api import _event

TODAY = datetime.now(UTC).date()


def _events(db):
    a = _event(db, '=HYPERLINK("http://evil")', countries=("TR", "IT"), d=TODAY)
    a.title_tr = "Türkiye ve İtalya ğüşıöç anlaşması"
    a.published_at = datetime.now(UTC)
    b = _event(db, "<script>alert(1)</script>", countries=("TR",), d=TODAY)
    b.published_at = datetime.now(UTC)
    demo = _event(db, "Demo olay", countries=("FR",), d=TODAY, origin="demo")
    demo.published_at = datetime.now(UTC)
    db.flush()
    return a, b, demo


def test_content_snapshot_excludes_demo_and_has_provenance(db):
    _events(db)
    c = reports.build_content(db, "weekly", {})
    assert c["meta"]["events_total"] == 2 and c["meta"]["includes_demo"] is False
    assert {x["iso2"] for x in c["by_country"]} == {"TR", "IT"}
    tr = next(x for x in c["by_country"] if x["iso2"] == "TR")
    assert tr["events"] == 2 and tr["label_point"] is not None
    assert "score_not_probability" in c["disclaimers"]
    with_demo = reports.build_content(db, "weekly", {"include_demo": True})
    assert with_demo["meta"]["events_total"] == 3 and with_demo["meta"]["demo_events"] == 1


def test_all_formats_render_safely(db):
    _events(db)
    c = reports.build_content(db, "weekly", {"include_demo": True})
    title = "Haftalık rapor ğüşİ"
    out = {f: render.render(c, f, "tr", title) for f in render.FORMATS}
    assert out["pdf"].startswith(b"%PDF") and len(out["pdf"]) > 2000
    for f in ("docx", "xlsx"):
        assert zipfile.is_zipfile(io.BytesIO(out[f]))
    rows = list(csv.reader(io.StringIO(out["csv"].decode("utf-8-sig"))))
    titles = [r[2] for r in rows[1:]]  # original_title column
    assert any(t.startswith("'=HYPERLINK") for t in titles)  # formula neutralised
    html = out["html"].decode()
    assert "<script>" not in html and "&lt;script&gt;" in html and "DEMO" in html
    assert "ğüşıöç" in html
    gj = json.loads(out["geojson"])
    assert all(f["properties"]["location_precision"] == "country" for f in gj["features"])
    assert json.loads(out["json"])["kpi"]["events"] == 3
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(out["xlsx"]))
    vals = [c.value for row in wb.worksheets[1].iter_rows() for c in row if isinstance(c.value, str)]
    assert not any(v.startswith("=") for v in vals)


def test_report_api_privacy_and_download(client, db, admin_headers, viewer_headers):
    _events(db)
    assert client.post("/api/v1/reports", json={"report_type": "weekly"}, headers=viewer_headers).status_code == 403
    r = client.post(
        "/api/v1/reports", json={"report_type": "weekly", "parameters": {"language": "en"}}, headers=admin_headers
    )
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["events_total"] == 2 and "pdf" in r.json()["formats"]
    d = client.get(f"/api/v1/reports/{rid}/download", params={"format": "html"}, headers=admin_headers)
    assert d.status_code == 200 and "attachment" in d.headers["content-disposition"]
    assert "sandbox" in d.headers["content-security-policy"] and b"Weekly report" in d.content
    assert (
        client.get(f"/api/v1/reports/{rid}/download", params={"format": "exe"}, headers=admin_headers).status_code
        == 422
    )
    bad = client.post("/api/v1/reports", json={"report_type": "country"}, headers=admin_headers)
    assert bad.status_code == 422
    other = db.scalar(select(User).where(User.email == "admin@test.local"))
    assert db.get(Report, rid).created_by == other.id


def test_schedule_runs_and_notifies(db, admin_headers, client):
    _events(db)
    s = client.post(
        "/api/v1/report-schedules",
        json={"name": "Her gün", "report_type": "daily", "frequency": "daily"},
        headers=admin_headers,
    )
    assert s.status_code == 201
    assert (
        client.post(
            "/api/v1/report-schedules",
            json={"name": "x", "report_type": "daily", "frequency": "daily", "parameters": {"date_from": "2026-01-01"}},
            headers=admin_headers,
        ).status_code
        == 422
    )
    now = datetime.now(UTC) + timedelta(seconds=5)
    assert notifications.run_due_schedules(db, now) == 1
    sched = db.get(ReportSchedule, s.json()["id"])
    assert sched.last_report_id is not None and sched.next_run_at > now
    assert notifications.run_due_schedules(db, now) == 0  # not due again
    n = client.get("/api/v1/notifications", headers=admin_headers).json()
    assert n["unread"] == 1 and n["items"][0]["kind"] == "report_ready"
    client.post(f"/api/v1/notifications/{n['items'][0]['id']}/read", headers=admin_headers)
    assert client.get("/api/v1/notifications", headers=admin_headers).json()["unread"] == 0


def test_subscription_notifies_only_new_matching_events(db, client, viewer_headers):
    r = client.post(
        "/api/v1/saved-filters",
        json={"name": "Türkiye", "filters": {"country": ["TR"]}, "is_subscription": True},
        headers=viewer_headers,
    )
    assert r.status_code == 201
    assert (
        client.post(
            "/api/v1/saved-filters",
            json={"name": "x", "filters": {}, "notify_channels": ["email"]},
            headers=viewer_headers,
        ).status_code
        == 422
    )  # external channels are not configured
    sf = db.get(SavedFilter, r.json()["id"])
    sf.last_notified_at = datetime.now(UTC) - timedelta(minutes=1)
    db.flush()
    _event(db, "TR yeni", countries=("TR",))
    _event(db, "FR yeni", countries=("FR",))
    _event(db, "TR demo", countries=("TR",), origin="demo")
    assert notifications.check_subscriptions(db, datetime.now(UTC) + timedelta(seconds=5)) == 1
    n = db.scalar(select(Notification).where(Notification.kind == "subscription_match"))
    assert n.payload["count"] == 1 and n.payload["events"][0]["title"] == "TR yeni"
    assert notifications.check_subscriptions(db, datetime.now(UTC) + timedelta(seconds=10)) == 0
    assert client.get("/api/v1/notifications/channels", headers=viewer_headers).json()["email"] == "not_configured"


def test_period_resolution():
    d0 = date(2026, 12, 17)
    assert reports.resolve_period("weekly", {}, d0) == (date(2026, 12, 10), d0)
    assert reports.resolve_period("custom", {"date_from": "2026-01-01", "date_to": "2026-02-01"}, d0) == (
        date(2026, 1, 1),
        date(2026, 2, 1),
    )
    assert Event is not None
