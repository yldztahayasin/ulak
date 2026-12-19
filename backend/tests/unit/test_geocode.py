from app.domain.enums import LocationPrecision as P
from app.domain.enums import LocationRole as R
from app.domain.geocode import Candidate, decide, norm, parse_name


def place(ref, name, cc, lat, lon, pop, code="PPL", admins=(), a2=None):
    return Candidate("place", ref, name, cc, lat, lon, pop, code, admin2_id=a2, admin_names=tuple(admins))


def admin(kind, ref, name, cc):
    return Candidate(kind, ref, name, cc)


def test_norm_folds_turkish_and_diacritics():
    assert norm("Kuşadası") == norm("Kusadasi") == "kusadasi"
    assert norm("İSTANBUL") == "istanbul"
    assert norm("Ḩalab") == "halab"
    assert norm("Kur'an  Kursu") == "kuran kursu"


def test_parse_name_qualifiers_directions_terms():
    p = parse_name("Reston, Virginia")
    assert p.key == "reston" and p.qualifiers == ("virginia",)
    p = parse_name("southern Syria")
    assert p.key == "syria" and p.directional
    p = parse_name("Van province")
    assert p.key == "van" and p.admin_hint
    assert parse_name("Yavansu Mahallesi").sublocal
    assert parse_name("Kibera slum").sublocal
    assert parse_name("Incirlik Air Base").sublocal
    p = parse_name("Hatay ili")
    assert p.key == "hatay" and p.admin_hint


def test_unique_place_gets_city_point():
    d = decide(
        parse_name("Kuşadası"),
        [place("1", "Kusadasi", "TR", 37.86, 27.26, 80000)],
        country_hint="TR",
        is_country_name=False,
        role=R.EVENT_SITE,
    )
    assert d.status == "resolved" and d.precision == P.CITY and d.keep_point


def test_country_hint_filters_other_countries():
    cands = [place("1", "Van", "TR", 38.49, 43.38, 370000, "PPLA"), place("2", "Van", "US", 32.0, -95.0, 2000)]
    d = decide(parse_name("Van"), cands, country_hint="TR", is_country_name=False, role=R.EVENT_SITE)
    assert d.candidate.ref == "1"


def test_ambiguous_places_stay_unresolved():
    cands = [place("1", "Springfield", "US", 39.8, -89.6, 114000), place("2", "Springfield", "US", 37.2, -93.3, 169000)]
    d = decide(parse_name("Springfield"), cands, country_hint="US", is_country_name=False, role=R.EVENT_SITE)
    assert d.status == "ambiguous" and d.candidate is None and d.precision == P.COUNTRY and d.alternatives


def test_qualifier_disambiguates():
    cands = [
        place("1", "Springfield", "US", 39.8, -89.6, 114000, admins=("illinois",)),
        place("2", "Springfield", "US", 37.2, -93.3, 169000, admins=("missouri",)),
    ]
    d = decide(parse_name("Springfield, Illinois"), cands, country_hint="US", is_country_name=False, role=None)
    assert d.candidate.ref == "1"


def test_dominant_population_wins_and_duplicates_collapse():
    cands = [place("1", "Ankara", "TR", 39.92, 32.85, 3_500_000, "PPLC"), place("2", "Ankara", "TR", 40.5, 30.0, 900)]
    assert decide(parse_name("Ankara"), cands, country_hint="TR", is_country_name=False, role=None).candidate.ref == "1"
    dup = [place("1", "Gaza", "PS", 31.50, 34.46, 410000, "PPLA"), place("2", "Gaza", "PS", 31.52, 34.45, 0)]
    assert decide(parse_name("Gaza"), dup, country_hint="PS", is_country_name=False, role=None).status == "resolved"


def test_directional_gives_area_not_point():
    d = decide(
        parse_name("northern Aleppo"),
        [place("1", "Aleppo", "SY", 36.2, 37.15, 1_800_000, "PPLA", a2=7)],
        country_hint="SY",
        is_country_name=False,
        role=R.EVENT_SITE,
    )
    assert d.precision == P.ADMIN2 and not d.keep_point


def test_admin_hint_prefers_area():
    cands = [place("1", "Van", "TR", 38.49, 43.38, 370000, "PPLA"), admin("admin1", "TUR-ADM1-1", "Van", "TR")]
    d = decide(parse_name("Van province"), cands, country_hint="TR", is_country_name=False, role=None)
    assert d.precision == P.ADMIN1 and d.candidate.kind == "admin1" and not d.keep_point


def test_force_position_is_dropped():
    d = decide(
        parse_name("Kherson"),
        [place("1", "Kherson", "UA", 46.6, 32.6, 280000)],
        country_hint="UA",
        is_country_name=False,
        role=R.FORCE_POSITION,
    )
    assert d.status == "dropped" and d.candidate is None


