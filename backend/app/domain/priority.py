"""Order of the AI queue by country and topic (pure, no framework imports).

This only decides WHICH REPORT IS READ FIRST by the single AI worker. It does not judge relevance, importance of an
event or reliability, and nothing is dropped: low scores wait longer. No model is called; names are matched in the
headline and the first lines of the report, so the result is a guess from wording, not an analysis.

score (0-100) = country weight x where the country is named (headline 1.0, opening 0.7) x topic factor
  country weight = max(weight of the groups it belongs to, automatic weight from recent event counts)
  topic factor   = strategic term (domain/prefilter.py) in the headline 1.0, in the opening 0.75, otherwise 0.4
The topic factor keeps ordinary domestic news of a neighbouring country from filling the front of the queue.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from app.domain.prefilter import fold, matched_term

FACTS_VERSION = 2  # raise when the name lists change: stored facts are then recomputed
LEAD_CHARS = 400
IN_TITLE, IN_LEAD = 1.0, 0.7
TOPIC_TITLE, TOPIC_LEAD, TOPIC_NONE = 1.0, 0.75, 0.4
NO_COUNTRY_WEIGHT = 30.0  # strategic news naming no known country stays above a neighbour's everyday news in the lead

# Word beginnings (regex fragments, written without accents) in Turkish, English, Greek, Bulgarian and Russian: the
# languages of the feeds. Countries not listed here are found by their exact Turkish / English name (other_names).
STEMS: dict[str, str] = {
    "TR": (
        r"turk(?!men|istan)|ankara|erdogan|aselsan|roketsan|baykar|tusas|τουρκ(?!μεν|ισταν)|αγκυρα|ερντογαν|"
        r"турц|турк(?!мен|ест)|турск|анкар|ердоган|эрдоган"
    ),
    "GR": r"greece|greek|athens|yunan|atina(?!\w)|ελλαδ|ελλην|αθηνα|гърц|гръц|атина|грец|греч",
    "CY": r"cypr|kibris|kktc|κυπρ|кипър|кипр",
    "BG": r"bulgar|sofya|βουλγαρ|българ|болгар",
    "GE": r"georgian?(?!\w)|tbilisi|gurcistan|gurcu|tiflis|γεωργια(?!\w)|τιφλιδα|грузи",
    "AM": r"armenia|yerevan|ermeni|erivan|αρμενι|армени|ереван",
    "AZ": r"azerba|azeri|baku(?!\w)|karabag|karabakh|nagorno|αζερμπ|азербай",
    "IR": (
        r"iran|tehran|tahran|hurmuz|hormuz|devrim muhafiz|irgc|hamaney|khamenei|pezeskiyan|pezeshkian|"
        r"ιραν|τεχεραν|иран|техеран"
    ),
    "IQ": r"iraq|baghdad|irak(?!\w{4})|bagdat|erbil|ketaib|ιρακ|βαγδατ|ирак|багдад",
    "SY": r"syria|damascus|suriye|(?:s)am(?='[a-z])|halep|aleppo|συρια|δαμασκ|сири[яийю]|дамаск",
    "US": (
        r"united states|america|washington|pentagon|white house|trump|amerika|beyaz saray|ηπα(?!\w)|αμερικ|"
        r"τραμπ|ουασινγκτον|сащ(?!\w)|сша(?!\w)|америк|тръмп|трамп|вашингтон"
    ),
    "RU": (
        r"russia|moscow|kremlin|putin|rusya|rus(?!\w)|ruslar|moskova|ρωσ(?:ι|ο|ικ)|μοσχα|κρεμλιν|πουτιν|руси|"
        r"росси|русск|российск|москв|кремл|путин"
    ),
    "UA": r"ukrain|kyiv|kiev|zelensk|ukrayna|ουκραν|κιεβ|ζελενσκι|украйн|украин|киев|зеленск",
    "DE": r"german(?!ic)|berlin|alman|γερμαν|βερολιν|герман|берлин",
    "GB": (
        r"united kingdom|britain|british|london|ingiliz|ingiltere|birlesik krallik|londra|βρεταν|λονδιν|"
        r"великобритан|британ|лондон"
    ),
    "FR": r"france|french|paris(?!\w)|macron|fransa|fransiz|γαλλ(?:ια|ικ|ο)|παρισι|μακρον|франци|франц|париж|макрон",
    "IT": r"italy|italian|italya|ιταλ|итал",
    "IL": r"israel|netanyahu|idf(?!\w)|israil|mossad|ισραηλ|νετανιαχου|израел|израил|нетаняху",
    "PS": r"palestin|gaza|west bank|hamas|filistin|gazze|bati seria|παλαιστιν|γαζα|χαμας|палестин|газа(?!\w)|хамас",
    "EG": r"egypt|cairo(?!\w)|misir(?!\w)|kahire|αιγυπτ|καιρο(?!\w)|египет|египт",
    "LY": r"libya|tripoli|trablus|hafter|haftar|λιβυ|χαφταρ|либи[яийю]|либия",
    "SA": r"saudi|riyadh|suudi|riyad|σαουδ|саудит",
    "AE": r"emirat|abu dhabi|dubai|birlesik arap|abu dabi|εμιρατ|ντουμπαι|оае(?!\w)|оаэ(?!\w)|емират|эмират",
    "QA": r"qatar|katar(?!\w{3})|καταρ(?!\w{3})|катар(?!\w{3})",
    "PK": r"pakistan|islamabad|πακισταν|пакистан",
    "CN": r"china|chinese|beijing|cin(?=')|cin(?!\w)|cinli|pekin|κινα(?!\w)|κινας|κινεζ|πεκιν|китай|китае|пекин",
    "LB": r"leban|beirut|hezbollah|lubnan|beyrut|hizbullah|λιβαν|βηρυτ|χεζμπολα|ливан|хизбул|хезбол",
    "YE": r"yemen|houthi|husi(?:ler\w*)?(?!\w)|υεμεν|χουθι|йемен|хуси",
    "JO": r"jordan(?:ian)?(?!\w)|amman(?!\w)|urdun|ιορδανι|йордани|иордани",
    "IN": r"india(?!n ocean|na)|new delhi|hindistan|ινδια(?!\w)|индия|индии",
    "JP": r"japan|tokyo|japon|ιαπων|япони",
    "KP": r"north korea|pyongyang|kuzey kore|βορεια κορεα|северна корея|кндр",
    "KR": r"south korea|seoul|guney kore|seul(?!\w)|νοτια κορεα|южна корея|южная корея",
    "TW": r"taiwan|tayvan|ταιβαν|тайван",
    "PL": r"poland|polish|warsaw|polonya|πολωνι|полша|польш",
    "RO": r"romania|bucharest|romanya|ρουμανι|румъни|румыни",
    "RS": r"serbia|belgrade|sirbistan|sirp|belgrad|σερβι|сърби|серби",
    "XK": r"kosov|κοσοβ|κοσσυφοπεδι|косов",
    "AL": r"albania|tirana|arnavut|αλβανι|албани",
    "MK": r"north macedonia|kuzey makedonya|βορεια μακεδονι|северна македония",
    "BA": r"bosnia|bosna|sarajevo|saraybosna|βοσνι|босн",
}
# Abbreviations that are ordinary words in lower case: matched in capitals only.
CAPS: dict[str, str] = {"US": r"US|USA|ABD|U\.S", "GB": r"UK", "AE": r"UAE|BAE", "TR": r"TSK|MSB|TCG"}
AMBIGUOUS_NAMES = {"mali", "chad", "jersey", "guinea", "togo", "benin", "cuba libre", "nauru", "cook islands", "oman"}

_STEM_RE = re.compile(r"(?<!\w)(?:" + "|".join(f"(?P<{k}>{v})" for k, v in STEMS.items()) + ")")
_CAPS_RE = re.compile(r"\b(?:" + "|".join(f"(?P<{k}>{v})" for k, v in CAPS.items()) + r")\b")


class CountryMatcher:
    def __init__(self, names: Iterable[tuple[str, str]] = ()):
        """names: (iso2, name) of every country; only those without a STEMS entry are used."""
        self._names = {
            fold(n): iso for iso, n in names if iso not in STEMS and len(n) >= 4 and fold(n) not in AMBIGUOUS_NAMES
        }
        alts = "|".join(re.escape(n) for n in sorted(self._names, key=len, reverse=True))
        self._re = re.compile(rf"(?<!\w)(?:{alts})(?!\w)") if alts else None

    def find(self, text: str) -> set[str]:
        f = fold(text)
        out = {m.lastgroup for m in _STEM_RE.finditer(f)} | {m.lastgroup for m in _CAPS_RE.finditer(text)}
        if self._re:
            out |= {self._names[m.group(0)] for m in self._re.finditer(f)}
        return {x for x in out if x}


def facts(title: str | None, body: str, matcher: CountryMatcher) -> dict:
    """What the wording says, independent of the configuration: {v, c: {iso2: where}, t: topic factor}."""
    title, lead = title or "", body[:LEAD_CHARS]
    countries = dict.fromkeys(sorted(matcher.find(lead)), IN_LEAD)
    countries |= dict.fromkeys(sorted(matcher.find(title)), IN_TITLE)
    topic = TOPIC_TITLE if matched_term(title) else TOPIC_LEAD if matched_term(lead) else TOPIC_NONE
    return {"v": FACTS_VERSION, "c": countries, "t": topic}


@dataclass(frozen=True)
class Score:
    value: float
    country: str | None
    group: str | None  # key of the group that gave the weight; "impact" = automatic; None = no known country


def impact_weights(events: Mapping[str, int], cap: float) -> dict[str, float]:
    """Automatic weight from how often a country occurs in recent events (logarithmic, the most frequent = cap)."""
    top = max(events.values(), default=0)
    if cap <= 0 or top <= 0:
        return {}
    return {k: round(cap * math.log1p(n) / math.log1p(top), 1) for k, n in events.items() if n > 0}


def country_weights(groups: Iterable[tuple[str, float, Iterable[str]]], impact: Mapping[str, float]) -> dict:
    """{iso2: (weight, group key)}; the highest weight wins when a country is in several groups."""
    out: dict[str, tuple[float, str]] = {k: (w, "impact") for k, w in impact.items()}
    for key, weight, members in groups:
        for iso in members:
            if iso not in out or weight >= out[iso][0]:
                out[iso] = (float(weight), key)
    return out


def score(f: Mapping, weights: Mapping[str, tuple[float, str]]) -> Score:
    best = Score(NO_COUNTRY_WEIGHT * f["t"], None, None)
    for iso, where in f["c"].items():
        w, key = weights.get(iso, (0.0, None))
        v = w * where * f["t"]
        if v > best.value:
            best = Score(v, iso, key)
    return Score(round(best.value, 1), best.country, best.group)
