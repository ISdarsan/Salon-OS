"""The development-only tools (local stack, test sign-in page, one-time-code viewer) refuse to run anywhere but locally."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = _load("dev_guard")


@pytest.mark.parametrize("environment", ["production", "staging", "Production", " staging "])
def test_it_refuses_a_production_or_staging_environment(environment: str) -> None:
    with pytest.raises(SystemExit, match="local development only"):
        guard.assert_development(environment)


@pytest.mark.parametrize("environment", ["", "local", "test", "LOCAL"])
def test_it_accepts_a_development_environment(environment: str) -> None:
    guard.assert_development(environment)


def test_it_reads_the_environment_variable_when_none_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(SystemExit):
        guard.assert_development()
    monkeypatch.setenv("ENVIRONMENT", "local")
    guard.assert_development()


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://postgres:x@db.abcdefgh.supabase.co:5432/postgres",
        "postgresql+psycopg://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",
        "postgresql://u:p@10.0.0.5/salonos",
        "postgresql://u:p@localhost.evil.example/salonos",
    ],
)
def test_it_refuses_a_database_that_is_not_this_computer(url: str) -> None:
    with pytest.raises(SystemExit, match="not this computer"):
        guard.assert_local_database(url)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:p@localhost:5432/salonos",
        "postgresql+psycopg://u:p@127.0.0.1:54329/salonos_live",
        "postgresql://u:p@[::1]/salonos",
        "postgresql:///salonos?host=/tmp/pgsock",
    ],
)
def test_it_accepts_a_local_database(url: str) -> None:
    guard.assert_local_database(url)


def test_it_refuses_to_listen_on_anything_but_the_loopback_address() -> None:
    for host in ("0.0.0.0", "192.168.1.20", "::"):  # noqa: S104 (the values under test)
        with pytest.raises(SystemExit, match="listen on 127.0.0.1 only"):
            guard.assert_loopback(host)
    guard.assert_loopback("127.0.0.1")


def test_the_combined_check_stops_on_the_first_problem() -> None:
    good = "postgresql://u:p@127.0.0.1:5432/x"
    guard.assert_safe_to_start(good, "127.0.0.1", "local")
    with pytest.raises(SystemExit):
        guard.assert_safe_to_start(good, "127.0.0.1", "production")
    with pytest.raises(SystemExit):
        guard.assert_safe_to_start("postgresql://u:p@db.supabase.co/x", "127.0.0.1", "local")
    with pytest.raises(SystemExit):
        guard.assert_safe_to_start(good, "0.0.0.0", "local")  # noqa: S104
