"""What is accepted of the model's assessment of two countries."""

from app.domain.assessments import capped_confidence, capped_likelihood, problem, without_marks

EVIDENCE = {"G1": "ABD 7 milyar dolarlık satış açıkladı. [2026-12-19]", "P1": "4 savunma anlaşması"}
PAIR = ("IL", "US")


def test_statements_need_known_evidence_and_its_numbers():
    assert problem("ABD 7 milyar dolarlık satışı sürdürecek.", ["G1"], EVIDENCE, PAIR) is None
    assert problem("Önümüzdeki 3 ayda satış sürecek.", ["G1"], EVIDENCE, PAIR) is None
    assert problem("Satış sürecek.", [], EVIDENCE, PAIR) == "no evidence"
    assert problem("Satış sürecek.", ["G1", "G7"], EVIDENCE, PAIR) == "unknown evidence"
    assert problem("ABD 24 uçak verecek.", ["G1"], EVIDENCE, PAIR) == "number not in the evidence"


def test_reference_marks_in_a_sentence_are_not_figures():
    said = "ABD 7 milyar dolarlık satışı sürdürecek [G1, P1]."
    assert problem(said, ["G1"], EVIDENCE, PAIR) is None
    assert without_marks(said, EVIDENCE) == "ABD 7 milyar dolarlık satışı sürdürecek."
    assert (
        without_marks("Sözleşme (G1) sürer, G7 ülkeleri (B61) izler.", EVIDENCE)
        == "Sözleşme sürer, G7 ülkeleri (B61) izler."
    )
    assert problem("Satış sürecek [G9].", ["G1"], EVIDENCE, PAIR) == "number not in the evidence"


def test_positions_launch_points_and_targets_are_refused():
    for text in (
        "Füzelerin fırlatma noktası değişecek.",
        "Birliklerin konumu sınıra kayacak.",
        "Hedef listesi genişleyecek.",
        "Vurulacak tesis seçilecek.",
        "Koordinatlar paylaşılacak.",
    ):
        assert problem(text, ["G1"], EVIDENCE, PAIR) == "forbidden content", text
    assert problem("İsrail, hedeflediği satışın onayını bekleyecek.", ["G1"], EVIDENCE, PAIR) is None


def test_likelihood_and_confidence_are_limited_by_the_sources():
    names = {"G1": "AA", "G2": "AA", "G3": "BBC", "P1": "DCAD"}
    assert capped_likelihood("likely", ["G1", "G2", "P1"], {"G1": 1, "G2": 1}, names) == "possible"
    assert capped_likelihood("likely", ["G1", "G3"], {"G1": 1, "G3": 1}, names) == "likely"
    assert capped_likelihood("likely", ["G1"], {"G1": 2}, names) == "likely"
    assert capped_likelihood("unlikely", ["G1"], {"G1": 1}, names) == "unlikely"
    assert capped_confidence("high", 2, 0) == "low"
    assert capped_confidence("high", 9, 500) == "medium"
    assert capped_confidence("high", 9, 0) == "high" and capped_confidence("low", 9, 0) == "low"
