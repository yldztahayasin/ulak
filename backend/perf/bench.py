"""API latency benchmark with budgets (Phase 11 performance test).

    py -3.12 backend/perf/bench.py --base http://127.0.0.1:8010/api/v1 [--include-demo] [--budget-ms 500]

Logs in with E2E_EMAIL / E2E_PASSWORD (or BOOTSTRAP_ADMIN_* from ../.env), calls each endpoint
`--runs` times after `--warmup` calls, prints median and max, exits 1 if a median exceeds its
budget. Read-only. Standard library only, so it runs anywhere Python 3.12 does.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# endpoint -> median budget in ms (scaled for ~100k events on a developer machine)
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
    "/queue/priority": 500,  # scores every pending report in memory
    "/queue/capacity": 800,  # 24 hourly buckets: 4 grouped counts + 24 Redis reads + Ollama /api/ps
    "/categories": 200,
    "/countries": 300,
}


def _dotenv(key: str) -> str | None:
    env = Path(__file__).resolve().parents[2] / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].strip()
    return None


def _login(base: str) -> str:
    email = os.environ.get("E2E_EMAIL") or _dotenv("BOOTSTRAP_ADMIN_EMAIL")
    password = os.environ.get("E2E_PASSWORD") or _dotenv("BOOTSTRAP_ADMIN_PASSWORD")
    if not email or not password:
        sys.exit("E2E_EMAIL / E2E_PASSWORD not set")
    req = urllib.request.Request(  # noqa: S310 - operator-supplied URL
        base + "/auth/login",
        data=json.dumps({"email": email, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - operator-supplied URL
        return json.load(r)["access_token"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8010/api/v1")
    ap.add_argument("--include-demo", action="store_true", help="needed for the synthetic perf database")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--budget-scale", type=float, default=1.0, help="multiply all budgets (slow CI machines)")
    args = ap.parse_args()
    headers = {"Authorization": "Bearer " + _login(args.base)}
    failures = []
    print(f"{'endpoint':40s} {'status':>6s} {'p50 ms':>8s} {'max ms':>8s} {'budget':>7s}")
    for ep, budget in ENDPOINTS.items():
        url = args.base + ep
        if args.include_demo:
            url += ("&" if "?" in ep else "?") + "include_demo=true"
        times, status = [], 0
        for i in range(args.warmup + args.runs):
            t = time.perf_counter()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as r:  # noqa: S310
                    r.read()
                    status = r.status
            except urllib.error.HTTPError as exc:
                status = exc.code
            if i >= args.warmup:
                times.append((time.perf_counter() - t) * 1000)
        p50, worst, limit = statistics.median(times), max(times), budget * args.budget_scale
        ok = status == 200 and p50 <= limit
        if not ok:
            failures.append(ep)
        print(f"{ep:40s} {status:>6d} {p50:8.1f} {worst:8.1f} {limit:7.0f} {'' if ok else '  <-- FAIL'}")
    print("OK" if not failures else f"{len(failures)} endpoint(s) over budget or failing")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
