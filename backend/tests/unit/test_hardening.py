"""Phase 10: offline guard, production config checks, API hardening (no database needed)."""

import socket
import sys
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient

from app.ai.providers import ModelConfig, ProviderUnavailableError, build_provider
from app.core import netguard
from app.core.config import Settings
from app.ingest.connectors import REGISTRY
from app.ingest.connectors.base import SourceSpec
from app.ingest.http import FetchError, SafeHttpClient
from app.main import app, create_app

OFFLINE = Settings(
    stratos_mode="offline",
    database_url="postgresql+psycopg://u:p@db:5432/x",
    redis_url="redis://redis:6379/0",
    ollama_base_url="http://host.docker.internal:11434",
    offline_allowed_hosts=["mirror.internal"],
)

# Every network attempt the process makes while a test runs (recorded before the guard decides).
_attempts: list[tuple[str, object]] = []


def _recorder(event: str, args: tuple) -> None:
    if event == "socket.getaddrinfo":
        _attempts.append((event, args[0]))
    elif event == "socket.connect" and getattr(args[0], "family", None) in (socket.AF_INET, socket.AF_INET6):
        _attempts.append((event, args[1][0]))


sys.addaudithook(_recorder)


@pytest.fixture()
def guard():
    netguard.install_offline_guard(OFFLINE)
    _attempts.clear()
    yield
    netguard.deactivate_offline_guard()


def _public(attempts):
    out = []
    for event, target in attempts:
        if event == "socket.connect" and not netguard.address_allowed(str(target)):
            out.append(target)
    return out


# ---------------------------------------------------------------- offline guard


def test_allowed_hosts_come_from_config():
    hosts = netguard.allowed_hosts(OFFLINE)
    assert {"db", "redis", "host.docker.internal", "localhost", "mirror.internal"} <= hosts
    assert "example.com" not in hosts


@pytest.mark.parametrize(
    "addr,ok",
    [
        ("127.0.0.1", True),
        ("10.1.2.3", True),
        ("172.18.0.5", True),
        ("192.168.1.10", True),
        ("::1", True),
        ("::ffff:10.0.0.1", True),
        ("93.184.216.34", False),
        ("8.8.8.8", False),
        ("2606:4700::6810:84e5", False),
        ("::ffff:8.8.8.8", False),
        ("not-an-ip", False),
    ],
)
def test_address_policy(addr, ok):
    assert netguard.address_allowed(addr) is ok


def test_guard_blocks_dns_and_public_connections(guard):
    with pytest.raises(netguard.OfflineNetworkBlocked):
        socket.getaddrinfo("example.com", 443)
    with pytest.raises(netguard.OfflineNetworkBlocked):
        socket.create_connection(("93.184.216.34", 80), timeout=1)
    with pytest.raises(urllib.error.URLError) as exc:
        urllib.request.urlopen("http://example.com/", timeout=2)  # noqa: S310
    assert isinstance(exc.value.reason, netguard.OfflineNetworkBlocked)
    # internal names and loopback stay usable (refused here only because nothing listens)
    socket.getaddrinfo("localhost", 1)
    with pytest.raises(OSError) as refused:  # refused or timed out (Windows), but not by the guard
        socket.create_connection(("127.0.0.1", 9), timeout=0.5)
    assert not isinstance(refused.value, netguard.OfflineNetworkBlocked)


def test_guard_off_after_deactivate():
    netguard.install_offline_guard(OFFLINE)
    netguard.deactivate_offline_guard()
    assert netguard.name_allowed("example.com", frozenset()) is False  # policy itself unchanged
    netguard._hook("socket.getaddrinfo", ("example.com", 80, 0, 0, 0))  # no raise while inactive


def test_offline_acceptance_no_external_connection(guard, monkeypatch):
    """ROADMAP Phase 10 acceptance: in offline mode nothing leaves the machine.

    Every outbound path is exercised (all connectors, robots.txt, indicator refresh client, external
    LLM providers); none may even attempt a connection to a public address.
    """
    http = SafeHttpClient(settings=OFFLINE)
    monkeypatch.setenv("DVIDS_API_KEY", "key-test")  # key-gated connectors must reach their HTTP path
    configs = {"gdelt_doc": {"query": "defence"}}
    for key, connector in REGISTRY.items():
        s = SourceSpec("s", "https://example.com", "https://example.com/feed", configs.get(key, {}), "en", True, 10)
        with pytest.raises((FetchError, OSError)):
            connector.fetch(s, http)
    with pytest.raises(FetchError):
        http.get("https://api.worldbank.org/v2/country", respect_robots=True)
    # the online-configured client must also be stopped by the guard (forgotten code path)
    online = SafeHttpClient(settings=Settings(stratos_mode="online"), max_retries=1, sleep=lambda s: None)
    with pytest.raises((FetchError, OSError)):
        online.get("https://example.com/", respect_robots=False)
    for prov in ("openai", "anthropic"):
        with pytest.raises(ProviderUnavailableError):
            build_provider(
                ModelConfig(prov, "m"), Settings(stratos_mode="offline", openai_api_key="k", anthropic_api_key="k")
            )
    assert _public(_attempts) == []


# ---------------------------------------------------------------- production configuration


def test_production_problems_listed():
    weak = Settings(
        stratos_env="production",
        jwt_secret="change-me",  # noqa: S106
        cors_origins="*",
        bootstrap_admin_password="short",  # noqa: S106
    )
    problems = " | ".join(weak.production_problems())
    assert "JWT_SECRET" in problems and "CORS" in problems and "BOOTSTRAP_ADMIN_PASSWORD" in problems
    with pytest.raises(RuntimeError):
        weak.assert_safe_for_production()
    good = Settings(
        stratos_env="production",
        jwt_secret="x" * 48,
        cors_origins="https://stratos.internal",
        database_url="postgresql+psycopg://u:strong@db/x",
    )
    assert good.production_problems() == []
    good.assert_safe_for_production()


def test_docs_hidden_in_production_and_offline(monkeypatch):
    import app.main as main

    for settings in (
        Settings(stratos_env="production", jwt_secret="x" * 48, database_url="postgresql+psycopg://u:s@db/x"),
        Settings(stratos_mode="offline"),
    ):
        monkeypatch.setattr(main, "get_settings", lambda s=settings: s)
        try:
            c = TestClient(create_app())
            assert c.get("/docs").status_code == 404
            assert c.get("/openapi.json").status_code == 404
        finally:
            netguard.deactivate_offline_guard()


# ---------------------------------------------------------------- API hardening

client = TestClient(app)


def test_security_headers():
    r = client.get("/api/v1/health")
    assert r.headers["content-security-policy"].startswith("default-src 'none'")
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cross-origin-resource-policy"] == "same-origin"


def test_body_size_limit():
    big = "x" * 2_100_000
    r = client.post("/api/v1/auth/login", content=big, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_metrics_open_to_private_clients_only(monkeypatch):
    r = client.get("/metrics")  # TestClient host counts as local
    assert r.status_code == 200
    assert "stratos_http_requests_total" in r.text
    assert 'route="/api/v1/health"' in r.text  # route template, never raw paths
    import app.main as main

    assert main._is_private("172.18.0.4") and not main._is_private("8.8.8.8") and not main._is_private(None)


def test_metrics_token(monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "get_settings", lambda: Settings(metrics_token="tok"))  # noqa: S106
    c = TestClient(create_app())
    assert c.get("/metrics").status_code == 401
    assert c.get("/metrics", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/metrics", headers={"Authorization": "Bearer tok"}).status_code == 200
