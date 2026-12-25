import logging
import uuid
from datetime import UTC, datetime
from functools import lru_cache

import redis

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.ingest.http import RedisRateLimiter, SafeHttpClient
from app.models import Source
from app.services import ingest, media
from app.workers.celery_app import celery_app

log = logging.getLogger(__name__)
HEARTBEAT_KEY = "stratos:worker:heartbeat"
LOCK_TTL_SECONDS = 15 * 60


@lru_cache
def _redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url)


@lru_cache
def _http() -> SafeHttpClient:
    """One client per worker process; rate limiting is shared across processes through Redis."""
    return SafeHttpClient(rate_limiter=RedisRateLimiter(_redis()))


@celery_app.task(name="stratos.system.heartbeat")
def heartbeat() -> str:
    """Scheduled by beat, executed by a worker: proves the beat -> broker -> worker chain works."""
    now = datetime.now(UTC).isoformat()
    _redis().set(HEARTBEAT_KEY, now, ex=300)
    return now


@celery_app.task(name="stratos.system.ping")
def ping() -> str:
    return "pong"


@celery_app.task(name="stratos.ingest.fetch_source")
def fetch_source(source_id: str, force: bool = False) -> dict:
    lock = _redis().lock(f"stratos:lock:source:{source_id}", timeout=LOCK_TTL_SECONDS, blocking=False)
    if not lock.acquire():
        return {"source_id": source_id, "status": "locked"}
    try:
        with get_sessionmaker()() as db:
            src = db.get(Source, uuid.UUID(source_id))
            if src is None:
                return {"source_id": source_id, "status": "not_found"}
            out = ingest.fetch_source(db, src, _http(), force=force)
            return {"source_id": source_id, **{k: getattr(out, k) for k in out.__dataclass_fields__}}
    finally:
        _redis().delete(f"stratos:queued:source:{source_id}")
        try:
            lock.release()
        except redis.exceptions.LockError:
            pass


@celery_app.task(name="stratos.ingest.fetch_images")
def fetch_images(batch: int = 20) -> dict:
    lock = _redis().lock("stratos:lock:images", timeout=LOCK_TTL_SECONDS, blocking=False)
    if not lock.acquire():
        return {"status": "locked"}
    try:
        with get_sessionmaker()() as db:
            pages = media.discover_page_images(db, _http(), batch=10)
            return {"pages": pages, "images": media.fetch_pending(db, _http(), batch)}
    finally:
        try:
            lock.release()
        except redis.exceptions.LockError:
            pass


@celery_app.task(name="stratos.ingest.recheck_dvids")
def recheck_dvids(batch: int = 50) -> dict:
    """DVIDS terms: drop cached assets DVIDS has unpublished (no-op without DVIDS_API_KEY or offline)."""
    lock = _redis().lock("stratos:lock:dvids-recheck", timeout=LOCK_TTL_SECONDS, blocking=False)
    if not lock.acquire():
        return {"status": "locked"}
    try:
        with get_sessionmaker()() as db:
            return media.recheck_dvids(db, _http(), batch)
    finally:
        try:
            lock.release()
        except redis.exceptions.LockError:
            pass


@celery_app.task(name="stratos.ingest.fetch_local_videos")
def fetch_local_videos(batch: int = 3) -> dict:
    """Copy public-domain DVIDS videos of event-linked reports (no-op without DVIDS_API_KEY or offline)."""
    from app.services import videos

    lock = _redis().lock("stratos:lock:local-videos", timeout=3600, blocking=False)
    if not lock.acquire():
        return {"status": "locked"}
    try:
        with get_sessionmaker()() as db:
            return videos.fetch_local(db, _http(), batch)
    finally:
        try:
            lock.release()
        except redis.exceptions.LockError:
            pass


@celery_app.task(name="stratos.ai.process_document")
def process_document(raw_document_id: str, force: bool = False) -> dict:
    from app.services import pipeline

    try:
        with get_sessionmaker()() as db:
            out = pipeline.process_document(db, uuid.UUID(raw_document_id), force=force)
        if out.event_id:
            _redis().publish("stratos:events", out.event_id)  # consumed by the WebSocket layer (Phase 6)
        return {
            "raw_document_id": raw_document_id,
            "status": out.status.value,
            "event_id": out.event_id,
            "reason": out.reason,
        }
    finally:
        _redis().delete(f"stratos:queued:doc:{raw_document_id}", f"stratos:priority:doc:{raw_document_id}")


