"""Offline-mode network guard (defence in depth).

STRATOS_MODE=offline is first enforced in code paths (SafeHttpClient refuses every request, external
LLM providers are refused). This guard is the second layer: a process-wide audit hook that refuses
any socket connection to a public IP address and any DNS lookup of a host name that is not one of
the configured internal services. So a forgotten code path or a third-party library cannot reach
the internet either.

Allowed while offline: loopback, private/link-local addresses, Unix sockets, and name lookups for the
hosts in DATABASE_URL, REDIS_URL, OLLAMA_BASE_URL, OPENAI_COMPATIBLE_BASE_URL, OSV5M_URL, SATLOC_URL,
OFFLINE_ALLOWED_HOSTS and "localhost". A name that resolves to a public address is still refused at connect time.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
import sys
from urllib.parse import urlsplit

from app.core.config import Settings

log = logging.getLogger(__name__)

_installed = False
_state: dict[str, object] = {"active": False, "hosts": frozenset()}


class OfflineNetworkBlocked(PermissionError):
    """Raised (as an OSError) when offline mode refuses a connection or DNS lookup."""


def allowed_hosts(settings: Settings) -> frozenset[str]:
    hosts = {"localhost"}
    for url in (
        settings.database_url,
        settings.redis_url,
        settings.ollama_base_url,
        settings.openai_compatible_base_url,
        settings.osv5m_url,
        settings.satloc_url,
    ):
        if url and (h := urlsplit(url).hostname):
            hosts.add(h.lower())
    hosts.update(h.strip().lower() for h in settings.offline_allowed_hosts if h.strip())
    return frozenset(hosts)


def address_allowed(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified


def name_allowed(host: str | bytes | None, hosts: frozenset[str]) -> bool:
    if host is None:
        return True  # passive lookups (bind) - no name resolution towards the outside
    if isinstance(host, bytes):
        host = host.decode("idna", "replace")
    host = host.lower().rstrip(".")
    return host in hosts or address_allowed(host)


def _hook(event: str, args: tuple) -> None:
    if not _state["active"]:
        return
    if event == "socket.getaddrinfo":
        if not name_allowed(args[0], _state["hosts"]):  # type: ignore[arg-type]
            raise OfflineNetworkBlocked(f"offline mode: DNS lookup of {args[0]!r} refused")
    elif event in ("socket.connect", "socket.sendto"):
        sock, address = args[0], args[1]
        if getattr(sock, "family", None) not in (socket.AF_INET, socket.AF_INET6):
            return  # Unix sockets etc.
        host = address[0] if isinstance(address, tuple) else str(address)
        if not address_allowed(host):
            raise OfflineNetworkBlocked(f"offline mode: connection to {host} refused")


def install_offline_guard(settings: Settings) -> None:
    """Idempotent. Audit hooks cannot be removed; the guard can only be switched off (tests)."""
    global _installed
    _state["hosts"] = allowed_hosts(settings)
    _state["active"] = True
    if not _installed:
        sys.addaudithook(_hook)
        _installed = True
    log.info("offline network guard active; allowed names: %s", sorted(_state["hosts"]))  # type: ignore[arg-type]


def deactivate_offline_guard() -> None:
    _state["active"] = False
