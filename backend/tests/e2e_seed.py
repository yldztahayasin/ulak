"""Fixtures for the write-flow E2E tests, created in the separate E2E database only.

    .venv\\Scripts\\python -m tests.e2e_seed --database-url postgresql+psycopg://...:55532/stratos_e2e --out fx.json

Runs the real AI pipeline with the scripted (fake) LLM used by the integration tests,
so events, evidence, candidates and contradictions have exactly the structure
production creates.

Sources use the reserved `.test` domain. This database holds test fixtures only
and is never mixed with live data.

The script accepts only the local stratos_e2e database on port 55532.
Each run adds a fresh scenario set (run id suffix) and writes the IDs
the tests need to --out.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import secrets
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy import text as sql_text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.domain.enums import ImageStatus
from app.models import (
    Contradiction,
    DocumentImage,
    Event,
    EventRelationship,
    EventSource,
    ProcessedDocument,
    Role,
    User,
)
from app.services.ingest import store_video
from app.services.media import reencode
from tests.integration.test_verification import SECOND, TEXT, _process, _source
from tests.unit.test_ai_unit import _x


class _Basis:
    """Orthogonal embedding directions within a single seed run."""

    def __init__(self):
        self.free = list(range(0, 1022, 2))
        secrets.SystemRandom().shuffle(self.free)

    def vec(self, i: int, cos: float = 1.0) -> list[float]:
        v = [0.0] * 1024
        v[i], v[i + 1] = cos, (1 - cos * cos) ** 0.5
        return v

    def embedder(self, *cosines: float):
        i = self.free.pop()
        it = iter([self.vec(i, c) for c in cosines])
        return lambda db_, texts: ("test:emb", [next(it) for _ in texts])


MONTHS = "January February March April May June July August September October November December".split()


class _Dates:
    """Each scenario gets its own month: event dates > 3 days apart never match (date window)."""

    def __init__(self, used: set[tuple[int, int]]):
        # months already used by earlier runs are skipped, so scenarios of different runs never match
        self.slots = [(y, m) for y in range(1950, 2025) for m in range(1, 13) if (y, m) not in used]
        self.slots.reverse()

    def take(self):
        if not self.slots:
            raise RuntimeError("Historical fixture slots exhausted; reset the isolated E2E stack.")
        year, month = self.slots.pop()

        def text(body: str, day: int) -> str:
            return body.replace("15 December 2026", f"{day} {MONTHS[month - 1]} {year}")

        def date(day: int) -> dict:
            return {
                "year": year,
                "month": month,
                "day": day,
                "evidence": f"in Rome on {day} {MONTHS[month - 1]} {year}",
            }

        return text, date


def seed(db: Session, run: str) -> dict:
    # Earlier runs of today would use up the daily limit of the image location page and leave images in its list.
    db.execute(sql_text("DELETE FROM audit_logs WHERE action LIKE 'image_geo.%'"))
    db.execute(sql_text("DELETE FROM analyst_images WHERE event_id IS NULL"))
    out: dict = {"run": run}
    basis = _Basis()
    used = {(d.year, d.month) for d in db.scalars(select(Event.event_date).where(Event.event_date.is_not(None)))}
    dates = _Dates(used)

    # 1) two independent reports merged into one event (split target)
    a, b = _source(db, f"e2e_split_a_{run}"), _source(db, f"e2e_split_b_{run}", primary=True)
    emb = basis.embedder(1.0, 1.0)
    text, date = dates.take()
    x = _x(event_date=date(15))
    first = _process(db, a, text(TEXT, 15), f"https://split-{run}.test/1", x=x, embedder=emb)
    _process(db, b, text(SECOND, 15), f"https://split-{run}.test/2", x=x, embedder=emb)
    out["split_event_id"] = str(first.event_id)
    # a locally generated lead image (no download) for the image display test
    raw_id = db.scalar(
        select(ProcessedDocument.raw_document_id)
        .join(EventSource, EventSource.processed_document_id == ProcessedDocument.id)
        .where(EventSource.event_id == first.event_id)
        .limit(1)
    )
    buf = io.BytesIO()
    Image.new("RGB", (640, 360), (14, 116, 144)).save(buf, "PNG")
    enc = reencode(buf.getvalue())
    db.add(
        DocumentImage(
            raw_document_id=raw_id,
            source_url=f"https://split-{run}.test/lead.png",
            status=ImageStatus.OK,
            mime="image/webp",
            width=enc.width,
            height=enc.height,
            data=enc.data,
            sha256=hashlib.sha256(enc.data).hexdigest(),
        )
    )
    # the same report carries a video (link only; .test domain, never opened by the tests)
    store_video(db, raw_id, {"url": f"https://split-{run}.test/video", "detected_by": "embed", "duration_seconds": 75})

    # 2) the same event with conflicting dates (contradiction to dismiss)
    a, b = _source(db, f"e2e_contra_a_{run}"), _source(db, f"e2e_contra_b_{run}")
    emb = basis.embedder(1.0, 1.0)
    text, date = dates.take()
    c1 = _process(db, a, text(TEXT, 15), f"https://contra-{run}.test/1", x=_x(event_date=date(15)), embedder=emb)
    _process(db, b, text(SECOND, 18), f"https://contra-{run}.test/2", x=_x(event_date=date(18)), embedder=emb)
    out["contradiction_event_id"] = str(c1.event_id)
    out["contradiction_id"] = db.scalar(select(Contradiction.id).where(Contradiction.event_id == c1.event_id))
    # a YouTube video on one report (click-to-play; the tests never press play, so nothing leaves the machine)
    store_video(
        db,
        uuid.UUID(c1.raw_document_id),
        {"url": "https://www.youtube.com/watch?v=AbCdEfGhIj0", "detected_by": "embed", "provider": "youtube"},
    )

    # 3) an uncertain match -> review candidate (accept / reject in the UI)
    for decision in ("accept", "reject"):
        a, b = _source(db, f"e2e_cand_a_{decision}_{run}"), _source(db, f"e2e_cand_b_{decision}_{run}")
        emb = basis.embedder(1.0, 0.66)
        text, date = dates.take()
        x2 = _x(
            title_en=f"Italy and Türkiye agreement {decision} {run}",
            summary_en=None,
            summary_tr=None,
            event_date=date(15),
            organizations=[],
            locations=[],
            claims=[{"claim_type": "agreement", "text": "pact signed", "evidence": "signed a new pact"}],
        )
        body2 = text(
            "Türkiye and Italy signed a new pact, officials said after long talks in Rome on 15 December 2026.", 15
        )
        e1 = _process(
            db, a, text(TEXT, 15), f"https://cand-{decision}-{run}.test/1", x=_x(event_date=date(15)), embedder=emb
        )
        e2 = _process(db, b, body2, f"https://cand-{decision}-{run}.test/2", x=x2, embedder=emb)
        rel = db.scalar(
            select(EventRelationship.id).where(
                EventRelationship.from_event_id.in_([e1.event_id, e2.event_id]),
                EventRelationship.to_event_id.in_([e1.event_id, e2.event_id]),
            )
        )
        if rel is None or e1.event_id == e2.event_id:
            raise RuntimeError(f"Candidate fixture was not created: {decision}")
        out[f"candidate_{decision}"] = {"id": rel, "event_a": str(e1.event_id), "event_b": str(e2.event_id)}

    # 4) a viewer account (permission checks) with a one-off password
    pw = secrets.token_urlsafe(16)
    viewer_role = db.scalar(select(Role).where(Role.name == "viewer"))
    if viewer_role is None:
        raise RuntimeError("Viewer role missing; initialize the E2E database first.")
    viewer = User(
        email=f"viewer-{run}@e2e.test",
        password_hash=hash_password(pw),
        roles=[viewer_role],
    )
    db.add(viewer)
    out["viewer"] = {"email": viewer.email, "password": pw}
    # a one-province gazetteer for the safety page (the E2E stack has no GeoNames / geoBoundaries data)
    if not db.scalar(sql_text("SELECT EXISTS (SELECT 1 FROM geo_admin_areas WHERE shape_id = 'E2E-ADM1')")):
        area_id = db.scalar(
            sql_text(
                "INSERT INTO geo_admin_areas (level, shape_id, name, name_norm, country_iso3, country_iso2, geom, "
                "label_point) VALUES (1, 'E2E-ADM1', 'Etestia', 'etestia', 'ITA', 'IT', "
                "ST_Multi(ST_MakeEnvelope(11.4, 40.8, 14.0, 42.9, 4326)), ST_SetSRID(ST_MakePoint(12.7, 41.8), 4326)) "
                "RETURNING id"
            )
        )
        db.execute(
            sql_text(
                "INSERT INTO geo_places (geonameid, name, country_iso2, feature_code, population, geom, admin1_id) "
                "VALUES (990001, 'Etestville', 'IT', 'PPL', 1000, ST_SetSRID(ST_MakePoint(12.5, 41.9), 4326), :a)"
            ),
            {"a": area_id},
        )
        db.execute(sql_text("INSERT INTO geo_place_names (name_norm, geonameid) VALUES ('etestville', 990001)"))
    out["safety_area"] = "Etestia"
    out["safety_place"] = "Etestville"

    # 5) a finished image analysis (scripted vision result, no model) for the shadow-check test
    from app.ai.media_geo import VisionResult
    from app.models import MediaGeoAnalysis
    from app.services import media_geo

    c1_raw = uuid.UUID(c1.raw_document_id)
    buf = io.BytesIO()
    Image.new("RGB", (320, 180), (90, 120, 60)).save(buf, "PNG")
    enc = reencode(buf.getvalue())
    db.add(
        DocumentImage(
            raw_document_id=c1_raw,
            source_url=f"https://contra-{run}.test/lead.png",
            status=ImageStatus.OK,
            mime="image/webp",
            width=enc.width,
            height=enc.height,
            data=enc.data,
            sha256=hashlib.sha256(enc.data).hexdigest(),
        )
    )
    db.flush()  # the analysis references the image row
    a = MediaGeoAnalysis(event_id=c1.event_id, raw_document_id=c1_raw, model="e2e-scripted", prompt_version="e2e")
    db.add(a)
    db.flush()
    media_geo.apply_result(
        db,
        a,
        VisionResult.model_validate(
            {
                "visible_text": ["ETESTVILLE"],
                "scene": "A town square on a sunny day.",
                "content": {
                    "military_forces_or_equipment": False,
                    "launch_or_firing": False,
                    "military_facility": False,
                    "identifiable_people": False,
                    "content_context": "civilian",
                    "classification_uncertain": False,
                    "classification_confidence": 0.9,
                    "classification_reason": "civilian square",
                },
                "analysis_summary": "A town square.",
                "headline_consistency": "insufficient_evidence",
                "consistency_reason": "No link to the headline visible.",
                "candidates": [
                    {
                        "name": "Etestville",
                        "country_iso2": "IT",
                        "basis": "visible_text",
                        "evidence": "ETESTVILLE",
                        "confidence": 0.9,
                    }
                ],
            }
        ),
    )
    a.country_hints = [{"country_iso2": "IT", "score": 0.41}]  # as the OSV-5M service would add
    out["shadow_event_id"] = str(c1.event_id)
    # 6) Recent synthetic event for time-filtered dashboard and graph reads.
    today = datetime.now(UTC).date()
    stamp = f"{today.day} {MONTHS[today.month - 1]} {today.year}"
    recent_source = _source(db, f"e2e_recent_{run}", primary=True)
    recent = _process(
        db,
        recent_source,
        TEXT.replace("15 December 2026", stamp),
        f"https://recent-{run}.test/1",
        x=_x(
            event_date={
                "year": today.year,
                "month": today.month,
                "day": today.day,
                "evidence": f"in Rome on {stamp}",
            }
        ),
        embedder=basis.embedder(1.0),
    )
    out["dashboard_event_id"] = str(recent.event_id)
    db.flush()
    for key in ("split_event_id", "contradiction_event_id", "shadow_event_id", "dashboard_event_id"):
        event_id = uuid.UUID(out[key])
        if db.get(Event, event_id) is None:
            raise RuntimeError(f"Missing seeded event: {key}")
        if db.scalar(select(EventSource.event_id).where(EventSource.event_id == event_id).limit(1)) is None:
            raise RuntimeError(f"Missing event source: {key}")
    if out["contradiction_id"] is None:
        raise RuntimeError("Contradiction fixture was not created.")
    out["events_total"] = len(db.scalars(select(Event.id)).all())
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    url = make_url(args.database_url)
    if (
        url.drivername != "postgresql+psycopg"
        or url.database != "stratos_e2e"
        or url.host not in {"localhost", "127.0.0.1"}
        or url.port != 55532
        or url.query
    ):
        print("Refusing database outside the isolated E2E endpoint.", file=sys.stderr)
        return 2
    run = secrets.token_hex(3)
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            data = seed(db, run)
            db.commit()
    finally:
        engine.dispose()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # Atomic replacement; fixture contains temporary viewer credentials.
    fd, temporary = tempfile.mkstemp(dir=args.out.parent, prefix=".e2e-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
        os.replace(temporary, args.out)
    finally:
        Path(temporary).unlink(missing_ok=True)
    print(json.dumps({k: v for k, v in data.items() if k != "viewer"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
