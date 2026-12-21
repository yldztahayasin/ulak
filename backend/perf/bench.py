"""API latency benchmark with budgets (Phase 11 performance test).

Local application:
    py -3.12 backend/perf/bench.py --base http://127.0.0.1:8010/api/v1

Isolated E2E environment:
    py -3.12 backend/perf/bench.py --base http://127.0.0.1:8110/api/v1 --budget-scale 2

Credentials:
    Isolated E2E: BOOTSTRAP_ADMIN_* from .env.e2e.
    Other environments: E2E_EMAIL / E2E_PASSWORD or BOOTSTRAP_ADMIN_* from .env.

Calls each endpoint --runs times after --warmup calls.
Reports median and maximum latency.
Exits with status 1 if an endpoint fails or exceeds its median budget.

Standard library only.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]

DEFAULT_BASE = "http://127.0.0.1:8010/api/v1"
E2E_BASE = "http://127.0.0.1:8110/api/v1"

# Endpoint -> median budget in milliseconds.
ENDPOINTS: dict[str, int] = {
    "/events?page_size=50": 300,
    "/events?q=nato&page_size=50": 400,
    "/events?countries=TR&page_size=50": 300,
    "/events?page=500&page_size=50": 400,
    "/map/countries": 600,
    "/map/relations": 500,
    "/map/locations": 600,
    "/map/areas?level=1": 800,
    "/map/areas?level=2": 800,
    "/safety/danger?level=1&days=30": 600,
    "/safety/danger?level=2&days=90": 800,
    "/safety/search?q=ankar": 300,
    "/stats/timeline": 400,
    "/stats/kpi": 400,
    "/stats/overview": 600,
    "/stats/countries": 600,
    "/countries/TR/profile": 400,
    "/relations/TR/US": 400,
    "/countries/TR/acts": 600,
    "/countries/TR/history": 400,
    "/stats/patterns": 800,
    "/relations/TR/US/assessment": 800,
    "/graph": 800,
    "/verification/queue": 400,
    "/queue/priority": 500,
    "/queue/capacity": 800,
    "/categories": 200,
    "/countries": 300,
}


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevent credentials or benchmark requests from following redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    NoRedirectHandler(),
)


def _dotenv(key: str, env_file: str) -> str | None:
    """Read a value from the explicitly selected environment file."""

    env = ROOT / env_file

    if not env.is_file():
        return None

    for line in env.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()

        if not line or line.startswith("#"):
            continue

        name, separator, value = line.partition("=")

        if not separator or name.strip() != key:
            continue

        value = value.strip()

        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]

        return value or None

    return None


def _is_e2e(base: str) -> bool:
    """Recognize the isolated E2E API address."""

    parsed = urlsplit(base)

    return (
        parsed.scheme == "http"
        and parsed.hostname in {"127.0.0.1", "localhost"}
        and parsed.port == 8110
        and parsed.path.rstrip("/") == "/api/v1"
    )


def _credentials(base: str) -> tuple[str, str]:
    """Select credentials without mixing live and E2E environments."""

    if _is_e2e(base):
        email = _dotenv("BOOTSTRAP_ADMIN_EMAIL", ".env.e2e")
        password = _dotenv("BOOTSTRAP_ADMIN_PASSWORD", ".env.e2e")
        source = ".env.e2e"

    else:
        email = os.environ.get("E2E_EMAIL")
        password = os.environ.get("E2E_PASSWORD")

        if email or password:
            source = "E2E environment variables"

        else:
            email = _dotenv("BOOTSTRAP_ADMIN_EMAIL", ".env")
            password = _dotenv("BOOTSTRAP_ADMIN_PASSWORD", ".env")
            source = ".env"

    if not email or not password:
        sys.exit(f"Benchmark credentials not configured: {source}")

    print(f"Credential source: {source}")

    return email, password


def _login(base: str) -> str:
    """Authenticate and return an API access token."""

    email, password = _credentials(base)

    req = urllib.request.Request(  # noqa: S310 - operator-supplied URL
        base + "/auth/login",
        data=json.dumps(
            {
                "email": email,
                "password": password,
            }
        ).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with OPENER.open(req, timeout=30) as response:
            payload = json.load(response)

    except urllib.error.HTTPError as exc:
        sys.exit(f"Benchmark login failed: HTTP {exc.code}")

    except (urllib.error.URLError, TimeoutError, OSError):
        sys.exit("Benchmark login failed: API connection unavailable")

    except (json.JSONDecodeError, UnicodeError):
        sys.exit("Benchmark login failed: invalid API response")

    if not isinstance(payload, dict):
        sys.exit("Benchmark login failed: unexpected API response")

    token = payload.get("access_token")

    if not isinstance(token, str) or not token:
        sys.exit("Benchmark login failed: access token missing")

    return token


def _validate_base(base: str) -> str:
    """Validate the API base address before sending credentials."""

    base = base.rstrip("/")

    try:
        parsed = urlsplit(base)
        port = parsed.port

    except ValueError:
        sys.exit("Invalid benchmark API address")

    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        sys.exit("Invalid benchmark API address")

    if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        sys.exit("Remote benchmark API addresses must use HTTPS")

    if port == 8110 and not _is_e2e(base):
        sys.exit("Invalid isolated E2E API address")

    if not parsed.path.endswith("/api/v1"):
        sys.exit("Benchmark API address must end with /api/v1")

    return base


def main() -> int:
    ap = argparse.ArgumentParser(description="STRATOS API latency benchmark")

    ap.add_argument(
        "--base",
        default=DEFAULT_BASE,
    )

    ap.add_argument(
        "--include-demo",
        action="store_true",
        help="needed for the synthetic perf database",
    )

    ap.add_argument(
        "--runs",
        type=int,
        default=5,
    )

    ap.add_argument(
        "--warmup",
        type=int,
        default=2,
    )

    ap.add_argument(
        "--budget-scale",
        type=float,
        default=1.0,
        help="multiply all budgets (slow CI machines)",
    )

    args = ap.parse_args()

    if args.runs < 1:
        ap.error("--runs must be at least 1")

    if args.warmup < 0:
        ap.error("--warmup must be non-negative")

    if not math.isfinite(args.budget_scale) or args.budget_scale <= 0:
        ap.error("--budget-scale must be finite and positive")

    base = _validate_base(args.base)

    print("=" * 80)
    print("STRATOS API PERFORMANCE BENCHMARK")
    print("=" * 80)
    print(f"API base: {base}")
    print(f"Environment: {'isolated E2E' if _is_e2e(base) else 'standard'}")
    print(f"Endpoints: {len(ENDPOINTS)}")
    print(f"Warmup requests per endpoint: {args.warmup}")
    print(f"Measured requests per endpoint: {args.runs}")
    print(f"Budget scale: {args.budget_scale}")
    print(f"Include demo: {args.include_demo}")

    headers = {
        "Authorization": "Bearer " + _login(base),
        "Accept": "application/json",
    }

    print("Authentication: OK")
    print()

    failures: list[str] = []
    total_requests = 0
    successful_requests = 0
    started = time.perf_counter()

    print(f"{'endpoint':40s} {'status':>8s} {'p50 ms':>9s} {'max ms':>9s} {'budget':>8s} {'result':>8s}")

    print("-" * 90)

    for ep, budget in ENDPOINTS.items():
        url = base + ep

        if args.include_demo:
            url += ("&" if "?" in ep else "?") + "include_demo=true"

        times: list[float] = []
        statuses: list[int] = []

        for i in range(args.warmup + args.runs):
            request = urllib.request.Request(  # noqa: S310 - validated base URL
                url,
                headers=headers,
                method="GET",
            )

            t = time.perf_counter()
            status = 0

            try:
                with OPENER.open(request, timeout=120) as response:
                    response.read()
                    status = response.status

            except urllib.error.HTTPError as exc:
                status = exc.code
                exc.close()

            except (urllib.error.URLError, TimeoutError, OSError):
                status = 0

            elapsed = (time.perf_counter() - t) * 1000

            total_requests += 1
            statuses.append(status)

            if status == 200:
                successful_requests += 1

            if i >= args.warmup:
                times.append(elapsed)

        p50 = statistics.median(times)
        worst = max(times)
        limit = budget * args.budget_scale

        all_requests_ok = all(status == 200 for status in statuses)

        ok = all_requests_ok and p50 <= limit

        if not ok:
            failures.append(ep)

        status_text = (
            "200"
            if all_requests_ok
            else ",".join(str(code) if code else "ERR" for code in sorted(set(statuses)) if code != 200)
        )

        print(f"{ep:40s} {status_text:>8s} {p50:9.1f} {worst:9.1f} {limit:8.1f} {'PASS' if ok else 'FAIL':>8s}")

    duration = time.perf_counter() - started

    print("-" * 90)
    print()
    print("BENCHMARK SUMMARY")
    print(f"Endpoints tested: {len(ENDPOINTS)}")
    print(f"Passed endpoints: {len(ENDPOINTS) - len(failures)}")
    print(f"Failed endpoints: {len(failures)}")
    print(f"Total requests: {total_requests}")
    print(f"Successful requests: {successful_requests}")
    print(f"Failed requests: {total_requests - successful_requests}")
    print(f"Total duration: {duration:.2f} seconds")

    if failures:
        print()
        print("Failed endpoints:")

        for endpoint in failures:
            print(f"  - {endpoint}")

        print()
        print("BENCHMARK RESULT: FAIL")

        return 1

    print()
    print("BENCHMARK RESULT: PASS")

    return 0


if __name__ == "__main__":
    sys.exit(main())
