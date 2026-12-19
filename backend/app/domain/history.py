"""Past ties between countries from open datasets (not from news): code mapping, notice parsing, comparison. Pure."""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime

DCAD, US_SALES, JME, JME_RU = "dcad", "us_arms_sales", "jme", "jme_russia"
DATASETS = {
    DCAD: {
        "kind": "agreement",
        "coverage": (1980, 2010),
        "name": "Defense Cooperation Agreement Dataset (DCAD) v1.0",
        "citation": "Kinne, Brandon J. 2020. The Defense Cooperation Agreement Dataset (DCAD). "
        "Journal of Conflict Resolution 64(4): 729-755.",
        "license": "Correlates of War terms: non-commercial use, cite, do not redistribute the file",
        "url": "https://correlatesofwar.org/data-sets/defense-cooperation-agreement-dataset/",
    },
    US_SALES: {
        "kind": "arms_sale_notice",
        "coverage": None,  # from the first stored notice to today
        "name": "U.S. Federal Register, Arms Sales Notification (AECA 36(b))",
        "citation": "Defense Security Cooperation Agency, Arms Sales Notification, Federal Register.",
        "license": "U.S. Government work",
        "url": "https://www.federalregister.gov/",
    },
    JME: {
        "kind": "exercise",
        "coverage": (1977, 2016),
        "name": "Joint Military Exercises Dataset",
        "citation": "Bernhardt, Jordan. 2021. Joint Military Exercises Dataset. Harvard Dataverse, V1.",
        "license": "CC0 1.0",
        "url": "https://doi.org/10.7910/DVN/HXQFHU",
    },
    JME_RU: {
        "kind": "exercise",
        "coverage": (2017, 2018),  # its earlier years are in the first dataset
        "name": "Joint Military Exercises Involving Russia",
        "citation": "Fomin, Ivan, et al. 2020. Joint Military Exercises Involving Russia. Harvard Dataverse, V1.",
        "license": "CC BY 4.0",
        "url": "https://doi.org/10.7910/DVN/UZHJMW",
    },
}

# Correlates of War number -> ISO2. Left out on purpose: Czechoslovakia (315) and East Germany (265).
COW = {
    2: "US", 20: "CA", 40: "CU", 42: "DO", 80: "BZ", 90: "GT", 91: "HN", 92: "SV", 93: "NI", 95: "PA", 100: "CO",
    101: "VE", 110: "GY", 115: "SR", 130: "EC", 135: "PE", 140: "BR", 145: "BO", 150: "PY", 155: "CL", 160: "AR",
    165: "UY", 200: "GB", 205: "IE", 210: "NL", 211: "BE", 212: "LU", 220: "FR", 225: "CH", 230: "ES", 235: "PT",
    255: "DE", 260: "DE", 290: "PL", 305: "AT", 310: "HU", 316: "CZ", 317: "SK", 325: "IT", 338: "MT", 339: "AL",
    341: "ME", 343: "MK", 344: "HR", 345: "RS", 346: "BA", 349: "SI", 350: "GR", 352: "CY", 355: "BG", 359: "MD",
    360: "RO", 365: "RU", 366: "EE", 367: "LV", 368: "LT", 369: "UA", 370: "BY", 371: "AM", 372: "GE", 373: "AZ",
    375: "FI", 380: "SE", 385: "NO", 390: "DK", 395: "IS", 402: "CV", 403: "ST", 404: "GW", 411: "GQ", 420: "GM",
    432: "ML", 433: "SN", 434: "BJ", 435: "MR", 438: "GN", 439: "BF", 450: "LR", 451: "SL", 452: "GH", 461: "TG",
    471: "CM", 475: "NG", 481: "GA", 482: "CF", 483: "TD", 484: "CG", 490: "CD", 500: "UG", 501: "KE", 510: "TZ",
    516: "BI", 517: "RW", 520: "SO", 522: "DJ", 530: "ET", 531: "ER", 540: "AO", 541: "MZ", 551: "ZM", 552: "ZW",
    553: "MW", 560: "ZA", 565: "NA", 570: "LS", 571: "BW", 581: "KM", 591: "SC", 600: "MA", 615: "DZ", 616: "TN",
    620: "LY", 625: "SD", 630: "IR", 640: "TR", 645: "IQ", 651: "EG", 652: "SY", 660: "LB", 663: "JO", 666: "IL",
    670: "SA", 679: "YE", 690: "KW", 692: "BH", 694: "QA", 696: "AE", 698: "OM", 700: "AF", 701: "TM", 702: "TJ",
    703: "KG", 704: "UZ", 705: "KZ", 710: "CN", 712: "MN", 713: "TW", 731: "KP", 732: "KR", 740: "JP", 750: "IN",
    31: "BS", 41: "HT", 51: "JM", 52: "TT", 53: "BB", 54: "DM", 55: "GD", 56: "LC", 57: "VC", 58: "AG", 60: "KN",
    70: "MX", 94: "CR", 347: "XK", 436: "NE", 437: "CI", 572: "SZ", 580: "MG", 590: "MU", 790: "NP", 950: "FJ",
    955: "TO", 990: "WS",
    770: "PK", 771: "BD", 775: "MM", 780: "LK", 781: "MV", 800: "TH", 811: "KH", 812: "LA", 816: "VN", 820: "MY",
    830: "SG", 835: "BN", 840: "PH", 850: "ID", 860: "TL", 900: "AU", 910: "PG", 920: "NZ",
}  # fmt: skip
# Rows of the file where number and abbreviation name different states: which one is right is unknown.
_COW_CONFLICTS = {(145, "VEN"), (652, "EGY")}


