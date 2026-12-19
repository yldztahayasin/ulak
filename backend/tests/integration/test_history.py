"""Past ties from open datasets: import, reading, comparison with present reports."""

import csv
import io
import json
import zipfile

import httpx

from app.ingest.http import InMemoryRateLimiter, SafeHttpClient
from app.services import history, relations
from tests.integration.test_pipeline import src  # noqa: F401  (a fixture)
from tests.integration.test_relations import ACT, _out, _report
from tests.integration.test_titles import _providers
from tests.unit.test_history import NOTICE, ROW

DOC = {
    "document_number": "2026-1",
    "title": "Arms Sales Notification",
    "publication_date": "2026-11-20",
    "html_url": "https://www.federalregister.gov/d/2026-1",
    "raw_text_url": "https://www.federalregister.gov/t/2026-1.txt",
}


def _http(calls: list) -> SafeHttpClient:
    sheet = io.StringIO()
    rows = [ROW, {**ROW, "DCAid": "y", "ccode1": "325", "cowName1": "ITA", "signDay": "5", "sourceType": "treaty"}]
    w = csv.DictWriter(sheet, list(ROW))
    w.writeheader()
    w.writerows(rows)
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as zf:
        zf.writestr(history.DCAD_MEMBER, sheet.getvalue())

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path.endswith(".zip"):
            return httpx.Response(200, content=packed.getvalue())
        if req.url.path.endswith("documents.json"):
            found = [DOC] if "2026" in str(req.url.params) else []
            return httpx.Response(200, text=json.dumps({"results": found}))
        return httpx.Response(200, text=NOTICE)

    return SafeHttpClient(
        rate_limiter=InMemoryRateLimiter(sleep=lambda s: None),
        transport=httpx.MockTransport(handler),
        resolver=lambda h: ["93.184.216.34"],
        sleep=lambda s: None,
    )


def test_import_is_repeatable_and_compared_with_reports(client, db, src, viewer_headers):  # noqa: F811
    calls: list = []
    http = _http(calls)
    assert history.import_dcad(db, http) == {"rows": 2, "usable": 2, "added": 2}
    assert history.import_dcad(db, http)["added"] == 0
    assert history.import_us_sales(db, http, 2026)["added"] == 1
    assert history.import_us_sales(db, http, 2026)["added"] == 0
    assert calls.count("/t/2026-1.txt") == 1  # a stored notice is not read again

    body = client.get("/api/v1/countries/tr/history", headers=viewer_headers).json()
    assert body["total"] == 3 and {p["iso2"] for p in body["partners"]} == {"US", "IT"}
    pair = client.get("/api/v1/countries/TR/history?partner=US", headers=viewer_headers).json()
    assert [r["kind"] for r in pair["records"]] == ["arms_sale_notice", "agreement"]
    assert pair["records"][0]["value_usd"] == 1_225_500_000
    assert next(d for d in pair["datasets"] if d["key"] == "dcad")["to"] == 2010
    assert client.get("/api/v1/countries/TR/history?partner=TR", headers=viewer_headers).status_code == 422
    assert client.get("/api/v1/countries/TR/history").status_code == 401

    _report(db, src)
    relations.refresh(db, _providers(_out(ACT), _out(ACT)))
    (p,) = client.get("/api/v1/stats/patterns?country=TR", headers=viewer_headers).json()["patterns"]
    assert (p["a"], p["b"], p["rule"], p["past"]["agreements"]) == ("IT", "TR", "continuing", 1)
    assert p["example"]["quote"] == ACT["quote"]
    assert len(client.get("/api/v1/stats/patterns", headers=viewer_headers).json()["patterns"]) == 1
    assert client.get("/api/v1/stats/patterns").status_code == 401


def test_stops_when_the_server_slows_us_down(db):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path.endswith("documents.json"):
            return httpx.Response(200, text=json.dumps({"results": [DOC, {**DOC, "document_number": "2026-2"}]}))
        return httpx.Response(429)

    http = SafeHttpClient(
        rate_limiter=InMemoryRateLimiter(sleep=lambda s: None),
        transport=httpx.MockTransport(handler),
        resolver=lambda h: ["93.184.216.34"],
        sleep=lambda s: None,
    )
    out = history.import_us_sales(db, http, 2026)
    assert out["stopped"] == "rate limited in 2026" and out["failed"] == 0


def test_exercise_files_are_imported_once(db, tmp_path):
    from openpyxl import Workbook

    (tmp_path / "tatbikat/jme").mkdir(parents=True)
    (tmp_path / "tatbikat/rusya").mkdir()
    wb = Workbook()
    head = ["xID", "primaryName", "series1", "countryCode", "startDay", "startMonth", "startYear", "numCountries"]
    for line in (head, [1, "Mavi", None, 640, 3, 5, 2014, 2], [1, "Mavi", None, 2, 3, 5, 2014, 2]):
        wb.active.append(line)
    for code in (640, 2, 325, 350, 220, 200):
        wb.active.append([2, "Large", None, code, None, None, 2015, 6])
    wb.save(tmp_path / "tatbikat/jme/jmeDataPublic.xlsx")
    (tmp_path / "tatbikat/rusya/Joint Military Exercises Involving Russia.csv").write_text(
        "id,name,yr,part1,part2\n1,Индра,2018,India,\n2,Old,2012,India,\n", encoding="utf-8"
    )
    assert history.import_exercises(db, tmp_path) == {"exercises": 2, "pairs": 2, "added": 2}
    assert history.import_exercises(db, tmp_path)["added"] == 0
    (r,) = history.past(db, "TR", "US")["records"]
    assert (r["kind"], r["day"], r["title"]) == ("exercise", "2014-05-03", "Mavi")
