import time

from celery import Celery
from celery.signals import task_postrun, task_prerun

from app.core.config import get_settings
from app.core.netguard import install_offline_guard

settings = get_settings()
if settings.is_offline:
    install_offline_guard(settings)  # inherited by forked worker processes

celery_app = Celery("stratos", broker=settings.redis_url, backend=settings.redis_url, include=["app.workers.tasks"])
celery_app.conf.update(
    task_default_queue="default",
    task_routes={
        "stratos.ingest.*": {"queue": "ingest"},
        "stratos.ai.*": {"queue": "ai"},
        "stratos.assistant.*": {"queue": "assistant"},
    },
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=600,
    task_soft_time_limit=540,
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "worker-heartbeat": {"task": "stratos.system.heartbeat", "schedule": 60.0},
        # Images of the image location page not attached to an event: deleted after image_geo.KEEP_DAYS.
        "purge-image-geo": {"task": "stratos.system.purge_image_geo", "schedule": 3600.0},
        # Per-source intervals live in the DB (sources.fetch_interval_minutes); this only checks who is due.
        "ingest-dispatch-due": {"task": "stratos.ingest.dispatch_due", "schedule": 60.0},
        # Feeds the single-concurrency AI worker; queue markers prevent double-enqueueing.
        "ai-dispatch-pending": {"task": "stratos.ai.dispatch_pending", "schedule": 120.0},
        # Local gazetteer only (no network): locations created before the gazetteer was loaded.
        "geo-geocode-pending": {"task": "stratos.geo.geocode_pending", "schedule": 600.0},
        # Turkish titles that could not be translated when the event was created (model unreachable).
        "ai-translate-titles": {"task": "stratos.ai.translate_titles", "schedule": 600.0},
        # Acts between states ("who did what with whom"), one model call per event report.
        "ai-refresh-assessments": {"task": "stratos.ai.refresh_assessments", "schedule": 3600.0},
        "ai-extract-relations": {"task": "stratos.ai.extract_relations", "schedule": 600.0},
        # OTOMATİK KONUM ÖNERİSİ - KAPALI (GPU desteği gelince açılacak)
        # Ne yapar: konumu olmayan olayların görselini kendiliğinden görsel modele gönderir (olay başına 1 görsel,
        #   24 saatte en çok 100; services/media_geo.py: AUTO_DAILY_LIMIT, AUTO_BATCH). Yalnız kuyruk boşken çalışır.
        # Neden kapalı: bir görsel ~2 dk sürüyor ve GPU haber kuyruğuyla paylaşılıyor (2026-12-19).
        # Sınırlar: yalnız öneri üretir, haritaya analist onayıyla düşer. İçerik elemesi yok: askerî unsur,
        #   atış, askerî tesis, tanınabilir kişi işaretleri yalnız kaydedilir.
        # Açmak için: alttaki satırın başındaki # işaretini kaldır, sonra
        #   docker compose up -d --build beat worker-ai
        # "ai-media-geo-auto": {"task": "stratos.ai.media_geo_auto", "schedule": 600.0},
        # Phase 5: events not yet matched (backfill / safety net); new events are matched inline by the pipeline.
        "ai-match-backfill": {"task": "stratos.ai.match_backfill", "schedule": 600.0},
        # Phase 7: World Bank WDI indicators. Daily, so a robots.txt outage (= disallow) heals fast.
        # Phase 8: chunk/embed event source documents for the assistant.
        "ai-index-chunks": {"task": "stratos.ai.index_chunks", "schedule": 300.0},
        # Phase 9: scheduled reports and saved-filter subscriptions (in-app notifications only).
        "reports-run-schedules": {"task": "stratos.reports.run_schedules", "schedule": 300.0},
        "reports-check-subscriptions": {"task": "stratos.reports.check_subscriptions", "schedule": 300.0},
        "safety-check-watch-zones": {"task": "stratos.safety.check_watch_zones", "schedule": 300.0},
        "ingest-us-arms-sales": {"task": "stratos.ingest.us_arms_sales", "schedule": 86400.0},
        "ingest-country-indicators": {"task": "stratos.ingest.country_indicators", "schedule": 86400.0},
        # Lead images named by the feeds (robots.txt + rate limit of the image host; skipped offline).
        "ingest-images": {"task": "stratos.ingest.fetch_images", "schedule": 300.0},
        # DVIDS API terms: unpublished assets leave our cache (each stored video re-asked at most weekly).
        "ingest-recheck-dvids": {"task": "stratos.ingest.recheck_dvids", "schedule": 3600.0},
        # Local copies of public-domain DVIDS videos (event-linked only; disk budget MEDIA_VIDEO_MAX_TOTAL_GB).
        "ingest-local-videos": {"task": "stratos.ingest.fetch_local_videos", "schedule": 600.0},
    },
)


# --- AI worker time accounting (admin capacity panel, app/services/capacity.py) -------------------------------
_started: dict[str, float] = {}


@task_prerun.connect
def _task_start(task_id=None, task=None, **_):
    if task is not None and task.name.startswith(("stratos.ai.", "stratos.assistant.")):
        _started[task_id] = time.monotonic()


@task_postrun.connect
def _task_end(task_id=None, task=None, **_):
    t0 = _started.pop(task_id, None)
    if t0 is not None and task is not None:
        from app.services import capacity

        capacity.record(task.name, time.monotonic() - t0)
