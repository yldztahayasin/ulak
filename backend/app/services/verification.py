"""Phase 5: event matching/merging, splitting, independence, contradictions and explainable assessment.

All functions take a Session and leave committing to the caller.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import date, timedelta

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.orm import Session

from app.domain import independence, matching
from app.domain import verification as vdomain
from app.domain.enums import ContradictionStatus, DataOrigin, RelationshipType
from app.models import (
    Contradiction,
    Event,
    EventClaim,
    EventCountry,
    EventEmbedding,
    EventOrganization,
    EventRelationship,
    EventSource,
    Organization,
    ProcessedDocument,
    RawDocument,
    Source,
    SystemSetting,
    VerificationRecord,
)

log = logging.getLogger(__name__)
_MATCH_LOCK = 0x5354_5241  # pg advisory lock id ("STRA"): one matcher at a time


def _setting(db: Session, key: str, default):
    row = db.get(SystemSetting, key)
    return row.value if row is not None and row.value is not None else default


def thresholds(db: Session) -> matching.Thresholds:
    d = matching.Thresholds()
    return matching.Thresholds(
        cosine_merge=float(_setting(db, "dedup.cosine_threshold", d.cosine_merge)),
        cosine_anchor_merge=float(_setting(db, "dedup.anchor_cosine_threshold", d.cosine_anchor_merge)),
        cosine_candidate=float(_setting(db, "dedup.candidate_threshold", d.cosine_candidate)),
        simhash_max_distance=int(_setting(db, "dedup.simhash_max_distance", d.simhash_max_distance)),
        date_window_days=int(_setting(db, "dedup.date_window_days", d.date_window_days)),
        require_country_overlap=bool(_setting(db, "dedup.require_country_overlap", d.require_country_overlap)),
        require_same_category=bool(_setting(db, "dedup.require_same_category", d.require_same_category)),
    )


# ---------------- signatures / candidates ----------------
def _doc_ids(db: Session, event_id) -> list[uuid.UUID]:
    return list(db.scalars(select(EventSource.processed_document_id).where(EventSource.event_id == event_id)))


def signature(db: Session, ev: Event) -> matching.EventSignature:
    countries = set(db.scalars(select(EventCountry.country_iso2).where(EventCountry.event_id == ev.id)))
    titles = [ev.title, ev.title_en, *db.scalars(select(EventSource.title).where(EventSource.event_id == ev.id))]
    names = list(
        db.scalars(
            select(EventClaim.text).where(
                EventClaim.event_id == ev.id, EventClaim.claim_type.in_(("organization", "location"))
            )
        )
    )
    simhashes = [
        s
        for s in db.scalars(select(ProcessedDocument.simhash).where(ProcessedDocument.id.in_(_doc_ids(db, ev.id))))
        if s is not None
    ]
    return matching.EventSignature(
        event_id=str(ev.id),
        countries=countries,
        category_id=ev.category_id,
        event_date=ev.event_date,
        event_date_precision=ev.event_date_precision,
        published=ev.published_at.date() if ev.published_at else None,
        anchors=matching.anchors_from(titles, names),
        simhashes=simhashes,
        data_origin=ev.data_origin.value,
    )


def _same_pool(ev: Event):
    """SQL side of matching.same_pool."""
    demo = ev.data_origin == DataOrigin.DEMO
    return Event.data_origin == DataOrigin.DEMO if demo else Event.data_origin != DataOrigin.DEMO


def _origin_of(db: Session, ev: Event) -> DataOrigin:
    """Origin of an event from its reports: "manual" only while every report was uploaded by hand."""
    found = set(
        db.scalars(select(ProcessedDocument.data_origin).where(ProcessedDocument.id.in_(_doc_ids(db, ev.id))))
    )
    if not found or ev.data_origin == DataOrigin.DEMO:
        return ev.data_origin
    return found.pop() if len(found) == 1 else DataOrigin.REAL


def candidates(db: Session, ev: Event, t: matching.Thresholds, limit: int = 10) -> list[tuple[Event, float | None]]:
    emb = db.get(EventEmbedding, ev.id)
    # hidden events are no merge target: a relevant report would disappear with them
    base = select(Event).where(
        Event.id != ev.id, Event.merged_into_id.is_(None), Event.hidden_at.is_(None), _same_pool(ev)
    )
    ref = ev.event_date or (ev.published_at.date() if ev.published_at else None)
    if ref:  # coarse pre-filter; decide() applies the exact window
        lo, hi = ref - timedelta(days=t.date_window_days + 7), ref + timedelta(days=t.date_window_days + 7)
        base = base.where(
            or_(
                Event.event_date.between(lo, hi),
                func.date(Event.published_at).between(lo, hi),
                Event.published_at.is_(None),
            )
        )
    if emb is None:
        return [(e, None) for e in db.scalars(base.order_by(Event.published_at.desc()).limit(limit))]
    dist = EventEmbedding.embedding.cosine_distance(emb.embedding)
    rows = db.execute(
        base.add_columns(dist.label("d"))
        .join(EventEmbedding, EventEmbedding.event_id == Event.id)
        .order_by(dist)
        .limit(limit)
    )
    return [(e, 1 - float(d)) for e, d in rows]


def _related(db: Session, a, b) -> bool:
    return (
        db.scalar(
            select(EventRelationship.id).where(
                or_(
                    (EventRelationship.from_event_id == a) & (EventRelationship.to_event_id == b),
                    (EventRelationship.from_event_id == b) & (EventRelationship.to_event_id == a),
                )
            )
        )
        is not None
    )


def _separated(db: Session, a, b) -> bool:
    return (
        db.scalar(
            select(EventRelationship.id).where(
                EventRelationship.relationship_type.in_((RelationshipType.SPLIT_FROM, RelationshipType.RELATED)),
                or_(
                    (EventRelationship.from_event_id == a) & (EventRelationship.to_event_id == b),
                    (EventRelationship.from_event_id == b) & (EventRelationship.to_event_id == a),
                ),
            )
        )
        is not None
    )


def match_event(db: Session, ev: Event) -> tuple[Event, list[dict]]:
    """Merge ev into an existing event when the evidence is strong; record review candidates otherwise.

    Returns the surviving event and the decisions taken (for logging / API).
    """
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _MATCH_LOCK})
    db.flush()  # app sessions do not autoflush: the event's new embedding, countries and claims must be readable
    t = thresholds(db)
    sig = signature(db, ev)
    decisions: list[tuple[Event, matching.MatchDecision]] = []
    for other, cos in candidates(db, ev, t):
        if _separated(db, ev.id, other.id):  # a human split them or rejected the pair: never auto-merge
            continue
        d = matching.decide(sig, signature(db, other), cos, t)
        if d.action != "none":
            decisions.append((other, d))
    log_out = [{"event_id": str(o.id), **d.as_dict()} for o, d in decisions]
    merges = sorted((x for x in decisions if x[1].action == "merge"), key=lambda x: -x[1].score)
    if merges:
        target, d = merges[0]
        if target.created_at and ev.created_at and target.created_at > ev.created_at:
            ev, target = target, ev  # always keep the older record
        merge_events(db, ev, target, actor="system", details=d.as_dict())
        survivor = target
    else:
        survivor = ev
        for other, d in decisions:
            if d.action == "candidate" and not _related(db, ev.id, other.id):
                db.add(
                    EventRelationship(
                        from_event_id=ev.id,
                        to_event_id=other.id,
                        relationship_type=RelationshipType.SAME_EVENT_CANDIDATE,
                        score=d.score,
                        created_by="system",
                        details=d.as_dict(),
                    )
                )
        recompute(db, ev)
    survivor.provenance = {**(survivor.provenance or {}), "matched": True}
    return survivor, log_out


# ---------------- merge / split ----------------
def rebuild_entities(db: Session, ev: Event) -> None:
    """Event countries/organizations are derived from the grounded claims of its documents."""
    db.flush()
    db.execute(delete(EventCountry).where(EventCountry.event_id == ev.id))
    db.execute(delete(EventOrganization).where(EventOrganization.event_id == ev.id))
    seen_c: dict[str, str | None] = {}
    seen_o: set = set()
    for c in db.scalars(select(EventClaim).where(EventClaim.event_id == ev.id).order_by(EventClaim.id)):
        v = c.value or {}
        if c.claim_type == "country" and v.get("iso2") and v["iso2"] not in seen_c:
            seen_c[v["iso2"]] = v.get("role")
        elif c.claim_type == "organization" and v.get("name"):
            org = db.scalar(select(Organization).where(func.lower(Organization.name) == v["name"].lower()))
            if org is None and v.get("acronym"):
                org = db.scalar(select(Organization).where(func.lower(Organization.acronym) == v["acronym"].lower()))
            if org is not None:
                seen_o.add(org.id)
    for iso2, role in seen_c.items():
        db.add(EventCountry(event_id=ev.id, country_iso2=iso2, role=role))
    for oid in seen_o:
        db.add(EventOrganization(event_id=ev.id, organization_id=oid))
    db.flush()
    db.expire(ev, ["countries", "sources"])


def merge_events(db: Session, src: Event, dst: Event, *, actor: str, details: dict | None = None) -> Event:
    if src.id == dst.id:
        raise ValueError("cannot merge an event into itself")
    if not matching.same_pool(src.data_origin.value, dst.data_origin.value):
        raise ValueError("demo and real events are never merged")
    if src.merged_into_id or dst.merged_into_id:
        raise ValueError("event already merged")
    n_src, n_dst = max(src.source_count, 1), max(dst.source_count, 1)
    dst_docs = set(_doc_ids(db, dst.id))
    for es in db.scalars(select(EventSource).where(EventSource.event_id == src.id)).all():
        if es.processed_document_id in dst_docs:
            db.delete(es)
        else:
            es.event_id = dst.id
            es.match_score = (details or {}).get("score")
            es.match_details = details
    db.execute(delete(Contradiction).where(Contradiction.event_id == src.id))
    db.execute(text("UPDATE event_claims SET event_id = :d WHERE event_id = :s"), {"d": dst.id, "s": src.id})
    db.execute(text("UPDATE event_locations SET event_id = :d WHERE event_id = :s"), {"d": dst.id, "s": src.id})
    db.execute(
        delete(EventRelationship).where(
            EventRelationship.relationship_type == RelationshipType.SAME_EVENT_CANDIDATE,
            or_(
                (EventRelationship.from_event_id == src.id) & (EventRelationship.to_event_id == dst.id),
                (EventRelationship.from_event_id == dst.id) & (EventRelationship.to_event_id == src.id),
            ),
        )
    )
    if src.ai_extraction_score is not None and dst.ai_extraction_score is not None:
        dst.ai_extraction_score = round(
            (float(dst.ai_extraction_score) * n_dst + float(src.ai_extraction_score) * n_src) / (n_dst + n_src), 2
        )
    if src.published_at and (dst.published_at is None or src.published_at < dst.published_at):
        dst.published_at = src.published_at
    if dst.event_date is None and src.event_date is not None:
        dst.event_date, dst.event_date_precision = src.event_date, src.event_date_precision
    if dst.title_tr is None and src.title_tr is not None:
        dst.title_tr_version = src.title_tr_version
    for f in ("title_tr", "title_en", "summary_tr", "summary_en", "category_id", "subcategory_id"):
        if getattr(dst, f) is None and getattr(src, f) is not None:
            setattr(dst, f, getattr(src, f))
    src.merged_into_id = dst.id
    if src.hidden_at is None:  # a visible event merged by hand into a hidden one stays visible
        dst.hidden_at = dst.hidden_reason = None
    db.add(
        EventRelationship(
            from_event_id=src.id,
            to_event_id=dst.id,
            relationship_type=RelationshipType.MERGED_INTO,
            score=(details or {}).get("score"),
            created_by=actor,
            details=details,
        )
    )
    dst.version += 1
    db.flush()
    dst.data_origin = _origin_of(db, dst)
    rebuild_entities(db, src)
    rebuild_entities(db, dst)
    recompute(db, dst)
    return dst


def split_event(
    db: Session,
    ev: Event,
    event_source_ids: list[int],
    *,
    actor: str,
    embedder: Callable[[Session, list[str]], tuple[str, list[list[float]]] | None] | None = None,
) -> Event:
    rows = db.scalars(select(EventSource).where(EventSource.event_id == ev.id)).all()
    moving = [r for r in rows if r.id in set(event_source_ids)]
    if not moving or len(moving) != len(set(event_source_ids)):
        raise ValueError("event_source_ids must belong to the event")
    if len(moving) == len(rows):
        raise ValueError("at least one source must stay on the original event")
    moving.sort(key=lambda r: (r.published_at is None, r.published_at))
    first_pd = db.get(ProcessedDocument, moving[0].processed_document_id)
    doc_ids = [r.processed_document_id for r in moving]
    new = Event(
        title=moving[0].title or ev.title,
        summary_tr=first_pd.summary_tr if first_pd else None,
        summary_en=first_pd.summary_en if first_pd else None,
        category_id=ev.category_id,
        subcategory_id=ev.subcategory_id,
        status=ev.status,
        published_at=moving[0].published_at,
        location_precision=ev.location_precision,
        ai_extraction_score=ev.ai_extraction_score,
        model_version=ev.model_version,
        data_origin=ev.data_origin,
        # matched=True: a split is a human decision; the backfill must not re-merge the pieces automatically
        provenance={
            "split_from": str(ev.id),
            "by": actor,
            "processed_document_ids": [str(d) for d in doc_ids],
            "matched": True,
        },
    )
    db.add(new)
    db.flush()
    for r in moving:
        r.event_id = new.id
    db.execute(
        text("UPDATE event_claims SET event_id = :n WHERE event_id = :e AND processed_document_id = ANY(:d)"),
        {"n": new.id, "e": ev.id, "d": doc_ids},
    )
    db.execute(
        text(
            "UPDATE event_locations SET event_id = :n WHERE event_id = :e AND evidence_claim_id IN "
            "(SELECT id FROM event_claims WHERE event_id = :n)"
        ),
        {"n": new.id, "e": ev.id},
    )
    db.execute(delete(Contradiction).where(Contradiction.event_id == ev.id))
    date_claim = db.scalar(
        select(EventClaim).where(EventClaim.event_id == new.id, EventClaim.claim_type == "event_date").limit(1)
    )
    if date_claim and date_claim.value:
        new.event_date = date.fromisoformat(date_claim.value["date"])
        new.event_date_precision = date_claim.value.get("precision")
    remaining_date = db.scalar(
        select(EventClaim).where(EventClaim.event_id == ev.id, EventClaim.claim_type == "event_date").limit(1)
    )
    if remaining_date is None:
        ev.event_date = ev.event_date_precision = None
    ev.published_at = db.scalar(select(func.min(EventSource.published_at)).where(EventSource.event_id == ev.id))
    db.add(
        EventRelationship(
            from_event_id=new.id, to_event_id=ev.id, relationship_type=RelationshipType.SPLIT_FROM, created_by=actor
        )
    )
    ev.version += 1
    db.flush()
    ev.data_origin, new.data_origin = _origin_of(db, ev), _origin_of(db, new)
    rebuild_entities(db, ev)
    rebuild_entities(db, new)
    if embedder:
        try:
            emb = embedder(db, [" ".join(p for p in (new.title, new.summary_en) if p)])
            if emb:
                db.add(EventEmbedding(event_id=new.id, model=emb[0], embedding=emb[1][0]))
        except Exception as exc:
            log.warning("embedding for split event failed: %s", exc)
    recompute(db, ev)
    recompute(db, new)
    return new


# ---------------- assessment ----------------
def _doc_infos(db: Session, ev: Event) -> list[independence.DocInfo]:
    rows = db.execute(
        select(EventSource, ProcessedDocument, RawDocument, Source)
        .join(ProcessedDocument, ProcessedDocument.id == EventSource.processed_document_id)
        .join(RawDocument, RawDocument.id == ProcessedDocument.raw_document_id)
        .outerjoin(Source, Source.id == EventSource.source_id)
        .where(EventSource.event_id == ev.id)
    ).all()
    out = []
    for es, pd, raw, src in rows:
        out.append(
            independence.DocInfo(
                key=str(pd.id),
                raw_id=str(raw.id),
                source_id=str(src.id) if src else None,
                source_name=src.name if src else None,
                parent_agency=src.parent_agency if src else None,
                is_primary=bool(es.is_primary or (src and src.is_primary_source)),
                reliability=float(src.reliability_score) if src and src.reliability_score is not None else None,
                content_duplicate_of=(raw.raw_metadata or {}).get("content_duplicate_of"),
                simhash=pd.simhash,
                published_at=es.published_at,
                text=pd.clean_text,
            )
        )
    return out


def recompute(db: Session, ev: Event, *, method: str = "automatic") -> vdomain.Assessment:
    db.flush()
    docs = _doc_infos(db, ev)
    t = thresholds(db)
    ind = independence.analyze(docs, simhash_max_distance=min(t.simhash_max_distance, 3))
    by_key = {d.key: d for d in docs}
    for es in db.scalars(select(EventSource).where(EventSource.event_id == ev.id)):
        k = str(es.processed_document_id)
        es.is_independent = k not in ind.syndicated_from
        if k in ind.syndicated_from:
            es.syndicated_from = ind.syndicated_from[k][:80]
        elif by_key.get(k) and by_key[k].parent_agency:
            es.syndicated_from = by_key[k].parent_agency
        else:
            es.syndicated_from = None

    claims = db.scalars(select(EventClaim).where(EventClaim.event_id == ev.id)).all()
    infos = [
        vdomain.ClaimInfo(c.id, str(c.processed_document_id), c.claim_type, c.text, c.quote, c.value) for c in claims
    ]
    existing = {
        frozenset((c.claim_a_id, c.claim_b_id))
        for c in db.scalars(select(Contradiction).where(Contradiction.event_id == ev.id))
    }
    for fc in vdomain.find_contradictions(infos, ind.group_of):
        if frozenset((fc.claim_a, fc.claim_b)) not in existing:
            db.add(
                Contradiction(
                    event_id=ev.id,
                    claim_a_id=fc.claim_a,
                    claim_b_id=fc.claim_b,
                    field=fc.field,
                    description=fc.description,
                    severity=fc.severity,
                )
            )
    db.flush()
    open_counts: dict[str, int] = {}
    for sev, n in db.execute(
        select(Contradiction.severity, func.count())
        .where(Contradiction.event_id == ev.id, Contradiction.status == ContradictionStatus.OPEN)
        .group_by(Contradiction.severity)
    ):
        open_counts[sev or "low"] = n

    facts: dict[str, set[int]] = {}
    for c in infos:
        g = ind.group_of.get(c.doc_key)
        if g is None:
            continue
        if c.claim_type == "country" and c.value and c.value.get("iso2"):
            facts.setdefault(f"country:{c.value['iso2']}", set()).add(g)
        elif c.claim_type == "event_date" and c.value and c.value.get("date"):
            d = c.value["date"]
            key = d[:4] if c.value.get("precision") == "year" else d[:7] if c.value.get("precision") == "month" else d
            facts.setdefault(f"date:{key}", set()).add(g)
    primary_groups = sum(1 for grp in ind.groups if any(by_key[m].is_primary for m in grp.members))
    reliabilities = [r for grp in ind.groups if (r := by_key[grp.representative].reliability) is not None]
    a = vdomain.assess(
        vdomain.AssessmentInput(
            independent_groups=ind.independent_count,
            primary_groups=primary_groups,
            reliabilities=reliabilities,
            facts_total=len(facts),
            facts_corroborated=sum(1 for g in facts.values() if len(g) >= 2),
            extraction_score=float(ev.ai_extraction_score) if ev.ai_extraction_score is not None else None,
            open_contradictions=open_counts,
            current_status=ev.verification_status,
        )
    )
    breakdown = a.breakdown()
    breakdown["independence_groups"] = [
        {
            "representative": by_key[g.representative].source_name or g.representative,
            "members": [by_key[m].source_name or m for m in g.members],
            "reasons": g.reasons,
        }
        for g in ind.groups
    ]
    breakdown["facts"] = {k: len(v) for k, v in sorted(facts.items())}
    prev_status, prev_score = ev.verification_status, ev.source_assessment_score
    ev.source_count = len(docs)
    ev.independent_source_count = ind.independent_count
    ev.has_contradictions = bool(open_counts)
    ev.verification_breakdown = breakdown
    ev.source_assessment_score = a.score
    ev.verification_status = a.status
    if prev_status != a.status or prev_score is None or float(prev_score) != a.score:
        db.add(
            VerificationRecord(
                event_id=ev.id,
                previous_status=prev_status if prev_score is not None else None,
                new_status=a.status,
                score=a.score,
                criteria=breakdown,
                method=method,
            )
        )
    db.flush()
    return a


def ensure_simhash(db: Session, ev: Event) -> None:
    """Fill SimHash for documents processed before Phase 5."""
    from app.domain.simhash import simhash64

    for pd in db.scalars(
        select(ProcessedDocument).where(
            ProcessedDocument.id.in_(_doc_ids(db, ev.id)), ProcessedDocument.simhash.is_(None)
        )
    ):
        pd.simhash = simhash64(pd.clean_text)


def unmatched_events(db: Session, limit: int) -> list[uuid.UUID]:
    return list(
        db.scalars(
            select(Event.id)
            .where(Event.merged_into_id.is_(None), Event.provenance["matched"].astext.is_(None))
            .order_by(Event.created_at)
            .limit(limit)
        )
    )
