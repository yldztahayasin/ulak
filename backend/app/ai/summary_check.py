"""Heuristic guard against facts introduced by the model in generated text (titles / summaries).

Summaries are free text, so they cannot be span-grounded like claims. Instead we reject a summary when it
contains numbers or proper names that do not occur in the source (plus localized names of countries that
were grounded). This catches the most damaging hallucinations (invented roles, figures, actors).
"""

from __future__ import annotations

import re
import unicodedata

_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_PROPER = re.compile(r"(?<![\w'’])([A-ZÇĞİÖŞÜ][\w'’\-]*(?:\s+[A-ZÇĞİÖŞÜ][\w'’\-]*)*)")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_ARABIC_HEBREW = re.compile(r"[\u0590-\u06ff]")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")

# Function words / generic nouns that are capitalized in titles or at sentence start, not entities
_COMMON = set(
    """
a about above across after against all also amid among an and any are as at be been before being below between
both but by can could did do does during each either first for from had has have he her his how if in into is
it its last more most new next no not now of off on once one only or other our out over per same she should since
so some such than that the their them then there these they this those through to too under until up upon us was
we were what when where which while who why will with within without would you
according meanwhile following officials official senators senator army navy air force forces ministry minister
president government parliament agency report reports says said say new first second third week weekend year
years month day days amid announces announced announce launches launched launch signs signed sign plans planned
expected expects warned warns warning debate deal deals talks visit visits meeting meets attack attacks killed
""".split()
)


def _fold(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold()


def _canonical(n: str) -> str:
    """Separators differ by language (1,200 = 1.200; 3.6 = 3,6) but a decimal must never equal a whole number:
    "3,6 months" was accepted for a source saying "36 months"."""
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", n):
        return re.sub(r"[.,]", "", n)
    whole, sep, frac = re.sub(r"[.,](?=.*[.,])", "", n).replace(",", ".").partition(".")
    frac = frac.rstrip("0")
    return f"{whole}.{frac}" if sep and frac else whole


def _numbers(s: str) -> set[str]:
    return {_canonical(n) for n in _NUM.findall(s)}


_SENTENCE = re.compile(r"(?<=[.!?…])\s+(?=[^\W\d_a-zçğıöşü]|[\"“‘«])")


def _grams(sentence: str, n: int) -> list[tuple[str, ...]]:
    w = re.findall(r"\w+", _fold(sentence))
    return [tuple(w[i : i + n]) for i in range(len(w) - n + 1)]


def tidy_summary(text: str | None, cap: int | None = None) -> str | None:
    """Small models loop in translations and stop mid-sentence at the length cap. Keep each statement once, drop
    sentences that repeat themselves, and drop a last sentence cut off at `cap`. Nothing is rewritten."""
    if not text:
        return text
    sentences = _SENTENCE.split(text.strip())
    if cap and len(text) >= cap - 2 and len(sentences) > 1 and not re.search(r"[.!?…][\"”’»)]*$", text.strip()):
        sentences.pop()
    kept: list[str] = []
    seen: set[tuple[str, ...]] = set()
    for s in sentences:
        grams = _grams(s, 4)
        if len(set(grams)) < len(grams):  # the same four words twice within one sentence
            continue
        if grams and sum(g in seen for g in grams) / len(grams) > 0.6:
            continue
        if not grams and s in kept:
            continue
        seen.update(grams)
        kept.append(s)
    return " ".join(kept) or None


def unsupported_numbers(generated: str, source: str) -> list[str]:
    src = _numbers(source)
    return sorted(n for n in _numbers(generated) if n not in src)


def unsupported_names(generated: str, source: str, allowed: list[str]) -> list[str]:
    src = _fold(source)
    allow = {_fold(a) for a in allowed}
    bad = []
    for m in _PROPER.finditer(generated):
        phrase = m.group(1)
        words = [w for w in re.split(r"\s+", phrase) if _fold(w) not in _COMMON]
        for w in words:
            fw = _fold(w).strip("'’-")
            if len(fw) < 3 or fw in src or fw in allow:
                continue
            if any(fw.startswith(a) or a.startswith(fw) for a in allow if len(a) >= 4):
                continue
            stem = fw[:5] if len(fw) > 5 else fw[:4]
            if re.search(rf"(?<!\w){re.escape(stem)}", src):  # inflected form of a source word
                continue
            bad.append(w)
    return sorted(set(bad))


def foreign_script(generated: str, source: str, target_lang: str) -> bool:
    """Target-language text should not contain scripts absent from both the source and the target language."""
    for pattern in (_CJK, _ARABIC_HEBREW, _CYRILLIC):
        if pattern.search(generated) and not pattern.search(source):
            return True
    return False


def check_english(text: str | None, source: str, allowed: list[str]) -> list[str]:
    if not text:
        return []
    problems = [f"number not in source: {n}" for n in unsupported_numbers(text, source)]
    problems += [f"name not in source: {n}" for n in unsupported_names(text, source, allowed)]
    if foreign_script(text, source, "en"):
        problems.append("foreign script")
    return problems


def check_translation(text: str | None, source: str, target_lang: str) -> list[str]:
    if not text:
        return []
    problems = [f"number not in source: {n}" for n in unsupported_numbers(text, source)]
    if foreign_script(text, source, target_lang):
        problems.append("foreign script")
    return problems
