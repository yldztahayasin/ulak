"""Order of the AI queue by country and topic (pure rules)."""

import pytest

from app.domain import priority as p

M = p.CountryMatcher([("CU", "Küba"), ("CU", "Cuba"), ("ES", "Spain"), ("TR", "ignored, has stems")])
W = p.country_weights([("turkiye", 100, ["TR"]), ("neighbours", 85, ["GR"]), ("low", 10, ["ES"])], {"ES": 30, "CU": 5})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Türkiye'nin yeni füzesi", {"TR"}),
        ("Οι Τούρκοι και η Ελλάδα για το Αιγαίο", {"TR", "GR"}),
        ("В Турции прошли учения", {"TR"}),
        ("Türkmenistan gaz anlaşması", set()),
        ("ABD ve Küba görüştü", {"US", "CU"}),
        ("Tell us about UK plans", {"GB"}),  # "us" in lower case is a pronoun
        ("U.S. Army contract", {"US"}),
        ("Çin'den açıklama", {"CN"}),
        ("Bunun için katarakt ameliyatı", set()),
        ("Şam'da patlama", {"SY"}),
        ("Akşam haberleri", set()),
        ("Devrim Muhafızları: Hürmüz Boğazı'nda patlama", {"IR"}),
        ("Husilerin saldırıları sürüyor", {"YE"}),
        ("ΗΠΑ: νέες κυρώσεις στη Ρωσία", {"US", "RU"}),
        ("Президентът Зеленски покани израелския премиер", {"UA", "IL"}),
        ("Καιρός: βροχές το Σαββατοκύριακο", set()),
        ("Indiana wins the cup", set()),
    ],
)
def test_country_names_in_feed_languages(text, expected):
    assert M.find(text) == expected


def test_strategic_news_of_a_neighbour_beats_its_domestic_news():
    army = p.score(p.facts("Greece buys new missiles", "", M), W)
    traffic = p.score(p.facts("Greece: traffic accident in the city centre", "", M), W)
    assert (army.value, army.country, army.group) == (85.0, "GR", "neighbours")
    assert traffic.value == 34.0
    assert p.score(p.facts("Türkiye: missile test", "", M), W).value == 100.0


def test_headline_counts_more_than_opening_and_the_best_country_wins():
    in_lead = p.score(p.facts("Missile test announced", "Officials in Türkiye said", M), W)
    assert in_lead.value == 70.0
    both = p.score(p.facts("Greece and Türkiye missile talks", "", M), W)
    assert both.country == "TR"


def test_automatic_weight_is_capped_and_never_lowers_a_group():
    w = p.impact_weights({"US": 60, "ES": 6, "XX": 0}, 45)
    assert w["US"] == 45 and 0 < w["ES"] < 45 and "XX" not in w
    assert p.impact_weights({"US": 60}, 0) == {} and p.impact_weights({}, 45) == {}
    assert W["ES"] == (30, "impact") and W["GR"] == (85.0, "neighbours")


def test_report_without_known_country_is_scored_low_not_dropped():
    s = p.score(p.facts("Local bakery wins a prize", "", M), W)
    assert s.value == 12.0 and s.country is None and s.group is None
