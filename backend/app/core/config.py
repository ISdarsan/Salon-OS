"""Application settings, loaded from environment variables (and an optional local .env file).

Secrets never have defaults. Nothing tenant-specific (salon, branch, owner) is configured here.
"""

import os
import re
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class Settings(BaseSettings):
    # SALONOS_ENV_FILE lets tests point at a non-existent file so a developer's real .env is never read.
    model_config = SettingsConfigDict(
        env_file=os.environ.get("SALONOS_ENV_FILE", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "salonos-api"
    app_version: str = "0.2.0"
    environment: Literal["local", "test", "staging", "production"] = "local"
    log_level: str = "INFO"
    # auto = JSON in staging/production, readable text otherwise.
    log_format: Literal["auto", "json", "text"] = "auto"

    # Comma-separated list of allowed browser origins.
    cors_origins: str = "http://localhost:5173"

    # --- Rate limiting (see app/core/ratelimit.py and docs/engineering/RATE_LIMITING.md) -----------------
    # Requests per 60-second window. Limits are per client address (ip, unauth) or per verified user (the rest).
    rate_limit_enabled: bool = True
    # "memory": per process (one API instance). "postgres": one shared allowance for every instance (migration 0038).
    rate_limit_backend: Literal["memory", "postgres"] = "memory"
    rate_limit_ip_per_minute: int = Field(default=600, ge=1, le=100_000)
    rate_limit_unauth_per_minute: int = Field(default=30, ge=1, le=10_000)
    rate_limit_agent_per_minute: int = Field(default=60, ge=1, le=10_000)
    rate_limit_sensitive_per_minute: int = Field(default=60, ge=1, le=10_000)
    rate_limit_export_per_minute: int = Field(default=120, ge=1, le=10_000)
    rate_limit_write_per_minute: int = Field(default=240, ge=1, le=100_000)
    # Number of reverse proxies YOU operate in front of the API. 0 = ignore X-Forwarded-For (safe default).
    rate_limit_trusted_proxy_hops: int = Field(default=0, ge=0, le=5)

    # --- Agents (Phase 12) ---------------------------------------------------------------------
    # Global kill switch: when true NO agent can be started or executed, whatever the organizations enabled.
    agents_kill_switch: bool = False
    # Which engine sequences the Orchestrator's steps: graph (LangGraph, the default since D-088) or classic (a plain loop). Both run the
    # same step functions (docs/master/orchestrator-graph.md); the choice changes sequencing only, never what a step may do.
    orchestrator_engine: Literal["classic", "graph"] = "graph"
    # How long an approval stays executable. A safety bound, not a business rule: after it, a new approval is needed.
    agent_approval_ttl_hours: int = Field(default=72, ge=1, le=720)

    # --- Shelf vision (Stage 11) -----------------------------------------------------------------
    # Photos are PRIVATE: stored outside any web root under a generated name, served only to people with inventory.read.
    vision_storage_dir: str = "var/shelf_photos"
    vision_retention_days: int = Field(
        default=30, ge=1, le=3650
    )  # DEFAULT, the owner decides; the file is deleted after
    vision_max_upload_bytes: int = Field(default=12_000_000, ge=100_000, le=50_000_000)
    # Per-person upload quota over any rolling 24 hours (DEFAULTS, a safety bound against runaway scripts, not a business
    # rule: the owner may tune them). Both are checked before the photo is decoded.
    vision_user_daily_photos: int = Field(default=200, ge=1, le=100_000)
    vision_user_daily_bytes: int = Field(default=1_000_000_000, ge=1_000_000, le=100_000_000_000)
    # The detector runs in its own process (the heavy ML libraries stay out of the API). All three empty = vision off:
    # photos stay queued and nothing is invented.
    vision_python: str = ""  # interpreter that has torch and torchvision
    vision_detector_dir: str = (
        ""  # folder with detector_api.py and tv_frcnn.py (Phase 11 prototype)
    )
    vision_checkpoint: str = ""  # model weights; the file name is stored as the model version
    vision_score_threshold: float = Field(default=0.5, ge=0.05, le=0.99)
    # Quality gates (DEFAULTS, tune with real photos): a photo failing one is rejected with the reason, not counted.
    vision_min_sharpness: float = Field(default=100.0, ge=0)
    vision_min_brightness: float = Field(default=40.0, ge=0, le=255)
    vision_max_brightness: float = Field(default=225.0, ge=0, le=255)
    vision_min_side_px: int = Field(default=480, ge=100)

    # --- LLM gateway (Phase 12, LLM milestone) --------------------------------------------------
    # Local first: Ollama is the default provider. Hosted/other providers are opt-in. Keys are server-side only.
    llm_enabled: bool = True
    llm_primary_provider: Literal["ollama", "gemini", "lmstudio"] = "ollama"
    # Comma-separated providers tried, in order, when the primary fails (e.g. "gemini"). Empty = no fallback.
    llm_fallback_providers: str = ""
    # Per-agent overrides, e.g. {"orchestrator": {"tier": "quality"}, "inventory": {"provider": "gemini"}}.
    llm_agent_routes: dict[str, dict[str, str]] = Field(default_factory=dict)
    llm_timeout_s: float = Field(
        default=120.0, ge=5, le=600
    )  # total deadline of one provider call (cold start included)
    llm_queue_timeout_s: float = Field(
        default=180.0, ge=0.1, le=900
    )  # how long a call may wait for a free slot
    llm_max_retries: int = Field(
        default=1, ge=0, le=3
    )  # extra attempts for transient failures, per provider
    llm_max_output_tokens: int = Field(default=450, ge=32, le=4096)
    llm_local_concurrency: int = Field(
        default=1, ge=1, le=4
    )  # local models run one call at a time by default
    llm_hosted_concurrency: int = Field(default=2, ge=1, le=8)  # hosted calls: bounded parallelism
    # The opt-in quality tier needs this much free RAM (GB) once other models are unloaded; otherwise it falls back
    # to the default tier and says so.
    llm_min_free_ram_gb: float = Field(default=3.0, ge=0, le=128)
    # Privacy: hosted providers receive nothing unless enabled, and never customer/personal data unless allowed.
    llm_external_enabled: bool = False
    llm_allow_customer_data_external: bool = False
    # Optional price table (USD per million tokens) so hosted usage can be estimated; local usage costs nothing.
    llm_price_input_usd_per_mtok: float | None = None
    llm_price_output_usd_per_mtok: float | None = None

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "gemma3:4b"
    ollama_quality_model: str = "llama3.1:8b"
    ollama_num_ctx: int = Field(default=4096, ge=512, le=32768)
    # Idle-unload policy: how long Ollama keeps the model in memory after the last call ("0" = unload at once,
    # "-1" = never). The model is NOT loaded at application start.
    ollama_keep_alive: str = "10m"

    lmstudio_base_url: str = ""  # e.g. http://127.0.0.1:1234/v1 ; empty = not used
    lmstudio_model: str = ""  # empty = use whatever the server reports

    gemini_api_key: SecretStr | None = (
        None  # server-side only; never sent to the browser, logged or committed
    )
    gemini_model: str = ""  # confirm the id against your own account before enabling
    gemini_quality_model: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com"

    # --- Public booking (Stage 4) -----------------------------------------------------------------
    # Off by default. The only delivery provider that exists is the FAKE one (nothing leaves the system, codes are
    # kept in memory for tests). Enabling public booking with it in production is refused at startup (D-038).
    public_booking_enabled: bool = False
    notification_provider: Literal["fake"] = "fake"
    # Signs manage links and keys the OTP / address hashes. Required whenever public booking is enabled (only the automated tests may use a built-in value).
    public_link_secret: SecretStr | None = None
    db_public_role: str = "salonos_public"
    public_otp_cooldown_seconds: int = Field(default=30, ge=0, le=3600)
    public_otp_phone_per_hour: int = Field(default=5, ge=1, le=100)
    public_otp_ip_per_hour: int = Field(default=20, ge=1, le=1000)

    # --- Database -----------------------------------------------------------------------------
    # SQLAlchemy URL of the Supabase Postgres, e.g.
    #   postgresql+psycopg://postgres.<ref>:<url-encoded-password>@<host>:5432/postgres
    # The connecting role owns the schema (used for migrations) and is switched to the restricted
    # `db_app_role` inside every request transaction, so Row Level Security always applies.
    database_url: SecretStr | None = Field(default=None)
    db_app_role: str = "salonos_app"
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)

    # --- Supabase Auth ------------------------------------------------------------------------
    supabase_url: str | None = None
    supabase_publishable_key: str | None = None
    # Server-side only; bypasses RLS. Not used by request handling.
    supabase_secret_key: SecretStr | None = None
    # Only for legacy projects that still sign JWTs with a shared HS256 secret. Leave unset when the
    # project uses asymmetric signing keys (verified through the JWKS endpoint).
    supabase_jwt_secret: SecretStr | None = None
    # Override only if your project publishes its signing keys somewhere other than the default
    # <SUPABASE_URL>/auth/v1/.well-known/jwks.json (Supabase docs show both that and /auth/v1/jwks).
    supabase_jwks_url: str | None = None
    jwt_audience: str = "authenticated"
    jwt_leeway_seconds: int = Field(default=10, ge=0, le=60)

    @field_validator("llm_price_input_usd_per_mtok", "llm_price_output_usd_per_mtok", mode="before")
    @classmethod
    def _blank_price_is_unset(cls, value: object) -> object:
        """A blank line in .env means "no price table", not a parse error."""
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("db_app_role", "db_public_role")
    @classmethod
    def _validate_role_identifier(cls, value: str) -> str:
        # The role name is interpolated into `SET LOCAL ROLE`, so it must be a plain identifier.
        if not _IDENTIFIER.match(value):
            raise ValueError("db_app_role must be a lowercase SQL identifier")
        return value

    @model_validator(mode="after")
    def _public_booking_is_safe(self) -> "Settings":
        if self.public_booking_enabled:
            if self.environment == "production" and self.notification_provider == "fake":
                raise ValueError(
                    "public booking cannot be enabled in production with the fake notification provider"
                )
            if self.public_link_secret is None and self.environment != "test":
                raise ValueError("PUBLIC_LINK_SECRET is required when public booking is enabled")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def jwt_issuer(self) -> str | None:
        return f"{self.supabase_url.rstrip('/')}/auth/v1" if self.supabase_url else None

    @property
    def jwks_url(self) -> str | None:
        if self.supabase_jwks_url:
            return self.supabase_jwks_url
        return f"{self.jwt_issuer}/.well-known/jwks.json" if self.jwt_issuer else None


@lru_cache
def get_settings() -> Settings:
    return Settings()
