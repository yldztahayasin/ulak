"""Place-name → gazetteer decision (pure; no framework, no I/O).

(TR) Yer adını gazetedeki (GeoNames / geoBoundaries) bir kayda bağlar. Koordinat yalnız gazeteden gelir,
tahmin edilmez; birden çok yer uyuyorsa ülke düzeyinde kalır. Rol sınırları aşağıda (force_position saklanmaz,
reported_origin en fazla il).

The model extracts place NAMES with a verbatim quote; this module decides which gazetteer entry (GeoNames
populated place or geoBoundaries admin area) a name refers to — or that it cannot be decided. Rules:

- Coordinates only ever come from a gazetteer entry. Nothing is interpolated or guessed.
- Ambiguity is not resolved by luck: if several distinct places fit and nothing in the text separates them,
  the location stays unresolved (country level).
- The location's ROLE limits what is stored (see CLAUDE.md "Kesin sınırlar"):
    * force_position  -> never stored (positions of units/vehicles/ships/air defence, launch/firing points)
    * reported_origin -> a claim: country / admin1 only, never coordinates
    * event_site / mentioned -> full gazetteer precision (populated place point or admin area)
  Recent conflict events are additionally capped when served (api layer), not here.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field

from app.domain.enums import LocationPrecision, LocationRole

# Turkish dotless/dotted i and a few letters NFKD does not decompose to ASCII.
_TRANSLIT = str.maketrans(
    {
        "ı": "i",
        "İ": "i",
        "ß": "ss",
        "ø": "o",
        "Ø": "o",
        "æ": "ae",
        "Æ": "ae",
        "đ": "d",
        "Đ": "d",
        "ł": "l",
        "Ł": "l",
        "ħ": "h",
    }
)

DIRECTIONS = {
    # en
    "north",
    "northern",
    "south",
    "southern",
    "east",
    "eastern",
    "west",
    "western",
    "central",
    "northeast",
    "northeastern",
    "northwest",
    "northwestern",
    "southeast",
    "southeastern",
    "southwest",
    "southwestern",
    "upper",
    "lower",
    "outskirts",
    # tr
    "kuzey",
    "guney",
    "dogu",
    "bati",
    "orta",
    "kuzeydogu",
    "kuzeybati",
    "guneydogu",
    "guneybati",
    "kuzeyi",
    "guneyi",
    "dogusu",
    "batisi",
}
ADMIN_TERMS = {
    "province",
    "region",
    "district",
    "governorate",
    "oblast",
    "county",
    "state",
    "prefecture",
    "department",
    "municipality",
    "canton",
    "voivodeship",
    "raion",
    "rayon",
    "emirate",
    "territory",
    "wilaya",
    "krai",
    "ili",
    "il",
    "ilcesi",
    "ilce",
    "bolgesi",
    "bolge",
    "valiligi",
    "belediyesi",
    "eyaleti",
    "vilayeti",
}
# Below city level: a gazetteer of populated places cannot place these; never pretend it can.
SUBLOCAL_TERMS = {
    "mahallesi",
    "mahalle",
    "sokak",
    "caddesi",
    "koyu",
    "mevkii",
    "neighbourhood",
    "neighborhood",
    "street",
    "village",
    "slum",
    "camp",
    "base",
    "airbase",
    "air",
    "port",
    "harbour",
    "harbor",
    "airport",
    "bridge",
}
PREFIX_ARTICLES = {"the", "city", "town", "of", "occupied"}
# Named military installations ("Fort Irwin", "Camp Lejeune", "Incirlik ussu"). GeoNames lists some as populated
# places, but a facility coordinate is never stored (CLAUDE.md): such names resolve to their district at most.
# Cities that merely start with "Fort" (Fort Worth) are capped too: the safe side.
FACILITY_PREFIXES = ("fort ", "camp ", "joint base ", "naval station ", "naval base ", "air force base ", "garrison ")
FACILITY_SUFFIXES = (" ussu", " us", " kislasi", " garnizonu", " barracks", " garrison", " cantonment")
# Generic geography, not a place name: "the Gulf", "the border", "the Sea". Never matched against the gazetteer
# (a US county called "Gulf" is not what a report means).
GENERIC = {
    "gulf",
    "sea",
    "ocean",
    "strait",
    "straits",
    "bay",
    "coast",
    "coastline",
    "border",
    "borders",
    "frontier",
    "front",
    "frontline",
    "river",
    "lake",
    "mountains",
    "desert",
    "peninsula",
    "island",
    "islands",
    "region",
    "capital",
    "city",
    # generic scene words (vision model / headlines): never a place name on their own
    "airport",
    "port",
    "harbour",
    "harbor",
    "station",
    "train station",
    "railway station",
    "town",
    "village",
    "downtown",
    "city center",
    "street",
    "square",
    "building",
    "bridge",
    "highway",
    "market",
    "hospital",
    "school",
    "camp",
    "refugee camp",
    "havalimani",
    "liman",
    "istasyon",
    "sehir",
    "koy",
    "countryside",
    "middle east",
    "near east",
    "far east",
    "europe",
    "asia",
    "africa",
    "americas",
    "west",
    "east",
    "north",
    "south",
    "korfez",
    "deniz",
    "sinir",
    "cephe",
    "bolge",
    "baskent",
}

# feature codes of GeoNames populated places, most important first
FEATURE_RANK = {"PPLC": 0, "PPLA": 1, "PPLG": 1, "PPLA2": 2, "PPLA3": 3, "PPLA4": 4, "PPL": 5}

SAME_PLACE_KM = 30.0  # duplicates of one place (e.g. PPL + PPLA entries) are this close
DOMINANCE_RATIO = 10.0  # the most populous candidate wins only if it is at least this many times larger
MIN_DOMINANT_POPULATION = 50_000


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).translate(_TRANSLIT)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = s.casefold()
    s = re.sub(r"[’'`´ʼ]", "", s)  # al-Quds / Kur'an -> one token
    s = re.sub(r"[^\w]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass(frozen=True)
class ParsedName:
    raw: str
    key: str  # normalized core name used for lookup
    qualifiers: tuple[str, ...] = ()  # normalized ", Virginia" / ", Türkiye" parts
    directional: bool = False  # "southern Syria" -> an area around, never a point
    admin_hint: bool = False  # "Van province" -> prefer the admin area
    sublocal: bool = False  # "Yavansu Mahallesi", "Kibera slum" -> below what the gazetteer can place
    facility: bool = False  # named military installation -> district at most, never a point


def parse_name(raw: str) -> ParsedName:
    parts = [p for p in (norm(x) for x in re.split(r"[,(/]", raw)) if p]
    if not parts:
        return ParsedName(raw, "")
    if parts[0] in GENERIC or parts[0].removeprefix("the ") in GENERIC:
        return ParsedName(raw, parts[0].removeprefix("the "), tuple(parts[1:]))
    facility = parts[0].startswith(FACILITY_PREFIXES) or parts[0].endswith(FACILITY_SUFFIXES)
    words = parts[0].split()
    directional = admin_hint = sublocal = False
    while words and (words[0] in DIRECTIONS or words[0] in PREFIX_ARTICLES):
        directional |= words[0] in DIRECTIONS
        words = words[1:]
    while words and words[-1] in DIRECTIONS:  # "Suriye'nin kuzeyi"
        directional = True
        words = words[:-1]
    while len(words) > 1 and (words[-1] in ADMIN_TERMS or words[-1] in SUBLOCAL_TERMS):
        admin_hint |= words[-1] in ADMIN_TERMS
        sublocal |= words[-1] in SUBLOCAL_TERMS
        words = words[:-1]
    if len(words) > 1 and words[0] in ("province", "region", "district", "governorate") and words[1] == "of":
        admin_hint, words = True, words[2:]
    # Turkish genitive "Suriyenin" (apostrophe already removed) is left as is: it will simply not match.
    return ParsedName(raw, " ".join(words), tuple(parts[1:]), directional, admin_hint, sublocal, facility)


@dataclass(frozen=True)
class Candidate:
    kind: str  # "place" | "admin1" | "admin2"
    ref: str  # geonameid / geoBoundaries shapeID
    name: str
    country_iso2: str | None
    lat: float | None = None
    lon: float | None = None
    population: int = 0
    feature_code: str | None = None
    admin1_id: int | None = None
    admin2_id: int | None = None
    admin_names: tuple[str, ...] = ()  # normalized names of the containing admin areas (for qualifiers)


@dataclass
class Decision:
    status: str  # resolved | ambiguous | not_found | country_only | sublocal | dropped
    precision: LocationPrecision
    candidate: Candidate | None = None
    keep_point: bool = False  # store the gazetteer coordinate
    reason: str = ""
    alternatives: list[str] = field(default_factory=list)


def _km(a: Candidate, b: Candidate) -> float:
    if None in (a.lat, a.lon, b.lat, b.lon):
        return math.inf
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def _rank(c: Candidate) -> tuple:
    return (FEATURE_RANK.get(c.feature_code or "", 9), -c.population)


def _pick_place(cands: list[Candidate]) -> tuple[Candidate | None, str, list[Candidate]]:
    """One populated place, or None when several distinct places fit equally well."""
    top = min(cands, key=_rank)
    if all(_km(c, top) <= SAME_PLACE_KM for c in cands):
        return top, "unique" if len(cands) == 1 else "same place", []
    best = max(cands, key=lambda c: c.population)
    rivals = [c for c in cands if _km(c, best) > SAME_PLACE_KM]
    runner_up = max((c.population for c in rivals), default=0)
    if best.population >= MIN_DOMINANT_POPULATION and best.population >= DOMINANCE_RATIO * max(runner_up, 1):
        return best, f"population {best.population:,} vs {runner_up:,}", []
    return None, "several places with this name", [best, *rivals]


# Disputed territory: sources (and the model) name either side; the gazetteer files it under one code.
COMPATIBLE_COUNTRIES = {"IL": {"PS"}, "PS": {"IL"}}


def _same_country(hint: str | None, c: Candidate) -> bool:
    if not hint:
        return True
    if c.country_iso2 is None:
        return c.kind != "place"  # geoBoundaries disputed areas carry no ISO code ("West Bank")
    return c.country_iso2 == hint or c.country_iso2 in COMPATIBLE_COUNTRIES.get(hint, set())


def _qualifies(qualifiers: tuple[str, ...], admin_names: tuple[str, ...]) -> bool:
    """Every qualifier names a containing area (country / province / district); token subset, so "d c" matches
    "washington d c" and "south carolina" matches "south carolina"."""
    areas = [set(a.split()) for a in admin_names]
    return all(any(set(q.split()) <= a for a in areas) for q in qualifiers)


def decide(
    parsed: ParsedName,
    candidates: list[Candidate],
    *,
    country_hint: str | None,
    is_country_name: bool,
    role: LocationRole | None,
) -> Decision:
    if role == LocationRole.FORCE_POSITION:
        return Decision("dropped", LocationPrecision.UNKNOWN, reason="position of forces is never stored")
    if is_country_name:
        return Decision("country_only", LocationPrecision.COUNTRY, reason="country name")
    if not parsed.key or parsed.key in GENERIC:
        why = "generic geographic term, not a place name" if parsed.key else ""
        return Decision(
            "not_found", LocationPrecision.COUNTRY if country_hint else LocationPrecision.UNKNOWN, reason=why
        )
    if parsed.sublocal:
        return Decision(
            "sublocal",
            LocationPrecision.COUNTRY if country_hint else LocationPrecision.UNKNOWN,
            reason="below city level (neighbourhood, village, facility): not in the gazetteer",
        )

    pool = [c for c in candidates if _same_country(country_hint, c)]
    if not pool:
        fallback = LocationPrecision.COUNTRY if country_hint else LocationPrecision.UNKNOWN
        why = "not in gazetteer for this country" if candidates else "not in gazetteer"
        return Decision("not_found", fallback, reason=why)
    if parsed.qualifiers:
        narrowed = [c for c in pool if _qualifies(parsed.qualifiers, c.admin_names)]
        if not narrowed:
            # "Washington, D.C." must not fall back to Washington State: an unmatched qualifier means we do not know
            return Decision(
                "ambiguous",
                LocationPrecision.COUNTRY if country_hint else LocationPrecision.UNKNOWN,
                reason=f"qualifier not matched: {', '.join(parsed.qualifiers)}",
                alternatives=[f"{c.kind}:{c.ref}:{c.name}" for c in pool[:8]],
            )
        pool = narrowed

    places = [c for c in pool if c.kind == "place"]
    admins = sorted((c for c in pool if c.kind != "place"), key=lambda c: c.kind)  # admin1 before admin2
    use_admin = parsed.admin_hint or not places

    chosen: Candidate | None = None
    reason = ""
    alts: list[Candidate] = []
    if not use_admin:
        chosen, reason, alts = _pick_place(places)
    if chosen is None and admins:
        place_alts = alts
        distinct = {(c.kind, c.ref) for c in admins}
        level_one = [c for c in admins if c.kind == admins[0].kind]
        area = level_one[0] if len(level_one) == 1 or len(distinct) == 1 else None
        if area is not None and place_alts and area.kind == "admin2":
            # several towns share the name: a district fits only if one of them lies in it (its seat: "Delice"),
            # otherwise "Franklin, Louisiana" would land on Franklin Parish instead of the city of Franklin
            if not any(p.admin2_id == area.admin2_id for p in place_alts):
                area = None
        if area is not None:
            chosen, alts = area, []
            reason = "admin area" + ("; same-named towns are smaller places" if place_alts else "")
        elif not place_alts:
            alts, reason = admins, "several admin areas with this name"
    if chosen is None:
        return Decision(
            "ambiguous",
            LocationPrecision.COUNTRY if country_hint else LocationPrecision.UNKNOWN,
            reason=reason or "no decisive candidate",
            alternatives=[f"{c.kind}:{c.ref}:{c.name}" for c in alts[:8]],
        )

    precision = {
        "place": LocationPrecision.CITY,
        "admin1": LocationPrecision.ADMIN1,
        "admin2": LocationPrecision.ADMIN2,
    }[chosen.kind]
    keep_point = chosen.kind == "place"
    if parsed.directional:
        # "north of X" / "southern X": an area around X, not X's coordinate
        keep_point = False
        if precision == LocationPrecision.CITY:
            precision = LocationPrecision.ADMIN2 if chosen.admin2_id else LocationPrecision.ADMIN1
        reason += "; directional → area only"
    if parsed.facility:
        keep_point = False
        precision = coarser(precision, LocationPrecision.ADMIN2 if chosen.admin2_id else LocationPrecision.ADMIN1)
        reason += "; military installation → district at most, no coordinates"
    return cap_for_role(Decision("resolved", precision, chosen, keep_point, reason), role)


_ORDER = [
    LocationPrecision.UNKNOWN,
    LocationPrecision.GLOBAL,
    LocationPrecision.REGION,
    LocationPrecision.COUNTRY,
    LocationPrecision.ADMIN1,
    LocationPrecision.ADMIN2,
    LocationPrecision.CITY,
    LocationPrecision.POINT,
]


def coarser(a: LocationPrecision, b: LocationPrecision) -> LocationPrecision:
    return a if _ORDER.index(a) <= _ORDER.index(b) else b


def cap_for_role(d: Decision, role: LocationRole | None) -> Decision:
    """reported_origin: a claim about where an attack came from — country/admin1 only, no coordinates."""
    if role == LocationRole.REPORTED_ORIGIN and d.candidate is not None:
        d.keep_point = False
        d.precision = coarser(d.precision, LocationPrecision.ADMIN1)
        d.reason += "; reported origin → admin1 at most, no coordinates"
    return d


# Common English / Turkish short forms CLDR does not give (country table aliases are empty by default).
# Without these "Turkey" would be looked up as a town (New Providence, NJ has "Turkey" as an alternate name).
COMMON_COUNTRY_ALIASES: dict[str, tuple[str, ...]] = {
    "TR": ("Turkey", "Turkiye", "Republic of Turkey"),
    "US": ("USA", "U.S.", "U.S.A.", "US", "America", "United States of America", "ABD"),
    "GB": ("UK", "U.K.", "Britain", "Great Britain", "England", "Ingiltere"),
    "RU": ("Russian Federation",),
    "KR": ("Korea, South", "Republic of Korea", "Guney Kore"),
    "KP": ("Korea, North", "DPRK", "Kuzey Kore"),
    "CZ": ("Czech Republic",),
    "CI": ("Ivory Coast",),
    "CD": ("DR Congo", "DRC", "Democratic Republic of Congo"),
    "CG": ("Republic of the Congo",),
    "MM": ("Burma",),
    "SY": ("Syrian Arab Republic",),
    "IR": ("Islamic Republic of Iran",),
    "AE": ("UAE", "Emirates", "BAE"),
    "NL": ("Holland",),
    "VA": ("Vatican",),
    "MK": ("Macedonia",),
    "SZ": ("Swaziland",),
    "CV": ("Cape Verde",),
    "TL": ("East Timor",),
}
