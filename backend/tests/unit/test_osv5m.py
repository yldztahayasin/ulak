import httpx

from app.services import osv5m


def test_aggregate_sums_cells_per_country_top3_above_threshold():
    table = ["TR", "TR", "GR", None, "IT", "FR", "DE"]
    cells = [(0, 0.30), (1, 0.15), (2, 0.20), (3, 0.25), (4, 0.05), (5, 0.02), (6, 0.01), (99, 0.5)]
    out = osv5m.aggregate(cells, table)
    assert out == [
        {"country_iso2": "TR", "score": 0.45},
        {"country_iso2": "GR", "score": 0.2},
        {"country_iso2": "IT", "score": 0.05},
    ]
    assert osv5m.aggregate([(5, 0.02)], table) == []  # below MIN_SCORE


def test_country_hints_optional_and_coordinate_free(monkeypatch):
    monkeypatch.setattr(osv5m, "_cell_country", ["TR", "GR"])
    s = osv5m.get_settings()
    monkeypatch.setattr(s, "osv5m_url", "")
    assert osv5m.country_hints(b"x") is None  # not configured -> no hints

    monkeypatch.setattr(s, "osv5m_url", "http://osv5m:8000")
    seen = {}

    def handler(req: httpx.Request):
        seen["path"], seen["type"] = req.url.path, req.headers["content-type"]
        return httpx.Response(200, json={"cells": [[0, 0.6], [1, 0.3]]})

    out = osv5m.country_hints(b"jpeg", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert out == [{"country_iso2": "TR", "score": 0.6}, {"country_iso2": "GR", "score": 0.3}]
    assert seen == {"path": "/predict", "type": "image/jpeg"}
    down = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    assert osv5m.country_hints(b"jpeg", client=down) is None
