"""LLM provider abstraction. Providers only *generate text*: they have no tools, cannot run commands and
cannot touch the database. API keys come from the environment and never leave the server."""

from __future__ import annotations

import copy
import json
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import Settings, get_settings

CONNECT_TIMEOUT_SECONDS = 5.0


@dataclass
class ChatMessage:
    role: str  # system | user | assistant
    content: str
    images: list[str] | None = None  # base64 JPEG/PNG; local Ollama only (see OllamaProvider)


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None


@dataclass
class ModelConfig:
    provider: str
    model: str
    base_url: str | None = None
    temperature: float = 0.1
    max_tokens: int = 2048
    timeout_seconds: int = 180
    num_ctx: int = 8192


class LLMError(Exception):
    pass


class ProviderUnavailableError(LLMError):
    pass


class LLMProvider(Protocol):
    config: ModelConfig

    def chat(self, messages: list[ChatMessage], json_schema: dict | None = None) -> LLMResponse: ...


def inline_refs(schema: dict) -> dict:
    """Resolve local $ref/$defs (some constrained decoders do not follow references)."""
    schema = copy.deepcopy(schema)
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                merged = {**resolve(defs[name]), **{k: v for k, v in node.items() if k != "$ref"}}
                return merged
            return {k: resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


def _no_images(messages: list[ChatMessage]) -> None:
    if any(m.images for m in messages):
        raise LLMError("images are analysed only by a local Ollama model")


class OllamaProvider:
    def __init__(self, config: ModelConfig, settings: Settings | None = None, transport=None):
        self.config, self.settings = config, settings or get_settings()
        self._transport = transport

    def chat(self, messages: list[ChatMessage], json_schema: dict | None = None) -> LLMResponse:
        body: dict[str, Any] = {
            "model": self.config.model,
            "stream": False,
            "think": False,
            "messages": [
                {"role": m.role, "content": m.content, **({"images": m.images} if m.images else {})} for m in messages
            ],
            "options": {
                "temperature": self.config.temperature,
                "num_predict": self.config.max_tokens,
                "num_ctx": self.config.num_ctx,
            },
        }
        if json_schema is not None:
            body["format"] = inline_refs(json_schema)
        url = (self.config.base_url or self.settings.ollama_base_url).rstrip("/") + "/api/chat"
        start = time.perf_counter()
        try:
            with httpx.Client(timeout=self.config.timeout_seconds, transport=self._transport) as c:
                r = c.post(url, json=body)
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"ollama unreachable: {exc}") from exc
        if r.status_code >= 400:
            raise LLMError(f"ollama HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
        return LLMResponse(
            text=data.get("message", {}).get("content", ""),
            model=f"ollama:{data.get('model', self.config.model)}",
            input_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"),
            latency_ms=int((time.perf_counter() - start) * 1000),
        )


class OpenAICompatibleProvider:
    """OpenAI and any OpenAI-compatible server (vLLM, LM Studio, llama.cpp server...)."""

    def __init__(self, config: ModelConfig, api_key: str, settings: Settings | None = None, transport=None):
        self.config, self.api_key, self.settings = config, api_key, settings or get_settings()
        self._transport = transport

    def chat(self, messages: list[ChatMessage], json_schema: dict | None = None) -> LLMResponse:
        _no_images(messages)
        body: dict[str, Any] = {
            "model": self.config.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        if json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "extraction", "schema": inline_refs(json_schema)},
            }
        if self.config.provider == "openai_compatible" and self.settings.openai_compatible_disable_thinking:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        base = (self.config.base_url or "https://api.openai.com/v1").rstrip("/")
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        # short connect limit: an unreachable network (e.g. off campus) must fall back quickly
        timeout = httpx.Timeout(self.config.timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS)
        start = time.perf_counter()
        try:
            with httpx.Client(timeout=timeout, transport=self._transport) as c:
                r = c.post(f"{base}/chat/completions", json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(str(exc)) from exc
        if r.status_code in (429, 503):  # rate limited / overloaded: no immediate retries, use the fallback model
            raise ProviderUnavailableError(f"HTTP {r.status_code}: rate limited or overloaded")
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
        usage = data.get("usage") or {}
        return LLMResponse(
            text=data["choices"][0]["message"]["content"] or "",
            model=f"{self.config.provider}:{data.get('model', self.config.model)}",
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            latency_ms=int((time.perf_counter() - start) * 1000),
        )


class AnthropicProvider:
    """Anthropic Messages API over HTTP. JSON is requested via the system prompt + schema and validated
    by Pydantic afterwards like every other provider."""

    API_URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, config: ModelConfig, api_key: str, transport=None):
        self.config, self.api_key, self._transport = config, api_key, transport

    def chat(self, messages: list[ChatMessage], json_schema: dict | None = None) -> LLMResponse:
        _no_images(messages)
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        if json_schema is not None:
            system += "\n\nRespond with a single JSON object matching this JSON schema, no prose:\n" + json.dumps(
                inline_refs(json_schema), ensure_ascii=False
            )
        body = {
            "model": self.config.model,
            "max_tokens": self.config.max_tokens,
            "temperature": self.config.temperature,
            "system": system,
            "messages": [{"role": m.role, "content": m.content} for m in messages if m.role != "system"],
        }
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
        start = time.perf_counter()
        try:
            with httpx.Client(timeout=self.config.timeout_seconds, transport=self._transport) as c:
                r = c.post(self.config.base_url or self.API_URL, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(str(exc)) from exc
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage") or {}
        return LLMResponse(
            text=text,
            model=f"anthropic:{data.get('model', self.config.model)}",
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            latency_ms=int((time.perf_counter() - start) * 1000),
        )


EXTERNAL_PROVIDERS = {"openai", "anthropic", "openai_compatible"}


def _is_local_url(url: str) -> bool:
    import ipaddress
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "").lower()
    if host in ("localhost", "host.docker.internal") or host.endswith((".local", ".internal", ".lan")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def build_provider(config: ModelConfig, settings: Settings | None = None) -> LLMProvider:
    s = settings or get_settings()
    if s.is_offline and config.provider in EXTERNAL_PROVIDERS:
        base = config.base_url or s.openai_compatible_base_url
        if not (config.provider == "openai_compatible" and base and _is_local_url(base)):
            raise ProviderUnavailableError(f"{config.provider} is disabled in offline mode (non-local endpoint)")
    if config.provider == "ollama":
        return OllamaProvider(config, s)
    if config.provider == "openai":
        if not s.openai_api_key:
            raise ProviderUnavailableError("OPENAI_API_KEY not set")
        return OpenAICompatibleProvider(config, s.openai_api_key, s)
    if config.provider == "openai_compatible":
        base = config.base_url or s.openai_compatible_base_url
        if not base:
            raise ProviderUnavailableError("OPENAI_COMPATIBLE_BASE_URL not set")
        return OpenAICompatibleProvider(ModelConfig(**{**config.__dict__, "base_url": base}), s.openai_api_key, s)
    if config.provider == "anthropic":
        if not s.anthropic_api_key:
            raise ProviderUnavailableError("ANTHROPIC_API_KEY not set")
        return AnthropicProvider(config, s.anthropic_api_key)
    raise ProviderUnavailableError(f"provider not supported: {config.provider} (hf_local is planned)")
