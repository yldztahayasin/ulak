"""Idempotent seed loader: `python -m seeds.run`.

Seeds reference data only (taxonomy, countries, roles, defaults). It never creates demo events.
Existing rows are left untouched so admin edits are preserved.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import yaml
from babel import Locale
from babel.core import get_global
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import get_sessionmaker
from app.models import AIModel, Category, Country, Permission, Role, Source, Subcategory, SystemSetting, User

log = logging.getLogger("seeds")
SEED_DIR = Path(__file__).parent

# CLDR codes that are not sovereign/dependent territories (groupings, pseudo-locales, reserved).
NON_COUNTRY_CODES = {"EU", "EZ", "UN", "QO", "ZZ", "XA", "XB", "AC", "CP", "DG", "EA", "IC", "TA", "CQ"}

PERMISSIONS = {
    "events:read": "Olayları görüntüleme",
    "assistant:use": "YZ asistanına soru sorma",
    "events:review": "Olay inceleme / birleştirme / ayırma",
    "sources:read": "Kaynakları görüntüleme",
    "sources:write": "Kaynak ekleme / düzenleme / tarama tetikleme",
    "categories:write": "Kategori yönetimi",
    "ai:admin": "Yapay zekâ model yönetimi",
    "settings:write": "Sistem ayarları",
    "users:admin": "Kullanıcı ve yetki yönetimi",
    "reports:write": "Rapor oluşturma",
    "documents:upload": "Belge yükleme (PDF/DOCX/TXT/HTML)",
}

# Permissions added after the first release are granted to existing default roles by the seed.
NEW_PERMISSIONS = {"assistant:use", "documents:upload"}

ROLES = {
    "admin": list(PERMISSIONS),
    "analyst": ["events:read", "sources:read", "reports:write", "assistant:use", "documents:upload"],
    "reviewer": ["events:read", "events:review", "sources:read", "assistant:use"],
    "viewer": ["events:read", "sources:read", "assistant:use"],
}

DEFAULT_SETTINGS = {
    "dedup.cosine_threshold": (0.85, "Bu cosine ve üstü: diğer koşullar sağlanırsa otomatik birleştirme"),
    "dedup.anchor_cosine_threshold": (
        0.70,
        "Bu cosine ve üstü: aynı kategori + ülke örtüşmesi ≥0.5 + ortak çapa (sayı/kısaltma) ile birleştirme",
    ),
    "dedup.candidate_threshold": (0.62, "Bu cosine ve üstü: insan incelemesi için aday eşleşme"),
    "dedup.simhash_max_distance": (6, "Olay eşleştirmede SimHash Hamming mesafesi üst sınırı (64 bit)"),
    "dedup.date_window_days": (3, "Olay eşleştirme tarih penceresi (gün)"),
    "dedup.require_country_overlap": (True, "Eşleşme için en az bir ortak ülke gerekli"),
    "dedup.require_same_category": (True, "Eşleşme için aynı kategori gerekli"),
    "ai.relevance_threshold": (0.5, "Anlamsal ilgi filtresi eşiği (0-1); yükseldikçe daha az haber modele gider"),
    "ai.max_json_retries": (2, "Geçersiz LLM JSON çıktısı için yeniden deneme sayısı"),
    "map.conflict_delay_days": (30, "Çatışma verisi harita gecikmesi (gün)"),
    "ui.default_locale": ("tr", "Varsayılan arayüz dili"),
    # cost estimates on the admin capacity panel; empty = "not set" (no invented defaults)
    "queue.priority": (None, "YZ kuyruğunda ülke önceliği (Kuyruk sayfası); boş = varsayılan"),
    "cost.gpu_watts": (None, "GPU'nun model çalışırken çektiği güç (W); elektrik tahmini için"),
    "cost.kwh_price": (None, "Elektrik birim fiyatı (1 kWh, cost.currency cinsinden)"),
    "cost.currency": ("TRY", "Maliyet para birimi"),
    "cost.model_prices": (
        {},
        "Harici API fiyatları: {ai_models.name: {input_per_mtok, output_per_mtok}} (1M token başına, cost.currency)",
    ),
    # "what would the same tokens cost on a hosted API" (admin capacity panel). List prices, USD per 1M tokens,
    # standard tier, short context; Batch API = 50% on both. Update here or via PATCH /settings when prices change.
    "cost.compare_prices": (
        {
            "currency": "USD",
            "batch_discount": 0.5,
            "models": [
                {"label": "Claude Fable 5.2", "vendor": "Anthropic", "input_per_mtok": 8.0, "output_per_mtok": 40.0},
                {"label": "Claude Opus 5.5", "vendor": "Anthropic", "input_per_mtok": 4.0, "output_per_mtok": 20.0},
                {"label": "Claude Sonnet 5.5", "vendor": "Anthropic", "input_per_mtok": 2.0, "output_per_mtok": 10.0},
                {"label": "Claude Haiku 5.5", "vendor": "Anthropic", "input_per_mtok": 0.10, "output_per_mtok": 0.50},
                {"label": "GPT-6.3 Astra", "vendor": "OpenAI", "input_per_mtok": 8.0, "output_per_mtok": 40.0},
                {"label": "GPT-6.2 Sol", "vendor": "OpenAI", "input_per_mtok": 2.0, "output_per_mtok": 10.0},
                {"label": "GPT-6.1 Terra", "vendor": "OpenAI", "input_per_mtok": 1.0, "output_per_mtok": 5.0},
                {"label": "GPT-6 Luna", "vendor": "OpenAI", "input_per_mtok": 0.10, "output_per_mtok": 0.50},
            ],
            "as_of": "2026-12-18",
            "sources": [
                "https://platform.claude.com/docs/en/about-claude/pricing (liste 2026-11-03)",
                "https://developers.openai.com/api/docs/pricing",
            ],
        },
        "Karşılaştırma: aynı token'lar barındırılan API'de ne tutardı (liste fiyatı, USD / 1M token)",
    ),
}


def seed_categories(db: Session) -> int:
    data = yaml.safe_load((SEED_DIR / "categories.yaml").read_text(encoding="utf-8"))
    created = 0
    for order, item in enumerate(data):
        cat = db.scalar(select(Category).where(Category.slug == item["slug"]))
        if cat is None:
            cat = Category(
                slug=item["slug"],
                name_tr=item["name_tr"],
                name_en=item["name_en"],
                color=item.get("color"),
                icon=item.get("icon"),
                sort_order=order,
            )
            db.add(cat)
            db.flush()
            created += 1
        existing = {s.slug for s in cat.subcategories}
        for sub_order, sub in enumerate(item.get("subcategories", [])):
            if sub["slug"] not in existing:
                db.add(
                    Subcategory(
                        category_id=cat.id,
                        slug=sub["slug"],
                        name_tr=sub["name_tr"],
                        name_en=sub["name_en"],
                        sort_order=sub_order,
                    )
                )
                created += 1
    return created


def country_names() -> dict[str, tuple[str, str]]:
    tr, en = Locale("tr").territories, Locale("en").territories
    deprecated = set(get_global("territory_aliases"))
    return {
        code: (tr.get(code, en[code]), en[code])
        for code in en
        if len(code) == 2 and code.isalpha() and code not in NON_COUNTRY_CODES and code not in deprecated
    }


def seed_countries(db: Session) -> int:
    have = set(db.scalars(select(Country.iso2)))
    created = 0
    for iso2, (name_tr, name_en) in sorted(country_names().items()):
        if iso2 not in have:
            db.add(Country(iso2=iso2, name_tr=name_tr, name_en=name_en, geo_source="CLDR (names only)"))
            created += 1
    return created


def seed_roles(db: Session) -> int:
    perms = {p.code: p for p in db.scalars(select(Permission))}
    for code, desc in PERMISSIONS.items():
        if code not in perms:
            perms[code] = Permission(code=code, description=desc)
            db.add(perms[code])
    created = 0
    for name, codes in ROLES.items():
        role = db.scalar(select(Role).where(Role.name == name))
        if role is None:
            db.add(Role(name=name, permissions=[perms[c] for c in codes]))
            created += 1
        else:  # additive only: new permissions introduced by later phases; never removes admin changes
            have = {p.code for p in role.permissions}
            role.permissions.extend(perms[c] for c in codes if c not in have and c in NEW_PERMISSIONS)
    return created


def seed_settings(db: Session) -> int:
    created = 0
    for key, (value, desc) in DEFAULT_SETTINGS.items():
        if db.get(SystemSetting, key) is None:
            db.add(SystemSetting(key=key, value=value, description=desc, is_public=key.startswith(("ui.", "map."))))
            created += 1
    return created


def seed_ai_models(db: Session) -> int:
    s = get_settings()
    wanted = [
        dict(
            name="ollama-chat-default",
            provider="ollama",
            model=s.llm_model,
            purpose="chat",
            is_default=True,
            is_active=True,
            temperature=0.0,
            max_tokens=2048,
            timeout_seconds=120,
            batch_size=1,
            concurrency=1,
        ),
        dict(
            name="ollama-chat-fallback",
            provider="ollama",
            model=s.llm_fallback_model,
            purpose="chat",
            is_active=True,
            temperature=0.0,
            max_tokens=2048,
            timeout_seconds=120,
            batch_size=1,
            concurrency=1,
        ),
        dict(
            name="ollama-embedding",
            provider="ollama",
            model=s.embedding_model,
            purpose="embedding",
            is_default=True,
            is_active=True,
            timeout_seconds=60,
            batch_size=16,
            concurrency=1,
        ),
    ]
    created = 0
    for row in wanted:
        if db.scalar(select(AIModel).where(AIModel.name == row["name"])) is None:
            db.add(AIModel(base_url=s.ollama_base_url, is_local=True, **row))
            created += 1
    db.flush()
    default = db.scalar(select(AIModel).where(AIModel.name == "ollama-chat-default"))
    fallback = db.scalar(select(AIModel).where(AIModel.name == "ollama-chat-fallback"))
    if default and fallback and default.fallback_model_id is None:
        default.fallback_model_id = fallback.id
    return created


def seed_admin(db: Session) -> int:
    s = get_settings()
    if not s.bootstrap_admin_password or db.scalar(select(User).limit(1)) is not None:
        return 0
    admin_role = db.scalar(select(Role).where(Role.name == "admin"))
    db.add(
        User(
            email=s.bootstrap_admin_email.lower(),
            full_name="Administrator",
            password_hash=hash_password(s.bootstrap_admin_password),
            roles=[admin_role],
        )
    )
    return 1


def seed_sources(db: Session) -> int:
    data = yaml.safe_load((SEED_DIR / "sources.yaml").read_text(encoding="utf-8"))
    have = {s.slug: s for s in db.scalars(select(Source))}
    created = 0
    for row in data:
        if row["slug"] not in have:
            db.add(Source(**row))
            created += 1
        elif row.get("config"):
            # new option keys reach existing installs; values an admin already set are never overwritten
            src = have[row["slug"]]
            missing = {k: v for k, v in row["config"].items() if k not in (src.config or {})}
            if missing:
                src.config = {**(src.config or {}), **missing}
    return created


BOUNDARY_FILE = Path(__file__).parent / "data" / "ne_50m_admin_0_countries.geojson"
BOUNDARY_SOURCE = "Natural Earth 1:50m admin-0 v5.1.2 (public domain); centroid = NE label point"
BOUNDARY_SHA256 = "3e458fc036ad0a66411f2c1e6cac49c5d7bfb81cb1123bc513b22511a2b7fdeb"


def seed_boundaries(db: Session) -> int:
    """Country display geometry from Natural Earth (de facto boundaries; shown as representative in the UI).

    Only countries already in the table are updated; the label point is a display anchor for country-level
    data, never an event location.
    """
    import hashlib

    loaded = db.scalar(text("SELECT count(*) FROM countries WHERE geo_source = :s"), {"s": BOUNDARY_SOURCE})
    if loaded or not BOUNDARY_FILE.exists():  # already loaded with this dataset version (admin edits kept)
        return 0
    raw = BOUNDARY_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BOUNDARY_SHA256:
        raise RuntimeError(f"{BOUNDARY_FILE.name}: checksum mismatch, refusing to load")
    have = set(db.scalars(text("SELECT iso2 FROM countries")))
    by_iso: dict[str, list[dict]] = {}
    labels: dict[str, tuple[float, float]] = {}
    for f in json.loads(raw)["features"]:
        p = f["properties"]
        iso = p.get("ISO_A2_EH") or p.get("ISO_A2")
        if not iso or iso == "-99" or iso not in have:
            continue
        by_iso.setdefault(iso, []).append(f["geometry"])
        if iso not in labels or p.get("TYPE") in ("Sovereign country", "Country"):
            labels[iso] = (float(p["LABEL_X"]), float(p["LABEL_Y"]))
    for iso, geoms in by_iso.items():
        db.execute(
            text(
                "UPDATE countries SET boundary = ("
                "  SELECT ST_Multi(ST_CollectionExtract(ST_MakeValid("
                "    ST_Union(ST_SetSRID(ST_GeomFromGeoJSON(g), 4326))), 3))"
                "  FROM unnest(CAST(:geoms AS text[])) AS g),"
                " centroid = ST_SetSRID(ST_MakePoint(:x, :y), 4326), geo_source = :s WHERE iso2 = :iso"
            ),
            {
                "geoms": [json.dumps(g) for g in geoms],
                "x": labels[iso][0],
                "y": labels[iso][1],
                "s": BOUNDARY_SOURCE,
                "iso": iso,
            },
        )
    return len(by_iso)


# Codes where Natural Earth has no ISO_A3 but international datasets use a user-assigned code.
ISO3_OVERRIDES = {"XK": "XKX"}


def seed_iso3(db: Session) -> int:
    """Fill countries.iso3 (needed to join statistical datasets) from the pinned Natural Earth file."""
    if not db.scalar(text("SELECT count(*) FROM countries WHERE iso3 IS NULL")) or not BOUNDARY_FILE.exists():
        return 0
    taken = set(db.scalars(text("SELECT iso3 FROM countries WHERE iso3 IS NOT NULL")))
    codes: dict[str, str] = dict(ISO3_OVERRIDES)
    for f in json.loads(BOUNDARY_FILE.read_bytes())["features"]:
        p = f["properties"]
        iso2, iso3 = p.get("ISO_A2_EH") or p.get("ISO_A2"), p.get("ISO_A3_EH") or p.get("ISO_A3")
        if iso2 and iso3 and "-99" not in (iso2, iso3):
            codes.setdefault(iso2, iso3)
    n = 0
    for iso2 in db.scalars(text("SELECT iso2 FROM countries WHERE iso3 IS NULL")).all():
        iso3 = codes.get(iso2)
        if iso3 and iso3 not in taken:
            db.execute(text("UPDATE countries SET iso3 = :c WHERE iso2 = :i"), {"c": iso3, "i": iso2})
            taken.add(iso3)
            n += 1
    return n


def run(db: Session) -> dict[str, int]:
    result = {
        "categories": seed_categories(db),
        "countries": seed_countries(db),
        "sources": seed_sources(db),
        "roles": seed_roles(db),
        "settings": seed_settings(db),
        "ai_models": seed_ai_models(db),
    }
    db.flush()
    result["boundaries"] = seed_boundaries(db)
    result["iso3"] = seed_iso3(db)
    result["admin"] = seed_admin(db)
    db.commit()
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    with get_sessionmaker()() as session:
        log.info("seed result: %s", run(session))