@celery_app.task(name="stratos.geo.geocode_pending")
def geocode_pending(limit: int = 200) -> dict:
    """Geocode event locations that were never geocoded (e.g. the gazetteer was loaded after they were created)."""
    from app.services import geocoding, geodata

    with get_sessionmaker()() as db:
        if not geodata.loaded(db):
            return {"status": "no gazetteer"}
        return geocoding.geocode_pending(db, limit=limit)


@celery_app.task(name="stratos.ai.dispatch_pending")
def dispatch_pending(batch_size: int = 20) -> int:
    from app.services import pipeline, priority, relevance

    with get_sessionmaker()() as db:
        relevance.score_pending(db, pipeline.embed_texts)  # semantic filter, used by settle_cheap
        pipeline.settle_cheap(db)  # no model call needed: must not take a slot of the batch
        priority.refresh(db)  # country-based order (admin setting queue.priority)
        ids = [str(i) for i in pipeline.pending_documents(db, batch_size)]
    queued = 0
    for did in ids:
        if _redis().set(f"stratos:queued:doc:{did}", "1", nx=True, ex=3600):
            process_document.delay(did)
            queued += 1
    return queued


@celery_app.task(name="stratos.ingest.dispatch_due")
def dispatch_due() -> int:
    if get_settings().is_offline:
        return 0
    with get_sessionmaker()() as db:
        ids = [str(s.id) for s in ingest.due_sources(db)]
    queued = 0
    for sid in ids:
        # Not enqueued again while a previous job for the source is still waiting or running.
        if _redis().set(f"stratos:queued:source:{sid}", "1", nx=True, ex=LOCK_TTL_SECONDS):
            fetch_source.delay(sid)
            queued += 1
    return queued


@celery_app.task(name="stratos.ai.translate_titles")
def translate_titles(batch_size: int = 20) -> dict:
    from app.services import pipeline, titles

    with get_sessionmaker()() as db:
        return titles.refresh(db, pipeline.chat_providers, batch_size)


@celery_app.task(name="stratos.ai.extract_relations")
def extract_relations(batch_size: int = 15) -> dict:
    from app.services import pipeline, relations

    with get_sessionmaker()() as db:
        return relations.refresh(db, pipeline.chat_providers, batch_size)


@celery_app.task(name="stratos.ingest.us_arms_sales")
def import_us_arms_sales() -> dict:
    """Daily: new U.S. arms sale notices (Federal Register API). Offline mode -> skipped."""
    from app.services import history

    if get_settings().is_offline:
        return {"skipped": "offline"}
    with get_sessionmaker()() as db:
        return history.import_us_sales(db, _http())


@celery_app.task(name="stratos.assistant.assess_countries")
def assess_countries(assessment_id: str) -> str:
    """Asked for by a person: on the `assistant` queue, ahead of batch work."""
    from app.models import CountryAssessment
    from app.services import assessments, pipeline

    with get_sessionmaker()() as db:
        row = db.get(CountryAssessment, uuid.UUID(assessment_id))
        if row is None or row.status != "queued":
            return "skipped"
        try:
            return assessments.make(db, row, pipeline.chat_providers)
        except Exception:
            db.rollback()
            row = db.get(CountryAssessment, uuid.UUID(assessment_id))
            row.status, row.error = "failed", "internal"
            db.commit()
            raise


@celery_app.task(name="stratos.assistant.summarize_area")
def summarize_area(summary_id: str) -> str:
    """Safety page AI summary, asked for by a person: on the `assistant` queue, ahead of batch work."""
    from app.models import AreaSummary
    from app.services import area_summaries, pipeline

    with get_sessionmaker()() as db:
        row = db.get(AreaSummary, uuid.UUID(summary_id))
        if row is None or row.status != "queued":
            return "skipped"
        try:
            return area_summaries.make(db, row, pipeline.chat_providers)
        except Exception:
            db.rollback()
            row = db.get(AreaSummary, uuid.UUID(summary_id))
            row.status, row.error = "failed", "internal"
            db.commit()
            raise


@celery_app.task(name="stratos.ai.refresh_assessments")
def refresh_assessments() -> dict:
    from app.services import assessments, pipeline

    with get_sessionmaker()() as db:
        return assessments.refresh(db, pipeline.chat_providers)


@celery_app.task(name="stratos.ai.match_backfill")
def match_backfill(batch_size: int = 50) -> dict:
    """Match/assess events that have not been through Phase 5 matching yet (e.g. created before it existed).

    Runs on the single-concurrency `ai` queue so it never races the pipeline's own matching.
    """
    from app.models import Event
    from app.services import verification

    done = merged = 0
    with get_sessionmaker()() as db:
        for eid in verification.unmatched_events(db, batch_size):
            ev = db.get(Event, eid)
            if ev is None or ev.merged_into_id:
                continue
            verification.ensure_simhash(db, ev)
            survivor, _ = verification.match_event(db, ev)
            merged += int(survivor.id != eid)
            db.commit()
            done += 1
    return {"matched": done, "merged": merged}


