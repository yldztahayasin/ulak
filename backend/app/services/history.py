"""Use case: past ties between countries (open datasets) and their comparison with the present reports."""

from __future__ import annotations

import csv
import io
import json
import logging
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain import history as domain
from app.domain.enums import DataOrigin
from app.domain.relations import ORGANIZATIONS
from app.ingest.http import FetchError, HTTPStatusError, SafeHttpClient
from app.models import Country, DocumentRelation, Event, EventSource, HistoryRecord, ProcessedDocument, RawDocument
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


HISTDATA_DIR = Path("/histdata")  # compose: ./histdata


def import_exercises(db: Session, directory: Path = HISTDATA_DIR) -> dict:
    """Files downloaded by a person (Harvard Dataverse answers automated requests with a bot check):
    tatbikat/jme/jmeDataPublic.xlsx and tatbikat/rusya/Joint Military Exercises Involving Russia.csv.
    The third dataset, Multinational Military Exercises 1980-2010, covers the same years again and is left out."""
    from openpyxl import load_workbook

    known = set(db.scalars(select(Country.iso2)))
    sheet = load_workbook(directory / "tatbikat/jme/jmeDataPublic.xlsx", read_only=True).worksheets[0]
    lines = sheet.iter_rows(values_only=True)
    head = [str(h) for h in next(lines)]
    found: dict = {}
    for line in lines:  # one line per participant
        r = dict(zip(head, line, strict=False))
        x = found.setdefault(r["xID"], {"row": r, "states": set(), "n": 0})
        x["states"].add(domain.COW.get(r["countryCode"]))
        x["n"] += 1
    rows = []
    for number, x in found.items():
        r = x["row"]
        try:
            day = date(int(r["startYear"]), int(r["startMonth"]), int(r["startDay"]))
        except (TypeError, ValueError):  # day or month unknown, or a season
            day = None
        name = r["primaryName"] or r["series1"]
        size = max(int(r["numCountries"] or 0), x["n"])
        pairs = domain.exercise_records(str(number), name, int(r["startYear"]), day, x["states"], size)
        rows += [{**p, "dataset": domain.JME} for p in pairs]

    codes = {n: c for c, n in db.execute(select(Country.iso2, Country.name_en))}
    path = directory / "tatbikat/rusya/Joint Military Exercises Involving Russia.csv"
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["yr"] not in ("2017", "2018"):
                continue
            named = [v.strip() for k, v in r.items() if k.startswith("part") and v and v.strip()]
            states = {"RU"} | {c for n in named for c in domain.buyers(n, codes)}
            pairs = domain.exercise_records(r["id"], r["name"], int(r["yr"]), None, states, len(named) + 1)
            rows += [{**p, "dataset": domain.JME_RU} for p in pairs]

    rows = [r for r in rows if {r["country_a"], r["country_b"]} <= known]
    added = sum(_save(db, rows[i : i + 1000]) for i in range(0, len(rows), 1000))
    db.commit()
    return {"exercises": len(found), "pairs": len(rows), "added": added}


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
DOCUMENTS = "documents"  # past acts told in uploaded documents, shown next to the datasets
EMPTY = {"agreements": 0, "exercises": 0, "sales": 0, "documents": 0, "last_year": None}
COUNTED_AS = {"agreement": "agreements", "exercise": "exercises", "arms_sale_notice": "sales"}


def _document_acts(db: Session, code: str | None = None, partner: str | None = None) -> list[tuple]:
    r = DocumentRelation
    hidden = (
        select(EventSource.processed_document_id)
        .join(Event, Event.id == EventSource.event_id)
        .where(Event.hidden_at.is_not(None), EventSource.processed_document_id.is_not(None))
    )
    stmt = (
        select(r, RawDocument)
        .join(ProcessedDocument, ProcessedDocument.id == r.processed_document_id)
        .join(RawDocument, RawDocument.id == ProcessedDocument.raw_document_id)
        .where(
            r.act_year.is_not(None),
            RawDocument.data_origin == DataOrigin.MANUAL,
            r.processed_document_id.not_in(hidden),
        )
        .order_by(r.act_year.desc(), r.position)
    )
    for c in filter(None, (code, partner)):
        stmt = stmt.where(or_(r.actor_a == c, r.actor_b == c))
    return list(db.execute(stmt).all())


