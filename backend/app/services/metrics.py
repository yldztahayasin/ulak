"""Prometheus metrics.

HTTP metrics are recorded by middleware in the API process. Pipeline/business gauges are read from
PostgreSQL and Redis at scrape time (one cheap aggregate query each, statement timeout 2 s), so the
numbers are correct no matter which Celery process did the work and nothing has to be shared
between processes. Labels are low-cardinality only: route templates (never raw paths), enum values.
No event text, user data or source URLs are exported.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator

import redis
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import text

from app.core.config import get_settings

log = logging.getLogger(__name__)

REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS = Counter("stratos_http_requests_total", "API requests", ["method", "route", "status"], registry=REGISTRY)
HTTP_LATENCY = Histogram(
    "stratos_http_request_duration_seconds",
    "API request latency",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
    registry=REGISTRY,
)
LOGIN_FAILURES = Counter("stratos_login_failures_total", "Failed or throttled logins", ["reason"], registry=REGISTRY)

CELERY_QUEUES = ("default", "ingest", "ai", "assistant")

_QUERIES: dict[str, tuple[str, str, list[str]]] = {
    # name: (sql, help, label columns) - last column of each row is the value
    "stratos_raw_documents": (
        "SELECT status::text, data_origin::text, count(*) FROM raw_documents GROUP BY 1, 2",
        "Fetched documents by processing status",
        ["status", "data_origin"],
    ),
    "stratos_events": (
        "SELECT verification_status::text, data_origin::text, count(*) FROM events GROUP BY 1, 2",
        "Events by verification status",
        ["verification_status", "data_origin"],
    ),
    "stratos_sources": (
        "SELECT status::text, count(*) FROM sources GROUP BY 1",
        "Sources by status",
        ["status"],
    ),
    "stratos_source_seconds_since_success": (
        "SELECT name, extract(epoch FROM now() - last_success_at) FROM sources "
        "WHERE status = 'active' AND last_success_at IS NOT NULL",
        "Seconds since the last successful fetch of each active source",
        ["source"],
    ),
    "stratos_ai_calls_last_hour": (
        "SELECT task, status, count(*) FROM ai_processing_logs "
        "WHERE created_at > now() - interval '1 hour' GROUP BY 1, 2",
        "LLM calls in the last hour by task and result",
        ["task", "status"],
    ),
    "stratos_ai_latency_ms_avg_last_hour": (
        "SELECT task, coalesce(avg(latency_ms), 0) FROM ai_processing_logs "
        "WHERE created_at > now() - interval '1 hour' GROUP BY 1",
        "Average LLM latency (ms) in the last hour",
        ["task"],
    ),
    "stratos_review_queue": (
        "SELECT count(*) FROM events WHERE review_status IN ('pending', 'in_review') AND hidden_at IS NULL",
        "Events waiting for human review",
        [],
    ),
}


class PipelineCollector(Collector):
    def __init__(self, session_factory=None, redis_client=None):
        self._session_factory = session_factory
        self._redis = redis_client

    def _session(self):
        if self._session_factory is None:
            from app.db.session import get_sessionmaker

            self._session_factory = get_sessionmaker()
        return self._session_factory()

    def collect(self) -> Iterator[GaugeMetricFamily]:
        up = GaugeMetricFamily("stratos_metrics_collector_up", "1 if the source could be read", labels=["source"])
        try:
            with self._session() as db:
                db.execute(text("SET LOCAL statement_timeout = 2000"))
                for name, (sql, help_, labels) in _QUERIES.items():
                    fam = GaugeMetricFamily(name, help_, labels=labels)
                    for row in db.execute(text(sql)).all():
                        fam.add_metric([str(v) for v in row[:-1]], float(row[-1] or 0))
                    yield fam
            up.add_metric(["database"], 1)
        except Exception as exc:  # a scrape must never crash the API
            log.warning("metrics: database read failed: %s", exc)
            up.add_metric(["database"], 0)
        try:
            client = self._redis or redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
            fam = GaugeMetricFamily(
                "stratos_celery_queue_length", "Tasks waiting in each Celery queue", labels=["queue"]
            )
            for q in CELERY_QUEUES:
                fam.add_metric([q], float(client.llen(q)))
            yield fam
            up.add_metric(["redis"], 1)
        except Exception as exc:
            log.warning("metrics: redis read failed: %s", exc)
            up.add_metric(["redis"], 0)
        yield up


REGISTRY.register(PipelineCollector())


def observe_request(method: str, route: str, status: int, started: float) -> None:
    HTTP_REQUESTS.labels(method, route, str(status)).inc()
    HTTP_LATENCY.labels(method, route).observe(time.perf_counter() - started)


def render() -> bytes:
    return generate_latest(REGISTRY)
