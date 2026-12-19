import time

import httpx
import redis
from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.api.deps import DbSession
from app.core.config import get_settings

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", summary="Liveness")
def liveness() -> dict:
    return {"status": "ok"}


def _timed(fn) -> dict:
    start = time.perf_counter()
    try:
        detail = fn()
        return {"ok": True, "latency_ms": round((time.perf_counter() - start) * 1000, 1), **(detail or {})}
    except Exception as exc:  # health check must never raise
        return {"ok": False, "error": type(exc).__name__, "message": str(exc)[:200]}


@router.get("/ready", summary="Readiness: database, extensions, migrations, redis, LLM")
def readiness(db: DbSession, response: Response) -> dict:
    s = get_settings()

    def check_db() -> dict:
        exts = dict(db.execute(text("SELECT extname, extversion FROM pg_extension")).all())
        rev = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
        missing = {"postgis", "vector"} - exts.keys()
        if missing:
            raise RuntimeError(f"missing extensions: {sorted(missing)}")
        return {"postgis": exts["postgis"], "pgvector": exts["vector"], "migration": rev}

    def check_redis() -> dict:
        client = redis.Redis.from_url(s.redis_url, socket_timeout=2)
        client.ping()
        return {}

    def check_llm() -> dict:
        if s.llm_provider != "ollama":
            return {"provider": s.llm_provider, "checked": False}
        r = httpx.get(f"{s.ollama_base_url}/api/tags", timeout=3)
        r.raise_for_status()
        names = {m["name"] for m in r.json().get("models", [])}
        return {
            "provider": "ollama",
            "chat_model_available": s.llm_model in names,
            "embedding_model_available": any(n.split(":")[0] == s.embedding_model.split(":")[0] for n in names),
        }

    def check_worker() -> dict:
        from app.workers.tasks import HEARTBEAT_KEY

        last = redis.Redis.from_url(s.redis_url, socket_timeout=2).get(HEARTBEAT_KEY)
        if last is None:
            raise RuntimeError("no worker heartbeat in last 5 minutes")
        return {"last_heartbeat": last.decode()}

    checks = {
        "database": _timed(check_db),
        "redis": _timed(check_redis),
        "worker": _timed(check_worker),
        "llm": _timed(check_llm),
    }
    # Worker / LLM are not required for the API itself to serve reads (degraded, not down).
    core_ok = checks["database"]["ok"] and checks["redis"]["ok"]
    if not core_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    all_ok = core_ok and checks["worker"]["ok"] and checks["llm"]["ok"]
    return {
        "status": "ok" if all_ok else ("degraded" if core_ok else "down"),
        "mode": s.stratos_mode,
        "checks": checks,
    }
