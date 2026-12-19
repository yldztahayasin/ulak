"""LLM output contract. Everything the model returns is validated here before it can touch the database.

Every factual field carries `evidence`: a verbatim quote from the document. Grounding (app/ai/grounding.py)
drops any value whose quote is not found in the source.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import EventStatus

PROMPT_VERSION = "extract-v6"  # v5: smaller wire schema, early exit for irrelevant documents; v6: stricter scope

CountryRole = Literal["party", "host", "participant", "target", "mentioned"]
OrgType = Literal["government", "military", "company", "international_org", "ngo", "other"]
LocationRoleX = Literal["event_site", "mentioned", "reported_origin", "force_position"]
ClaimType = Literal["agreement", "exercise", "procurement", "statement", "figure", "status", "other"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class XCountry(_Strict):
    name: str = Field(max_length=120, description="Country name exactly as written in the document")
    iso2: str | None = Field(default=None, description="ISO 3166-1 alpha-2 code if certain")
    role: CountryRole | None = None
    evidence: str = Field(max_length=400, description="Verbatim quote from the document mentioning this country")

    @field_validator("iso2")
    @classmethod
    def _iso(cls, v: str | None) -> str | None:
        return v.upper() if v and re.fullmatch(r"[A-Za-z]{2}", v) else None


class XOrganization(_Strict):
    name: str = Field(max_length=200)
    acronym: str | None = Field(default=None, max_length=40)
    org_type: OrgType | None = None
    country_iso2: str | None = None
    evidence: str = Field(max_length=400)


class XLocation(_Strict):
    name: str = Field(max_length=200, description="Place name as written (city/region). No coordinates.")
    country_iso2: str | None = None
    role: LocationRoleX | None = Field(
        default=None,
        description="event_site | mentioned | reported_origin (where an attack is said to come from) | "
        "force_position (where forces/weapons are, launch or firing point)",
    )
    evidence: str = Field(max_length=400)


class XDate(_Strict):
    year: int = Field(ge=1900, le=2100)
    month: int | None = Field(default=None, ge=1, le=12)
    day: int | None = Field(default=None, ge=1, le=31)
    evidence: str = Field(max_length=300, description="Verbatim quote containing the date")


class XClaim(_Strict):
    claim_type: ClaimType
    text: str = Field(max_length=400, description="One factual assertion, paraphrased neutrally")
    evidence: str = Field(max_length=500, description="Verbatim supporting quote")


class Extraction(_Strict):
    # Field order matters for autoregressive decoding: reason and category are written BEFORE the decision.
    relevance_reason: str | None = Field(default=None, max_length=300, description="Why it is / is not in scope")
    category: str | None = Field(default=None, description="Category slug from the provided list")
    subcategory: str | None = Field(default=None, description="'<category>.<subcategory>' from the taxonomy")
    is_relevant: bool
    event_status: EventStatus | None = None
    title_en: str | None = Field(default=None, max_length=300)
    title_tr: str | None = Field(default=None, max_length=300)
    summary_en: str | None = Field(default=None, max_length=1200)
    summary_tr: str | None = Field(default=None, max_length=1200)
    event_date: XDate | None = None
    countries: list[XCountry] = Field(default_factory=list, max_length=20)
    organizations: list[XOrganization] = Field(default_factory=list, max_length=20)
    locations: list[XLocation] = Field(default_factory=list, max_length=10)
    claims: list[XClaim] = Field(default_factory=list, max_length=8)
    keywords: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("event_status", mode="before")
    @classmethod
    def _status(cls, v):
        if isinstance(v, str):
            v = v.strip().lower()
            return v if v in {s.value for s in EventStatus} else None
        return v


def _require_all(node):
    if isinstance(node, dict):
        if node.get("type") == "object" and "properties" in node:
            node["required"] = list(node["properties"])  # every key must be emitted (null allowed)
        for v in node.values():
            _require_all(v)
    elif isinstance(node, list):
        for v in node:
            _require_all(v)
    return node


# Wire-only caps: what the model may WRITE. The Pydantic models above stay more tolerant. Measured 2026-12-18 on
# extract-v4: long Greek articles repeated one 200+ character quote for every place and were cut off at 2048
# tokens (invalid JSON, retried 3-4 times, ~3 h of model time a day).
MAX_ITEMS = {"countries": 5, "organizations": 3, "locations": 4, "claims": 3, "keywords": 5}
MAX_CHARS = {"relevance_reason": 160, "title_en": 160, "title_tr": 160, "summary_en": 400, "summary_tr": 400}
MAX_EVIDENCE, MAX_CLAIM_TEXT = 200, 200
DECISION_FIELDS = ("relevance_reason", "category", "subcategory", "is_relevant")


def _cap_string(node: dict, limit: int) -> None:
    for n in (node, *node.get("anyOf", [])):
        if n.get("type") == "string":
            n["maxLength"] = limit


def _shrink(schema: dict) -> None:
    props = schema["properties"]
    for k, n in MAX_ITEMS.items():
        props[k]["maxItems"] = n
    for k, n in MAX_CHARS.items():
        _cap_string(props[k], n)
    for d in schema.get("$defs", {}).values():
        for k, p in d.get("properties", {}).items():
            if k == "evidence":
                _cap_string(p, MAX_EVIDENCE)
            elif k == "text":
                _cap_string(p, MAX_CLAIM_TEXT)


def llm_json_schema(
    categories: list[str] | None = None, subcategories: list[str] | None = None, early_exit: bool = False
) -> dict:
    """JSON schema sent to the model (Ollama `format`, OpenAI `response_format`).

    All keys are required so constrained decoding cannot silently skip fields; unknown values are null.
    With a taxonomy, category/subcategory are constrained to existing slugs (no invented values).
    early_exit: an irrelevant document may stop after `is_relevant: false` (root anyOf; Ollama only, the OpenAI
    response_format needs an object at the root).
    """
    schema = _require_all(Extraction.model_json_schema())
    _shrink(schema)
    if categories:
        schema["properties"]["category"] = {"anyOf": [{"enum": sorted(categories)}, {"type": "null"}]}
    if subcategories:  # qualified as "<category>.<subcategory>" so the pairing is explicit
        schema["properties"]["subcategory"] = {"anyOf": [{"enum": sorted(set(subcategories))}, {"type": "null"}]}
    if not early_exit:
        return schema
    props = schema["properties"]
    stop = {
        "type": "object",
        "properties": {**{k: props[k] for k in DECISION_FIELDS}, "is_relevant": {"const": False}},
        "required": list(DECISION_FIELDS),
    }
    full = {
        "type": "object",
        "properties": {**props, "is_relevant": {"const": True}},
        "required": schema["required"],
    }
    return {"anyOf": [stop, full], "$defs": schema.get("$defs", {})}
