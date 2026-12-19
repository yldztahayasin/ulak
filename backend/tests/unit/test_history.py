from datetime import date

from app.domain.history import buyers, cow_iso2, dcad_record, exercise_records, parse_notice, pattern, topic_side

NAMES = {
    "Romania": "RO",
    "Oman": "OM",
    "Guinea": "GN",
    "Papua New Guinea": "PG",
    "Türkiye": "TR",
    "United States": "US",
}
NOTICE = """<html><body><pre>
Transmittal 26-103, Policy Justification, and Sensitivity of Technology.

    Dated: today.
Transmittal No. RSAT 26-103
Notice of Proposed Issuance of Letter of Offer
    (i) Prospective Purchaser: Government of Turkey
    (ii) Total Estimated Value:

Major Defense Equipment*................  $ 0.1 billion
  TOTAL.................................  $1,225.5 million

    (viii) Date Report Delivered to Congress: October 8, 2026

POLICY JUSTIFICATION

[[Page 75311]]

T&uuml;rkiye--Air-to-Air
Missiles

    The Government has requested
"""
ROW = {
    "ccode1": "2", "cowName1": "USA", "ccode2": "640", "cowName2": "TUR", "signDay": "", "signMonth": "3",
    "signYear": "1980", "category1": "DCA", "sourceType": "factiva", "factivaConf": "2", "factivaSign": "1",
    "DCAid": "x",
}  # fmt: skip


def test_notice_is_parsed():
    n = parse_notice(NOTICE, NAMES)
    assert (n.transmittal, n.buyers, n.day, n.value_usd) == ("26-103", ("TR",), date(2026, 10, 8), 1_225_500_000)
    assert n.title == "Air-to-Air Missiles"
    assert parse_notice("In notice document 2026-1, make the following correction", NAMES) is None
    assert parse_notice("SEC. 36(B)(5)(C), AECA\n" + NOTICE, NAMES) is None  # upgrade of an earlier sale
    short = "(i) Prospective Purchaser: Oman\n\nEquipment $ 12 million\n\nTOTAL.. $140 million"
    assert parse_notice(short, NAMES).buyers == ("OM",) and parse_notice(short, NAMES).value_usd == 140_000_000


def test_longest_country_name_wins():
    assert buyers("Government of Romania", NAMES) == ("RO",)
    assert buyers("Papua New Guinea", NAMES) == ("PG",)
    assert buyers("Taipei Economic and Cultural Representative Office in the United States", NAMES) == ("TW",)


def test_dcad_rows():
    r = dcad_record(ROW)
    assert (r["country_a"], r["country_b"], r["day"], r["certainty"]) == ("US", "TR", None, "press_weak")
    assert dcad_record({**ROW, "factivaConf": "4"})["certainty"] == "press"
    assert dcad_record({**ROW, "factivaSign": "0"}) is None  # discussed, not signed
    assert cow_iso2("315", "CZE") is None and cow_iso2("652", "EGY") is None and cow_iso2("652", "SYR") == "SY"


def test_exercise_gives_one_record_per_pair_unless_it_is_large():
    got = exercise_records("7", "Bright Star", 2009, None, ["TR", "EG", "US", None], 4)
    assert [(r["country_a"], r["country_b"]) for r in got] == [("EG", "TR"), ("EG", "US"), ("TR", "US")]
    assert len({(r["external_id"], r["country_b"]) for r in got}) == 3 and got[0]["subtype"] == "4"
    assert exercise_records("8", "x", 2009, None, ["TR", "US"], 28) == []
    assert exercise_records("9", "(ARM-RUS Bilateral JME) 1995", 1995, None, ["AM", "RU"], 2)[0]["title"] is None


def test_rules():
    assert topic_side([("arms_transfer", "negotiating")]) is None
    assert topic_side([("agreement", "signed_or_decided"), ("dispute", "statement_only")]) == "cooperation"
    assert topic_side([("dispute", "statement_only")]) == "tension"
    assert topic_side([("arms_transfer", "completed"), ("dispute", "denied")]) is None
    assert [pattern(1, 0, 0), pattern(1, 0, 3), pattern(1, 1, 0), pattern(0, 1, 2), pattern(0, 1, 0)] == [
        "no_past_record", "continuing", "mixed", "strained", None,
    ]  # fmt: skip
