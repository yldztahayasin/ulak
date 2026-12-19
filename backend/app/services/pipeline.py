"""Use case: process one raw document through the AI pipeline (Phase 4).

raw_documents -> clean text -> language -> LLM extraction (validated, retried) -> grounding -> processed_documents
-> (if relevant & grounded) events + event_sources + event_countries/orgs/locations + event_claims
-> translations (titles) + verification record + embedding.

Phase 5 will replace "one event per document" with matching/merging into existing events.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ai.extractor import ExtractionRun, run_extraction
from app.ai.prompts import TaxonomyEntry, build_messages
from app.ai.providers import LLMProvider, ModelConfig, ProviderUnavailableError, build_provider
from app.ai.relevance import DEFAULT_THRESHOLD
from app.ai.schemas import MAX_CHARS, PROMPT_VERSION, Extraction, llm_json_schema
from app.ai.summary_check import check_english, check_translation, tidy_summary
from app.ai.text import build_clean_text, detect_language
from app.ai.validate import CountryIndex, GroundedResult, ground_extraction
from app.core.config import get_settings
from app.domain import prefilter
from app.domain.enums import (
    ContradictionStatus,
    EventStatus,
    GeoScope,
    LocationPrecision,
    LocationRole,
    ProcessingStatus,
    ReviewStatus,
    VerificationStatus,
)
from app.domain.simhash import simhash64
from app.models import (
    AIModel,
    AIProcessingLog,
    AuditLog,
    Category,
    Contradiction,
    Country,
    Event,
    EventClaim,
    EventCountry,
    EventEmbedding,
    EventLocation,
    EventOrganization,
    EventSource,
    Organization,
    ProcessedDocument,
    RawDocument,
    Source,
    SystemSetting,
    Translation,
)
from app.services import geocoding, priority, titles, verification, visibility

log = logging.getLogger(__name__)
MIN_TEXT_CHARS = 60


@dataclass
class PipelineOutcome:
    raw_document_id: str
    status: ProcessingStatus
    event_id: str | None = None
    reason: str | None = None


# ---------------- runtime configuration ----------------
def _model_config(row: AIModel) -> ModelConfig:
    return ModelConfig(
        provider=row.provider,
        model=row.model,
        base_url=row.base_url,
        temperature=float(row.temperature) if row.temperature is not None else 0.1,
        max_tokens=row.max_tokens or 2048,
        timeout_seconds=row.timeout_seconds or 180,
    )


def _within_daily_limit(db: Session, row: AIModel) -> bool:
    if not row.daily_limit:
        return True
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    used = db.scalar(
        select(func.count()).where(AIProcessingLog.ai_model_id == row.id, AIProcessingLog.created_at >= today)
    )
    return (used or 0) < row.daily_limit


def chat_providers(db: Session) -> list[tuple[AIModel, LLMProvider]]:
    """Default active chat model followed by its fallback chain. Rows over their daily limit are skipped."""
    row = db.scalar(
        select(AIModel).where(AIModel.purpose == "chat", AIModel.is_active.is_(True), AIModel.is_default.is_(True))
    )
    out: list[tuple[AIModel, LLMProvider]] = []
    seen: set[int] = set()
    while row is not None and row.id not in seen:
        seen.add(row.id)
        if row.is_active and _within_daily_limit(db, row):
            try:
                out.append((row, build_provider(_model_config(row))))
            except ProviderUnavailableError as exc:
                log.warning("provider %s unavailable: %s", row.name, exc)
        row = db.get(AIModel, row.fallback_model_id) if row.fallback_model_id else None
    return out


def _setting(db: Session, key: str, default):
    row = db.get(SystemSetting, key)
    return row.value if row is not None and row.value is not None else default


def load_taxonomy(db: Session) -> tuple[list[TaxonomyEntry], dict[str, tuple[int, dict[str, int]]]]:
    cats = db.scalars(select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order)).all()
    entries, index = [], {}
    for c in cats:
        subs = [s for s in c.subcategories if s.is_active]
        entries.append(TaxonomyEntry(c.slug, c.name_en, tuple(s.slug for s in subs)))
        index[c.slug] = (c.id, {s.slug: s.id for s in subs})
    return entries, index


def load_country_index(db: Session) -> CountryIndex:
    return CountryIndex(list(db.execute(select(Country.iso2, Country.name_tr, Country.name_en, Country.aliases))))


# ---------------- embeddings ----------------
def embed_texts(db: Session, texts: list[str]) -> tuple[str, list[list[float]]] | None:
    row = db.scalar(
        select(AIModel).where(AIModel.purpose == "embedding", AIModel.is_active.is_(True), AIModel.is_default.is_(True))
    )
    if row is None or row.provider != "ollama":
        return None
    base = (row.base_url or get_settings().ollama_base_url).rstrip("/")
    r = httpx.post(f"{base}/api/embed", json={"model": row.model, "input": texts}, timeout=row.timeout_seconds or 60)
    r.raise_for_status()
    return f"ollama:{row.model}", r.json()["embeddings"]


# ---------------- helpers ----------------
def _log_attempts(db: Session, run: ExtractionRun, rows: dict[str, AIModel], pd_id, event_id=None, unsupported=None):
    for a in run.attempts:
        model_row = next((r for k, r in rows.items() if a.model.endswith(k)), None)
        db.add(
            AIProcessingLog(
                processed_document_id=pd_id,
                event_id=event_id,
                ai_model_id=model_row.id if model_row else None,
                model_version=a.model,
                task="extraction",
                prompt_version=PROMPT_VERSION,
                attempt=a.attempt,
                status=a.status,
                validation_errors={"error": a.error} if a.error else None,
                unsupported_fields=unsupported if a.status == "ok" else None,
                input_tokens=a.input_tokens,
                output_tokens=a.output_tokens,
                latency_ms=a.latency_ms,
                output=a.output,
            )
        )


def _org(db: Session, g) -> Organization:
    q = select(Organization).where(func.lower(Organization.name) == g.name.lower())
    org = db.scalar(q)
    if org is None and g.acronym:
        org = db.scalar(select(Organization).where(func.lower(Organization.acronym) == g.acronym.lower()))
    if org is None:
        org = Organization(name=g.name, acronym=g.acronym, org_type=g.org_type, country_iso2=g.country_iso2)
        db.add(org)
        db.flush()
    return org


def _geo_scope(n_countries: int) -> GeoScope | None:
    if n_countries == 0:
        return None
    return (
        GeoScope.NATIONAL if n_countries == 1 else (GeoScope.BILATERAL if n_countries == 2 else GeoScope.MULTILATERAL)
    )


def entity_check(original: str | None, translated: str | None, entities: list[str]) -> tuple[list[str], bool | None]:
    """Latin-script names/acronyms present in the original title must survive translation verbatim."""
    if not original or not translated:
        return [], None
    protected = [e for e in entities if e and e.isascii() and e.lower() in original.lower()]
    ok = all(e.lower() in translated.lower() for e in protected)
    return protected, ok


def checked_texts(
    x: Extraction, clean: str, g: GroundedResult, countries: CountryIndex, source_lang: str | None = "en"
) -> tuple[dict, list[dict]]:
    """Drop generated titles/summaries that introduce numbers, names or scripts absent from the source."""
    allowed: list[str] = []
    for c in g.countries:
        allowed += countries.names.get(c.iso2, [])
    allowed += [o.name for o in g.organizations] + [o.acronym for o in g.organizations if o.acronym]
    # (TR) force_position yer adları özet/başlık doğrulamasında "izinli ad" sayılmaz: birlik/atış yeri metne taşınmaz.
    allowed += [loc.name for loc in g.locations if loc.role != LocationRole.FORCE_POSITION]
    out = {"title_en": x.title_en, "summary_en": x.summary_en, "title_tr": x.title_tr, "summary_tr": x.summary_tr}
    for f in ("summary_en", "summary_tr"):
        out[f] = tidy_summary(out[f], MAX_CHARS[f])
    problems: list[dict] = []
    for f in ("title_en", "summary_en"):
        # Name check only when the source is English; otherwise EN text is a translation (numbers/script only)
        issues = (
            check_english(out[f], clean, allowed) if source_lang == "en" else check_translation(out[f], clean, "en")
        )
        if issues:
            problems.append({"field": f, "value": out[f], "reason": "; ".join(issues)})
            out[f] = None
    for f in ("title_tr", "summary_tr"):
        issues = check_translation(out[f], clean, "tr")
        if f == "summary_tr" and out[f] and out["summary_en"] is None and x.summary_en:
            issues.append("English summary rejected; Turkish version not trusted either")
        if issues:
            problems.append({"field": f, "value": out[f], "reason": "; ".join(issues)})
            out[f] = None
    return out, problems


def relevance_threshold(db: Session) -> float:
    return float(_setting(db, "ai.relevance_threshold", DEFAULT_THRESHOLD))


def cheap_verdict(
    title: str | None,
    clean: str,
    config: dict | None,
    force: bool = False,
    score: float | None = None,
    threshold: float = DEFAULT_THRESHOLD,
) -> ProcessingStatus | None:
    """Documents settled without an LLM call: too short, or not strategic. The semantic score decides for every
    source; the keyword rule (opt-in per source) only remains for documents that could not be scored."""
    if len(clean) < MIN_TEXT_CHARS or not title:
        return ProcessingStatus.INSUFFICIENT_TEXT
    if force:
        return None
    if score is not None:
        # borderline score but strategic wording in the headline: the LLM decides (2026-12-19 test set: recall
        # 0.925 -> 0.975, same precision)
        borderline = score >= threshold / 2 and prefilter.matched_term(title)
        return None if score >= threshold or borderline else ProcessingStatus.IRRELEVANT
    if (config or {}).get("prefilter") == "strategic" and not prefilter.matched_term(f"{title}\n{clean}"):
        return ProcessingStatus.IRRELEVANT
    return None


# ---------------- processing a document again (force) ----------------
def linked_event(db: Session, pd_id) -> Event | None:
    """The event this document is already evidence for (follows merges and splits: they move event_sources)."""
    return db.scalar(
        select(Event)
        .join(EventSource, EventSource.event_id == Event.id)
        .where(EventSource.processed_document_id == pd_id, Event.merged_into_id.is_(None))
        .order_by(Event.created_at)
        .limit(1)
    )


def touched_by_person(db: Session, ev: Event) -> bool:
    """Reviewed, edited, merged, split... by a user: a new model run must not overwrite it."""
    if ev.review_status != ReviewStatus.PENDING or ev.verification_status == VerificationStatus.HUMAN_REVIEWED:
        return True
    audited = select(AuditLog.id).where(AuditLog.entity_type == "event", AuditLog.entity_id == str(ev.id))
    resolved = select(Contradiction.id).where(
        Contradiction.event_id == ev.id, Contradiction.status != ContradictionStatus.OPEN
    )
    return db.scalar(audited.limit(1)) is not None or db.scalar(resolved.limit(1)) is not None


def drop_evidence(db: Session, ev: Event, pd_id) -> None:
    """Remove what earlier runs extracted from this document; evidence of other documents and analyst places stay."""
    claims = select(EventClaim.id).where(EventClaim.event_id == ev.id, EventClaim.processed_document_id == pd_id)
    db.execute(
        delete(EventLocation).where(EventLocation.event_id == ev.id, EventLocation.evidence_claim_id.in_(claims))
    )
    db.execute(delete(EventClaim).where(EventClaim.event_id == ev.id, EventClaim.processed_document_id == pd_id))
    db.flush()
    db.expire(ev)


# ---------------- main use case ----------------
def process_document(
    db: Session,
    raw_id,
    *,
    providers_factory: Callable[[Session], list[tuple[AIModel, LLMProvider]]] = chat_providers,
    embedder: Callable[[Session, list[str]], tuple[str, list[list[float]]] | None] = embed_texts,
    force: bool = False,
) -> PipelineOutcome:
    raw = db.get(RawDocument, raw_id)
    if raw is None:
        return PipelineOutcome(str(raw_id), ProcessingStatus.FAILED, reason="not found")
    if raw.status not in (ProcessingStatus.PENDING, ProcessingStatus.FAILED) and not force:
        return PipelineOutcome(str(raw.id), raw.status, reason="already processed")
    source = db.get(Source, raw.source_id) if raw.source_id else None

    clean = build_clean_text(raw.title, raw.raw_content)
    lang, conf = detect_language(clean, raw.language_hint)
    pd = db.scalar(select(ProcessedDocument).where(ProcessedDocument.raw_document_id == raw.id))
    linked = linked_event(db, pd.id) if pd is not None else None
    if linked is not None and touched_by_person(db, linked):
        return PipelineOutcome(str(raw.id), raw.status, event_id=str(linked.id), reason="event reviewed by a person")
    if pd is None:
        pd = ProcessedDocument(raw_document_id=raw.id, clean_text=clean, data_origin=raw.data_origin)
        db.add(pd)
    pd.clean_text, pd.title, pd.language, pd.language_confidence = clean, raw.title, lang, conf
    pd.simhash = simhash64(clean)
    pd.status = ProcessingStatus.PROCESSING
    db.flush()

    threshold = relevance_threshold(db)
    cheap = cheap_verdict(raw.title, clean, source.config if source else None, force, raw.relevance_score, threshold)
    if cheap == ProcessingStatus.INSUFFICIENT_TEXT:
        pd.status = raw.status = ProcessingStatus.INSUFFICIENT_TEXT
        pd.extraction = {"reason": f"text shorter than {MIN_TEXT_CHARS} chars or no title"}
        db.commit()
        return PipelineOutcome(str(raw.id), ProcessingStatus.INSUFFICIENT_TEXT, reason="insufficient text")

    if cheap == ProcessingStatus.IRRELEVANT:
        pd.status = raw.status = ProcessingStatus.IRRELEVANT
        pd.is_relevant = False
        pd.extraction = {
            "reason": "keyword prefilter: no strategic term (source config.prefilter=strategic)"
            if raw.relevance_score is None
            else f"semantic filter {raw.relevance_version}: {raw.relevance_score:.2f} < {threshold:.2f}"
        }
        db.commit()
        return PipelineOutcome(str(raw.id), ProcessingStatus.IRRELEVANT, reason="prefilter")

    providers = providers_factory(db)
    if not providers:
        pd.status = ProcessingStatus.PENDING
        db.commit()
        return PipelineOutcome(str(raw.id), ProcessingStatus.PENDING, reason="no LLM provider available")

    taxonomy, tax_index = load_taxonomy(db)
    messages, _ = build_messages(
        clean,
        taxonomy=taxonomy,
        language=lang,
        published_at=raw.published_at.isoformat() if raw.published_at else None,
        source_name=source.name if source else None,
    )
    schema = llm_json_schema(
        [t.slug for t in taxonomy], [f"{t.slug}.{sub}" for t in taxonomy for sub in t.subcategories],
        early_exit=all(p.config.provider == "ollama" for _, p in providers),
    )
    run = run_extraction([p for _, p in providers], messages, int(_setting(db, "ai.max_json_retries", 2)), schema)
    rows = {r.model: r for r, _ in providers}

    if run.extraction is None:
        _log_attempts(db, run, rows, pd.id)
        pd.status = raw.status = ProcessingStatus.FAILED
        pd.extraction = {"reason": "no valid LLM output", "attempts": len(run.attempts)}
        db.commit()
        return PipelineOutcome(str(raw.id), ProcessingStatus.FAILED, reason="no valid LLM output")

    x: Extraction = run.extraction
    pd.model_version = run.model_version
    pd.is_relevant = x.is_relevant

    if not x.is_relevant:
        _log_attempts(db, run, rows, pd.id)
        if linked is not None and len(linked.sources) == 1:  # processed again, no longer relevant
            visibility.hide(linked, "irrelevant when processed again")
        pd.status = raw.status = ProcessingStatus.IRRELEVANT
        pd.extraction = {"llm": x.model_dump(mode="json"), "prompt_version": PROMPT_VERSION}
        db.commit()
        return PipelineOutcome(str(raw.id), ProcessingStatus.IRRELEVANT, reason=x.relevance_reason)

    cindex = load_country_index(db)
    g: GroundedResult = ground_extraction(x, clean, cindex, tax_index, raw.published_at)
    texts, text_problems = checked_texts(x, clean, g, cindex, lang)
    g.unsupported.extend(text_problems)
    pd.summary_tr, pd.summary_en = texts["summary_tr"], texts["summary_en"]
    pd.keywords = x.keywords or None
    pd.extraction = {
        "llm": x.model_dump(mode="json"),
        "prompt_version": PROMPT_VERSION,
        "unsupported": g.unsupported,
        "grounded": {
            "countries": len(g.countries),
            "organizations": len(g.organizations),
            "locations": len(g.locations),
            "claims": len(g.claims),
            "event_date": bool(g.event_date),
        },
    }

    if not g.claims and not g.countries:
        _log_attempts(db, run, rows, pd.id, unsupported=g.unsupported)
        pd.status = raw.status = ProcessingStatus.PROCESSED
        pd.extraction["reason"] = "relevant but no grounded facts; no event created"
        db.commit()
        return PipelineOutcome(str(raw.id), ProcessingStatus.PROCESSED, reason="no grounded facts")

    new_title = titles.NewTitle()
    if linked is None or len(linked.sources) == 1:
        default = titles.default_model(providers)
        # not answering for the extraction a moment ago: do not wait for it again, the periodic task will translate
        reached = default is not None and run.model_version.endswith(default[0].model)
        try:
            new_title = titles.make_title(default[1] if reached else None, raw.title or "", clean, lang)
        except Exception as exc:  # a title must not lose the extraction
            log.warning("title translation failed for document %s: %s", raw.id, exc)
    if new_title.text:
        texts["title_tr"] = new_title.text

    primary = bool(source and source.is_primary_source)
    fields = dict(
        title=raw.title or texts["title_en"] or "",
        title_tr=texts["title_tr"],
        title_tr_version=new_title.version,
        title_en=texts["title_en"],
        category_id=g.category_id,
        subcategory_id=g.subcategory_id,
        status=x.event_status or EventStatus.UNKNOWN,
        event_date=g.event_date.value if g.event_date else None,
        event_date_precision=g.event_date.precision if g.event_date else None,
        published_at=raw.published_at,
        geo_scope=_geo_scope(len(g.countries)),
        # Country-level display geometry is attached in Phase 6 (boundary dataset); never fabricated here.
        location_precision=LocationPrecision.COUNTRY if g.countries else LocationPrecision.UNKNOWN,
        summary_tr=texts["summary_tr"],
        summary_en=texts["summary_en"],
        keywords=x.keywords or None,
        verification_status=(
            VerificationStatus.PRIMARY_SOURCE_SUPPORTED if primary else VerificationStatus.SINGLE_SOURCE
        ),
        ai_extraction_score=g.extraction_score,
        model_version=run.model_version,
        provenance={
            "raw_document_id": str(raw.id),
            "processed_document_id": str(pd.id),
            "source": source.slug if source else None,
            "prompt_version": PROMPT_VERSION,
            "event_date_year_inferred": bool(g.event_date and g.event_date.year_inferred_from_publication),
            "pipeline": "phase5",
        },
    )
    if linked is None:
        ev = Event(
            **fields,
            source_count=1,
            independent_source_count=1,
            data_origin=raw.data_origin,  # demo stays demo, real stays real
        )
        db.add(ev)
        db.flush()
    else:  # processed again: refresh the same event, a second one would count the document as new evidence
        ev = linked
        only_source = len(ev.sources) == 1
        drop_evidence(db, ev, pd.id)
        if only_source:
            fields["provenance"] = {**(ev.provenance or {}), **fields["provenance"]}
            for name, value in fields.items():
                setattr(ev, name, value)
            db.execute(delete(EventEmbedding).where(EventEmbedding.event_id == ev.id))
        ev.version += 1
        db.flush()

    if linked is None:
        db.add(
            EventSource(
                event_id=ev.id,
                processed_document_id=pd.id,
                source_id=raw.source_id,
                url=raw.url,
                title=raw.title,
                published_at=raw.published_at,
                is_primary=primary,
                is_independent=True,
                syndicated_from=source.parent_agency if source else None,
            )
        )
    for c in g.countries:
        if linked is None:
            db.add(EventCountry(event_id=ev.id, country_iso2=c.iso2, role=c.role))
        db.add(
            EventClaim(
                event_id=ev.id,
                processed_document_id=pd.id,
                claim_type="country",
                field="countries",
                value={"iso2": c.iso2, "role": c.role},
                text=c.iso2,
                quote=c.quote,
                span_start=c.span[0],
                span_end=c.span[1],
                span_verified=True,
                model_version=run.model_version,
            )
        )
    seen_orgs = set()
    for o in g.organizations:
        org = _org(db, o)
        if linked is None and org.id not in seen_orgs:
            seen_orgs.add(org.id)
            db.add(EventOrganization(event_id=ev.id, organization_id=org.id))
        db.add(
            EventClaim(
                event_id=ev.id,
                processed_document_id=pd.id,
                claim_type="organization",
                field="organizations",
                value={"name": o.name, "acronym": o.acronym},
                text=o.name,
                quote=o.quote,
                span_start=o.span[0],
                span_end=o.span[1],
                span_verified=True,
                model_version=run.model_version,
            )
        )
    for loc in g.locations:
        if loc.role == LocationRole.FORCE_POSITION:
            # (TR) METİN ELEMESİ: LLM bir yeri "birlik/araç/gemi/hava savunması konumu ya da atış noktası" olarak
            # işaretlediyse (force_position) bu yer hiç kaydedilmez. CLAUDE.md "Kesin sınırlar".
            continue  # positions of forces / launch points are never stored (CLAUDE.md "Kesin sınırlar")
        claim = EventClaim(
            event_id=ev.id,
            processed_document_id=pd.id,
            claim_type="location",
            field="locations",
            value={"name": loc.name, "country_iso2": loc.country_iso2, "role": loc.role},
            text=loc.name,
            quote=loc.quote,
            span_start=loc.span[0],
            span_end=loc.span[1],
            span_verified=True,
            model_version=run.model_version,
        )
        db.add(claim)
        db.flush()
        # Named place; coordinates only from the local gazetteer (services.geocoding), never invented.
        db.add(
            EventLocation(
                event_id=ev.id,
                name=loc.name,
                country_iso2=loc.country_iso2,
                precision=LocationPrecision.UNKNOWN,
                geom=None,
                evidence_claim_id=claim.id,
                role=LocationRole(loc.role) if loc.role else None,
            )
        )
    if g.event_date:
        db.add(
            EventClaim(
                event_id=ev.id,
                processed_document_id=pd.id,
                claim_type="event_date",
                field="event_date",
                value={
                    "date": g.event_date.value.isoformat(),
                    "precision": g.event_date.precision,
                    "year_inferred": g.event_date.year_inferred_from_publication,
                },
                text=g.event_date.value.isoformat(),
                quote=g.event_date.quote,
                span_start=g.event_date.span[0],
                span_end=g.event_date.span[1],
                span_verified=True,
                model_version=run.model_version,
            )
        )
    for cl in g.claims:
        db.add(
            EventClaim(
                event_id=ev.id,
                processed_document_id=pd.id,
                claim_type=cl.claim_type,
                field=None,
                value=None,
                text=cl.text,
                quote=cl.quote,
                span_start=cl.span[0],
                span_end=cl.span[1],
                span_verified=True,
                model_version=run.model_version,
            )
        )

    entities = [o.name for o in g.organizations] + [o.acronym for o in g.organizations if o.acronym]
    db.execute(delete(Translation).where(Translation.processed_document_id == pd.id, Translation.field == "title"))
    for target, text in (("tr", texts["title_tr"]), ("en", texts["title_en"])):
        if text and lang != target:
            protected, ok = entity_check(raw.title, text, entities)
            db.add(
                Translation(
                    processed_document_id=pd.id,
                    field="title",
                    source_language=lang,
                    target_language=target,
                    text=text,
                    protected_entities=protected or None,
                    entity_check_passed=ok,
                    model_version=(new_title.version if target == "tr" and new_title.text else run.model_version),
                )
            )

    try:
        emb_text = " ".join(p for p in (texts["title_en"] or raw.title, texts["summary_en"]) if p)
        emb = embedder(db, [emb_text]) if emb_text and (linked is None or only_source) else None
        if emb:
            db.add(
                EventEmbedding(
                    event_id=ev.id,
                    model=emb[0],
                    embedding=emb[1][0],
                    text_hash=hashlib.sha256(emb_text.encode()).hexdigest(),
                )
            )
    except Exception as exc:  # embedding failure must not lose the extraction
        log.warning("embedding failed for event %s: %s", ev.id, exc)

    _log_attempts(db, run, rows, pd.id, event_id=ev.id, unsupported=g.unsupported)
    if new_title.attempts:
        titles.log_attempts(db, new_title, default[0], pd.id, ev.id)
    # Phase 5: attach to an existing event when the evidence is strong, then assess independence/contradictions
    if linked is None:
        survivor, decisions = verification.match_event(db, ev)
    else:  # already matched once; only its evidence changed
        survivor, decisions = ev, []
        verification.rebuild_entities(db, ev)
        verification.recompute(db, ev)
    if decisions:
        pd.extraction = {**pd.extraction, "matching": decisions[:5]}
    try:
        with db.begin_nested():
            geocoding.geocode_event(db, survivor)
    except Exception as exc:  # geocoding failure must not lose the extraction; backfill retries it
        log.warning("geocoding failed for event %s: %s", survivor.id, exc)
    pd.status = raw.status = ProcessingStatus.PROCESSED
    db.commit()
    return PipelineOutcome(str(raw.id), ProcessingStatus.PROCESSED, event_id=str(survivor.id))


def settle_cheap(db: Session, limit: int | None = 300) -> int:
    """Finish pending documents that need no model call, so they do not hold dispatch slots of the AI worker
    (2026-12-19: 47 % of a 7,300 document backlog). limit=None: the whole backlog."""
    rows = db.execute(
        select(
            RawDocument.id, RawDocument.title, RawDocument.raw_content, Source.config, RawDocument.relevance_score
        )
        .outerjoin(Source, Source.id == RawDocument.source_id)
        .where(RawDocument.status == ProcessingStatus.PENDING)
        .order_by(RawDocument.published_at.desc().nulls_last())
        .limit(limit)
    ).all()
    threshold = relevance_threshold(db)
    ids = [
        rid
        for rid, title, body, cfg, score in rows
        if cheap_verdict(title, build_clean_text(title, body), cfg, score=score, threshold=threshold)
    ]
    for rid in ids:
        process_document(db, rid, providers_factory=lambda _db: [])  # settled before any provider is needed
    return len(ids)


def pending_documents(db: Session, limit: int) -> list:
    return priority.next_documents(db, limit)
