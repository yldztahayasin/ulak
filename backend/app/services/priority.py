"""Country-based order of the AI queue: configuration (system setting `queue.priority`), scoring, admin overview.

Scores are refreshed by dispatch_pending (every 2 minutes) and when an administrator saves the configuration, so
the automatic part follows the recent events. Rules: domain/priority.py."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, aliased

from app.ai.text import build_clean_text
from app.domain import priority as rules
from app.domain.enums import DataOrigin, ProcessingStatus
from app.models import Country, Event, EventCountry, RawDocument, SystemSetting

log = logging.getLogger(__name__)
KEY = "queue.priority"
IMPACT_DAYS, SUGGEST_DAYS, SUGGEST_MIN_EVENTS = 30, 90, 3
HOME = "TR"


class Group(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(pattern=r"^[a-z0-9_]{1,40}$")
    name: str = Field(min_length=1, max_length=80)
    weight: int = Field(ge=0, le=100)
    countries: list[str] = Field(default_factory=list, max_length=250)

    @field_validator("countries")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(x.strip().upper() for x in v))


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    groups: list[Group] = Field(max_length=20)
    impact_max: int = Field(default=45, ge=0, le=100, description="Highest automatic weight (0 = off)")
    newest_share: int = Field(default=20, ge=0, le=100, description="% of each batch sent newest first, any country")

    @model_validator(mode="after")
    def _keys(self) -> Config:
        keys = [g.key for g in self.groups]
        if len(set(keys)) != len(keys) or "impact" in keys:
            raise ValueError("group keys must be unique and not 'impact'")
        return self


# Starting point, editable by administrators. The partner list is an editorial default, not derived from our data.
DEFAULT = Config(
    groups=[
        Group(key="turkiye", name="Türkiye", weight=100, countries=["TR"]),
        Group(
            key="neighbours",
            name="Komşular",
            weight=85,
            countries=["GR", "BG", "GE", "AM", "AZ", "IR", "IQ", "SY", "CY"],
        ),
        Group(
            key="partners",
            name="En çok etkileşilen ülkeler",
            weight=70,
            countries=["US", "RU", "UA", "DE", "GB", "FR", "IT", "IL", "PS", "EG", "LY", "SA", "AE", "QA", "PK", "CN"],
        ),
        Group(
            key="balkans",
            name="Balkanlar",
            weight=55,
            countries=["AL", "BA", "HR", "XK", "ME", "MK", "RS", "SI", "RO", "MD"],
        ),
        Group(key="central_asia", name="Orta Asya", weight=55, countries=["KZ", "KG", "TJ", "TM", "UZ"]),
        Group(
            key="mena",
            name="Orta Doğu ve Kuzey Afrika",
            weight=50,
            countries=["LB", "JO", "KW", "BH", "OM", "YE", "TN", "DZ", "MA", "SD"],
        ),
    ]
)


def load(db: Session) -> Config:
    row = db.get(SystemSetting, KEY)
    if row is None or row.value is None:
        return DEFAULT
    try:
        return Config.model_validate(row.value)
    except ValidationError as exc:  # edited through the generic settings API: never stop the queue for it
        log.warning("%s is invalid, using defaults: %s", KEY, exc.error_count())
        return DEFAULT


def _recent_events(days: int):
    return (
        Event.data_origin != DataOrigin.DEMO,
        Event.hidden_at.is_(None),
        Event.created_at >= datetime.now(UTC) - timedelta(days=days),
    )


def event_counts(db: Session) -> dict[str, int]:
    return dict(
        db.execute(
            select(EventCountry.country_iso2, func.count())
            .join(Event, Event.id == EventCountry.event_id)
            .where(*_recent_events(IMPACT_DAYS))
            .group_by(EventCountry.country_iso2)
        ).all()
    )


def weights(db: Session, cfg: Config) -> dict[str, tuple[float, str]]:
    # scaled among the countries outside the groups: next to the US or Russia all others would end up below the
    # weight of a report that names no country, i.e. without any effect
    listed = {c for g in cfg.groups for c in g.countries}
    others = {k: n for k, n in event_counts(db).items() if k not in listed}
    return rules.country_weights(
        ((g.key, g.weight, g.countries) for g in cfg.groups), rules.impact_weights(others, cfg.impact_max)
    )


def refresh(db: Session, cfg: Config | None = None) -> int:
    """Read the wording of new pending reports once, then bring every pending score up to date. -> rows changed"""
    cfg = cfg or load(db)
    if not cfg.enabled:
        return 0
    pending = RawDocument.status == ProcessingStatus.PENDING
    version = RawDocument.priority_facts["v"].as_integer()
    new = db.execute(
        select(RawDocument.id, RawDocument.title, RawDocument.raw_content)
        .where(pending, RawDocument.priority_facts.is_(None) | (version != rules.FACTS_VERSION))
        .order_by(RawDocument.id)
    ).all()
    if new:
        names = db.execute(select(Country.iso2, Country.name_tr, Country.name_en)).all()
        matcher = rules.CountryMatcher((iso, n) for iso, tr, en in names for n in (tr, en) if n)
        rows = [
            {"id": i, "priority_facts": rules.facts(t, build_clean_text(None, body), matcher)} for i, t, body in new
        ]
        db.execute(update(RawDocument), rows)
    w = weights(db, cfg)
    changed = [
        {"id": i, "priority_score": s}
        for i, f, old in db.execute(
            select(RawDocument.id, RawDocument.priority_facts, RawDocument.priority_score)
            .where(pending, RawDocument.priority_facts.is_not(None))
            .order_by(RawDocument.id)
        )
        if (s := rules.score(f, w).value) != old
    ]
    if changed:
        db.execute(update(RawDocument), changed)
    db.commit()
    return len(changed)


def newest_first() -> tuple:
    return (RawDocument.published_at.desc().nulls_last(), RawDocument.fetched_at.desc(), RawDocument.id)


def order(cfg: Config) -> tuple:
    return (RawDocument.priority_score.desc().nulls_last(), *newest_first()) if cfg.enabled else newest_first()


def next_documents(db: Session, limit: int) -> list:
    """Ids for the next batch: highest score first, plus a share taken newest first so nothing waits forever."""
    cfg = load(db)
    base = select(RawDocument.id).where(RawDocument.status == ProcessingStatus.PENDING)
    share = round(limit * cfg.newest_share / 100) if cfg.enabled else 0
    ids = list(db.scalars(base.order_by(*order(cfg)).limit(limit - share)))
    if share:
        ids += db.scalars(base.where(RawDocument.id.not_in(ids)).order_by(*newest_first()).limit(share))
    return ids


def overview(db: Session) -> dict:
    cfg = load(db)
    events = event_counts(db)
    w = weights(db, cfg)
    by_group: Counter[str] = Counter()
    for f in db.scalars(select(RawDocument.priority_facts).where(RawDocument.status == ProcessingStatus.PENDING)):
        by_group["unscored" if f is None else rules.score(f, w).group or "none"] += 1
    other = aliased(EventCountry)
    n = func.count()
    together = db.execute(
        select(other.country_iso2, n)
        .select_from(EventCountry)
        .join(Event, Event.id == EventCountry.event_id)
        .join(other, (other.event_id == EventCountry.event_id) & (other.country_iso2 != HOME))
        .where(EventCountry.country_iso2 == HOME, *_recent_events(SUGGEST_DAYS))
        .group_by(other.country_iso2)
        .having(n >= SUGGEST_MIN_EVENTS)
        .order_by(n.desc(), other.country_iso2)
        .limit(20)
    ).all()
    listed = {c for g in cfg.groups for c in g.countries}
    auto = sorted(((k, v[0]) for k, v in w.items() if v[1] == "impact"), key=lambda x: (-x[1], x[0]))
    return {
        "config": cfg.model_dump(),
        "defaults": DEFAULT.model_dump(),
        "pending_by_group": dict(by_group),
        "impact_days": IMPACT_DAYS,
        "impact": [{"iso2": k, "weight": v, "events": events.get(k, 0)} for k, v in auto[:20]],
        "suggest_days": SUGGEST_DAYS,
        "suggest_min_events": SUGGEST_MIN_EVENTS,
        "suggestions": [{"iso2": k, "events": c} for k, c in together if k not in listed],
    }


def save(db: Session, cfg: Config, user_id) -> dict | None:
    """-> previous value. Unknown country codes raise ValueError."""
    wanted = {c for g in cfg.groups for c in g.countries}
    unknown = wanted - set(db.scalars(select(Country.iso2).where(Country.iso2.in_(wanted))))
    if unknown:
        raise ValueError("unknown country: " + ", ".join(sorted(unknown)))
    row = db.get(SystemSetting, KEY)
    if row is None:
        row = SystemSetting(key=KEY, description="YZ kuyruğunda ülke önceliği (Kuyruk sayfası)", is_public=False)
        db.add(row)
    old, row.value, row.updated_by = row.value, cfg.model_dump(), user_id
    return old
