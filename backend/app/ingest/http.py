"""The ONLY way ingest code may reach the network.

Guarantees:
- offline mode -> every request refused (no external connections)
- http/https only, no credentials in URL, every hop (incl. redirects) resolved and checked: private, loopback,
  link-local, multicast, reserved addresses are refused (SSRF protection)
- robots.txt honoured (cached), per-host rate limit, bounded retries with backoff and Retry-After
- response size cap, timeouts, identifying User-Agent

Known limitation: the address is checked before httpx connects (re-resolution), so a DNS-rebinding attacker
controlling an authoritative DNS server could race it. Sources are admin-configured, which limits exposure.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)

MAX_REDIRECTS = 5
MAX_BYTES = 10 * 1024 * 1024
RETRY_STATUSES = {429, 500, 502, 503, 504}
ROBOTS_TTL_SECONDS = 6 * 3600


SECRET_PARAMS = {"api_key", "apikey", "key", "token", "access_token", "client_secret", "appname", "secret"}


def redact_url(url: str) -> str:
    """URL with credential-like query values masked: safe for logs, fetch logs and error messages."""
    try:
        parts = urlsplit(url)
        if not parts.query:
            return url
        pairs = [(k, "***" if k.lower() in SECRET_PARAMS else v) for k, v in parse_qsl(parts.query, True)]
        return urlunsplit(parts._replace(query=urlencode(pairs, safe="*")))
    except ValueError:
        return "<unparseable url>"


class _RedactingFilter(logging.Filter):
    """httpx logs every request URL at INFO ("HTTP Request: GET <url> ..."): mask credentials in it."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and record.args:
            record.args = tuple(redact_url(str(a)) if isinstance(a, httpx.URL) else a for a in record.args)
        return True


logging.getLogger("httpx").addFilter(_RedactingFilter())


class FetchError(Exception):
    """Base error. `retryable` tells the caller whether trying later makes sense."""

    retryable = False


class OfflineModeError(FetchError):
    pass


class BlockedURLError(FetchError):
    pass


class RobotsDisallowedError(FetchError):
    pass


class ResponseTooLargeError(FetchError):
    pass


class HTTPStatusError(FetchError):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} for {redact_url(url)}")
        self.status = status
        self.retryable = status in RETRY_STATUSES


class TransientFetchError(FetchError):
    retryable = True


Resolver = Callable[[str], list[str]]


def system_resolver(host: str) -> list[str]:
    return list({info[4][0] for info in socket.getaddrinfo(host, None)})


