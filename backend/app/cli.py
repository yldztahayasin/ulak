"""Operator commands (run inside the api container).

python -m app.cli datapack export /datapacks/stratos-2026-12-17.tar.gz [--include-demo]
python -m app.cli datapack import /datapacks/stratos-2026-12-17.tar.gz [--dry-run]
python -m app.cli security-check        # production configuration problems, exit 1 if any
python -m app.cli geodata fetch-boundaries   # geoBoundaries CGAZ ADM1/ADM2 -> /geodata (SafeHttpClient)
python -m app.cli geodata import [--replace] [--boundaries-only]  # GeoNames (by a person) + boundaries
python -m app.cli geodata geocode [--all]    # geocode event locations (pending ones, or all)
python -m app.cli osv5m fetch [--force]      # OSV-5M files -> /geomodels/osv5m (SafeHttpClient, sha256 recorded)
python -m app.cli osv5m cells                # cell -> country table (needs geoBoundaries loaded)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.core.config import get_settings


def _osv5m(args) -> int:
    from app.services import osv5m

    if args.action == "fetch":
        from app.ingest.http import SafeHttpClient

        with SafeHttpClient() as http:
            print(json.dumps(osv5m.fetch(http, force=args.force), indent=2))
        return 0
    from app.db.session import get_sessionmaker

    with get_sessionmaker()() as db:
        print(json.dumps(osv5m.build_cell_countries(db), indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    dp = sub.add_parser("datapack", help="export/import data packages")
    dps = dp.add_subparsers(dest="action", required=True)
    ex = dps.add_parser("export")
    ex.add_argument("path", type=Path)
    ex.add_argument("--include-demo", action="store_true")
    im = dps.add_parser("import")
    im.add_argument("path", type=Path)
    im.add_argument("--dry-run", action="store_true")
    sub.add_parser("security-check", help="list production configuration problems")
    gd = sub.add_parser("geodata", help="gazetteer (GeoNames + geoBoundaries) and geocoding")
    gds = gd.add_subparsers(dest="action", required=True)
    gds.add_parser("fetch-boundaries")
    gi = gds.add_parser("import")
    gi.add_argument("--replace", action="store_true")
    gi.add_argument("--dir", type=Path, default=None)
    gi.add_argument("--boundaries-only", action="store_true", help="load geoBoundaries now, GeoNames later")
    gds.add_parser("aliases", help="rebuild province/district alternative names, then re-geocode")
    gg = gds.add_parser("geocode")
    gg.add_argument("--all", action="store_true")
    hd = sub.add_parser("hide-irrelevant", help="hide events whose reports all score below a relevance limit")
    hd.add_argument("--below", type=float, default=0.2)
    hd.add_argument("--dry-run", action="store_true")
    hd.add_argument("--undo", action="store_true", help="show the automatically hidden events again")
    tt = sub.add_parser("titles", help="translate Turkish event titles that were not made by the title step yet")
    tt.add_argument("--limit", type=int, default=1000)
    tt.add_argument("--workers", type=int, default=2, help="parallel model calls")
    tt.add_argument("--dry-run", action="store_true", help="only count")
    tt.add_argument("--undo", action="store_true", help="put the replaced titles back")
    rl = sub.add_parser("relations", help="extract acts between states from event reports not done yet")
    rl.add_argument("--limit", type=int, default=1000)
    rl.add_argument("--pause", type=float, default=3.0, help="seconds between model calls")
    rl.add_argument("--dry-run", action="store_true", help="only count")
    hi = sub.add_parser("history", help="past agreements (DCAD) and U.S. arms sale notices -> history_records")
    hi.add_argument("dataset", choices=["dcad", "us-sales", "exercises"])
    hi.add_argument("--from-year", type=int, default=None, help="us-sales: first year (default: last 45 days)")
    ov = sub.add_parser("osv5m", help="OSV-5M country hint model files (OPERATIONS.md §10)")
    ovs = ov.add_subparsers(dest="action", required=True)
    of = ovs.add_parser("fetch")
    of.add_argument("--force", action="store_true")
    ovs.add_parser("cells")
    args = parser.parse_args(argv)

    if args.cmd == "hide-irrelevant":
        return _hide_irrelevant(args)
    if args.cmd == "titles":
        return _titles(args)
    if args.cmd == "history":
        return _history(args)
    if args.cmd == "relations":
        return _relations(args)
    if args.cmd == "osv5m":
        return _osv5m(args)

    if args.cmd == "geodata":
        return _geodata(args)

    if args.cmd == "security-check":
        problems = get_settings().production_problems()
        for p in problems:
            print(f"- {p}")
        print("OK" if not problems else f"{len(problems)} problem(s)")
        return 1 if problems else 0

    from app.db.session import get_sessionmaker
    from app.services import datapack

    with get_sessionmaker()() as db:
        try:
            if args.action == "export":
                if args.path.exists():
                    print(f"refusing to overwrite {args.path}", file=sys.stderr)
                    return 2
                manifest = datapack.export_package(db, args.path, include_demo=args.include_demo)
                db.rollback()
                print(json.dumps(manifest, indent=2, ensure_ascii=False))
            else:
                report = datapack.import_package(db, args.path, dry_run=args.dry_run)
                db.commit()
                print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
        except datapack.DatapackError as exc:
            db.rollback()
            print(f"datapack error: {exc}", file=sys.stderr)
            return 2
    return 0


def _hide_irrelevant(args) -> int:
    from app.db.session import get_sessionmaker
    from app.services import visibility

    with get_sessionmaker()() as db:
        if args.undo:
            print(json.dumps({"shown": visibility.show_auto_hidden(db)}))
            return 0
        events = (visibility.low_relevance if args.dry_run else visibility.hide_low_relevance)(db, args.below)
        if args.dry_run:
            for ev in events:
                print(ev.id, ev.title)
        print(json.dumps({"dry_run" if args.dry_run else "hidden": len(events)}))
    return 0


def _titles(args) -> int:
    from app.db.session import get_sessionmaker
    from app.services import pipeline, titles

    with get_sessionmaker()() as db:
        if args.undo:
            print(json.dumps({"restored": titles.undo(db)}))
        elif args.dry_run:
            print(json.dumps({"waiting": titles.waiting(db)}))
        else:
            print(json.dumps(titles.refresh(db, pipeline.chat_providers, args.limit, args.workers)))
            print(json.dumps({"waiting": titles.waiting(db)}))
    return 0


def _relations(args) -> int:
    from app.db.session import get_sessionmaker
    from app.services import pipeline, relations

    with get_sessionmaker()() as db:
        if not args.dry_run:
            print(json.dumps(relations.refresh(db, pipeline.chat_providers, args.limit, args.pause)))
        print(json.dumps({"waiting": relations.waiting(db)}))
    return 0


def _history(args) -> int:
    from app.db.session import get_sessionmaker
    from app.ingest.http import SafeHttpClient
    from app.services import history

    with get_sessionmaker()() as db, SafeHttpClient() as http:
        if args.dataset == "dcad":
            print(json.dumps(history.import_dcad(db, http)))
        elif args.dataset == "exercises":
            print(json.dumps(history.import_exercises(db)))
        else:
            print(json.dumps(history.import_us_sales(db, http, args.from_year)))
    return 0


def _geodata(args) -> int:
    from app.db.session import get_sessionmaker
    from app.ingest.http import SafeHttpClient
    from app.services import geocoding, geodata

    if args.action == "fetch-boundaries":
        with SafeHttpClient() as http:
            print(json.dumps(geodata.fetch_boundaries(http), indent=2))
        return 0
    with get_sessionmaker()() as db:
        try:
            if args.action == "import":
                report = geodata.import_all(
                    db, args.dir or geodata.GEODATA_DIR, replace=args.replace, boundaries_only=args.boundaries_only
                )
                db.commit()
                print(json.dumps(report, indent=2))
                report = geocoding.geocode_pending(db, all_rows=True)
            elif args.action == "aliases":
                print(json.dumps({"area_aliases": geodata.link_admin_aliases(db)}))
                db.commit()
                report = geocoding.geocode_pending(db, all_rows=True)
            else:
                report = geocoding.geocode_pending(db, all_rows=args.all, limit=100_000)
            print(json.dumps(report, indent=2))
        except geodata.GeodataError as exc:
            db.rollback()
            print(f"geodata error: {exc}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
