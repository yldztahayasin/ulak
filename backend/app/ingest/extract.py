"""Text extraction from uploaded files (untrusted input).

The type is decided by the file's own bytes (magic numbers), never by its name or the client's
Content-Type. Only plain text leaves this module; the original file is not stored. Limits guard
against decompression bombs: DOCX members/total uncompressed size, PDF pages, output length.
Encrypted PDFs, macros, images and everything else are refused.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from dataclasses import dataclass, field

from app.ai.text import page_text

MAX_OUTPUT_CHARS = 200_000
MAX_PDF_PAGES = 300
MAX_ZIP_MEMBERS = 2_000
MAX_ZIP_UNCOMPRESSED = 60 * 1024 * 1024
MAX_ZIP_RATIO = 200  # per member: uncompressed / compressed

_HTML_RE = re.compile(rb"^\s*(<!doctype\s+html|<html|<head|<body|<article|<div|<p[\s>])", re.IGNORECASE)


class ExtractionError(ValueError):
    """The file cannot be accepted; message is safe to show to the user."""


@dataclass
class Extracted:
    kind: str  # pdf | docx | html | text
    content_type: str
    text: str
    title_hint: str | None = None
    details: dict = field(default_factory=dict)


def detect_kind(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return "zip"
    head = data[:2048]
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "text"  # UTF-16 with BOM (contains NUL bytes by design)
    if b"\x00" in head:
        return "binary"
    return "html" if _HTML_RE.match(head) else "text"


def _decode(data: bytes) -> str:
    encodings = ("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",)
    for enc in encodings:
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    try:
        return data.decode("cp1254")  # Turkish Windows text files
    except UnicodeDecodeError:
        raise ExtractionError("Metin kodlaması çözülemedi (UTF-8 bekleniyor).") from None


def _clip(text: str) -> tuple[str, bool]:
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()
    return (text[:MAX_OUTPUT_CHARS], len(text) > MAX_OUTPUT_CHARS)


def _pdf(data: bytes) -> Extracted:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ExtractionError("Şifreli PDF kabul edilmez.")
        pages = len(reader.pages)
        if pages > MAX_PDF_PAGES:
            raise ExtractionError(f"PDF en fazla {MAX_PDF_PAGES} sayfa olabilir ({pages}).")
        parts: list[str] = []
        size = 0
        for page in reader.pages:
            t = page.extract_text() or ""
            parts.append(t)
            size += len(t)
            if size > MAX_OUTPUT_CHARS * 2:
                break
        title = (reader.metadata.title if reader.metadata else None) or None
    except ExtractionError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise ExtractionError(f"PDF okunamadı: {type(exc).__name__}") from None
    text, clipped = _clip("\n\n".join(parts))
    if not text:
        raise ExtractionError("PDF'te metin yok (taranmış görüntü olabilir; OCR yapılmaz).")
    return Extracted(
        "pdf", "application/pdf", text, str(title)[:300] if title else None, {"pages": pages, "clipped": clipped}
    )


def _docx(data: bytes) -> Extracted:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ExtractionError("Bozuk ZIP/DOCX dosyası.") from None
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_MEMBERS:
        raise ExtractionError("DOCX çok fazla parça içeriyor.")
    total = 0
    for i in infos:
        total += i.file_size
        if total > MAX_ZIP_UNCOMPRESSED or (i.compress_size and i.file_size / i.compress_size > MAX_ZIP_RATIO):
            raise ExtractionError("DOCX açıldığında çok büyük (sıkıştırma bombası koruması).")
    names = {i.filename for i in infos}
    if "word/document.xml" not in names or "[Content_Types].xml" not in names:
        raise ExtractionError("Desteklenmeyen dosya: yalnız PDF, DOCX, TXT, HTML.")
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise ExtractionError("Makro içeren belge kabul edilmez.")
    from docx import Document

    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises assorted errors on malformed parts
        raise ExtractionError(f"DOCX okunamadı: {type(exc).__name__}") from None
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    text, clipped = _clip("\n".join(parts))
    if not text:
        raise ExtractionError("DOCX'te metin yok.")
    title = (doc.core_properties.title or "").strip() or None
    return Extracted(
        "docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        text,
        title[:300] if title else None,
        {"clipped": clipped},
    )


def extract(data: bytes) -> Extracted:
    if not data:
        raise ExtractionError("Dosya boş.")
    kind = detect_kind(data)
    if kind == "pdf":
        return _pdf(data)
    if kind == "zip":
        return _docx(data)
    if kind == "binary":
        raise ExtractionError("Desteklenmeyen dosya: yalnız PDF, DOCX, TXT, HTML.")
    raw = _decode(data)
    if kind == "html":
        # whole pages carry menus and footers; only the article text is kept (and clipped), not the markup
        m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.IGNORECASE | re.DOTALL)
        title = re.sub(r"\s+", " ", m.group(1)).strip()[:300] if m else None
        text, clipped = _clip(page_text(raw))
        if not text:
            raise ExtractionError("HTML sayfasında metin yok.")
        return Extracted("html", "text/html", text, html.unescape(title) if title else None, {"clipped": clipped})
    text, clipped = _clip(raw)
    if not text:
        raise ExtractionError("Dosyada metin yok.")
    first = text.split("\n", 1)[0].strip()
    return Extracted("text", "text/plain", text, first[:300] if 0 < len(first) <= 300 else None, {"clipped": clipped})
