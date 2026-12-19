"""Use case: past ties between countries (open datasets) and their comparison with the present reports."""

from __future__ import annotations

import csv
import io
import json
import logging
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain import history as domain
from app.domain.relations import ORGANIZATIONS
from app.ingest.http import FetchError, HTTPStatusError, SafeHttpClient
from app.models import Country, HistoryRecord
from app.services import relations

log = logging.getLogger(__name__)

DCAD_URL = "https://correlatesofwar.org/wp-content/uploads/kinne_dca.zip"
DCAD_MEMBER = "kinne_dca/DCAD-v1.0-main.csv"
REGISTER_URL = "https://www.federalregister.gov/api/v1/documents.json"
RECENT = timedelta(days=45)  # what the daily task looks at
RATE = 10  # requests per minute to the Federal Register; 40 were answered with HTTP 429


def _save(db: Session, rows: list[dict]) -> int:
    if not rows:
        return 0
    stmt = insert(HistoryRecord).on_conflict_do_nothing(constraint="uq_history_records_dataset_external")
    return len(db.execute(stmt.returning(HistoryRecord.id), rows).all())


def import_dcad(db: Session, http: SafeHttpClient) -> dict:
    sink = io.BytesIO()
    http.download(DCAD_URL, sink, max_bytes=20 * 1024**2)
    with zipfile.ZipFile(sink) as zf, zf.open(DCAD_MEMBER) as fh:
        rows = list(csv.DictReader(io.StringIO(fh.read(5 * 1024**2).decode("utf-8-sig"))))
    known = set(db.scalars(select(Country.iso2)))
    records = [r for r in map(domain.dcad_record, rows) if r and {r["country_a"], r["country_b"]} <= known]
    added = _save(db, [{**r, "dataset": domain.DCAD} for r in records])
    db.commit()
    return {"rows": len(rows), "usable": len(records), "added": added}


def import_us_sales(db: Session, http: SafeHttpClient, first_year: int | None = None) -> dict:
    """Arms sale notices from `first_year` to today, newest first (default: of the last 45 days).
    Notices already stored are not read again, so a run that the server slowed down (HTTP 429) is simply started
    again later."""
    out = {"listed": 0, "added": 0, "not_a_sale": 0, "failed": 0, "stopped": None}
    names = {n: c for c, n in db.execute(select(Country.iso2, Country.name_en))}
    today = datetime.now(UTC).date()
    unreadable = 0  # in a row
    for year in range(today.year, (first_year or (today - RECENT).year) - 1, -1):
        docs = _listing(http, year, None if first_year else today - RECENT)
        out["listed"] += len(docs)
        seen = set(
            db.scalars(
                select(HistoryRecord.external_id).where(
                    HistoryRecord.dataset == domain.US_SALES,
                    HistoryRecord.external_id.in_([d["document_number"] for d in docs]),
                )
            )
        )
        db.commit()  # no transaction stays open during downloads
        for d in docs:
            if d["document_number"] in seen:
                continue
            try:
                text = http.get(d["raw_text_url"], rate_per_minute=RATE).text
            except FetchError as exc:
                log.warning("notice %s: %s", d["document_number"], exc)
                if isinstance(exc, HTTPStatusError) and exc.status == 429:
                    out["stopped"] = f"rate limited in {year}"
                    return out
                out["failed"] += 1
                continue
            unreadable = 0 if "urchaser" in text else unreadable + 1
            if unreadable >= 10:
                out["stopped"] = f"only scanned pages in {year}"
                return out
            notice = domain.parse_notice(text, names)
            if notice is None or not notice.buyers:
                out["not_a_sale"] += 1
                continue
            day = notice.day or date.fromisoformat(d["publication_date"])
            out["added"] += _save(
                db,
                [
                    {
                        "dataset": domain.US_SALES,
                        "external_id": d["document_number"],
                        "country_a": "US",
                        "country_b": buyer,
                        "year": day.year,
                        "day": day,
                        "subtype": notice.transmittal,
                        "certainty": "document",
                        "title": notice.title,
                        # the total of a joint purchase cannot be divided between the buyers
                        "value_usd": notice.value_usd if len(notice.buyers) == 1 else None,
                        "url": d["html_url"],
                    }
                    for buyer in notice.buyers
                ],
            )
            db.commit()
    return out


def _listing(http: SafeHttpClient, year: int, since: date | None = None) -> list[dict]:
    params = [
        ("per_page", "1000"),
        ("conditions[term]", '"Arms Sales Notification"'),
        ("conditions[agencies][]", "defense-department"),
        ("conditions[type][]", "NOTICE"),
        ("conditions[publication_date][gte]", max(f"{year}-01-01", since.isoformat() if since else "")),
        ("conditions[publication_date][lte]", f"{year}-12-31"),
        *(("fields[]", f) for f in ("document_number", "title", "publication_date", "html_url", "raw_text_url")),
    ]
    docs = json.loads(http.get(REGISTER_URL, params=params, rate_per_minute=RATE).text).get("results") or []
    return [d for d in docs if "arms sale" in d["title"].lower() and "correction" not in d["title"].lower()]


