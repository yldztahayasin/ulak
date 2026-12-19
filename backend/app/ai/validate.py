"""Turns a raw LLM Extraction into grounded, normalized facts. Anything not supported by a verbatim quote,
or not resolvable to known reference data, is dropped and listed in `unsupported`."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime

from app.ai.grounding import Grounder, date_parts_in_quote
from app.ai.schemas import Extraction

# Common English/Turkish variants and demonyms that CLDR names do not cover (quote may say "Turkish", "U.S.")
EXTRA_ALIASES: dict[str, list[str]] = {
    "TR": ["turkey", "turkish", "türk", "turkiye", "ankara"],
    "US": ["united states of america", "usa", "u.s.", "u.s.a.", "america", "american", "abd", "washington"],
    "GB": ["uk", "u.k.", "britain", "great britain", "british", "england", "ingiltere", "birleşik krallık"],
    "RU": ["russian", "russian federation", "rus", "rusya", "moscow", "kremlin"],
    "CN": ["chinese", "prc", "people's republic of china", "çin", "beijing"],
    "UA": ["ukrainian", "ukrayna", "kyiv", "kiev"],
    "IT": ["italian", "italya", "rome"],
    "FR": ["french", "fransa", "paris"],
    "DE": ["german", "almanya", "berlin"],
    "IL": ["israeli", "israil"],
    "IR": ["iranian", "islamic republic of iran", "tehran"],
    "SY": ["syrian", "suriye", "damascus"],
    "KR": ["south korean", "republic of korea", "rok", "güney kore", "seoul"],
    "KP": ["north korean", "dprk", "kuzey kore", "pyongyang"],
    "JP": ["japanese", "japonya", "tokyo"],
    "IN": ["indian", "hindistan", "new delhi"],
    "PK": ["pakistani"],
    "GR": ["greek", "yunanistan", "athens"],
    "PL": ["polish", "polonya", "warsaw"],
    "AZ": ["azerbaijani", "azerbaycan", "baku"],
    "SA": ["saudi", "saudi arabia", "suudi arabistan", "riyadh"],
    "AE": ["uae", "emirati", "birleşik arap emirlikleri", "bae"],
    "QA": ["qatari", "katar"],
    "EG": ["egyptian", "mısır", "cairo"],
    "ES": ["spanish", "ispanya", "madrid"],
    "NL": ["dutch", "netherlands", "holland", "hollanda"],
    "CZ": ["czech republic", "czech"],
    "CI": ["ivory coast"],
    "TW": ["taiwanese", "taipei"],
    "VN": ["vietnamese"],
    "PH": ["philippine", "filipino", "manila"],
    "AU": ["australian", "avustralya", "canberra"],
    "CA": ["canadian", "kanada", "ottawa"],
    "SE": ["swedish", "isveç"],
    "FI": ["finnish", "finlandiya"],
    "NO": ["norwegian", "norveç"],
    "HU": ["hungarian", "macaristan"],
    "RO": ["romanian", "romanya"],
    "BG": ["bulgarian", "bulgaristan"],
    "IQ": ["iraqi", "irak", "baghdad"],
    "LB": ["lebanese", "lübnan"],
    "PS": ["palestine", "palestinian", "filistin", "gaza", "gazze", "west bank"],
    "YE": ["yemeni"],
    "LY": ["libyan", "libya"],
    "SD": ["sudanese"],
    "VE": ["venezuelan"],
    "BR": ["brazilian", "brezilya"],
    "MX": ["mexican", "meksika"],
    "NP": ["nepalese", "nepali", "nepalli"],
    "NG": ["nigerian", "nijerya"],
    "AM": ["armenian", "ermenistan"],
    "GE": ["georgian", "gürcistan", "tbilisi"],
    "AF": ["afghan", "afganistan", "kabul"],
    "ET": ["ethiopian", "etiyopya"],
    "SO": ["somali", "somalia"],
    "ML": ["malian"],
    "MM": ["burmese", "myanmar"],
    "BY": ["belarusian", "belarus", "minsk"],
    "MD": ["moldovan", "moldova"],
    "RS": ["serbian", "sırbistan"],
    "CY": ["cypriot", "kıbrıs"],
}


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold().strip()


class CountryIndex:
    def __init__(self, rows: list[tuple[str, str, str, list[str] | None]]):
        """rows: (iso2, name_tr, name_en, aliases)"""
        self.names: dict[str, list[str]] = {}
        self.lookup: dict[str, str] = {}
        for iso2, tr, en, aliases in rows:
            names = [tr, en, *(aliases or []), *EXTRA_ALIASES.get(iso2, [])]
            self.names[iso2] = names
            for n in names:
                self.lookup.setdefault(_norm(n), iso2)

    def resolve(self, name: str | None, iso2: str | None) -> str | None:
        by_name = self.lookup.get(_norm(name)) if name else None
        if by_name:
            return by_name  # the written name wins over the model's code guess
        if iso2 and iso2 in self.names:
            return iso2
        return None

    def exists(self, iso2: str | None) -> bool:
        return bool(iso2) and iso2 in self.names


@dataclass
class GroundedCountry:
    iso2: str
    role: str | None
    quote: str
    span: tuple[int, int]


@dataclass
class GroundedOrg:
    name: str
    acronym: str | None
    org_type: str | None
    country_iso2: str | None
    quote: str
    span: tuple[int, int]


@dataclass
class GroundedLocation:
    name: str
    country_iso2: str | None
    quote: str
    span: tuple[int, int]
    role: str | None = None


@dataclass
class GroundedDate:
    value: date
    precision: str  # day | month | year
    year_inferred_from_publication: bool
    quote: str
    span: tuple[int, int]


@dataclass
class GroundedClaim:
    claim_type: str
    text: str
    quote: str
    span: tuple[int, int]


@dataclass
class GroundedResult:
    countries: list[GroundedCountry] = field(default_factory=list)
    organizations: list[GroundedOrg] = field(default_factory=list)
    locations: list[GroundedLocation] = field(default_factory=list)
    event_date: GroundedDate | None = None
    claims: list[GroundedClaim] = field(default_factory=list)
    category_id: int | None = None
    subcategory_id: int | None = None
    unsupported: list[dict] = field(default_factory=list)
    total_items: int = 0
    grounded_items: int = 0

    @property
    def extraction_score(self) -> float | None:
        """Share of model-proposed facts that survived grounding (0-100). Quality signal, not truth."""
        if self.total_items == 0:
            return None
        return round(100.0 * self.grounded_items / self.total_items, 2)


def ground_extraction(
    x: Extraction,
    clean_text: str,
    countries: CountryIndex,
    taxonomy: dict[str, tuple[int, dict[str, int]]],  # slug -> (category_id, {sub_slug: sub_id})
    published_at: datetime | None,
) -> GroundedResult:
    g = Grounder(clean_text)
    out = GroundedResult()

    def reject(kind: str, value, reason: str) -> None:
        out.unsupported.append({"field": kind, "value": value, "reason": reason})

    seen_iso: set[str] = set()
    for c in x.countries:
        out.total_items += 1
        iso2 = countries.resolve(c.name, c.iso2)
        if iso2 is None:
            reject("country", c.name, "unknown country")
            continue
        span = g.supports(c.evidence, c.name, *countries.names[iso2])
        if span is None:
            reject("country", c.name, "evidence not found or does not mention country")
            continue
        out.grounded_items += 1
        if iso2 not in seen_iso:
            seen_iso.add(iso2)
            out.countries.append(GroundedCountry(iso2, c.role, clean_text[span[0] : span[1]], span))

    for o in x.organizations:
        out.total_items += 1
        span = g.supports(o.evidence, o.name, o.acronym)
        if span is None:
            reject("organization", o.name, "evidence not found or does not mention organization")
            continue
        out.grounded_items += 1
        cc = o.country_iso2.upper() if o.country_iso2 and countries.exists(o.country_iso2.upper()) else None
        out.organizations.append(GroundedOrg(o.name, o.acronym, o.org_type, cc, clean_text[span[0] : span[1]], span))

    for loc in x.locations:
        out.total_items += 1
        span = g.supports(loc.evidence, loc.name)
        if span is None:
            reject("location", loc.name, "evidence not found or does not mention place")
            continue
        out.grounded_items += 1
        cc = loc.country_iso2.upper() if loc.country_iso2 and countries.exists(loc.country_iso2.upper()) else None
        out.locations.append(GroundedLocation(loc.name, cc, clean_text[span[0] : span[1]], span, loc.role))

    if x.event_date is not None:
        d = x.event_date
        out.total_items += 1
        span = g.find(d.evidence)
        parts = date_parts_in_quote(d.evidence, d.year, d.month, d.day) if span else None
        result = None
        if parts:
            year, inferred = (d.year, False) if parts["year"] else (None, False)
            if year is None and parts["month"] and published_at is not None:
                year, inferred = published_at.year, True
            if year is not None:
                month = d.month if parts["month"] else None
                day = d.day if (month and parts["day"]) else None
                try:
                    value = date(year, month or 1, day or 1)
                    precision = "day" if day else ("month" if month else "year")
                    result = GroundedDate(value, precision, inferred, clean_text[span[0] : span[1]], span)
                except ValueError:
                    result = None
        if result is None:
            reject("event_date", d.model_dump(), "date not literally stated in evidence")
        else:
            out.grounded_items += 1
            out.event_date = result

    for cl in x.claims:
        out.total_items += 1
        span = g.find(cl.evidence)
        if span is None:
            reject("claim", cl.text, "evidence not found in document")
            continue
        out.grounded_items += 1
        out.claims.append(GroundedClaim(cl.claim_type, cl.text, clean_text[span[0] : span[1]], span))

    cat_slug, sub_slug = x.category, x.subcategory
    if sub_slug and "." in sub_slug:  # qualified "<category>.<subcategory>"
        sub_cat, sub_slug = sub_slug.split(".", 1)
        if cat_slug is None:
            cat_slug = sub_cat
        elif sub_cat != cat_slug:
            reject("subcategory", x.subcategory, "subcategory belongs to a different category")
            sub_slug = None
    if cat_slug:
        entry = taxonomy.get(cat_slug)
        if entry is None:
            reject("category", cat_slug, "not an active category")
        else:
            out.category_id = entry[0]
            if sub_slug:
                sub_id = entry[1].get(sub_slug)
                if sub_id is None:
                    reject("subcategory", sub_slug, "not a subcategory of the category")
                out.subcategory_id = sub_id
    return out
