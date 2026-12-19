"""Failed-login throttling (Redis counters, fixed window).

Two independent counters per attempt: the e-mail address (protects one account from password
guessing) and the client IP (protects all accounts from one client, limit x5 because many users can
share one address behind NAT). A successful login clears the e-mail counter only.

If Redis is unreachable the throttle fails open (logins keep working) and logs a warning: an
outage of the cache must not lock every analyst out. Argon2 hashing still makes each guess slow.
"""

from __future__ import annotations

import hashlib
import logging

import redis

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)
IP_FACTOR = 5


def _key(kind: str, value: str) -> str:
    return f"stratos:login_fail:{kind}:{hashlib.sha256(value.encode()).hexdigest()[:32]}"


class LoginThrottle:
    def __init__(self, client: redis.Redis | None = None, settings: Settings | None = None):
        self.s = settings or get_settings()
        self.client = client or redis.Redis.from_url(self.s.redis_url, socket_timeout=2)
        self.window = self.s.login_window_minutes * 60

    def _limits(self, email: str, ip: str | None) -> list[tuple[str, int]]:
        keys = [(_key("email", email.lower()), self.s.login_max_failures)]
        if ip:
            keys.append((_key("ip", ip), self.s.login_max_failures * IP_FACTOR))
        return keys

    def retry_after(self, email: str, ip: str | None) -> int | None:
        """Seconds until a new attempt is allowed, or None if not blocked."""
        try:
            for key, limit in self._limits(email, ip):
                count = int(self.client.get(key) or 0)
                if count >= limit:
                    ttl = self.client.ttl(key)
                    return ttl if ttl and ttl > 0 else self.window
        except redis.RedisError as exc:
            log.warning("login throttle unavailable (fail open): %s", exc)
        return None

    def record_failure(self, email: str, ip: str | None) -> None:
        try:
            pipe = self.client.pipeline()
            for key, _ in self._limits(email, ip):
                pipe.incr(key)
                pipe.expire(key, self.window, nx=True)
            pipe.execute()
        except redis.RedisError as exc:
            log.warning("login throttle unavailable (fail open): %s", exc)

    def record_success(self, email: str) -> None:
        try:
            self.client.delete(_key("email", email.lower()))
        except redis.RedisError as exc:
            log.warning("login throttle unavailable: %s", exc)


_throttle: LoginThrottle | None = None


def get_login_throttle() -> LoginThrottle:
    global _throttle
    if _throttle is None:
        _throttle = LoginThrottle()
    return _throttle