def cow_iso2(number: str, abbreviation: str) -> str | None:
    n = int(number)
    return None if (n, abbreviation.strip()) in _COW_CONFLICTS else COW.get(n)


def dcad_record(row: Mapping[str, str]) -> dict | None:
    """One treaty of DCAD-v1.0-main.csv; None if a party is not a present-day country or it was not signed."""
    a, b = cow_iso2(row["ccode1"], row["cowName1"]), cow_iso2(row["ccode2"], row["cowName2"])
    if not a or not b or a == b or row["factivaSign"] == "0":
        return None
    year = int(row["signYear"])
    try:
        day = date(year, int(row["signMonth"]), int(row["signDay"]))
    except ValueError:
        day = None
    treaty = row["sourceType"] == "treaty"
    # the codebook recommends press-based agreements only from confidence 3 upwards
    sure = treaty or (int(row["factivaConf"] or 0) >= 3 and row["factivaSign"] == "1")
    return {
        "external_id": row["DCAid"],
        "country_a": a,
        "country_b": b,
        "year": year,
        "day": day,
        "subtype": row["category1"].lower(),
        "certainty": "document" if treaty else "press" if sure else "press_weak",
    }


# ---------------- joint exercises ----------------
# An exercise of a few states says something about each pair of them; one of 30 NATO members does not.
MAX_PARTICIPANTS = 5


def exercise_records(
    number: str, name: str | None, year: int, day: date | None, states: Iterable[str | None], size: int
) -> list[dict]:
    """One record per pair of participants. `size`: participants according to the file, mapped to ISO2 or not."""
    known = sorted({s for s in states if s})
    if not 2 <= max(size, len(known)) <= MAX_PARTICIPANTS:
        return []
    name = None if not name or name.startswith("(") else name.strip()[:300]  # "(ARM-RUS Bilateral JME) 1995"
    return [
        {
            "external_id": f"{number}:{a}",
            "country_a": a,
            "country_b": b,
            "year": year,
            "day": day,
            "subtype": str(max(size, len(known))),
            "certainty": "document",
            "title": name,
        }
        for i, a in enumerate(known)
        for b in known[i + 1 :]
    ]


