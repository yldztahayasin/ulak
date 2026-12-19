"""Calls the LLM, validates JSON against the Pydantic contract, retries with the validator error, then falls
back to the next provider. Every attempt is recorded for ai_processing_logs."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.ai.prompts import repair_message, shorter_message
from app.ai.providers import ChatMessage, LLMError, LLMProvider, ProviderUnavailableError
from app.ai.schemas import Extraction, llm_json_schema


@dataclass
class Attempt:
    attempt: int
    model: str
    status: str  # ok | invalid_json | schema_error | provider_error | unavailable
    error: str | None = None
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    output: dict | None = None


@dataclass
class ExtractionRun:
    extraction: Extraction | None
    model_version: str | None
    attempts: list[Attempt] = field(default_factory=list)


def parse_extraction(text: str) -> tuple[Extraction | None, str, str | None, dict | None]:
    """-> (extraction, status, error, raw_dict)"""
    cleaned = text.strip()
    if cleaned.startswith("```"):  # tolerate fenced output from providers without constrained decoding
        cleaned = cleaned.strip("`")
        cleaned = cleaned[cleaned.find("{") :] if "{" in cleaned else cleaned
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return None, "invalid_json", f"Invalid JSON: {exc}", None
    if not isinstance(data, dict):
        return None, "schema_error", "Top-level value must be a JSON object", None
    try:
        return Extraction.model_validate(data), "ok", None, data
    except ValidationError as exc:
        return None, "schema_error", exc.json(include_url=False)[:2000], data


def run_extraction(
    providers: list[LLMProvider], messages: list[ChatMessage], max_retries: int = 2, schema: dict | None = None
) -> ExtractionRun:
    attempts: list[Attempt] = []
    schema = schema or llm_json_schema()
    n = 0
    for provider in providers:
        convo = list(messages)
        cut_off = False
        for _ in range(max_retries + 1):
            n += 1
            try:
                resp = provider.chat(convo, json_schema=schema)
            except ProviderUnavailableError as exc:
                attempts.append(Attempt(n, provider.config.model, "unavailable", str(exc)[:500]))
                break  # next provider
            except LLMError as exc:
                attempts.append(Attempt(n, provider.config.model, "provider_error", str(exc)[:500]))
                continue
            extraction, status, error, raw = parse_extraction(resp.text)
            attempts.append(
                Attempt(
                    n,
                    resp.model,
                    status,
                    error,
                    resp.latency_ms,
                    resp.input_tokens,
                    resp.output_tokens,
                    raw if raw is not None else {"text": resp.text[:4000]},
                )
            )
            if extraction is not None:
                return ExtractionRun(extraction, resp.model, attempts)
            if status == "invalid_json" and (resp.output_tokens or 0) >= provider.config.max_tokens:
                # cut off at the output limit: same input would give the same cut -> one shorter try, then move on
                if cut_off:
                    break
                cut_off = True
                convo = [*messages, shorter_message()]
                continue
            convo = [*convo, ChatMessage("assistant", resp.text[:4000]), repair_message(error or status)]
    return ExtractionRun(None, None, attempts)
