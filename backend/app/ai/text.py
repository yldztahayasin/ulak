"""HTML -> plain text and language detection. Pure functions, no network."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

from langdetect import DetectorFactory, LangDetectException, detect_langs

DetectorFactory.seed = 0  # deterministic

SUPPORTED_LANGUAGES = {"tr", "en", "ru", "ar", "zh", "fr", "de", "es", "fa", "uk", "he", "el", "it", "ja", "ko"}
_BLOCK = {
    "p",
    "div",
    "br",
    "li",
    "ul",
    "ol",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "table",
    "blockquote",
    "section",
}
_SKIP = {"script", "style", "noscript", "iframe", "svg", "object", "embed", "form", "button", "template"}


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self._skip += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP and self._skip:
            self._skip -= 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


class _MainExtractor(_Extractor):
    """Text of <main> (or <article>) without navigation, page header and footer."""

    _CHROME = {"nav", "footer", "aside", "header"}

    def __init__(self, region: str) -> None:
        super().__init__()
        self.region, self._in, self._chrome = region, 0, 0

    def handle_starttag(self, tag, attrs):
        if tag == self.region:
            self._in += 1
            self.parts.append("\n")
        elif self._in and tag in self._CHROME:
            self._chrome += 1
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag == self.region and self._in:
            self._in -= 1
            self._chrome = 0  # an unclosed <header> must not swallow the rest of the page
        elif self._in and tag in self._CHROME and self._chrome:
            self._chrome -= 1

    def handle_data(self, data):
        if self._in and not self._chrome:
            super().handle_data(data)


MIN_MAIN_CHARS = 200


def page_text(value: str) -> str:
    """Article text of a whole web page. Without a usable <main>/<article>: everything, as html_to_text does."""
    for region in ("main", "article"):
        ex = _MainExtractor(region)
        ex.feed(value)
        ex.close()
        text = _squeeze("".join(ex.parts))
        if len(text) >= MIN_MAIN_CHARS:
            return text
    return html_to_text(value)


def _squeeze(value: str) -> str:
    value = re.sub(r"[ \t\r\f\v]+", " ", value.replace("\xa0", " "))
    return re.sub(r"\s*\n\s*", "\n", value).strip()


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    if "<" in value and ">" in value:
        ex = _Extractor()
        ex.feed(value)
        ex.close()
        value = "".join(ex.parts)
    return _squeeze(html.unescape(value))


def build_clean_text(title: str | None, body: str | None) -> str:
    """Title + body as one text. Evidence spans index into exactly this string."""
    t, b = html_to_text(title), html_to_text(body)
    if b and t and b.startswith(t):
        return b
    return "\n\n".join(p for p in (t, b) if p)


def normalize_lang(code: str | None) -> str | None:
    if not code:
        return None
    code = code.strip().lower().replace("_", "-").split("-")[0]
    return {"iw": "he", "zh": "zh"}.get(code, code) or None


def detect_language(text: str, hint: str | None = None) -> tuple[str | None, float | None]:
    """Detector result wins when confident; otherwise the feed's declared language."""
    hint = normalize_lang(hint)
    sample = text[:3000]
    if len(sample) >= 20:
        try:
            best = detect_langs(sample)[0]
            lang = normalize_lang("zh" if best.lang.startswith("zh") else best.lang)
            if best.prob >= 0.80 or not hint:
                return lang, round(best.prob, 3)
        except LangDetectException:
            pass
    return hint, None
