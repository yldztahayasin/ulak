"""Download the OSV-5M test split metadata + one image archive for offline evaluation (CC BY-SA 4.0).

    python -m evals.osv5m_testset            # -> /geomodels/eval/osv5m-test/{test.csv, 04.zip, SOURCES.json}

SafeHttpClient (robots, SSRF, size caps); sha256 of each file recorded. Only 04.zip (the smallest test archive)
is fetched: enough for a sample of a few hundred images.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from app.ingest.http import SafeHttpClient
from app.services.osv5m import _sha256

BASE = "https://huggingface.co/datasets/osv5m/osv5m/resolve/main"
DIR = Path(os.environ.get("EVAL_DIR", "/geomodels/eval/osv5m-test"))
FILES = [("test.csv", f"{BASE}/test.csv", 200_000_000), ("04.zip", f"{BASE}/images/test/04.zip", 700_000_000)]


def main() -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = DIR / "SOURCES.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    with SafeHttpClient() as http:
        for name, url, cap in FILES:
            dst = DIR / name
            if dst.exists() and name in manifest:
                continue
            part = dst.with_name(name + ".part")
            with part.open("wb") as fh:
                http.download(url, fh, max_bytes=cap, rate_per_minute=6)
            os.replace(part, dst)
            manifest[name] = {
                "url": url,
                "sha256": _sha256(dst),
                "bytes": dst.stat().st_size,
                "license": "CC BY-SA 4.0 (OSV-5M, osv5m/osv5m)",
                "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
