import pytest

from app.domain.prefilter import fold, matched_term


@pytest.mark.parametrize(
    "text",
    [
        "Milli Savunma Bakanlığı'ndan açıklama",
        "SİHA'lar sınır hattında",
        "Τουρκικά μαχητικά παραβίασαν τον εναέριο χώρο",
        "Ο ΥΠΕΘΑ για τις φρεγάτες Belharra",
        "Министерството на отбраната обяви учение",
        "Ceasefire talks resume in Doha",
        "EU agrees new sanctions package",
    ],
)
def test_strategic_text_passes(text):
    assert matched_term(text)


@pytest.mark.parametrize(
    "text",
    [
        "Galatasaray derbiyi 2-1 kazandı",
        "Συνταγή για μουσακά με μελιτζάνες",
        "Времето утре: слънчево и топло",
        "Celebrity wedding photos released",
    ],
)
def test_everyday_text_filtered(text):
    assert matched_term(text) is None


def test_fold_turkish_and_greek_accents():
    assert fold("İSTANBUL Iğdır") == "istanbul igdir"
    assert fold("Άμυνα") == "αμυνα"


def test_russian_and_added_turkish_terms():
    """Real headlines the filter dropped before 2026-12-19 (no Russian list, gaps in the Turkish one)."""
    for title in (
        "Путин в пятый раз за год увеличил численность армии РФ",
        "Зеленский подписал оборонный пакт с Евросоюзом",
        "İran Donanması, Hürmüz Boğazı'nın doğusunda bir mayın döşeme gemisinde yangın çıktığını duyurdu",
        "İsrail, Batı Şeria'da 3 bin 104 yeni yerleşim biriminin inşasına yönelik planları hızlandırdı",
        "Husiler, Taiz'in güneyinde 19'dan fazla köyü ele geçirdi",
    ):
        assert matched_term(title), title
    for title in (
        "Гороскоп на 18 декабря: Овнам - вдохновение, Стрельцам - свобода",
        "Что нужно добавить в борщ, чтобы он был красным и очень вкусным",
        "Arpa ekmeği mi tam buğday ekmeği mi?",
    ):
        assert matched_term(title) is None, title
