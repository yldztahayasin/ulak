"""Separate, throw-away Haberci stack for write-flow E2E tests (never the live stack).

    py -3.12 scripts/e2e_stack.py            # up + seed + all E2E tests (read + write)
    py -3.12 scripts/e2e_stack.py --stop     # stop the E2E containers (data volume kept)

Compose project `stratos-e2e`: own containers, own volumes, own ports (UI 8190, API 8110,
DB 55532, Redis 56479), STRATOS_MODE=offline (no crawling), database `stratos_e2e`, own random
secrets in `.env.e2e` (created once, git-ignored). Fixtures come from backend/tests/e2e_seed.py.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env.e2e"
PROJECT = "stratos-e2e"
PORTS = {"DB_HOST_PORT": "55532", "REDIS_HOST_PORT": "56479", "API_HOST_PORT": "8110", "UI_HOST_PORT": "8190"}
SERVICES = ["db", "redis", "api", "frontend"]


def env_values() -> dict[str, str]:
    out = {}
    for line in ENV.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.split("#", 1)[0].strip()
    return out


def ensure_env() -> None:
    if ENV.exists():
        return
    pg = secrets.token_urlsafe(24)
    overrides = {
        "STRATOS_ENV": "test",
        "STRATOS_MODE": "offline",
        "POSTGRES_DB": "stratos_e2e",
        "POSTGRES_PASSWORD": pg,
        "DATABASE_URL": f"postgresql+psycopg://stratos:{pg}@localhost:{PORTS['DB_HOST_PORT']}/stratos_e2e",
        "TEST_DATABASE_URL": "",
        "REDIS_URL": f"redis://localhost:{PORTS['REDIS_HOST_PORT']}/0",
        "JWT_SECRET": secrets.token_urlsafe(48),
        "BOOTSTRAP_ADMIN_EMAIL": "admin@e2e.test",
        "BOOTSTRAP_ADMIN_PASSWORD": secrets.token_urlsafe(18),
        "CORS_ORIGINS": "http://127.0.0.1:8190",
        **PORTS,
    }
    lines = ["# E2E stack only (scripts/e2e_stack.py). Generated; never use for the live stack."]
    seen = set()
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        key = line.split("=", 1)[0].strip() if "=" in line and not line.startswith("#") else None
        if key in overrides:
            lines.append(f"{key}={overrides[key]}")
            seen.add(key)
        else:
            lines.append(line)
    lines += [f"{k}={v}" for k, v in overrides.items() if k not in seen]
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"created {ENV.name}")


def compose(*args: str) -> None:
    env = {**os.environ, "STRATOS_ENV_FILE": ENV.name}
    subprocess.run(["docker", "compose", "-p", PROJECT, "--env-file", str(ENV), *args], cwd=ROOT, env=env, check=True)


def wait_healthy(url: str, timeout: int = 180) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:  # noqa: S310 - fixed local URL
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    sys.exit(f"E2E stack not healthy: {url}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stop", action="store_true")
    ap.add_argument("--no-tests", action="store_true")
    ap.add_argument("playwright_args", nargs="*")
    args = ap.parse_args()
    ensure_env()
    if args.stop:
        compose("stop")
        return 0
    compose("up", "-d", "--build", *SERVICES)
    wait_healthy(f"http://127.0.0.1:{PORTS['UI_HOST_PORT']}/api/v1/health")
    v = env_values()
    fixtures = ROOT / "frontend" / ".e2e-fixtures.json"  # not in e2e-results: Playwright empties that
    fixtures.parent.mkdir(parents=True, exist_ok=True)
    py = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = Path(sys.executable)
    subprocess.run(
        [str(py), "-m", "tests.e2e_seed", "--database-url", v["DATABASE_URL"], "--out", str(fixtures)],
        cwd=ROOT / "backend",
        check=True,
    )
    if args.no_tests:
        return 0
    env = {
        **os.environ,
        "E2E_BASE_URL": f"http://127.0.0.1:{PORTS['UI_HOST_PORT']}",
        "E2E_EMAIL": v["BOOTSTRAP_ADMIN_EMAIL"],
        "E2E_PASSWORD": v["BOOTSTRAP_ADMIN_PASSWORD"],
        "E2E_WRITE": "1",
        "E2E_FIXTURES": str(fixtures),
    }
    npx = "npx.cmd" if os.name == "nt" else "npx"
    r = subprocess.run([npx, "playwright", "test", *args.playwright_args], cwd=ROOT / "frontend", env=env)
    print(json.dumps({"stack": f"http://127.0.0.1:{PORTS['UI_HOST_PORT']}", "exit": r.returncode}))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
