from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    stratos_env: Literal["development", "production", "test"] = "development"
    stratos_mode: Literal["online", "offline"] = "online"
    default_locale: Literal["tr", "en"] = "tr"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://stratos:stratos@localhost:55432/stratos"
    redis_url: str = "redis://localhost:56379/0"

    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:5173"])

    jwt_secret: str = "change-me"
    jwt_access_ttl_minutes: int = 30
    jwt_refresh_ttl_days: int = 7
    bootstrap_admin_email: str = "admin@haberci.local"
    bootstrap_admin_password: str = ""

    llm_provider: Literal["ollama", "openai", "anthropic", "openai_compatible"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    llm_model: str = "qwen3:8b"
    llm_fallback_model: str = "qwen2.5:7b"
    # image -> place-name suggestions (Phase 3); local Ollama only, images never go to an external API
    vision_model: str = "qwen2.5vl:7b"
    # optional OSV-5M country hint service (compose profile "geoml"); empty -> no hints
    osv5m_url: str = ""
    osv5m_dir: str = "/geomodels/osv5m"
    # optional satellite image search (compose profile "satloc"); empty -> the page does not offer it
    satloc_url: str = ""
    satloc_scenes_dir: str = "/satscenes"  # shared with the satloc container
    embedding_model: str = "bge-m3"
    embedding_dim: int = 1024
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    openai_compatible_base_url: str = ""
    # Send chat_template_kwargs.enable_thinking=false (vLLM/SGLang with Qwen3-style hybrid models): otherwise the
    # reasoning uses up max_tokens and the JSON is cut. Off by default, strict servers reject unknown fields.
    openai_compatible_disable_thinking: bool = False

    http_user_agent: str = "Haberci-research-bot/0.1"
    http_timeout_seconds: float = 20.0

    # --- Phase 10: hardening / operations ---
    # Catalog/boundary reads (categories, countries, map boundaries) need a login too.
    auth_required_for_read: bool = True
    login_max_failures: int = 10  # per e-mail and per client IP, within the window
    login_window_minutes: int = 15
    max_request_body_bytes: int = 2_000_000
    upload_max_bytes: int = 10_000_000  # POST /documents/upload only
    media_images_enabled: bool = True  # download feed-named lead images (same-origin display, attribution)
    # stored WebP quality. 78 looked fine but cut OSV-5M country accuracy from 70% to 51% (compression artefacts,
    # evals/media_geo.py, 2026-12-18); 95 keeps 68.5% at ~2.4x the bytes
    media_image_quality: int = Field(default=95, ge=60, le=100)
    # Click-to-play YouTube/Vimeo players (the viewer's browser contacts the provider only after "Play";
    # never in offline mode). The nginx CSP frame-src must list the same two hosts.
    media_embeds_enabled: bool = True
    # Local copies of public-domain DVIDS videos, played from our own origin
    media_videos_enabled: bool = True
    media_video_dir: str = "/data/media/videos"
    media_video_max_file_mb: int = 80
    media_video_max_total_gb: float = 20.0  # oldest local copies are evicted above this
    # /metrics: empty token -> only reachable from loopback/private addresses (Prometheus in compose)
    metrics_token: str = ""
    # Offline mode: extra host names the process may still resolve/connect to (comma separated)
    offline_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Data packages: HMAC-SHA256 key; when set, export signs and import requires a valid signature
    datapack_signing_key: str = ""

    @field_validator("cors_origins", "offline_allowed_hosts", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def is_offline(self) -> bool:
        return self.stratos_mode == "offline"

    def production_problems(self) -> list[str]:
        """Configuration that is acceptable for development but not for production."""
        problems: list[str] = []
        if self.jwt_secret in ("", "change-me") or len(self.jwt_secret) < 32:
            problems.append("JWT_SECRET must be a random value of at least 32 characters")
        if "*" in self.cors_origins:
            problems.append("CORS_ORIGINS must not contain '*'")
        if self.bootstrap_admin_password and len(self.bootstrap_admin_password) < 12:
            problems.append("BOOTSTRAP_ADMIN_PASSWORD must be at least 12 characters (or empty)")
        if not self.auth_required_for_read:
            problems.append("AUTH_REQUIRED_FOR_READ must be true")
        if "change-me" in self.database_url:
            problems.append("POSTGRES_PASSWORD must not be the example value")
        return problems

    def assert_safe_for_production(self) -> None:
        if self.stratos_env == "production" and (problems := self.production_problems()):
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
