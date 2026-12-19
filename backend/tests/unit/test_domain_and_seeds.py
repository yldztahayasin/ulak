from pathlib import Path

import yaml
from pydantic import BaseModel

from app.domain.enums import DataOrigin, EventStatus, VerificationStatus
from app.services.audit import apply_update
from seeds.run import NON_COUNTRY_CODES, country_names


def test_required_enum_values():
    assert {e.value for e in EventStatus} == {
        "announced",
        "planned",
        "signed",
        "ongoing",
        "completed",
        "cancelled",
        "disputed",
        "unknown",
    }
    assert {e.value for e in VerificationStatus} == {
        "unverified",
        "single_source",
        "multiple_sources",
        "primary_source_supported",
        "human_reviewed",
        "disputed",
        "retracted",
    }
    assert DataOrigin.DEMO.value == "demo"


def test_category_seed_has_15_main_categories_with_unique_slugs():
    data = yaml.safe_load((Path(__file__).parents[2] / "seeds" / "categories.yaml").read_text(encoding="utf-8"))
    assert len(data) == 15
    slugs = [c["slug"] for c in data]
    assert len(set(slugs)) == 15
    for c in data:
        assert c["name_tr"] and c["name_en"]
        subs = [s["slug"] for s in c.get("subcategories", [])]
        assert len(subs) == len(set(subs))
    by_slug = {c["slug"]: c for c in data}
    assert len(by_slug["defense_agreements"]["subcategories"]) == 6
    assert len(by_slug["military_exercises"]["subcategories"]) == 5


def test_country_names_from_cldr():
    names = country_names()
    assert names["TR"] == ("Türkiye", "Türkiye")
    assert names["IT"][0] == "İtalya"
    assert not NON_COUNTRY_CODES & names.keys()
    assert 240 <= len(names) <= 260


def test_apply_update_only_changes_set_fields():
    class Obj:
        a = 1
        b = "x"

    class Upd(BaseModel):
        a: int | None = None
        b: str | None = None

    o = Obj()
    diff = apply_update(o, Upd(a=2))
    assert diff == {"a": {"old": 1, "new": 2}}
    assert o.a == 2 and o.b == "x"
    assert apply_update(o, Upd(a=2)) == {}
