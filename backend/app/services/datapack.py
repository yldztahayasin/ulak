"""Data packages: move collected intelligence data between installations (e.g. into a closed network).

Package = tar.gz with
  manifest.json   format, version, alembic revision, per-file row count + SHA-256
  manifest.sig    HMAC-SHA256 of manifest.json (only when DATAPACK_SIGNING_KEY is set)
  data/<table>.csv  PostgreSQL COPY CSV (types round-trip exactly: geometry, vectors, arrays, JSONB)

What is exported: sources, documents, translations, chunks, events and their evidence/verification
records, organisations and the reference catalog. Never exported: users, roles, audit log, reports,
saved filters, notifications, assistant questions, settings, AI logs, fetch logs (personal or
installation-specific data). Columns that point at those tables are written as NULL. Demo rows
(data_origin='demo') and everything hanging off them are left out unless include_demo=True.

Import rules ("local wins", never overwrite):
  * the package must come from the same schema revision (alembic) - no guessing across migrations;
  * rows are matched to local rows by natural key (source slug, normalized URL, category slug, ...)
    or by UUID; a matching local row is kept unchanged and the package row only maps to it;
  * an event that already exists locally keeps its own evidence, sources and human review
    decisions: child rows of an event are imported only together with a new event;
  * integer ids get fresh local ids; foreign keys are remapped; references whose target is missing
    are set NULL (nullable) or the row is dropped (required);
  * imported real rows get data_origin='imported' (demo stays demo), so provenance stays visible;
  * everything runs in one transaction; dry_run rolls it back after counting.

The archive is untrusted input: only expected member names are read, never extracted by member
name, sizes are capped, hashes and (optionally) the signature are checked before any SQL runs.
"""

# ruff: noqa: S608  -- identifiers come only from TABLES/metadata and CSV headers checked against
# information_schema; every value travels via COPY or bind parameters.
from __future__ import annotations

import hashlib
import hmac
import io
import json
import tarfile
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import Base

FORMAT = "stratos-datapack"
FORMAT_VERSION = 1
MAX_MEMBER_BYTES = 8 * 1024**3
MAX_TOTAL_BYTES = 32 * 1024**3
CHUNK = 1 << 20

# Export/import order respects foreign keys.
TABLES: tuple[str, ...] = (
    "regions",
    "countries",
    "categories",
    "subcategories",
    "organizations",
    "sources",
    "raw_documents",
    "processed_documents",
    "translations",
    "document_relations",
    "document_chunks",
    "events",
    "event_embeddings",
    "event_countries",
    "event_organizations",
    "event_sources",
    "event_claims",
    "event_locations",
    "event_relationships",
    "verification_records",
    "contradictions",
)

# Matching to existing local rows (default: the primary key itself).
NATURAL_KEYS: dict[str, tuple[str, ...]] = {
    "regions": ("code",),
    "categories": ("slug",),
    "subcategories": ("category_id", "slug"),
    "sources": ("slug",),
    "raw_documents": ("url_normalized",),
    "processed_documents": ("raw_document_id",),
    "translations": ("processed_document_id", "field", "target_language"),
    "document_relations": ("processed_document_id", "position"),
    "document_chunks": ("processed_document_id", "chunk_index"),
    "event_sources": ("event_id", "processed_document_id"),
}

# Child rows of an event: imported only when the event itself is new to this database.
EVENT_GATED: dict[str, tuple[str, ...]] = {
    "event_embeddings": ("event_id",),
    "event_countries": ("event_id",),
    "event_organizations": ("event_id",),
    "event_sources": ("event_id",),
    "event_claims": ("event_id",),
    "event_locations": ("event_id",),
    "event_relationships": ("from_event_id", "to_event_id"),
    "verification_records": ("event_id",),
    "contradictions": ("event_id",),
}


class DatapackError(ValueError):
    pass


@dataclass
class TableResult:
    in_package: int = 0
    inserted: int = 0
    matched_existing: int = 0
    dropped: int = 0  # gated (event exists locally) or required reference missing


