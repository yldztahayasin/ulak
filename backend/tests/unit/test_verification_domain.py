from datetime import UTC, date, datetime

from app.domain.enums import VerificationStatus
from app.domain.independence import DocInfo, analyze, wire_attributions
from app.domain.matching import EventSignature, Thresholds, anchors_from, decide
from app.domain.simhash import hamming, simhash64
from app.domain.verification import AssessmentInput, ClaimInfo, assess, find_contradictions

TEXT = "Turkey and Italy signed a defence industry cooperation agreement in Rome on Monday, officials said."


def test_simhash_near_duplicates_close_unrelated_far():
    a = simhash64(TEXT)
    b = simhash64(TEXT.replace("Monday", "Tuesday"))
    c = simhash64("Heavy rain caused floods in northern regions, closing roads and schools for a week.")
    assert -(2**63) <= a < 2**63
    assert hamming(a, a) == 0
    assert hamming(a, b) < hamming(a, c)
    assert simhash64("") is None and hamming(None, a) is None


def test_wire_attribution_detection():
    assert wire_attributions("ANKARA (Reuters) - Turkey said") == {"reuters"}
    assert wire_attributions("according to AFP, three people") == {"afp"}
    assert wire_attributions("Reuters is a news agency topic") == set()


def _doc(key, source, **kw):
    return DocInfo(key=key, raw_id=f"r{key}", source_id=source, source_name=source, **kw)


def test_independence_groups():
    t = datetime(2026, 12, 1, tzinfo=UTC)
    docs = [
        _doc("1", "aa_en", parent_agency="anadolu", published_at=t),
        _doc("2", "aa_tr", parent_agency="anadolu", published_at=t.replace(hour=2)),
        _doc("3", "bbc", published_at=t.replace(hour=1)),
        _doc("4", "bbc", published_at=t.replace(hour=3)),  # same outlet twice
        _doc("5", "defense_news", text="WASHINGTON (Reuters) - The Pentagon said"),
        _doc("6", "reuters_feed", parent_agency="reuters"),
        _doc("7", "blog", content_duplicate_of="r3"),  # verbatim copy of bbc
        _doc("8", "dod", is_primary=True),
    ]
    r = analyze(docs)
    assert r.independent_count == 4  # anadolu, bbc(+copy), reuters lineage, dod
    assert r.group_of["1"] == r.group_of["2"] and r.group_of["3"] == r.group_of["4"] == r.group_of["7"]
    assert r.group_of["5"] == r.group_of["6"]
    assert "1" not in r.syndicated_from and r.syndicated_from["2"].startswith("same parent agency")
    assert r.syndicated_from["4"] == "same source"


def _sig(eid, countries=("IL", "SY"), cat=1, d=date(2026, 12, 16), prec="day", anchors=(), origin="real", sh=()):
    return EventSignature(eid, set(countries), cat, d, prec, d, set(anchors), list(sh), origin)


def test_matching_bands():
    t = Thresholds()
    a = _sig("a", anchors={"a:UNDOF"})
    assert decide(a, _sig("b"), 0.86, t).action == "merge"
    assert decide(a, _sig("b"), 0.81, t).action == "candidate"  # reaction pieces live here
    assert decide(a, _sig("b", anchors={"a:UNDOF"}), 0.72, t).action == "merge"  # anchor band
    assert decide(a, _sig("b"), 0.72, t).action == "candidate"  # no shared anchor
    assert decide(a, _sig("b", cat=2, anchors={"a:UNDOF"}), 0.85, t).action == "candidate"  # category conflict
    assert decide(a, _sig("b", countries=("US",)), 0.95, t).action == "none"  # no shared country
    assert decide(a, _sig("b", d=date(2026, 12, 1)), 0.95, t).action == "none"  # outside date window
    assert decide(a, _sig("b", origin="demo"), 0.99, t).action == "none"  # demo never meets real
    assert decide(a, _sig("b"), 0.5, t).action == "none"
    sh = simhash64(TEXT)
    assert decide(_sig("a", sh=[sh]), _sig("b", cat=3, sh=[sh]), 0.3, t).action == "merge"  # near-identical text


def test_anchors_skip_years_and_common_acronyms():
    an = anchors_from(["US House rejects $1.15T NDAA in 2026", "AI deal"], ["Pentagon", "UNDOF", "United Nations"])
    assert an == {"n:115", "a:NDAA", "a:UNDOF"}  # no years, generic acronyms or plain names


def test_contradictions_only_across_groups():
    def dc(i, doc, d, p="day"):
        return ClaimInfo(i, doc, "event_date", d, d, {"date": d, "precision": p})

    claims = [dc(1, "x", "2026-12-10"), dc(2, "y", "2026-12-20"), dc(3, "x2", "2026-12-14")]
    found = find_contradictions(claims, {"x": 0, "x2": 0, "y": 1})
    assert {(c.claim_a, c.claim_b, c.severity) for c in found} == {(1, 2, "high"), (2, 3, "medium")}
    assert (
        find_contradictions([dc(1, "x", "2026-12-10"), dc(2, "y", "2026-12-11")], {"x": 0, "y": 1})[0].severity == "low"
    )
    assert not find_contradictions([dc(1, "x", "2026-12-10", "month"), dc(2, "y", "2026-12-28")], {"x": 0, "y": 1})
    figs = [
        ClaimInfo(5, "x", "figure", "", "Four peacekeepers and 12 soldiers killed", None),
        ClaimInfo(6, "y", "figure", "", "15 soldiers were killed", None),
    ]
    f = find_contradictions(figs, {"x": 0, "y": 1})
    assert len(f) == 1 and f[0].severity == "low" and "12 vs 15" in f[0].description


def test_assessment_breakdown_and_status():
    single = assess(AssessmentInput(1, 0, [], 2, 0, 80.0))
    assert single.status == VerificationStatus.SINGLE_SOURCE
    assert single.score == sum(c["points"] for c in single.criteria) == 10 + 12
    multi = assess(AssessmentInput(3, 1, [0.8], 2, 2, 100.0))
    assert multi.status == VerificationStatus.MULTIPLE_SOURCES and multi.score == 33 + 20 + 15 + 8 + 15
    disputed = assess(AssessmentInput(2, 0, [], 1, 1, 100.0, {"medium": 1}))
    assert disputed.status == VerificationStatus.DISPUTED
    assert any(c["key"] == "contradictions" and c["points"] == -8 for c in disputed.criteria)
    kept = assess(AssessmentInput(2, 0, [], 1, 1, 100.0, {"high": 1}, VerificationStatus.HUMAN_REVIEWED))
    assert kept.status == VerificationStatus.HUMAN_REVIEWED
    assert assess(AssessmentInput(1, 1, [], 0, 0, None)).status == VerificationStatus.PRIMARY_SOURCE_SUPPORTED
    assert "not a probability" in multi.breakdown()["note"]
    codes = {c["key"]: (c["code"], c["params"]) for c in multi.criteria}
    assert codes["corroboration"] == ("corroboration_ok", {"a": 2, "b": 2})
    assert codes["independent_sources"] == ("independent_sources", {"n": 3})
