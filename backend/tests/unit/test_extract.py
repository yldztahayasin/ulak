"""Upload text extraction: type by content, limits, refusal of risky files."""

import io
import zipfile

import pytest
from docx import Document
from pypdf import PdfWriter
from reportlab.pdfgen import canvas

from app.ingest import extract as ex
from app.services.uploads import safe_filename


def _pdf(text="Türkiye and Italy signed a defence agreement in Rome.", pages=1) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.setTitle("Rome pact")
    for _ in range(pages):
        c.drawString(72, 720, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def _docx(text="NATO announced a new exercise.") -> bytes:
    d = Document()
    d.core_properties.title = "Exercise note"
    d.add_paragraph(text)
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Country", "Türkiye"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_pdf_text_and_title():
    r = ex.extract(_pdf())
    assert r.kind == "pdf" and "defence agreement" in r.text and r.title_hint == "Rome pact"
    assert r.details["pages"] == 1


def test_pdf_page_limit(monkeypatch):
    monkeypatch.setattr(ex, "MAX_PDF_PAGES", 2)
    with pytest.raises(ex.ExtractionError, match="sayfa"):
        ex.extract(_pdf(pages=3))


def test_encrypted_pdf_refused():
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.encrypt("secret")
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(ex.ExtractionError, match="Şifreli"):
        ex.extract(buf.getvalue())


def test_scanned_pdf_without_text_refused():
    w = PdfWriter()
    w.add_blank_page(200, 200)
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(ex.ExtractionError, match="metin yok"):
        ex.extract(buf.getvalue())


def test_docx_paragraphs_tables_title():
    r = ex.extract(_docx())
    assert r.kind == "docx" and "new exercise" in r.text and "Country | Türkiye" in r.text
    assert r.title_hint == "Exercise note"


def test_docx_with_macro_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_docx())) as src, zipfile.ZipFile(buf, "w") as dst:
        for i in src.infolist():
            dst.writestr(i, src.read(i))
        dst.writestr("word/vbaProject.bin", b"x")
    with pytest.raises(ex.ExtractionError, match="Makro"):
        ex.extract(buf.getvalue())


def test_zip_bomb_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("word/document.xml", b"0" * 5_000_000)  # ratio ~1000:1
    with pytest.raises(ex.ExtractionError, match="bomba"):
        ex.extract(buf.getvalue())


def test_other_zip_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.txt", "hi")
    with pytest.raises(ex.ExtractionError, match="Desteklenmeyen"):
        ex.extract(buf.getvalue())


@pytest.mark.parametrize(
    "data",
    [b"\x89PNG\r\n\x1a\n\x00\x00", b"MZ\x90\x00\x03\x00\x00\x00", b"\x7fELF\x02\x01\x01\x00"],
)
def test_binary_refused(data):
    with pytest.raises(ex.ExtractionError):
        ex.extract(data)


def test_text_encodings():
    r = ex.extract("Başlık satırı\n\nAnkara'da toplantı yapıldı.".encode())
    assert r.kind == "text" and r.title_hint == "Başlık satırı"
    assert "Ankara'da" in ex.extract("Ankara'da görüşme".encode("cp1254")).text
    assert "Ankara" in ex.extract("Ankara görüşmesi".encode("utf-16")).text


def test_html_page_keeps_article_without_site_chrome():
    body = "The Council adopted the package on Thursday. " * 8
    page = (
        "<!DOCTYPE html><html><head><title>A &amp; B</title></head><body><header>Menu</header><nav>Home</nav>"
        f"<main><header>Breadcrumb</header><p>{body}</p><nav>Share</nav><p>Last line.</p></main>"
        "<footer>Contact us</footer></body></html>"
    )
    r = ex.extract(page.encode())
    assert r.title_hint == "A & B" and r.text.startswith("The Council") and r.text.endswith("Last line.")
    assert not any(w in r.text for w in ("Menu", "Home", "Breadcrumb", "Share", "Contact"))
    # no usable <main>: nothing is thrown away
    assert "Kenar" in ex.extract(b"<html><body><main>x</main><p>Kenar metni</p></body></html>").text


def test_html_without_main():
    r = ex.extract(b"<!DOCTYPE html><html><head><title>Hello</title><script>x()</script></head><body>t</body></html>")
    assert r.kind == "html" and r.content_type == "text/html" and r.title_hint == "Hello"


def test_empty_refused():
    with pytest.raises(ex.ExtractionError):
        ex.extract(b"")


def test_safe_filename():
    assert safe_filename("C:\\Users\\x\\..\\rapor\x00.pdf") == "rapor.pdf"
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("\u202eexe.pdf") == "exe.pdf"  # bidi override removed
    assert safe_filename(None) is None