@dataclass
class ImportReport:
    manifest: dict
    dry_run: bool
    tables: dict[str, TableResult] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "package_id": self.manifest.get("package_id"),
            "created_at": self.manifest.get("created_at"),
            "dry_run": self.dry_run,
            "tables": {k: v.__dict__ for k, v in self.tables.items()},
        }


# ---------------------------------------------------------------- helpers


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _table(name: str):
    import app.models  # noqa: F401  (register all tables on Base.metadata)

    return Base.metadata.tables[name]


def _pk_cols(name: str) -> list[str]:
    return [c.name for c in _table(name).primary_key.columns]


def _int_pk(name: str) -> bool:
    cols = list(_table(name).primary_key.columns)
    return len(cols) == 1 and cols[0].type.python_type is int


def _db_columns(db: Session, table: str) -> list[tuple[str, bool]]:
    """Writable columns of the live table: (name, nullable). Generated columns are excluded."""
    rows = db.execute(
        text(
            "SELECT column_name, is_nullable = 'YES' FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :t AND is_generated = 'NEVER' "
            "ORDER BY ordinal_position"
        ),
        {"t": table},
    ).all()
    return [(r[0], bool(r[1])) for r in rows]


def _raw(db: Session):
    return db.connection().connection.driver_connection


def _revision(db: Session) -> str | None:
    return db.execute(text("SELECT version_num FROM alembic_version")).scalar()


def _sign(manifest_bytes: bytes, key: str) -> str:
    return hmac.new(key.encode(), manifest_bytes, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- export


def _export_filters(include_demo: bool) -> dict[str, str]:
    """WHERE clause per table (demo rows and their dependants left out)."""
    where: dict[str, str] = {}
    for name in TABLES:
        t = _table(name)
        parts: list[str] = []
        if not include_demo and "data_origin" in t.c:
            parts.append("data_origin <> 'demo'")
        for fk in t.foreign_keys:
            parent = fk.column.table.name
            if parent in where and parent != name:
                col = _q(fk.parent.name)
                parts.append(
                    f"({col} IS NULL OR {col} IN (SELECT {_q(fk.column.name)} FROM {_q(parent)} WHERE {where[parent]}))"
                )
        if parts:
            where[name] = " AND ".join(parts)
    return where


def export_package(db: Session, out_path: Path, include_demo: bool = False) -> dict:
    settings = get_settings()
    out_path = Path(out_path)
    where = _export_filters(include_demo)
    manifest: dict = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "package_id": hashlib.sha256(f"{datetime.now(UTC).isoformat()}{out_path}".encode()).hexdigest()[:16],
        "created_at": datetime.now(UTC).isoformat(),
        "alembic_revision": _revision(db),
        "include_demo": include_demo,
        "excluded_personal_tables": "users, roles, audit_logs, reports, saved_filters, notifications, "
        "assistant_queries",
        "files": {},
    }
    raw = _raw(db)
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(out_path, "w:gz") as tar:
        for name in TABLES:
            t = _table(name)
            select_cols = []
            for col, _ in _db_columns(db, name):
                fk_targets = {fk.column.table.name for fk in t.c[col].foreign_keys} if col in t.c else set()
                if fk_targets and not fk_targets <= set(TABLES):
                    select_cols.append(f"NULL AS {_q(col)}")  # points at personal/installation data
                else:
                    select_cols.append(_q(col))
            sql = f"SELECT {', '.join(select_cols)} FROM {_q(name)}"
            if name in where:
                sql += f" WHERE {where[name]}"
            path = Path(tmp) / f"{name}.csv"
            digest, size, rows = hashlib.sha256(), 0, 0
            with path.open("wb") as fh, raw.cursor() as cur:
                with cur.copy(f"COPY ({sql}) TO STDOUT WITH (FORMAT csv, HEADER true)") as copy:
                    for chunk in copy:
                        b = bytes(chunk)
                        fh.write(b)
                        digest.update(b)
                        size += len(b)
            rows = db.execute(text(f"SELECT count(*) FROM ({sql}) s")).scalar() or 0
            tar.add(path, arcname=f"data/{name}.csv")
            manifest["files"][name] = {"rows": rows, "bytes": size, "sha256": digest.hexdigest()}
        mbytes = json.dumps(manifest, indent=2, sort_keys=True).encode()
        _add_bytes(tar, "manifest.json", mbytes)
        if settings.datapack_signing_key:
            _add_bytes(tar, "manifest.sig", _sign(mbytes, settings.datapack_signing_key).encode())
    manifest["signed"] = bool(settings.datapack_signing_key)
    return manifest


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = int(datetime.now(UTC).timestamp())
    tar.addfile(info, io.BytesIO(data))