def _datasets(db: Session) -> list[dict]:
    h = HistoryRecord
    rows = db.execute(select(h.dataset, func.count(), func.min(h.year), func.max(h.year)).group_by(h.dataset))
    out = []
    for key, n, first, last in rows:
        d = domain.DATASETS[key]
        lo, hi = d["coverage"] or (first, last)
        out.append({"key": key, **{k: v for k, v in d.items() if k != "coverage"}, "from": lo, "to": hi, "records": n})
    told = [r.act_year for r, _ in _document_acts(db)]
    if told:
        out.append(
            {"key": DOCUMENTS, "kind": "document_act", "name": None, "citation": None, "license": None, "url": None}
            | {"from": min(told), "to": max(told), "records": len(told)}
        )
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
    told = _document_acts(db, code, partner)
    for r, _ in told:
        years[r.act_year]["document_act"] += 1
        other = r.actor_b if r.actor_a == code else r.actor_a
        if other not in ORGANIZATIONS:
            partners[other]["document_act"] += 1
    records = [_record(r) for r in rows] + [_told(r, raw) for r, raw in told]
    records.sort(key=lambda x: (x["year"], x["day"] or ""), reverse=True)
    return {
        "country": code,
        "partner": partner,
        "datasets": _datasets(db),
        "total": len(records),
        "years": [{"year": y, **years[y]} for y in sorted(years)],
        "partners": sorted(
            ({"iso2": c, **k} for c, k in partners.items()),
            key=lambda p: (-sum(v for k, v in p.items() if k != "iso2"), p["iso2"]),
        ),
        "records": records[:limit],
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


def _told(r: DocumentRelation, raw: RawDocument) -> dict:
    return {
        "id": str(r.id),
        "dataset": DOCUMENTS,
        "kind": "document_act",
        "a": r.actor_a,
        "b": r.actor_b,
        "year": r.act_year,
        "day": None,
        "subtype": r.relation_type,
        "certainty": "document",
        "title": r.summary_tr,
        "value_usd": None,
        "url": raw.url,
        "document": raw.title,
        "claimed_by": r.claimed_by,
        "quote": r.quote,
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
        p = recorded.setdefault(tuple(sorted((a, b))), dict(EMPTY))
        p[COUNTED_AS[domain.DATASETS[dataset]["kind"]]] += n
        p["last_year"] = max(p["last_year"] or 0, last)
    for r, _ in _document_acts(db, code):
        if r.relation_type in domain.CONCRETE and r.stage in domain.DONE:
            p = recorded.setdefault(tuple(sorted((r.actor_a, r.actor_b))), dict(EMPTY))
            p["documents"] += 1
            p["last_year"] = max(p["last_year"] or 0, r.act_year)

    since = (datetime.now(UTC).date() - relations.PRESENT).isoformat()
    pairs: dict[tuple, dict] = defaultdict(lambda: {"cooperation": [], "tension": []})
    for pair, topic in relations.all_topics(db, code, include_demo):
        if topic["last"] is None or topic["last"] < since:
            continue  # undated or old: says nothing about the present
        side = domain.topic_side((a["type"], a["stage"]) for a in topic["acts"])
        if side and not set(pair) & set(ORGANIZATIONS):
            pairs[pair][side].append(topic)

    out = []
    datasets = _datasets(db)
    for pair, t in pairs.items():
        before = recorded.get(pair, EMPTY)
        rule = domain.pattern(
            len(t["cooperation"]), len(t["tension"]), sum(v for k, v in before.items() if k != "last_year")
        )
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
                "reports": len({a["url"] for a in acts}),
                "sources": len({a["source"] for a in acts if a["source"]}),
                "past": before,
                "example": _example(lead["acts"], tense=not t["cooperation"]),
            }
        )
    out.sort(key=lambda p: (-p["sources"], -p["reports"], p["a"], p["b"]))
    return {"country": code, "patterns": out, "datasets": datasets, "reports_waiting": relations.waiting(db)}
