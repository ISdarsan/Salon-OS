from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def make(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_defaults_contain_no_secrets_and_no_tenant_data() -> None:
    settings = make()
    assert settings.database_url is None
    assert settings.supabase_secret_key is None
    assert settings.supabase_jwt_secret is None
    assert settings.db_app_role == "salonos_app"
    assert settings.cors_origin_list == ["http://localhost:5173"]


def test_jwt_urls_are_derived_from_the_project_url() -> None:
    settings = make(supabase_url="https://abc.supabase.co/")
    assert settings.jwt_issuer == "https://abc.supabase.co/auth/v1"
    assert settings.jwks_url == "https://abc.supabase.co/auth/v1/.well-known/jwks.json"
    assert make().jwt_issuer is None


def test_cors_origins_are_parsed_and_trimmed() -> None:
    assert make(cors_origins="https://a.test, https://b.test ,").cors_origin_list == [
        "https://a.test",
        "https://b.test",
    ]


@pytest.mark.parametrize(
    "role", ['x"; DROP SCHEMA salonos; --', "Has Space", "UPPER", "", "a" * 80]
)
def test_app_role_must_be_a_plain_identifier(role: str) -> None:
    with pytest.raises(ValidationError):
        make(db_app_role=role)


def test_secrets_are_masked_in_repr() -> None:
    settings = make(
        database_url="postgresql+psycopg://u:supersecret@h/db", supabase_secret_key="sb_secret_zzz"
    )
    text = repr(settings)
    assert "supersecret" not in text and "sb_secret_zzz" not in text
