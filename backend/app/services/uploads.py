"""Manual document upload: file -> text -> raw_documents (data_origin='manual') -> normal AI pipeline."""

from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.documents import content_hash, normalize_url
from app.domain.enums import DataOrigin, ProcessingStatus
from app.ingest.extract import ExtractionError, extract
from app.models import RawDocument, Source, User
from app.services import audit

LANG_RE = re.compile(r"^[a-z]{2}$")


class UploadError(ValueError):
    def __init__(self, message: str, status: int = 422, existing_id: uuid.UUID | None = None):
        super().__init__(message)
        self.status, self.existing_id = status, existing_id


@dataclass
class UploadResult:
    document: RawDocument
    chars: int
    kind: str
    content_duplicate_of: str | None


def safe_filename(name: str | None) -> str | None:
    """Display-only copy of the client file name: no paths, no control characters, bounded length."""
    if not name:
        return None
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in unicodedata.normalize("NFC", name) if unicodedata.category(ch)[0] != "C")
    return name.strip()[:200] or None


def source_for_url(db: Session, url: str) -> Source | None:
    """The known source whose site the link belongs to (same host or a subdomain, longest host wins).
    None when several sources share that host (e.g. language editions, channels on one platform)."""
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    best: dict[str, list[Source]] = {}
    for s in db.scalars(select(Source)):
        h = (urlsplit(s.url).hostname or "").removeprefix("www.")
        if h and (host == h or host.endswith(f".{h}")):
            best.setdefault(h, []).append(s)
    if not best:
        return None
    found = best[max(best, key=len)]
    return found[0] if len(found) == 1 else None


def store_upload(
    db: Session,
    user: User,
    data: bytes,
    *,
    filename: str | None,
    title: str | None,
    language: str | None,
    published_at: datetime | None,
    source_id: uuid.UUID | None,
    original_url: str | None,
    note: str | None,
) -> UploadResult:
    try:
        ex = extract(data)
    except ExtractionError as exc:
        raise UploadError(str(exc)) from None

    source = None
    if source_id:
        source = db.get(Source, source_id)
        if source is None:
            raise UploadError("Kaynak bulunamadı.", 404)
    if language and not LANG_RE.match(language):
        raise UploadError("Dil iki harfli ISO kodu olmalı (ör. tr, en).")

    file_sha = hashlib.sha256(data).hexdigest()
    if original_url:
        try:
            norm = normalize_url(original_url)
        except ValueError:
            raise UploadError("Özgün bağlantı http(s) olmalı.") from None
        url = original_url.strip()
    else:
        url = norm = f"upload:sha256:{file_sha}"

    if source is None and original_url:
        source = source_for_url(db, url)

    existing = db.scalar(select(RawDocument.id).where(RawDocument.url_normalized == norm))
    if existing:
        raise UploadError("Bu belge (veya bağlantı) zaten sistemde.", 409, existing)

    final_title = (title or "").strip()[:500] or ex.title_hint or safe_filename(filename)
    chash = content_hash(final_title, ex.text)
    dup_of = None
    if chash:
        same = db.scalar(select(RawDocument.id).where(RawDocument.content_hash == chash))
        if same:
            dup_of = str(same)

    doc = RawDocument(
        source_id=source.id if source else None,
        url=url,
        url_normalized=norm,
        title=final_title,
        published_at=published_at,
        content_type=ex.content_type,
        raw_content=ex.text,
        raw_metadata={
            "upload": {
                "filename": safe_filename(filename),
                "bytes": len(data),
                "sha256": file_sha,
                "kind": ex.kind,
                "uploaded_by": str(user.id),
                "note": (note or "").strip()[:1000] or None,
                **ex.details,
            },
            **({"content_duplicate_of": dup_of} if dup_of else {}),
        },
        content_hash=chash,
        language_hint=language,
        data_origin=DataOrigin.MANUAL,
        status=ProcessingStatus.PENDING,
    )
    db.add(doc)
    db.flush()
    audit.record(
        db,
        "document.upload",
        user=user,
        entity_type="raw_document",
        entity_id=doc.id,
        diff={
            "kind": ex.kind,
            "bytes": len(data),
            "sha256": file_sha,
            "source_id": str(source.id) if source else None,
            "source_detected": bool(source and not source_id),
        },
    )
    return UploadResult(doc, len(ex.text), ex.kind, dup_of)