# ---------------- reading ----------------
def _datasets(db: Session) -> list[dict]:
    h = HistoryRecord
    rows = db.execute(select(h.dataset, func.count(), func.min(h.year), func.max(h.year)).group_by(h.dataset))
    out = []
    for key, n, first, last in rows:
        d = domain.DATASETS[key]
        lo, hi = d["coverage"] or (first, last)
        out.append({"key": key, **{k: v for k, v in d.items() if k != "coverage"}, "from": lo, "to": hi, "records": n})
    return sorted(out, key=lambda d: d["key"])


def past(db: Session, code: str, partner: str | None = None, limit: int = 200) -> dict:
    h = HistoryRecord
    where = [or_(h.country_a == code, h.country_b == code)]
    if partner:
        where.append(or_(h.country_a == partner, h.country_b == partner))
    rows = db.scalars(select(h).where(*where).order_by(h.year.desc(), h.day.desc().nulls_last(), h.external_id)).all()
    years: dict[int, Counter] = defaultdict(Counter)
    partners: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        kind = domain.DATASETS[r.dataset]["kind"]
        years[r.year][kind] += 1
        partners[r.country_b if r.country_a == code else r.country_a][kind] += 1
    return {
        "country": code,
        "partner": partner,
        "datasets": _datasets(db),
        "total": len(rows),
        "years": [{"year": y, **years[y]} for y in sorted(years)],
        "partners": sorted(
            ({"iso2": c, **k} for c, k in partners.items()), key=lambda p: (-p.get("agreement", 0), p["iso2"])
        ),
        "records": [_record(r) for r in rows[:limit]],
    }


def _record(r: HistoryRecord) -> dict:
    return {
        "id": str(r.id),
        "dataset": r.dataset,
        "kind": domain.DATASETS[r.dataset]["kind"],
        "a": r.country_a,
        "b": r.country_b,
        "year": r.year,
        "day": r.day.isoformat() if r.day else None,
        "subtype": r.subtype,
        "certainty": r.certainty,
        "title": r.title,
        "value_usd": r.value_usd,
        "url": r.url,
    }


def _example(acts: list[dict], tense: bool) -> dict:
    """The act that shows why the pair is listed: a dispute for tension, a concluded act for cooperation."""

    def fits(a: dict) -> bool:
        return a["type"] in domain.TENSE if tense else a["type"] in domain.CONCRETE and a["stage"] in domain.DONE

    return next((a for a in acts if fits(a) and a["summary_tr"]), next(filter(fits, acts), acts[0]))


def patterns(db: Session, code: str | None = None, include_demo: bool = False) -> dict:
    """Pairs of countries whose present reports stand out against their past records. Rules, not a model: the counts
    that led to each entry are returned with it (domain.pattern)."""
    h = HistoryRecord
    recorded: dict[tuple, dict] = {}
    for a, b, dataset, n, last in db.execute(
        select(h.country_a, h.country_b, h.dataset, func.count(), func.max(h.year)).group_by(
            h.country_a, h.country_b, h.dataset
        )
    ):
        p = recorded.setdefault(tuple(sorted((a, b))), {"agreements": 0, "sales": 0, "last_year": 0})
        p["agreements" if dataset == domain.DCAD else "sales"] += n
        p["last_year"] = max(p["last_year"], last)

    pairs: dict[tuple, dict] = defaultdict(lambda: {"cooperation": [], "tension": []})
    for pair, topic in relations.all_topics(db, code, include_demo):
        side = domain.topic_side((a["type"], a["stage"]) for a in topic["acts"])
        if side and not set(pair) & set(ORGANIZATIONS):
            pairs[pair][side].append(topic)

    out = []
    datasets = _datasets(db)
    for pair, t in pairs.items():
        before = recorded.get(pair, {"agreements": 0, "sales": 0, "last_year": None})
        rule = domain.pattern(len(t["cooperation"]), len(t["tension"]), before["agreements"] + before["sales"])
        if rule is None:
            continue
        acts = [a for side in t.values() for topic in side for a in topic["acts"]]
        # the side that makes the pair stand out is shown first
        lead = max(t["cooperation"] or t["tension"], key=lambda x: (x["sources"], x["last"] or ""))
        out.append(
            {
                "a": pair[0],
                "b": pair[1],
                "rule": rule,
                "cooperation": len(t["cooperation"]),
                "tension": len(t["tension"]),
                "reports": len({a["url"] or a["event_id"] for a in acts}),
                "sources": len({a["source"] for a in acts if a["source"]}),
                "past": before,
                "example": _example(lead["acts"], tense=not t["cooperation"]),
            }
        )
    out.sort(key=lambda p: (-p["sources"], -p["reports"], p["a"], p["b"]))
    return {"country": code, "patterns": out, "datasets": datasets, "reports_waiting": relations.waiting(db)}