def test_reported_origin_never_keeps_a_point():
    d = decide(
        parse_name("Sanaa"),
        [place("1", "Sanaa", "YE", 15.35, 44.2, 1_900_000, "PPLC")],
        country_hint="YE",
        is_country_name=False,
        role=R.REPORTED_ORIGIN,
    )
    assert d.status == "resolved" and not d.keep_point and d.precision == P.ADMIN1


def test_sublocal_and_country_and_missing():
    assert (
        decide(parse_name("Yavansu Mahallesi"), [], country_hint="TR", is_country_name=False, role=None).status
        == "sublocal"
    )
    assert decide(parse_name("Italy"), [], country_hint="IT", is_country_name=True, role=None).precision == P.COUNTRY
    d = decide(parse_name("Atlantis"), [], country_hint=None, is_country_name=False, role=None)
    assert d.status == "not_found" and d.precision == P.UNKNOWN


def test_unmatched_qualifier_does_not_fall_back():
    state = admin("admin1", "USA-ADM1-WA", "Washington", "US")
    state = Candidate(**{**state.__dict__, "admin_names": ("united states",)})
    d = decide(parse_name("Washington, D.C."), [state], country_hint="US", is_country_name=False, role=None)
    assert d.status == "ambiguous" and d.candidate is None and "qualifier" in d.reason
    dc = place("1", "Washington", "US", 38.9, -77.04, 689545, "PPLC", admins=("washington d c", "united states"))
    d = decide(parse_name("Washington, D.C."), [state, dc], country_hint="US", is_country_name=False, role=None)
    assert d.candidate is dc


def test_generic_terms_are_not_places():
    gulf = admin("admin2", "USA-ADM2-GULF", "Gulf", "US")
    for name in ("Gulf", "the Gulf", "border", "Middle East"):
        d = decide(parse_name(name), [gulf], country_hint="US", is_country_name=False, role=None)
        assert d.status == "not_found" and d.candidate is None, name


def test_military_installation_never_gets_a_point():
    fort = place("5", "Fort Irwin", "US", 35.26, -116.68, 8845, a2=77)
    d = decide(parse_name("Fort Irwin"), [fort], country_hint="US", is_country_name=False, role=None)
    assert d.status == "resolved" and not d.keep_point and d.precision == P.ADMIN2
    assert "military installation" in d.reason
    assert parse_name("İncirlik Üssü").facility and parse_name("Camp Lejeune").facility
    assert not parse_name("Fortaleza").facility


def test_ambiguous_towns_fall_back_to_unique_admin_area():
    towns = [place("1", "California", "US", 40.0, -80.0, 6000), place("2", "California", "US", 38.6, -92.6, 4300)]
    state = Candidate("admin1", "USA-CA", "California", "US", admin1_id=10)
    d = decide(parse_name("California"), [*towns, state], country_hint="US", is_country_name=False, role=None)
    assert d.candidate is state and d.precision == P.ADMIN1


def test_district_needs_its_seat_among_the_towns():
    seat = place("1", "Delice", "TR", 39.95, 34.03, 5000, a2=42)
    village = place("2", "Delice", "TR", 37.0, 30.0, 900, a2=99)
    dist = Candidate("admin2", "TUR-DELICE", "Delice", "TR", admin2_id=42)
    d = decide(parse_name("Delice"), [seat, village, dist], country_hint="TR", is_country_name=False, role=None)
    assert d.candidate is dist and d.precision == P.ADMIN2
    parish = Candidate("admin2", "USA-FRANKLIN-PARISH", "Franklin", "US", admin2_id=500)
    towns = [
        place("3", "Franklin", "US", 29.79, -91.5, 7000, a2=600),
        place("4", "Franklin", "US", 30.8, -90.1, 900, a2=700),
    ]
    d = decide(parse_name("Franklin"), [*towns, parish], country_hint="US", is_country_name=False, role=None)
    assert d.status == "ambiguous"


def test_disputed_territory_country_codes():
    wb = Candidate("admin1", "WB", "West Bank", None, admin1_id=7)
    d = decide(parse_name("West Bank"), [wb], country_hint="PS", is_country_name=False, role=None)
    assert d.candidate is wb
    gaza = place("9", "Gaza", "PS", 31.5, 34.47, 410000)
    d = decide(parse_name("Gaza"), [gaza], country_hint="IL", is_country_name=False, role=None)
    assert d.candidate is gaza
    stray = place("10", "Nowhere", None, 0, 0, 1)
    assert decide(parse_name("Nowhere"), [stray], country_hint="FR", is_country_name=False, role=None).candidate is None
