import ipaddress
import logging
import re
import secrets
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.netguard import install_offline_guard
from app.ingest.http import redact_url
from app.services import metrics
from app.services.media import UPLOAD_MAX_BYTES

# JSON API: nothing in a response may load or run anything. /docs (Swagger UI) needs its own assets.
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
DOCS_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
    "frame-ancestors 'none'"
)
_BODY_METHODS = {"POST", "PUT", "PATCH"}
# image uploads by analysts; keep in step with the location in frontend/nginx.conf
_IMAGE_UPLOAD = re.compile(r"/api/v1/(image-geo|events/[^/]+/media-geo-uploads|media-geo/[^/]+/exif-gps)")


def _is_private(host: str | None) -> bool:
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host == "testclient"  # Starlette TestClient
    return ip.is_loopback or ip.is_private


def _route_label(request: Request) -> str:
    """Route template for metric labels (ids replaced by {name}); unknown paths collapse to one label."""
    if request.scope.get("route") is None:
        return "<unmatched>"
    path = request.url.path
    for name, value in (request.scope.get("path_params") or {}).items():
        path = path.replace(f"/{value}", f"/{{{name}}}", 1)
    return path


class _AccessLogRedactor(logging.Filter):
    """uvicorn's access log prints path + query: mask media tokens (and any other credential parameter)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(redact_url(a) if isinstance(a, str) and "?" in a else a for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(_AccessLogRedactor())


def create_app() -> FastAPI:
    settings = get_settings()
    settings.assert_safe_for_production()
    logging.basicConfig(level=settings.log_level)
    if settings.is_offline:
        install_offline_guard(settings)

    # Interactive docs load Swagger UI from a CDN: not in production, not offline.
    docs_enabled = settings.stratos_env != "production" and not settings.is_offline
    app = FastAPI(
        title="Haberci API",
        version="0.1.0",
        description="AI-powered global strategic analysis platform (open, permitted sources only).",
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,  # bearer tokens in headers, no cookies -> no CSRF surface
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def hardening(request: Request, call_next):
        started = time.perf_counter()
        if request.method in _BODY_METHODS:
            length = request.headers.get("content-length")
            if length is None and request.headers.get("transfer-encoding"):
                # chunked upload without a declared size: refuse instead of buffering it
                return JSONResponse({"detail": "Content-Length required"}, status_code=411)
            if request.url.path == "/api/v1/documents/upload":
                limit = settings.upload_max_bytes + 64_000  # multipart framing
            elif _IMAGE_UPLOAD.fullmatch(request.url.path):
                limit = UPLOAD_MAX_BYTES + 64_000
            else:
                limit = settings.max_request_body_bytes
            if length is not None and (not length.isdigit() or int(length) > limit):
                return JSONResponse({"detail": "Request body too large"}, status_code=413)
        response = await call_next(request)
        path = request.url.path
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault("Content-Security-Policy", DOCS_CSP if path == "/docs" else API_CSP)
        if path.startswith("/api/") and "Cache-Control" not in response.headers:
            # authenticated data must not land in shared/browser caches
            response.headers["Cache-Control"] = "no-store"
        metrics.observe_request(request.method, _route_label(request), response.status_code, started)
        return response

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics(request: Request) -> Response:
        """Prometheus scrape. Without METRICS_TOKEN only loopback/private clients (compose network) may read it."""
        token = settings.metrics_token
        if token:
            given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
            if not secrets.compare_digest(given.encode(), token.encode()):
                return Response(status_code=401)
        elif not _is_private(request.client.host if request.client else None):
            return Response(status_code=403)
        return Response(metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8")

    app.include_router(api_router)
    return app


app = create_app()