# ---------------- U.S. arms sale notices ----------------
_BUYERS = {
    "Taipei Economic": "TW", "Republic of Korea": "KR", "Korea": "KR", "Turkey": "TR", "Turkiye": "TR",
    "Czech Republic": "CZ", "Bosnia": "BA", "Cote d'Ivoire": "CI", "Macedonia": "MK", "Slovak Republic": "SK",
    "Great Britain": "GB", "Trinidad": "TT",
}  # fmt: skip
_AMOUNT = r"\$?\s*([\d,]+(?:\.\d+)?)\s*(million|billion)"
_TOTAL = re.compile(r"TOTAL[ .*]*" + _AMOUNT, re.I)
_PURCHASER = re.compile(
    r"\(i\)\s*(?:\(U\)\s*)?Prospective Purchasers?:?\s*(.+?)\s*(?=\(ii\)|Total Estimated|\n\s*\n)", re.I | re.S
)
_DELIVERED = re.compile(r"Date Report Delivered to\s+Congress:?\s*([A-Z][a-z]+ \d{1,2}, ?\d{4})", re.I)
# the heading stands alone in its line ("Policy Justification, and Sensitivity of Technology." above does not)
_HEADLINE = re.compile(r"^[ \t]*POLICY JUSTIFICATION[ \t]*\n\s*(.+?)\n[ \t]*\n", re.I | re.S | re.M)
_CHANGE = re.compile(r"36\(b\)\(5\)\(C\)", re.I)  # upgrade of a sale notified earlier
_TRANSMITTAL = re.compile(r"Transmittal No\.?\s*(?:RSAT[- ]*)?(\d{2}-[0-9A-Z]{1,4})\b", re.I)


@dataclass(frozen=True)
class Notice:
    transmittal: str | None
    buyers: tuple[str, ...]
    day: date | None
    value_usd: int | None
    title: str | None


def buyers(text: str, names: Mapping[str, str]) -> tuple[str, ...]:
    """Countries named as purchaser. The longest name wins: Papua New Guinea is not Guinea, Oman is not in Romania."""
    found, rest = [], text
    known = {**names, **_BUYERS}
    for name in sorted(known, key=len, reverse=True):
        rest, n = re.subn(rf"(?<!\w){re.escape(name)}(?!\w)", " ", rest, flags=re.I)
        if n:
            found.append(known[name])
    return tuple(sorted(set(found) - {"US"}))


def parse_notice(text: str, names: Mapping[str, str]) -> Notice | None:
    """Buyer, value, day and subject of one notice; None if it is not a new sale (correction, upgrade of an
    earlier sale) or the text is missing (until the 2010s the notices were published as scanned pages)."""
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = re.sub(r"\n*\[\[Page \d+\]\]\n*", "\n", text)
    who = _PURCHASER.search(text)
    if not who or _CHANGE.search(text[: who.start()]):
        return None
    total, day, head, number = (p.search(text) for p in (_TOTAL, _DELIVERED, _HEADLINE, _TRANSMITTAL))
    value = None
    if total:
        value = round(float(total[1].replace(",", "")) * (1e9 if total[2].lower() == "billion" else 1e6))
    delivered = None
    if day:
        try:
            delivered = datetime.strptime(re.sub(r",\s*", ", ", day[1]), "%B %d, %Y").date()
        except ValueError:
            delivered = None
    title = re.sub(r"\s+", " ", head[1]).strip() if head else None
    if title and ("--" not in title or len(title) > 250):
        title = None
    return Notice(
        number[1].upper() if number else None,
        buyers(re.sub(r"\s+", " ", who[1])[:400], names),
        delivered,
        value or None,
        title.split("--", 1)[1].strip()[:300] if title else None,
    )


# ---------------- present compared with the past ----------------
CONCRETE = frozenset({"agreement", "joint_exercise", "military_cooperation", "arms_transfer", "co_production"})
DONE = frozenset({"signed_or_decided", "in_progress", "completed"})
TENSE = frozenset({"sanction_or_restriction", "dispute", "military_incident"})


def topic_side(acts: Iterable[tuple[str, str]]) -> str | None:
    """cooperation | tension | None for one topic, from its (type, stage) pairs. A denied matter counts as neither."""
    acts = list(acts)
    if any(stage == "denied" for _, stage in acts):
        return None
    if any(t in CONCRETE and s in DONE for t, s in acts):
        return "cooperation"
    return "tension" if any(t in TENSE for t, _ in acts) else None


def pattern(cooperation: int, tension: int, past: int) -> str | None:
    """Which rule a pair of countries falls under."""
    if cooperation and tension:
        return "mixed"
    if cooperation:
        return "continuing" if past else "no_past_record"
    return "strained" if tension and past else None
