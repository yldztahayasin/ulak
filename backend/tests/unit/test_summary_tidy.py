from app.ai.summary_check import check_english, tidy_summary, unsupported_numbers


def test_decimal_is_not_the_same_number_as_a_whole_one():
    src = "extends sanctions from 12 to 36 months; 1,200 troops; 3.6 billion; 0.50 percent"
    assert unsupported_numbers("from 12 to 3,6 months", src.replace("3.6 billion", "")) == ["3.6"]
    assert unsupported_numbers("36 ay, 1.200 asker, 3,6 milyar, 0,5", src) == []
    assert check_english("It runs to 3,6 months.", "It runs to 36 months.", [])


def test_looping_translation_is_cut_back():
    good = "AB, Rusya'ya karşı 22. paketi onayladı. Ekonomik yaptırımlar 12'den 36 aya uzatıldı."
    loop = (
        " Ekonomik yaptırımlar 12'den 36 aya uzatıldı. Paket, Rusya'nın enerji sektörünü hedef alıyor ve Rusya'nın"
        " enerji sektörünü hedef alıyor."
    )
    assert tidy_summary(good + loop) == good
    assert tidy_summary(good) == good and tidy_summary(None) is None


def test_sentence_cut_at_the_cap_is_dropped():
    text = "The package lists 82 people and 81 entities. It also activates a tool and bans a"
    assert tidy_summary(text, len(text)) == "The package lists 82 people and 81 entities."
    assert tidy_summary(text, 400) == text
