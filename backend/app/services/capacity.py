"""AI worker time accounting (Redis, hourly buckets) + the capacity summary for the admin queue page.

Every task of the AI worker (stratos.ai.*, stratos.assistant.*) adds its wall time to an hourly Redis hash
(`stratos:busy:<YYYYMMDDHH>`, fields `<task>:s` seconds and `<task>:n` count, kept 3 days). No migration, no
personal data. If Redis is down, accounting is skipped (never fails a task).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import httpx
import redis
from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domain.capacity import assess, costs, what_if
from app.domain.enums import ProcessingStatus
from app.models import AIModel, AIProcessingLog, MediaGeoAnalysis, ProcessedDocument, RawDocument, SystemSetting

log = logging.getLogger(__name__)

KEY = "stratos:busy:{}"
TTL = 3 * 86400
TRACKED = ("stratos.ai.", "stratos.assistant.")
REPORT_TASK = "stratos.ai.process_document"
DISPATCH_BATCH, DISPATCH_EVERY_S = 20, 120  # app/workers: dispatch_pending(batch_size=20) every 120 s


def _redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)


def _bucket(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y%m%d%H")


def record(task_name: str, seconds: float, now: datetime | None = None, r: redis.Redis | None = None) -> None:
    if not task_name.startswith(TRACKED) or seconds < 0:
        return
    try:
        r = r or _redis()
        key = KEY.format(_bucket(now or datetime.now(UTC)))
        p = r.pipeline()
        p.hincrbyfloat(key, f"{task_name}:s", round(seconds, 3))
        p.hincrby(key, f"{task_name}:n", 1)
        p.expire(key, TTL)
        p.execute()
    except redis.RedisError as exc:  # accounting must never break a task
        log.debug("busy accounting skipped: %s", exc)


def busy_hours(hours: int, now: datetime, r: redis.Redis | None = None) -> list[dict]:
    """Per hour (oldest first): worker seconds (all AI tasks), report seconds + count, or None if no data."""
    try:
        r = r or _redis()
        out = []
        for i in range(hours - 1, -1, -1):
            h = (now - timedelta(hours=i)).replace(minute=0, second=0, microsecond=0)
            raw = {k.decode(): float(v) for k, v in r.hgetall(KEY.format(_bucket(h))).items()}
            out.append(
                {
                    "hour": h,
                    "seconds": sum(v for k, v in raw.items() if k.endswith(":s")) if raw else None,
                    "report_seconds": raw.get(f"{REPORT_TASK}:s", 0.0),
                    "reports": int(raw.get(f"{REPORT_TASK}:n", 0)),
                }
            )
        return out
    except redis.RedisError:
        return []


def _hour(col):
    # literal 'hour': a bound parameter would make SELECT and GROUP BY different expressions for PostgreSQL
    return func.date_trunc(literal_column("'hour'"), col)


def _per_hour(db: Session, stmt_col, since: datetime) -> dict[datetime, int]:
    h = _hour(stmt_col)
    return {k: v for k, v in db.execute(select(h, func.count()).where(stmt_col >= since).group_by(h))}


def _model_seconds(db: Session, since: datetime) -> dict[datetime, float]:
    out: dict[datetime, float] = {}
    for col, tbl in ((AIProcessingLog.created_at, AIProcessingLog), (MediaGeoAnalysis.finished_at, MediaGeoAnalysis)):
        h = _hour(col)
        lat = tbl.latency_ms
        for k, v in db.execute(select(h, func.sum(lat)).where(col >= since, lat.is_not(None)).group_by(h)):
            out[k] = out.get(k, 0.0) + float(v or 0) / 1000.0
    return out


def _setting(db: Session, key: str):
    row = db.get(SystemSetting, key)
    return row.value if row else None


def usage(db: Session, since: datetime, model_seconds: float, reports_finished: int, window_hours: float = 24) -> dict:
    """Tokens by task and by model in the window, tokens per finished report, and cost estimates.
    Embedding calls are not counted (they are not logged with token counts)."""
    by_task = [
        {"task": t, "calls": n, "input_tokens": int(i or 0), "output_tokens": int(o or 0)}
        for t, n, i, o in db.execute(
            select(
                AIProcessingLog.task,
                func.count(),
                func.sum(AIProcessingLog.input_tokens),
                func.sum(AIProcessingLog.output_tokens),
            )
            .where(AIProcessingLog.created_at >= since)
            .group_by(AIProcessingLog.task)
        )
    ]
    mg_n, mg_timed, mg_i, mg_o = db.execute(
        select(
            func.count(),
            func.count(MediaGeoAnalysis.input_tokens),
            func.sum(MediaGeoAnalysis.input_tokens),
            func.sum(MediaGeoAnalysis.output_tokens),
        ).where(MediaGeoAnalysis.finished_at >= since, MediaGeoAnalysis.model.is_not(None))
    ).one()
    if mg_n:
        # analyses before token logging (migration 0017) have no counts: shown as unknown, not as 0
        by_task.append(
            {
                "task": "media_geo",
                "calls": mg_n,
                "input_tokens": int(mg_i) if mg_timed else None,
                "output_tokens": int(mg_o or 0) if mg_timed else None,
                "calls_with_tokens": mg_timed,
            }
        )
    models: dict[str, dict] = {}
    for name, engine, local, version, i, o in db.execute(
        select(
            AIModel.name,
            AIModel.model,
            AIModel.is_local,
            AIProcessingLog.model_version,
            func.sum(AIProcessingLog.input_tokens),
            func.sum(AIProcessingLog.output_tokens),
        )
        .outerjoin(AIModel, AIModel.id == AIProcessingLog.ai_model_id)
        .where(AIProcessingLog.created_at >= since)
        .group_by(AIModel.name, AIModel.model, AIModel.is_local, AIProcessingLog.model_version)
    ):
        key = name or version or "?"
        m = models.setdefault(
            key,
            {
                "model": key,
                "engine": engine or version,
                "local": True if local is None else bool(local),
                "input_tokens": 0,
                "output_tokens": 0,
            },
        )
        m["input_tokens"] += int(i or 0)
        m["output_tokens"] += int(o or 0)
    for mname, i, o in db.execute(
        select(
            MediaGeoAnalysis.model, func.sum(MediaGeoAnalysis.input_tokens), func.sum(MediaGeoAnalysis.output_tokens)
        )
        .where(MediaGeoAnalysis.finished_at >= since, MediaGeoAnalysis.model.is_not(None))
        .group_by(MediaGeoAnalysis.model)
    ):
        models[f"media_geo:{mname}"] = {
            "model": mname,
            "engine": mname,
            "local": True,
            "input_tokens": int(i or 0),
            "output_tokens": int(o or 0),
        }
    total_in = sum(t["input_tokens"] or 0 for t in by_task)
    total_out = sum(t["output_tokens"] or 0 for t in by_task)
    c = costs(
        tokens_by_model=list(models.values()),
        model_seconds=model_seconds,
        reports_finished=reports_finished,
        gpu_watts=_setting(db, "cost.gpu_watts"),
        kwh_price=_setting(db, "cost.kwh_price"),
        model_prices=_setting(db, "cost.model_prices"),
    )
    return {
        "by_task": sorted(by_task, key=lambda t: -((t["input_tokens"] or 0) + (t["output_tokens"] or 0))),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "tokens_per_report": round((total_in + total_out) / reports_finished) if reports_finished else None,
        "currency": _setting(db, "cost.currency") or "TRY",
        "gpu_watts": _setting(db, "cost.gpu_watts"),
        "kwh_price": _setting(db, "cost.kwh_price"),
        **c,
        "what_if": what_if(
            input_tokens=total_in,
            output_tokens=total_out,
            window_hours=window_hours,
            reports=reports_finished,
            table=_setting(db, "cost.compare_prices"),
        ),
    }


def ollama_models(client: httpx.Client | None = None) -> list[dict] | None:
    """Models loaded in Ollama right now and their VRAM (from /api/ps); None if unreachable."""
    try:
        with client or httpx.Client(timeout=3) as c:
            r = c.get(get_settings().ollama_base_url.rstrip("/") + "/api/ps")
            r.raise_for_status()
            out = []
            for m in r.json().get("models", []):
                size, vram = m.get("size") or 0, m.get("size_vram") or 0
                out.append(
                    {
                        "name": m.get("name"),
                        "vram_mb": round(vram / 1_048_576),
                        "size_mb": round(size / 1_048_576),
                        # part of the model runs on the CPU (VRAM full): much slower
                        "cpu_share": round(1 - vram / size, 2) if size else None,
                    }
                )
            return out
    except (httpx.HTTPError, ValueError):
        return None


def _wall_hours(timed: list[dict], now: datetime) -> float:
    """Hours the timed buckets really cover: the current hour only up to now (else the busy share is too low)."""
    return sum(min(3600.0, max((now - b["hour"]).total_seconds(), 60.0)) for b in timed) / 3600.0


def summary(db: Session, hours: int = 24, now: datetime | None = None, r: redis.Redis | None = None) -> dict:
    now = now or datetime.now(UTC)
    since = (now - timedelta(hours=hours - 1)).replace(minute=0, second=0, microsecond=0)
    arrived = _per_hour(db, RawDocument.fetched_at, since)
    finished = {
        k: v
        for k, v in db.execute(
            select(_hour(ProcessedDocument.updated_at), func.count())
            .where(ProcessedDocument.updated_at >= since, ProcessedDocument.status != ProcessingStatus.PROCESSING)
            .group_by(_hour(ProcessedDocument.updated_at))
        )
    }
    model = _model_seconds(db, since)
    busy = {b["hour"]: b for b in busy_hours(hours, now, r)}
    series = []
    for i in range(hours):
        h = since + timedelta(hours=i)
        b = busy.get(h) or {}
        series.append(
            {
                "hour": h.isoformat(),
                "arrived": arrived.get(h, 0),
                "finished": finished.get(h, 0),
                "worker_seconds": None if b.get("seconds") is None else round(b["seconds"]),
                "model_seconds": round(model.get(h, 0.0)),
            }
        )
    timed = [b for b in busy.values() if b.get("seconds") is not None]
    # rates over the whole window; worker timing only over the hours that have it (accounting may be new)
    timed_hours = len(timed)
    a = assess(
        arrivals_per_hour=sum(s["arrived"] for s in series) / hours,
        finished_per_hour=sum(s["finished"] for s in series) / hours,
        worker_seconds=sum(b["report_seconds"] for b in timed) if timed else None,
        reports_timed=sum(b["reports"] for b in timed),
        busy_seconds=sum(b["seconds"] for b in timed) if timed else None,
        window_hours=_wall_hours(timed, now) or hours,
        model_seconds=sum(model.get(b["hour"], 0.0) for b in timed) if timed else sum(model.values()),
        backlog=db.scalar(
            select(func.count()).select_from(RawDocument).where(RawDocument.status == ProcessingStatus.PENDING)
        )
        or 0,
        concurrency=1,
        dispatch_per_hour=DISPATCH_BATCH * 3600 / DISPATCH_EVERY_S,
    )
    out = a.as_dict()
    models = ollama_models()
    if models and any((m.get("cpu_share") or 0) > 0.1 for m in models):
        out["hints"] = [*out["hints"], "model_on_cpu"]
    out.update(
        usage=usage(
            db,
            since,
            model_seconds=sum(model.values()),
            reports_finished=sum(s["finished"] for s in series),
            window_hours=hours,
        ),
        window_hours=hours,
        timed_hours=timed_hours,
        dispatch_per_hour=DISPATCH_BATCH * 3600 / DISPATCH_EVERY_S,
        ollama_models=models,
        series=series,
        generated_at=now.isoformat(timespec="seconds"),
    )
    return out
