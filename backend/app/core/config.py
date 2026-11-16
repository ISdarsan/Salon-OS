"""Application settings, loaded from environment variables (and an optional local .env file).

Secrets never have defaults. Nothing tenant-specific (salon, branch, owner) is configured here.
"""

import os
import re
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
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

    # Comma-separated list of allowed browser origins.
    cors_origins: str = "http://localhost:5173"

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

    @field_validator("db_app_role")
    @classmethod
    def _validate_role_identifier(cls, value: str) -> str:
        # The role name is interpolated into `SET LOCAL ROLE`, so it must be a plain identifier.
        if not _IDENTIFIER.match(value):
            raise ValueError("db_app_role must be a lowercase SQL identifier")
        return value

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