# ---------------------------------------------------------------- read + verify


def _read_package(path: Path, workdir: Path) -> tuple[dict, dict[str, Path]]:
    """Copies the expected members to files named by us; verifies hashes and signature."""
    settings = get_settings()
    allowed = {"manifest.json", "manifest.sig"} | {f"data/{t}.csv" for t in TABLES}
    files: dict[str, Path] = {}
    total = 0
    try:
        tar = tarfile.open(path, "r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise DatapackError(f"not a readable tar.gz: {exc}") from None
    with tar:
        for m in tar:
            if not m.isfile() or m.name not in allowed or m.name in files:
                raise DatapackError(f"unexpected archive member: {m.name!r}")
            if m.size > MAX_MEMBER_BYTES or (total := total + m.size) > MAX_TOTAL_BYTES:
                raise DatapackError("archive too large")
            target = workdir / f"m{len(files)}.bin"
            src = tar.extractfile(m)
            assert src is not None
            with target.open("wb") as fh:
                while chunk := src.read(CHUNK):
                    fh.write(chunk)
            files[m.name] = target
    if "manifest.json" not in files:
        raise DatapackError("manifest.json missing")
    mbytes = files["manifest.json"].read_bytes()
    key = settings.datapack_signing_key
    if key:
        if "manifest.sig" not in files:
            raise DatapackError("package is not signed but DATAPACK_SIGNING_KEY is set")
        if not hmac.compare_digest(
            files["manifest.sig"].read_bytes().strip().decode(errors="replace"), _sign(mbytes, key)
        ):
            raise DatapackError("signature mismatch")
    try:
        manifest = json.loads(mbytes)
    except ValueError:
        raise DatapackError("manifest.json is not valid JSON") from None
    if manifest.get("format") != FORMAT or manifest.get("format_version") != FORMAT_VERSION:
        raise DatapackError("unsupported package format")
    data: dict[str, Path] = {}
    for name, meta in (manifest.get("files") or {}).items():
        if name not in TABLES:
            raise DatapackError(f"unknown table in manifest: {name!r}")
        p = files.get(f"data/{name}.csv")
        if p is None:
            raise DatapackError(f"data file missing: {name}")
        h = hashlib.sha256()
        with p.open("rb") as fh:
            while chunk := fh.read(CHUNK):
                h.update(chunk)
        if h.hexdigest() != meta.get("sha256"):
            raise DatapackError(f"checksum mismatch: {name}")
        data[name] = p
    extra = {k for k in files if k.startswith("data/")} - {f"data/{n}.csv" for n in data}
    if extra:
        raise DatapackError(f"data files not listed in manifest: {sorted(extra)}")
    return manifest, data


# ---------------------------------------------------------------- import


def import_package(db: Session, path: Path, dry_run: bool = False) -> ImportReport:
    with tempfile.TemporaryDirectory() as tmp:
        manifest, data = _read_package(Path(path), Path(tmp))
        local_rev = _revision(db)
        if manifest.get("alembic_revision") != local_rev:
            raise DatapackError(
                f"schema revision differs: package {manifest.get('alembic_revision')!r}, local {local_rev!r}"
            )
        report = ImportReport(manifest=manifest, dry_run=dry_run)
        savepoint = db.begin_nested()
        try:
            db.execute(text("CREATE TEMP TABLE IF NOT EXISTS _dp_new_events (id uuid PRIMARY KEY)"))
            db.execute(text("TRUNCATE _dp_new_events"))
            mapped: set[str] = set()
            for name in TABLES:
                if name in data:
                    report.tables[name] = _import_table(db, name, data[name], mapped)
            for name in mapped:
                db.execute(text(f"DROP TABLE IF EXISTS {_q('_dp_map_' + name)}"))
            db.execute(text("DROP TABLE IF EXISTS _dp_new_events"))
            if dry_run:
                savepoint.rollback()
            else:
                savepoint.commit()
        except Exception:
            savepoint.rollback()
            raise
        if not dry_run:
            from app.services import audit

            audit.record(
                db,
                "datapack.import",
                entity_type="datapack",
                entity_id=manifest.get("package_id"),
                diff={k: v.__dict__ for k, v in report.tables.items()},
            )
        return report


def _import_table(db: Session, name: str, csv_path: Path, mapped: set[str]) -> TableResult:
    t = _table(name)
    res = TableResult()
    cols = dict(_db_columns(db, name))
    tmp = _q(f"_dp_{name}")
    with csv_path.open("rb") as fh:
        header = fh.readline().decode("utf-8").strip().split(",")
    header = [h.strip('"') for h in header]
    unknown = [h for h in header if h not in cols]
    if unknown:
        raise DatapackError(f"{name}: unknown columns {unknown}")
    pk = _pk_cols(name)
    single_pk = pk[0] if len(pk) == 1 else None

    db.execute(text(f"DROP TABLE IF EXISTS {tmp}"))
    db.execute(text(f"CREATE TEMP TABLE {tmp} (LIKE {_q(name)})"))
    for col in pk:  # NOT NULL from LIKE would block allocating ids later; PKs are always in the CSV
        db.execute(text(f"ALTER TABLE {tmp} ALTER COLUMN {_q(col)} DROP NOT NULL"))
    raw = _raw(db)
    with raw.cursor() as cur, csv_path.open("rb") as fh:
        with cur.copy(
            f"COPY {tmp} ({', '.join(_q(h) for h in header)}) FROM STDIN WITH (FORMAT csv, HEADER true)"
        ) as copy:
            while chunk := fh.read(CHUNK):
                copy.write(chunk)
    res.in_package = db.execute(text(f"SELECT count(*) FROM {tmp}")).scalar() or 0
    db.execute(
        text(f"ALTER TABLE {tmp} ADD COLUMN _local_pk {_pk_sql_type(t)}, ADD COLUMN _exists boolean DEFAULT false")
    )

    # 1) remap foreign keys to remapped parents (not self references: handled after id allocation)
    for fk in t.foreign_keys:
        parent, col = fk.column.table.name, fk.parent.name
        if parent != name and parent in mapped and col in header:
            db.execute(
                text(
                    f"UPDATE {tmp} SET {_q(col)} = m.loc FROM {_q('_dp_map_' + parent)} m WHERE {tmp}.{_q(col)} = m.pkg"
                )
            )

    # 2) events that exist locally keep their own children
    if name in EVENT_GATED:
        cond = " OR ".join(f"{_q(c)} IN (SELECT id FROM _dp_new_events)" for c in EVENT_GATED[name])
        res.dropped += db.execute(text(f"DELETE FROM {tmp} WHERE NOT ({cond})")).rowcount

    # 3) references to rows that exist neither locally nor in this batch
    for fk in t.foreign_keys:
        parent, col, pcol = fk.column.table.name, fk.parent.name, fk.column.name
        if col not in header or parent == name:
            continue
        missing = (
            f"{_q(col)} IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {_q(parent)} p WHERE p.{_q(pcol)} = {tmp}.{_q(col)})"
        )
        if cols.get(col, True):
            db.execute(text(f"UPDATE {tmp} SET {_q(col)} = NULL WHERE {missing}"))
        else:
            res.dropped += db.execute(text(f"DELETE FROM {tmp} WHERE {missing}")).rowcount

    # 4) match local rows
    key = NATURAL_KEYS.get(name, tuple(pk))
    match = " AND ".join(f"l.{_q(k)} IS NOT DISTINCT FROM {tmp}.{_q(k)}" for k in key)
    if single_pk:
        db.execute(
            text(f"UPDATE {tmp} SET _exists = true, _local_pk = l.{_q(single_pk)} FROM {_q(name)} l WHERE {match}")
        )
    else:
        db.execute(text(f"UPDATE {tmp} SET _exists = true FROM {_q(name)} l WHERE {match}"))
    res.matched_existing = db.execute(text(f"SELECT count(*) FROM {tmp} WHERE _exists")).scalar() or 0

    # 5) ids for new rows + package->local id map
    if single_pk:
        if _int_pk(name):
            db.execute(
                text(f"UPDATE {tmp} SET _local_pk = nextval(pg_get_serial_sequence(:t, :c)) WHERE NOT _exists"),
                {"t": name, "c": single_pk},
            )
        else:
            db.execute(text(f"UPDATE {tmp} SET _local_pk = {_q(single_pk)} WHERE NOT _exists"))
        mt = _q(f"_dp_map_{name}")
        db.execute(text(f"DROP TABLE IF EXISTS {mt}"))
        db.execute(text(f"CREATE TEMP TABLE {mt} AS SELECT {_q(single_pk)} AS pkg, _local_pk AS loc FROM {tmp}"))
        db.execute(text(f"CREATE INDEX ON {mt} (pkg)"))
        mapped.add(name)
        for fk in t.foreign_keys:  # self references (events.merged_into_id, regions.parent_id, ...)
            if fk.column.table.name == name and fk.parent.name in header:
                c = _q(fk.parent.name)
                db.execute(text(f"UPDATE {tmp} SET {c} = m.loc FROM {mt} m WHERE {tmp}.{c} = m.pkg"))
                db.execute(
                    text(
                        f"UPDATE {tmp} SET {c} = NULL WHERE {c} IS NOT NULL AND NOT EXISTS "
                        f"(SELECT 1 FROM {_q(name)} p WHERE p.{_q(single_pk)} = {tmp}.{c}) "
                        f"AND NOT EXISTS (SELECT 1 FROM {tmp} b WHERE NOT b._exists AND b._local_pk = {tmp}.{c})"
                    )
                )

    # 6) insert new rows (local rows are never updated)
    target_cols, select_exprs = [], []
    for col in header:
        target_cols.append(_q(col))
        if single_pk and col == single_pk:
            select_exprs.append("_local_pk")
        elif col == "data_origin":
            select_exprs.append("CASE WHEN data_origin = 'demo' THEN data_origin ELSE 'imported' END")
        else:
            select_exprs.append(_q(col))
    insert = (
        f"INSERT INTO {_q(name)} ({', '.join(target_cols)}) SELECT {', '.join(select_exprs)} FROM {tmp} "
        f"WHERE NOT _exists ON CONFLICT DO NOTHING"
    )
    if name == "events":
        res.inserted = db.execute(
            text(f"WITH ins AS ({insert} RETURNING id) INSERT INTO _dp_new_events SELECT id FROM ins")
        ).rowcount
    else:
        res.inserted = db.execute(text(insert)).rowcount
    db.execute(text(f"DROP TABLE {tmp}"))
    return res


def _pk_sql_type(t) -> str:
    cols = list(t.primary_key.columns)
    if len(cols) != 1:
        return "text"
    py = cols[0].type.python_type
    if py is int:
        return "bigint"
    if cols[0].type.__class__.__name__.upper() == "UUID":
        return "uuid"
    return "text"
