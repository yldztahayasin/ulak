"""Offline evaluation of image -> place suggestions on the OSV-5M test split (CC BY-SA 4.0). Nothing is written
to the database: analyses are transient objects and the session is rolled back after every image.

    python -m evals.media_geo --n 200 [--osv-only] [--seed 1]      # appends to /geomodels/eval/results/*.jsonl
    python -m evals.media_geo --summary <results.jsonl>

Per image it records outcomes only (status, flags, candidate basis/precision and whether each candidate's
country / province / 25 km matches the ground truth; OSV-5M top countries and whether the top cell equals the
labelled cell). No coordinate is written to the results. The creator columns of the dataset are not read.
Ground truth country / province come from the labelled point through OUR boundaries (same mapping as the app).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import ValidationError
from sqlalchemy import text

from app.ai import media_geo as prompt
from app.ai.providers import ChatMessage, LLMError
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import MediaGeoAnalysis
from app.services import media, osv5m
from app.services import media_geo as mg

DIR = Path(os.environ.get("EVAL_DIR", "/geomodels/eval/osv5m-test"))
OUT = DIR.parent / "results"
KM = 25.0


def _images() -> tuple[zipfile.ZipFile, dict[str, str]]:
    zf = zipfile.ZipFile(DIR / "04.zip")
    names = {Path(n).stem: n for n in zf.namelist() if n.lower().endswith((".jpg", ".jpeg", ".png"))}
    return zf, names


def _labels(ids: set[str]) -> dict[str, dict]:
    out = {}
    with (DIR / "test.csv").open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["id"] in ids:
                out[r["id"]] = {
                    "lat": float(r["latitude"]),
                    "lon": float(r["longitude"]),
                    "country": r["country"],
                    "cell": int(float(r["quadtree_10_1000"])) if r["quadtree_10_1000"] else None,
                }
    return out


def _truth_areas(db, lat: float, lon: float) -> tuple[str | None, int | None]:
    row = db.execute(
        text(
            "SELECT country_iso2, id FROM geo_admin_areas WHERE level = 1 "
            "AND ST_Covers(geom, ST_SetSRID(ST_Point(:lon, :lat), 4326)) LIMIT 1"
        ),
        {"lat": lat, "lon": lon},
    ).one_or_none()
    return (row[0], row[1]) if row else (None, None)


_WITHIN_PLACE = text(
    "SELECT ST_DWithin(geom::geography, ST_SetSRID(ST_Point(:lon, :lat), 4326)::geography, :m) "
    "FROM geo_places WHERE geonameid = :id"
)
_WITHIN_AREA = text(
    "SELECT ST_DWithin(geom::geography, ST_SetSRID(ST_Point(:lon, :lat), 4326)::geography, :m) "
    "FROM geo_admin_areas WHERE id = :id"
)


def _within(db, g: dict, lat: float, lon: float) -> bool | None:
    """Is the gazetteer entry within KM of the labelled point? (place: its point; area: covers or within KM)"""
    if g["kind"] == "place":
        q, ref = _WITHIN_PLACE, int(g["ref"])
    else:
        q, ref = _WITHIN_AREA, mg.gazetteer_area_id(g)
        if ref is None:
            return None
    return db.scalar(q, {"lat": lat, "lon": lon, "m": KM * 1000, "id": int(ref)})


def _osv(jpeg: bytes) -> dict:
    s = get_settings()
    if not s.osv5m_url:
        return {"available": False}
    r = httpx.post(f"{s.osv5m_url.rstrip('/')}/predict", content=jpeg, timeout=120)
    r.raise_for_status()
    cells = [(int(i), float(p)) for i, p in r.json()["cells"]]
    return {"available": True, "top_cell": cells[0][0], "countries": osv5m.aggregate(cells, osv5m.cell_countries())}


def evaluate(n: int, seed: int, osv_only: bool) -> Path:
    zf, names = _images()
    ids = sorted(names)
    random.Random(seed).shuffle(ids)  # noqa: S311 - reproducible sample, not security
    labels = _labels(set(ids))
    ids = [i for i in ids if i in labels][:n]
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{'osv' if osv_only else 'full'}-n{n}-s{seed}.jsonl"
    done = set()
    if out.exists():
        done = {json.loads(line)["id"] for line in out.read_text(encoding="utf-8").splitlines() if line.strip()}
    provider = None if osv_only else mg.vision_provider()
    db = get_sessionmaker()()
    with out.open("a", encoding="utf-8") as fh:
        for k, iid in enumerate(ids, 1):
            if iid in done:
                continue
            lab = labels[iid]
            rec: dict = {"id": iid, "dataset_country": lab["country"]}
            try:
                webp = media.reencode(zf.read(names[iid])).data  # same path as news images
                jpeg = mg._jpeg_bytes(webp)
                cc, a1 = _truth_areas(db, lab["lat"], lab["lon"])
                rec["truth_country"] = cc
                o = _osv(jpeg)
                if o.get("available"):
                    top = [c["country_iso2"] for c in o["countries"]]
                    rec["osv"] = {
                        "top1_ok": bool(top) and top[0] == cc,
                        "top3_ok": cc in top,
                        "cell_ok": o["top_cell"] == lab["cell"],
                        "countries": o["countries"],
                    }
                if not osv_only:
                    rec["vision"] = _vision(db, provider, webp, lab, cc, a1)
            except (media.ImageRejected, httpx.HTTPError, OSError) as exc:
                rec["error"] = f"{type(exc).__name__}: {exc}"[:300]
            finally:
                db.rollback()
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            print(f"[{k}/{len(ids)}] {iid} {rec.get('osv', {}).get('top1_ok')} {rec.get('vision', {}).get('status')}")
    return out


def _vision(db, provider, webp: bytes, lab: dict, cc: str | None, a1: int | None) -> dict:
    a = MediaGeoAnalysis(id=uuid.uuid4(), event_id=uuid.uuid4())  # transient: never added to the session
    t = time.monotonic()
    try:
        resp = provider.chat(
            [
                ChatMessage("system", prompt.SYSTEM),
                ChatMessage("user", prompt.user_prompt(None), images=[mg._jpeg_b64(webp)]),
            ],
            json_schema=prompt.vision_json_schema(),
        )
        result = prompt.VisionResult.model_validate_json(resp.text)
    except (LLMError, ValidationError) as exc:
        return {"status": "failed", "error": str(exc)[:200], "seconds": round(time.monotonic() - t, 1)}
    mg.apply_result(db, a, result, headline=None)
    cands = []
    for c in a.candidates or []:
        g = c.get("gazetteer")
        row = {"basis": c["basis"], "status": c["status"], "precision": c["precision"]}
        if c["status"] == "resolved" and g:
            row["country_ok"] = g["country_iso2"] == cc
            row["admin1_ok"] = bool(a1) and (g.get("admin1") or {}).get("id") == a1
            row["within_25km"] = bool(_within(db, g, lab["lat"], lab["lon"]))
        cands.append(row)
    return {
        "status": a.status.value,
        "flags": a.flags,
        "visible_text_n": len(a.visible_text or []),
        "candidates": cands,
        "seconds": round(time.monotonic() - t, 1),
    }


def summarize(path: Path) -> dict:
    recs = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    n = len(recs)
    pct = lambda k, d: round(100 * k / d, 1) if d else None  # noqa: E731
    s: dict = {"file": path.name, "images": n, "errors": sum(1 for r in recs if "error" in r)}
    osv = [r["osv"] for r in recs if "osv" in r]
    with_truth = [r for r in recs if "osv" in r and r.get("truth_country")]
    if osv:
        s["osv5m"] = {
            "n": len(with_truth),
            "country_top1_%": pct(sum(r["osv"]["top1_ok"] for r in with_truth), len(with_truth)),
            "country_top3_%": pct(sum(r["osv"]["top3_ok"] for r in with_truth), len(with_truth)),
            "cell_top1_%": pct(sum(r["osv"]["cell_ok"] for r in with_truth), len(with_truth)),
            "no_hint_%": pct(sum(1 for r in with_truth if not r["osv"]["countries"]), len(with_truth)),
        }
    vis = [r["vision"] for r in recs if "vision" in r]
    if vis:
        done = [v for v in vis if v["status"] == "done"]
        resolved_first = [next((c for c in v["candidates"] if c["status"] == "resolved"), None) for v in done]
        firsts = [c for c in resolved_first if c]
        by_basis: dict[str, list] = {}
        for v in done:
            for c in v["candidates"]:
                if c["status"] == "resolved":
                    by_basis.setdefault(c["basis"], []).append(c)
        s["vision"] = {
            "n": len(vis),
            "status_%": {
                st: pct(sum(1 for v in vis if v["status"] == st), len(vis)) for st in ("done", "refused", "failed")
            },
            "refused_flags": _flag_counts([v for v in vis if v["status"] == "refused"]),
            "with_visible_text_%": pct(sum(1 for v in done if v["visible_text_n"]), len(done)),
            "with_resolved_candidate_%": pct(len(firsts), len(done)),
            "first_resolved": {
                "country_ok_%": pct(sum(c["country_ok"] for c in firsts), len(firsts)),
                "admin1_ok_%": pct(sum(c["admin1_ok"] for c in firsts), len(firsts)),
                "within_25km_%": pct(sum(c["within_25km"] for c in firsts), len(firsts)),
            },
            "any_resolved_country_ok_%_of_done": pct(
                sum(1 for v in done if any(c.get("country_ok") for c in v["candidates"])), len(done)
            ),
            "by_basis": {
                b: {
                    "n": len(cs),
                    "country_ok_%": pct(sum(c["country_ok"] for c in cs), len(cs)),
                    "within_25km_%": pct(sum(c["within_25km"] for c in cs), len(cs)),
                }
                for b, cs in sorted(by_basis.items())
            },
            "median_seconds": sorted(v["seconds"] for v in vis)[len(vis) // 2],
        }
    s["generated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    return s


def _flag_counts(vs: list[dict]) -> dict:
    out: dict[str, int] = {}
    for v in vs:
        for k, val in (v.get("flags") or {}).items():
            if val:
                out[k] = out.get(k, 0) + 1
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--osv-only", action="store_true")
    ap.add_argument("--summary", type=Path)
    args = ap.parse_args()
    path = args.summary or evaluate(args.n, args.seed, args.osv_only)
    s = summarize(path)
    print(json.dumps(s, indent=2, ensure_ascii=False))
    path.with_suffix(".summary.json").write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
