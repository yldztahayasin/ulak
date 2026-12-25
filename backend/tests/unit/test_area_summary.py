"""Checks on the AI area summary: references, no safety judgement or advice, no invented numbers."""

from app.ai.area_summary import SummaryOut, build_messages, check

EVIDENCE = [
    {"n": "C", "text": "son 90 gün: 3 olay bildirildi, 2 tanesi güvenlikle ilgili", "event_id": None},
    {"n": "E1", "text": "2026-12-19 · Çatışmalar · Roma · Roma'da patlama bildirildi · single source", "event_id": "a"},
    {"n": "E2", "text": "2026-12-10 · İnsani krizler · Roma · Yardım konvoyu · multiple sources", "event_id": "b"},
]


def _out(*sentences):
    return SummaryOut.model_validate({"sentences": [{"text": t, "refs": r} for t, r in sentences]})


def test_keeps_supported_sentences_with_known_refs():
    kept, dropped = check(
        _out(
            ("Son 90 günde 3 olay bildirildi; 2 tanesi güvenlikle ilgili.", ["C"]),
            ("En son 19 Aralık'ta Roma'da bir patlama tek kaynaktan bildirildi.", ["e1", "E1", "E9"]),
        ),
        EVIDENCE,
    )
    assert [k["refs"] for k in kept] == [["C"], ["E1"]]  # unknown E9 dropped, case and duplicates normalised
    assert dropped == []


def test_drops_unreferenced_judging_and_invented_numbers():
    kept, dropped = check(
        _out(
            ("Bölgede olaylar bildirildi.", []),
            ("Roma şu anda güvenli değil, seyahatten kaçının.", ["E1"]),
            ("Roma'da 12 kişi yaralandı.", ["E1"]),
            ("Yardım konvoyu haberi birden fazla kaynakta geçti.", ["E2"]),
        ),
        EVIDENCE,
    )
    assert [k["text"] for k in kept] == ["Yardım konvoyu haberi birden fazla kaynakta geçti."]
    assert [d["reason"] for d in dropped] == [
        "no valid reference",
        "judges safety, advises or predicts",
        "number not in the cited evidence: 12",
    ]


def test_number_must_be_in_the_cited_item_not_just_anywhere():
    kept, dropped = check(_out(("Roma'da 3 patlama bildirildi.", ["E1"])), EVIDENCE)  # 3 is only in C
    assert kept == [] and dropped[0]["reason"].startswith("number not in the cited evidence")


def test_reference_marks_in_the_text_are_removed_not_counted():
    kept, _ = check(
        _out(("Roma'da bir patlama bildirildi [E1].", ["E1"]), ("Yardım konvoyu (E2) geçti.", ["E2"])), EVIDENCE
    )
    assert [k["text"] for k in kept] == ["Roma'da bir patlama bildirildi.", "Yardım konvoyu geçti."]


def test_messages_carry_evidence_and_the_rejection_reason():
    msgs = build_messages("Roma, Lazio, IT", EVIDENCE, refused="no valid reference")
    assert "E2: 2026-12-10" in msgs[1].content and "AREA: Roma, Lazio, IT" in msgs[1].content
    assert "no valid reference" in msgs[-1].content
