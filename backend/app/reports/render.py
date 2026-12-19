"""Render a report snapshot (reports.content) into PDF, DOCX, XLSX, CSV, JSON, GeoJSON or HTML.

Source titles/URLs are untrusted web data:
- HTML: everything is escaped, no scripts, links only http(s) with rel=noopener noreferrer nofollow.
- CSV/XLSX: cells that a spreadsheet would interpret as a formula are prefixed with an apostrophe.
- GeoJSON: one point per COUNTRY at its published label point, flagged as country-level; events get no invented
  coordinates.
"""

from __future__ import annotations

import csv
import html
import io
import json
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

FORMATS = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json",
    "geojson": "application/geo+json",
    "html": "text/html; charset=utf-8",
}

L = {
    "tr": {
        "period": "Dönem",
        "generated": "Oluşturulma",
        "basis": "Tarih esası: yayın tarihi",
        "filters": "Filtreler",
        "summary": "Özet",
        "events": "Olay",
        "countries": "Ülke",
        "multi_source": "Çok kaynaklı (≥2 bağımsız)",
        "single_source": "Tek kaynak",
        "disputed": "Tartışmalı",
        "with_contradictions": "Çelişkili",
        "by_category": "Kategoriye göre",
        "by_country": "Ülkeye göre",
        "verification": "Doğrulama durumu",
        "event_list": "Olaylar",
        "title": "Başlık",
        "date": "Olay tarihi",
        "published": "İlk yayın",
        "category": "Kategori",
        "status": "Doğrulama",
        "score": "Değerlendirme puanı",
        "sources": "Kaynaklar",
        "independent": "bağımsız",
        "copy": "kopya / aynı ajans",
        "summary_ai": "YZ özeti",
        "none": "—",
        "demo": "DEMO VERİ",
        "truncated": "Listede en yüksek puanlı {n} olay var (toplam {t}).",
        "active_sources": "Etkin kaynak sayısı",
        "country_level": "ülke seviyesi",
        "disclaimer_title": "Okuma notları",
        "coverage_bias": "Sayılar toplanan kaynaklardaki haber hacmini gösterir; olayların gerçek sıklığını veya önemini göstermez.",
        "score_not_probability": "Değerlendirme puanı bir olasılık değildir; bağımsız kaynak, resmî kaynak, çapraz teyit, güvenilirlik ve kanıta dayalı çıkarım kriterlerinin toplamıdır.",
        "single_source_note": "Tek kaynaklı olaylar teyit edilmiş değildir.",
        "ai_generated": "Çeviri başlıklar ve özetler YZ tarafından kaynak metinden üretilmiştir; kaynakta olmayan ad/sayı içeren özetler otomatik reddedilir.",
        "location_precision": "Konumlar ülke seviyesindedir; olaylara yapay koordinat üretilmez.",
        "verification_status": {
            "unverified": "Doğrulanmamış",
            "single_source": "Tek kaynak",
            "multiple_sources": "Çok kaynaklı",
            "primary_source_supported": "Resmî kaynak destekli",
            "human_reviewed": "İnsan incelemesinden geçti",
            "disputed": "Tartışmalı",
            "retracted": "Geri çekildi",
        },
    },
    "en": {
        "period": "Period",
        "generated": "Generated",
        "basis": "Date basis: publication date",
        "filters": "Filters",
        "summary": "Summary",
        "events": "Events",
        "countries": "Countries",
        "multi_source": "Multi-source (≥2 independent)",
        "single_source": "Single source",
        "disputed": "Disputed",
        "with_contradictions": "With contradictions",
        "by_category": "By category",
        "by_country": "By country",
        "verification": "Verification status",
        "event_list": "Events",
        "title": "Title",
        "date": "Event date",
        "published": "First published",
        "category": "Category",
        "status": "Verification",
        "score": "Assessment score",
        "sources": "Sources",
        "independent": "independent",
        "copy": "copy / same agency",
        "summary_ai": "AI summary",
        "none": "—",
        "demo": "DEMO DATA",
        "truncated": "The list contains the {n} highest-scored events (total {t}).",
        "active_sources": "Active sources",
        "country_level": "country level",
        "disclaimer_title": "Reading notes",
        "coverage_bias": "Counts reflect the volume of reporting in the collected sources, not how often things happen or how important they are.",
        "score_not_probability": "The assessment score is not a probability; it is the sum of criteria: independent sources, official source, cross-corroboration, reliability and evidence-grounded extraction.",
        "single_source_note": "Single-source events are not corroborated.",
        "ai_generated": "Translated titles and summaries are AI-generated from the source text; summaries with names/numbers absent from the source are rejected automatically.",
        "location_precision": "Locations are country level; no coordinates are invented for events.",
        "verification_status": {
            "unverified": "Unverified",
            "single_source": "Single source",
            "multiple_sources": "Multiple sources",
            "primary_source_supported": "Official source supported",
            "human_reviewed": "Human reviewed",
            "disputed": "Disputed",
            "retracted": "Retracted",
        },
    },
}