@celery_app.task(name="stratos.ingest.country_indicators")
def refresh_country_indicators() -> dict:
    """Daily: national indicators from the World Bank WDI API (public, CC BY 4.0). Offline mode -> skipped."""
    from app.services import indicators

    if get_settings().is_offline:
        return {"skipped": "offline"}
    with get_sessionmaker()() as db:
        return indicators.refresh(db, _http())


@celery_app.task(name="stratos.assistant.answer")
def assistant_answer(query_id: str) -> str:
    """Runs on the AI worker; the `assistant` queue is listed first there so questions overtake batch work."""
    from app.api.v1.assistant import AssistantFilters
    from app.models import AssistantQuery, Event
    from app.services import assistant

    with get_sessionmaker()() as db:
        q = db.get(AssistantQuery, uuid.UUID(query_id))
        if q is None or q.status not in ("queued", "running"):
            return "skipped"
        try:
            f = AssistantFilters.model_validate(q.filters or {}).event_filters()
            from sqlalchemy import select

            assistant.answer_query(db, q, event_ids=f.apply(select(Event.id)))
        except Exception as exc:  # never leave a question hanging in "running"
            db.rollback()
            q = db.get(AssistantQuery, uuid.UUID(query_id))
            q.status, q.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
            db.commit()
            raise
        return q.status


@celery_app.task(name="stratos.ai.index_chunks")
def index_chunks() -> dict:
    """Chunk + embed source documents of events for the assistant (backfill / safety net)."""
    from app.services import assistant

    with get_sessionmaker()() as db:
        return assistant.index_backfill(db)


@celery_app.task(name="stratos.reports.run_schedules")
def run_report_schedules() -> int:
    from app.services import notifications

    with get_sessionmaker()() as db:
        return notifications.run_due_schedules(db)


@celery_app.task(name="stratos.reports.check_subscriptions")
def check_subscriptions() -> int:
    from app.services import notifications

    with get_sessionmaker()() as db:
        return notifications.check_subscriptions(db)


@celery_app.task(name="stratos.safety.check_watch_zones")
def check_watch_zones() -> int:
    from app.services import safety

    with get_sessionmaker()() as db:
        return safety.check_watch_zones(db)


@celery_app.task(name="stratos.ai.media_geo_analyze")
def media_geo_analyze(analysis_id: str, automatic: bool = False) -> str | None:
    """Image -> place-name suggestions with the local vision model (one image; GPU worker, ai queue)."""
    import uuid

    from sqlalchemy.orm.exc import StaleDataError

    from app.services import media_geo

    with get_sessionmaker()() as db:
        try:
            a = media_geo.run(
                db,
                uuid.UUID(analysis_id),
                gps_reader=lambda d, img: media_geo.original_gps(d, img, _http()),
                automatic=automatic,
            )
        except StaleDataError:  # the uploader deleted the image while the model was reading it
            db.rollback()
            return None
        return a.status.value if a and a.status else None


@celery_app.task(name="stratos.system.purge_image_geo")
def purge_image_geo() -> int:
    """Delete images of the image location page that were not attached to an event in time."""
    from app.services import image_geo

    with get_sessionmaker()() as db:
        return image_geo.purge(db)


@celery_app.task(name="stratos.system.satellite_search")
def satellite_search(search_id: str) -> str | None:
    """Uploaded satellite image -> its footprint on the map (satloc service; downloads one Sentinel-2 scene)."""
    import uuid

    from sqlalchemy.orm.exc import StaleDataError

    from app.services import satellite

    with get_sessionmaker()() as db:
        try:
            s = satellite.run(db, uuid.UUID(search_id), _http())
        except StaleDataError:  # the uploader deleted the image meanwhile
            db.rollback()
            return None
        return s.status if s else None


@celery_app.task(name="stratos.ai.media_geo_auto")
def media_geo_auto() -> int:
    """Automatic place suggestions. NOT scheduled: see the commented beat entry in celery_app.py."""
    from app.services import media_geo

    if any(_redis().llen(q) for q in ("assistant", "priority", "ai")):
        return 0  # news and analysts first
    with get_sessionmaker()() as db:
        return media_geo.dispatch_auto(
            db, lambda i: media_geo_analyze.apply_async(args=[str(i)], kwargs={"automatic": True}, queue="ai")
        )