def assert_public_url(url: str, resolver: Resolver) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedURLError(f"scheme not allowed: {parts.scheme!r}")
    if parts.username or parts.password:
        raise BlockedURLError("credentials in URL not allowed")
    host = parts.hostname
    if not host:
        raise BlockedURLError("missing host")
    try:
        literal = ipaddress.ip_address(host)
        addresses = [str(literal)]
    except ValueError:
        if host.lower() in ("localhost",) or host.lower().endswith((".localhost", ".local", ".internal")):
            raise BlockedURLError(f"internal host name: {host}") from None
        try:
            addresses = resolver(host)
        except OSError as exc:
            raise TransientFetchError(f"DNS resolution failed for {host}: {exc}") from exc
    if not addresses:
        raise BlockedURLError(f"no address for {host}")
    for addr in addresses:
        ip = ipaddress.ip_address(addr.split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise BlockedURLError(f"non-public address {ip} for {host}")


class RateLimiter(Protocol):
    def wait(self, key: str, min_interval: float) -> None: ...


class InMemoryRateLimiter:
    def __init__(self, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()
        self._sleep, self._clock = sleep, clock

    def wait(self, key: str, min_interval: float) -> None:
        with self._lock:
            now = self._clock()
            slot = max(now, self._next.get(key, now))
            self._next[key] = slot + min_interval
        if slot > now:
            self._sleep(slot - now)


class RedisRateLimiter:
    """Cross-process spacing of requests per host (shared by all workers)."""

    def __init__(self, redis_client, sleep: Callable[[float], None] = time.sleep):
        self._r, self._sleep = redis_client, sleep

    def wait(self, key: str, min_interval: float) -> None:
        rkey = f"stratos:ratelimit:{key}"
        ms = max(1, int(min_interval * 1000))
        for _ in range(600):
            if self._r.set(rkey, "1", nx=True, px=ms):
                return
            ttl = self._r.pttl(rkey)
            self._sleep(max(ttl, 50) / 1000)
        raise TransientFetchError(f"rate limiter timeout for {key}")


@dataclass
class FetchResult:
    url: str  # final URL after redirects
    status: int
    content: bytes
    headers: dict[str, str]

    @property
    def text(self) -> str:
        return self.content.decode(self.encoding, errors="replace")

    @property
    def encoding(self) -> str:
        ctype = self.headers.get("content-type", "")
        if "charset=" in ctype:
            return ctype.split("charset=")[-1].split(";")[0].strip().strip('"') or "utf-8"
        return "utf-8"


@dataclass
class _RobotsEntry:
    parser: RobotFileParser | None  # None = allow all (missing robots.txt)
    fetched_at: float


@dataclass
class SafeHttpClient:
    settings: Settings = field(default_factory=get_settings)
    resolver: Resolver = system_resolver
    rate_limiter: RateLimiter = field(default_factory=InMemoryRateLimiter)
    transport: httpx.BaseTransport | None = None
    max_retries: int = 3
    backoff_base: float = 2.0
    sleep: Callable[[float], None] = time.sleep
    _robots: dict[str, _RobotsEntry] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._client = httpx.Client(
            transport=self.transport,
            timeout=httpx.Timeout(self.settings.http_timeout_seconds),
            follow_redirects=False,
            headers={"User-Agent": self.settings.http_user_agent, "Accept-Encoding": "gzip, deflate"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> SafeHttpClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---------- public ----------
    def get(
        self,
        url: str,
        *,
        params: dict | list[tuple[str, str]] | None = None,
        respect_robots: bool = True,
        rate_per_minute: int = 10,
        accept: str | None = None,
    ) -> FetchResult:
        if self.settings.is_offline:
            raise OfflineModeError("STRATOS_MODE=offline: external requests are disabled")
        if params:
            url = str(httpx.URL(url, params=params))
        if respect_robots and not self.robots_allowed(url, rate_per_minute):
            raise RobotsDisallowedError(f"robots.txt disallows {redact_url(url)}")
        attempt = 0
        while True:
            attempt += 1
            try:
                return self._get_following_redirects(url, rate_per_minute, accept)
            except FetchError as exc:
                if not exc.retryable or attempt > self.max_retries:
                    raise
                delay = getattr(exc, "retry_after", None) or self.backoff_base**attempt
                log.info("retry %s/%s for %s in %.1fs: %s", attempt, self.max_retries, redact_url(url), delay, exc)
                self.sleep(min(delay, 120))

    def download(
        self,
        url: str,
        sink,
        *,
        max_bytes: int,
        params: dict | list[tuple[str, str]] | None = None,
        respect_robots: bool = True,
        rate_per_minute: int = 10,
        accept: str | None = None,
        byte_range: tuple[int, int] | None = None,
    ) -> FetchResult:
        """Like get(), but streams the body into `sink` (a binary file) with its own size cap; the returned
        FetchResult has empty content. Same SSRF / robots.txt / rate limit / offline rules. No retries: the
        caller retries on a later run (a half-written sink is the caller's to discard).
        byte_range: first and last byte wanted; the caller checks for status 206."""
        if self.settings.is_offline:
            raise OfflineModeError("STRATOS_MODE=offline: external requests are disabled")
        if params:
            url = str(httpx.URL(url, params=params))
        if respect_robots and not self.robots_allowed(url, rate_per_minute):
            raise RobotsDisallowedError(f"robots.txt disallows {redact_url(url)}")
        return self._get_following_redirects(
            url, rate_per_minute, accept, max_bytes=max_bytes, sink=sink, byte_range=byte_range
        )

    def robots_allowed(self, url: str, rate_per_minute: int = 10) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        entry = self._robots.get(origin)
        if entry is None or time.monotonic() - entry.fetched_at > ROBOTS_TTL_SECONDS:
            entry = _RobotsEntry(self._load_robots(origin, rate_per_minute), time.monotonic())
            self._robots[origin] = entry
        if entry.parser is None:
            return True
        return entry.parser.can_fetch(self.settings.http_user_agent, url)

    # ---------- internals ----------
    def _load_robots(self, origin: str, rate_per_minute: int) -> RobotFileParser | None:
        robots_url = f"{origin}/robots.txt"
        try:
            res = self._get_following_redirects(robots_url, rate_per_minute, "text/plain")
        except HTTPStatusError as exc:
            if 400 <= exc.status < 500:
                return None  # no robots.txt -> allowed (RFC 9309)
            raise TransientFetchError(f"robots.txt unavailable ({exc.status})") from exc
        if res.status != 200:  # e.g. 202 with an empty body from a bot check: the rules are unknown, not "allow all"
            raise TransientFetchError(f"robots.txt unavailable ({res.status})")
        parser = RobotFileParser()
        parser.parse(res.text.splitlines())
        return parser

    def _get_following_redirects(
        self,
        url: str,
        rate_per_minute: int,
        accept: str | None,
        max_bytes: int | None = None,
        sink=None,
        byte_range: tuple[int, int] | None = None,
    ) -> FetchResult:
        max_bytes = MAX_BYTES if max_bytes is None else max_bytes
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            assert_public_url(current, self.resolver)
            host = urlsplit(current).hostname or ""
            self.rate_limiter.wait(host, 60.0 / max(rate_per_minute, 1))
            headers = {"Accept": accept} if accept else {}
            if byte_range:
                headers["Range"] = f"bytes={byte_range[0]}-{byte_range[1]}"
            try:
                with self._client.stream("GET", current, headers=headers) as resp:
                    if resp.is_redirect:
                        location = resp.headers.get("location")
                        if not location:
                            raise HTTPStatusError(resp.status_code, current)
                        current = urljoin(current, location)
                        continue
                    if resp.status_code >= 400:
                        err = HTTPStatusError(resp.status_code, current)
                        ra = resp.headers.get("retry-after")
                        if ra and ra.isdigit():
                            err.retry_after = float(ra)
                        raise err
                    declared = resp.headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > max_bytes:
                        raise ResponseTooLargeError(f"{declared} bytes > {max_bytes}")
                    chunks, size = [], 0
                    for chunk in resp.iter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            raise ResponseTooLargeError(f"> {max_bytes} bytes")
                        if sink is not None:
                            sink.write(chunk)
                        else:
                            chunks.append(chunk)
                    return FetchResult(current, resp.status_code, b"".join(chunks), dict(resp.headers))
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                raise TransientFetchError(f"{type(exc).__name__}: {exc}") from exc
        raise BlockedURLError(f"too many redirects from {redact_url(url)}")