# ------------------------------------------------------------------ helpers
def _lang(lang: str | None) -> str:
    return lang if lang in L else "tr"


def safe_url(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    return url.strip() if parts.scheme in ("http", "https") and parts.netloc else None


def cell(value):
    """Neutralise spreadsheet formula injection (=, +, -, @, tab, CR at the start of a text cell)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _name(obj: dict | None, lang: str) -> str:
    if not obj:
        return L[lang]["none"]
    return obj.get(f"name_{lang}") or obj.get("name_en") or obj.get("slug") or obj.get("iso2") or L[lang]["none"]


def _title(e: dict, lang: str) -> str:
    return e.get(f"title_{lang}") or e.get("title") or ""


def _countries(ev: dict, lang: str) -> str:
    names = ", ".join(_name(c, lang) for c in ev["countries"])
    return f"{names} ({L[lang]['country_level']})" if names else L[lang]["none"]


def _ver(v: str, lang: str) -> str:
    return L[lang]["verification_status"].get(v, v)


def _rows(content: dict, lang: str) -> list[dict]:
    """Flat event rows shared by CSV / XLSX."""
    out = []
    for e in content["events"]:
        out.append(
            {
                "id": e["id"],
                L[lang]["title"]: _title(e, lang),
                "original_title": e["title"],
                L[lang]["date"]: e["event_date"] or "",
                L[lang]["published"]: (e["published_at"] or "")[:10],
                L[lang]["category"]: _name(e["category"], lang),
                L[lang]["countries"]: ", ".join(
                    f"{c['iso2']}" + (f" ({c['role']})" if c.get("role") else "") for c in e["countries"]
                ),
                L[lang]["status"]: _ver(e["verification_status"], lang),
                L[lang]["score"]: e["assessment_score"],
                "sources": e["source_count"],
                "independent_sources": e["independent_source_count"],
                "contradictions": e["has_contradictions"],
                "location_precision": e["location_precision"],
                "data_origin": e["data_origin"],
                "source_urls": " ".join(u for u in (safe_url(s["url"]) for s in e["sources"]) if u),
            }
        )
    return out


# ------------------------------------------------------------------ simple formats
def render_json(content: dict, lang: str, title: str) -> bytes:
    return json.dumps({"title": title, "language": lang, **content}, ensure_ascii=False, indent=2).encode("utf-8")


def render_csv(content: dict, lang: str, title: str) -> bytes:
    rows = _rows(content, lang)
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow({k: cell(v) for k, v in r.items()})
    return ("\ufeff" + buf.getvalue()).encode("utf-8")  # BOM so Excel detects UTF-8 (Turkish characters)


def render_geojson(content: dict, lang: str, title: str) -> bytes:
    feats = []
    for c in content["by_country"]:
        if not c.get("label_point"):
            continue
        feats.append(
            {
                "type": "Feature",
                "id": c["iso2"],
                "geometry": {"type": "Point", "coordinates": c["label_point"]},
                "properties": {
                    "iso2": c["iso2"],
                    "name": _name(c, lang),
                    "events": c["events"],
                    "multi_source": c["multi_source"],
                    "location_precision": "country",
                    "note": "Country display point (Natural Earth label point); not an event location.",
                },
            }
        )
    fc = {"type": "FeatureCollection", "name": title, "features": feats, "meta": content["meta"]}
    return json.dumps(fc, ensure_ascii=False).encode("utf-8")


# ------------------------------------------------------------------ HTML
def render_html(content: dict, lang: str, title: str) -> bytes:
    t, m, k = L[lang], content["meta"], content["kpi"]
    e_ = html.escape

    def table(head: list[str], rows: list[list]) -> str:
        th = "".join(f"<th>{e_(str(h))}</th>" for h in head)
        trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
        return f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>"

    parts = [
        "<!DOCTYPE html>",
        f'<html lang="{lang}"><head><meta charset="utf-8">',
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        f"<title>{e_(title)}</title><style>"
        "body{font-family:system-ui,Segoe UI,DejaVu Sans,sans-serif;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#0f172a}"
        "table{border-collapse:collapse;width:100%;margin:.5rem 0 1.5rem;font-size:13px}"
        "th,td{border:1px solid #cbd5e1;padding:4px 6px;text-align:left;vertical-align:top}th{background:#f1f5f9}"
        ".demo{background:#c026d3;color:#fff;padding:2px 6px;border-radius:4px;font-weight:600}"
        ".muted{color:#64748b;font-size:12px}.ev{border-top:1px solid #e2e8f0;padding:.6rem 0}"
        "</style></head><body>",
        f"<h1>{e_(title)}</h1>",
        f'<p class="muted">{e_(t["period"])}: {e_(m["period"]["from"])} – {e_(m["period"]["to"])} · {e_(t["basis"])} · '
        f"{e_(t['generated'])}: {e_(m['generated_at'])} · {e_(t['active_sources'])}: {m['active_sources']}</p>",
    ]
    if m["includes_demo"]:
        parts.append(f'<p><span class="demo">{e_(t["demo"])}</span></p>')
    parts.append(f"<h2>{e_(t['summary'])}</h2>")
    parts.append(
        table(
            [t[x] for x in ("events", "countries", "multi_source", "single_source", "disputed", "with_contradictions")],
            [
                [
                    k["events"],
                    k["countries"],
                    k["multi_source"],
                    k["single_source"],
                    k["disputed"],
                    k["with_contradictions"],
                ]
            ],
        )
    )
    parts.append(f"<h2>{e_(t['by_category'])}</h2>")
    parts.append(
        table([t["category"], t["events"]], [[e_(_name(c, lang)), c["events"]] for c in content["by_category"]])
    )
    parts.append(f"<h2>{e_(t['by_country'])}</h2>")
    parts.append(
        table(
            [t["countries"], t["events"], t["multi_source"]],
            [[e_(_name(c, lang)), c["events"], c["multi_source"]] for c in content["by_country"][:40]],
        )
    )
    parts.append(f"<h2>{e_(t['event_list'])}</h2>")
    if m["truncated"]:
        parts.append(f'<p class="muted">{e_(t["truncated"].format(n=m["events_listed"], t=m["events_total"]))}</p>')
    for ev in content["events"]:
        srcs = []
        for s in ev["sources"]:
            u = safe_url(s["url"])
            label = e_(s["source"] or s["title"] or "?")
            link = f'<a href="{e_(u)}" rel="noopener noreferrer nofollow">{label}</a>' if u else label
            srcs.append(
                f"{link} ({e_((s['published_at'] or '')[:10])}, {e_(t['independent'] if s['independent'] else t['copy'])})"
            )
        summary = ev.get(f"summary_{lang}")
        demo = f' <span class="demo">{e_(t["demo"])}</span>' if ev["data_origin"] == "demo" else ""
        parts.append(
            f'<div class="ev"><strong>{e_(_title(ev, lang))}</strong>{demo}<br>'
            f'<span class="muted">{e_(_name(ev["category"], lang))} · {e_(t["date"])}: {e_(ev["event_date"] or t["none"])} · '
            f"{e_(t['published'])}: {e_((ev['published_at'] or '')[:10])} · {e_(_ver(ev['verification_status'], lang))} · "
            f"{e_(t['score'])}: {ev['assessment_score'] if ev['assessment_score'] is not None else t['none']} · "
            f"{e_(_countries(ev, lang))}</span>"
            + (f"<br><em>{e_(t['summary_ai'])}:</em> {e_(summary)}" if summary else "")
            + f'<br><span class="muted">{e_(t["sources"])}: {"; ".join(srcs)}</span></div>'
        )
    parts.append(
        f"<h2>{e_(t['disclaimer_title'])}</h2><ul>"
        + "".join(f"<li>{e_(t[d])}</li>" for d in content["disclaimers"])
        + "</ul>"
    )
    parts.append("</body></html>")
    return "\n".join(parts).encode("utf-8")


# ------------------------------------------------------------------ XLSX
def render_xlsx(content: dict, lang: str, title: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    t, m, k = L[lang], content["meta"], content["kpi"]
    wb = Workbook()
    ws = wb.active
    ws.title = t["summary"][:31]
    bold = Font(bold=True)
    for r in (
        [title],
        [t["period"], m["period"]["from"], m["period"]["to"], t["basis"]],
        [t["generated"], m["generated_at"]],
        [t["active_sources"], m["active_sources"]],
        [t["demo"] if m["includes_demo"] else ""],
        [],
        *[
            [t[x], k[x]]
            for x in ("events", "countries", "multi_source", "single_source", "disputed", "with_contradictions")
        ],
        [],
        [t["disclaimer_title"]],
        *[[t[d]] for d in content["disclaimers"]],
    ):
        ws.append([cell(v) for v in r])
    ws["A1"].font = Font(bold=True, size=14)

    def sheet(name: str, head: list[str], rows: list[list]):
        s = wb.create_sheet(name[:31])
        s.append(head)
        for c in s[1]:
            c.font = bold
        for r in rows:
            s.append([cell(v) for v in r])
        s.freeze_panes = "A2"

    rows = _rows(content, lang)
    if rows:
        sheet(t["event_list"], list(rows[0].keys()), [list(r.values()) for r in rows])
    sheet(
        t["by_country"],
        ["iso2", t["countries"], t["events"], t["multi_source"]],
        [[c["iso2"], _name(c, lang), c["events"], c["multi_source"]] for c in content["by_country"]],
    )
    sheet(
        t["by_category"], [t["category"], t["events"]], [[_name(c, lang), c["events"]] for c in content["by_category"]]
    )
    src_rows = [
        [
            ev["id"],
            _title(ev, lang),
            s["source"],
            s["title"],
            safe_url(s["url"]) or "",
            (s["published_at"] or "")[:10],
            t["independent"] if s["independent"] else t["copy"],
        ]
        for ev in content["events"]
        for s in ev["sources"]
    ]
    sheet(t["sources"], ["event_id", t["title"], "source", "source_title", "url", t["published"], ""], src_rows)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ DOCX
def render_docx(content: dict, lang: str, title: str) -> bytes:
    from docx import Document
    from docx.shared import Pt

    t, m, k = L[lang], content["meta"], content["kpi"]
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10)
    doc.add_heading(title, 0)
    doc.add_paragraph(
        f"{t['period']}: {m['period']['from']} – {m['period']['to']} · {t['basis']} · {t['generated']}: {m['generated_at']}"
    )
    if m["includes_demo"]:
        doc.add_paragraph().add_run(t["demo"]).bold = True

    def table(head: list[str], rows: list[list]):
        tb = doc.add_table(rows=1, cols=len(head))
        tb.style = "Light Grid Accent 1"
        for i, h in enumerate(head):
            tb.rows[0].cells[i].text = str(h)
        for r in rows:
            cells = tb.add_row().cells
            for i, v in enumerate(r):
                cells[i].text = "" if v is None else str(v)

    doc.add_heading(t["summary"], 1)
    table(
        [t[x] for x in ("events", "countries", "multi_source", "single_source", "disputed", "with_contradictions")],
        [[k["events"], k["countries"], k["multi_source"], k["single_source"], k["disputed"], k["with_contradictions"]]],
    )
    doc.add_heading(t["by_category"], 1)
    table([t["category"], t["events"]], [[_name(c, lang), c["events"]] for c in content["by_category"]])
    doc.add_heading(t["by_country"], 1)
    table(
        [t["countries"], t["events"], t["multi_source"]],
        [[_name(c, lang), c["events"], c["multi_source"]] for c in content["by_country"][:40]],
    )
    doc.add_heading(t["event_list"], 1)
    if m["truncated"]:
        doc.add_paragraph(t["truncated"].format(n=m["events_listed"], t=m["events_total"]))
    for ev in content["events"]:
        p = doc.add_paragraph()
        p.add_run(_title(ev, lang)).bold = True
        if ev["data_origin"] == "demo":
            p.add_run(f"  [{t['demo']}]").bold = True
        doc.add_paragraph(
            f"{_name(ev['category'], lang)} · {t['date']}: {ev['event_date'] or t['none']} · {t['published']}: {(ev['published_at'] or '')[:10]} · "
            f"{_ver(ev['verification_status'], lang)} · {t['score']}: {ev['assessment_score'] if ev['assessment_score'] is not None else t['none']} · "
            f"{_countries(ev, lang)}"
        )
        summary = ev.get(f"summary_{lang}")
        if summary:
            doc.add_paragraph(f"{t['summary_ai']}: {summary}")
        for s in ev["sources"]:
            doc.add_paragraph(
                f"{s['source'] or '?'} — {s['title'] or ''} ({(s['published_at'] or '')[:10]}, {t['independent'] if s['independent'] else t['copy']}) "
                f"{safe_url(s['url']) or ''}",
                style="List Bullet",
            )
    doc.add_heading(t["disclaimer_title"], 1)
    for d in content["disclaimers"]:
        doc.add_paragraph(t[d], style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ PDF
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
)


@lru_cache
def _pdf_font() -> str:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for path in FONT_CANDIDATES:
        if Path(path).exists():
            pdfmetrics.registerFont(TTFont("ReportSans", path))
            bold = Path(path).with_name("DejaVuSans-Bold.ttf")
            if not bold.exists():
                bold = Path(path).with_name("arialbd.ttf")
            pdfmetrics.registerFont(TTFont("ReportSans-Bold", str(bold if bold.exists() else path)))
            return "ReportSans"
    raise RuntimeError("No Unicode TTF font found for PDF reports (install fonts-dejavu-core)")


def render_pdf(content: dict, lang: str, title: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font = _pdf_font()
    t, m, k = L[lang], content["meta"], content["kpi"]
    e_ = html.escape  # reportlab Paragraph parses a mini-markup: escape untrusted text
    st = {
        "h0": ParagraphStyle("h0", fontName=f"{font}-Bold", fontSize=16, leading=20, spaceAfter=6),
        "h1": ParagraphStyle("h1", fontName=f"{font}-Bold", fontSize=12, leading=15, spaceBefore=10, spaceAfter=4),
        "p": ParagraphStyle("p", fontName=font, fontSize=9, leading=12),
        "small": ParagraphStyle("s", fontName=font, fontSize=7.5, leading=10, textColor=colors.HexColor("#475569")),
        "b": ParagraphStyle("b", fontName=f"{font}-Bold", fontSize=9.5, leading=12, spaceBefore=6),
    }

    def table(head: list[str], rows: list[list], widths=None):
        data = [[Paragraph(e_(str(h)), st["small"]) for h in head]] + [
            [Paragraph(e_("" if v is None else str(v)), st["p"]) for v in r] for r in rows
        ]
        tb = Table(data, colWidths=widths, repeatRows=1)
        tb.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        return tb

    flow = [
        Paragraph(e_(title), st["h0"]),
        Paragraph(
            e_(
                f"{t['period']}: {m['period']['from']} – {m['period']['to']} · {t['basis']} · {t['generated']}: {m['generated_at']} · {t['active_sources']}: {m['active_sources']}"
            ),
            st["small"],
        ),
    ]
    if m["includes_demo"]:
        flow.append(Paragraph(f'<font color="#c026d3"><b>{e_(t["demo"])}</b></font>', st["p"]))
    flow += [
        Paragraph(e_(t["summary"]), st["h1"]),
        table(
            [t[x] for x in ("events", "countries", "multi_source", "single_source", "disputed", "with_contradictions")],
            [
                [
                    k["events"],
                    k["countries"],
                    k["multi_source"],
                    k["single_source"],
                    k["disputed"],
                    k["with_contradictions"],
                ]
            ],
        ),
        Paragraph(e_(t["by_category"]), st["h1"]),
        table(
            [t["category"], t["events"]],
            [[_name(c, lang), c["events"]] for c in content["by_category"]],
            [12 * cm, 3 * cm],
        ),
        Paragraph(e_(t["by_country"]), st["h1"]),
        table(
            [t["countries"], t["events"], t["multi_source"]],
            [[_name(c, lang), c["events"], c["multi_source"]] for c in content["by_country"][:30]],
            [9 * cm, 3 * cm, 4 * cm],
        ),
        Paragraph(e_(t["event_list"]), st["h1"]),
    ]
    if m["truncated"]:
        flow.append(Paragraph(e_(t["truncated"].format(n=m["events_listed"], t=m["events_total"])), st["small"]))
    for ev in content["events"]:
        demo = f' <font color="#c026d3">[{e_(t["demo"])}]</font>' if ev["data_origin"] == "demo" else ""
        flow.append(Paragraph(e_(_title(ev, lang)) + demo, st["b"]))
        flow.append(
            Paragraph(
                e_(
                    f"{_name(ev['category'], lang)} · {t['date']}: {ev['event_date'] or t['none']} · {t['published']}: {(ev['published_at'] or '')[:10]} · "
                    f"{_ver(ev['verification_status'], lang)} · {t['score']}: {ev['assessment_score'] if ev['assessment_score'] is not None else t['none']} · "
                    f"{_countries(ev, lang)}"
                ),
                st["small"],
            )
        )
        summary = ev.get(f"summary_{lang}")
        if summary:
            flow.append(Paragraph(f"<i>{e_(t['summary_ai'])}:</i> {e_(summary)}", st["p"]))
        for s in ev["sources"]:
            u = safe_url(s["url"])
            label = e_(
                f"{s['source'] or '?'} ({(s['published_at'] or '')[:10]}, {t['independent'] if s['independent'] else t['copy']})"
            )
            link = f'<link href="{e_(u)}" color="#0369a1">{label}</link>' if u else label
            flow.append(Paragraph("• " + link, st["small"]))
    flow += [Spacer(1, 8), Paragraph(e_(t["disclaimer_title"]), st["h1"])]
    flow += [Paragraph("• " + e_(t[d]), st["p"]) for d in content["disclaimers"]]

    buf = io.BytesIO()
    SimpleDocTemplate(
        buf,
        pagesize=A4,
        title=title,
        leftMargin=1.6 * cm,
        rightMargin=1.6 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
    ).build(flow)
    return buf.getvalue()


RENDERERS: dict[str, Callable[[dict, str, str], bytes]] = {
    "pdf": render_pdf,
    "docx": render_docx,
    "xlsx": render_xlsx,
    "csv": render_csv,
    "json": render_json,
    "geojson": render_geojson,
    "html": render_html,
}


def render(content: dict, fmt: str, lang: str | None, title: str) -> bytes:
    if fmt not in RENDERERS:
        raise ValueError(f"unsupported format {fmt}")
    return RENDERERS[fmt](content, _lang(lang), title)
