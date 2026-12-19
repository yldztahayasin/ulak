from datetime import date

from app.ai.relations import ActsOut, check
from app.domain.relations import (
    Act,
    actor,
    eu_called_us,
    group_topics,
    has_coordinates,
    locate_quote,
    misnames_cyprus,
    system_keys,
)

TEXT = (
    "Ankara’da  imzalanan “Savunma İşbirliği Yol Haritası” iki ülkenin bakanlarınca duyuruldu. Uçaklar 2027'de gelecek."
)


def _act(**over):
    return {
        "a": "TR",
        "b": "EG",
        "type": "agreement",
        "stage": "signed_or_decided",
        "basis": "fact",
        "speaker": None,
        "timing": "current",
        "summary_tr": "Türkiye ve Mısır yol haritası imzaladı.",
        "system": None,
        "quote": "imzalanan Savunma İşbirliği Yol Haritası iki ülkenin",
        **over,
    }


def _check(*acts):
    return check(ActsOut.model_validate({"acts": list(acts)}), TEXT, {"TR", "EG", "GR"})


def test_quote_is_located_word_for_word():
    s = locate_quote('imzalanan "Savunma İşbirliği Yol Haritası" iki', TEXT)
    assert TEXT[s[0] : s[1]] == "imzalanan “Savunma İşbirliği Yol Haritası” iki"
    assert locate_quote("imzalanan Savunma İşbirliği... iki ülkenin bakanlarınca duyuruldu", TEXT)
    assert locate_quote("iki ülkenin bakanlarınca reddedildi", TEXT) is None
    assert locate_quote("iki ülkenin bakanlarınca ... Ankara'da imzalanan Savunma", TEXT) is None  # wrong order


def test_only_provable_current_acts_are_kept():
    kept, dropped = _check(
        _act(),
        _act(),
        _act(b="TR"),
        _act(b="Mars"),
        _act(basis="opinion", speaker="x"),
        _act(timing="background"),
    )
    assert len(kept) == 1 and kept[0]["actor_b"] == "EG"
    assert [d["reason"] for d in dropped] == ["repeated", "actors", "actors", "opinion", "background"]
    kept, dropped = _check(
        _act(basis="official_claim"),
        _act(basis="official_claim", speaker="MSB"),
        _act(type="dispute", quote="hiç yok böyle"),
    )
    assert kept[0]["claimed_by"] == "MSB"
    assert [d["reason"] for d in dropped] == ["claim without speaker", "quote not in the report"]


def test_coordinates_are_recognised():
    assert has_coordinates("39.92345, 32.85412") and has_coordinates("36° kuzey")
    assert not has_coordinates("2027'de 7,5 milyar dolar, 1.200 asker")


def test_actors_and_systems():
    assert actor("uk", {"GB"}) == "GB" and actor("nato", set()) == "NATO" and actor("XX", {"GB"}) is None
    assert system_keys("F-35", "S 400 and CAATSA") == {"F35", "S400", "caatsa"}
    assert system_keys("G20 summit, Made in Europe") == {"made in eu"}


def test_one_matter_is_one_topic():
    d = date(2026, 12, 10)
    us, eg = ("TR", "US"), ("EG", "TR")
    acts = [
        Act("1", "e1", us, "arms_transfer", d, frozenset({"F35"})),
        Act("2", "e2", us, "dispute", d, frozenset({"F35", "S400"})),
        Act("3", "e3", us, "sanction_or_restriction", d, frozenset({"S400"})),
        Act("4", "e4", us, "agreement", d, frozenset()),
        Act("5", "e5", eg, "agreement", d, frozenset()),
        Act("6", "e6", eg, "agreement", date(2026, 12, 12), frozenset()),
        Act("7", "e7", eg, "agreement", date(2025, 1, 1), frozenset()),
    ]
    groups = sorted(sorted(a.id for a in g) for g in group_topics(acts, {("e5", "e6"), ("e6", "e7")}))
    assert groups == [["1", "2", "3"], ["4"], ["5", "6"], ["7"]]


def test_cyprus_is_not_called_kktc():
    assert misnames_cyprus("Türkiye, KKTC'yi suçladı.", "στρατιωτική συνεργασία Λευκωσίας και Παρισιού")
    assert not misnames_cyprus("Türkiye, KKTC ile anlaştı.", "agreement with the TRNC")
    assert not misnames_cyprus("Türkiye, Kıbrıs'ı suçladı.", "Λευκωσία")


def test_eu_is_not_called_us():
    assert eu_called_us("ABD, Rusya'ya karşı yaptırım kabul etti.", ("EU", "RU"))
    assert not eu_called_us("İran, Avrupa'yı ABD'ye ortak olmakla suçladı.", ("IR", "EU"))
    assert not eu_called_us("ABD, AB'ye vergi getirdi.", ("US", "EU"))
