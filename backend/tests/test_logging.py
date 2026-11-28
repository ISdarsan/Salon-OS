"""Structured logging: redaction, injection safety, correlation ids, request metadata, exceptions, providers, database."""

from __future__ import annotations

import io
import json
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.logging import (
    JsonFormatter,
    SanitizingFilter,
    TextFormatter,
    _CopyingStreamHandler,
    bind_agent_run,
    clean,
    configure_logging,
    resolve_format,
    safe_id,
    sanitize,
)
from app.db.session import Database
from app.main import create_app
from app.services.llm.errors import LLMUnavailableError, ProviderError
from app.services.llm.schema import inline_schema
from app.services.llm.types import LLMRequest
from tests.api_helpers import Api, auth
from tests.helpers import World
from tests.llm_fakes import FakeProvider, make_gateway
from tests.test_llm_gateway import Out


@contextmanager
def capture(formatter: logging.Formatter | None = None) -> Iterator[io.StringIO]:
    """Route the root logger through the application handler into a buffer."""
    stream = io.StringIO()
    handler = _CopyingStreamHandler(stream)
    handler.addFilter(SanitizingFilter())
    handler.setFormatter(formatter or JsonFormatter())
    root = logging.getLogger()
    previous = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield stream
    finally:
        root.removeHandler(handler)
        root.setLevel(previous)


def lines(stream: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


# ------------------------------------------------------------------------------------------------- redaction
SECRETS = [
    "password=hunter2hunter2",
    'login failed {"password": "s3cr3t-value"}',
    "Authorization: Bearer abcdef1234567890abcdef",
    "token: tkn_live_9f8e7d6c5b4a",
    "api_key=sk-test-1234567890abcdef1234",
    "postgresql+psycopg://app_user:Sup3rSecret@db.example.test:5432/postgres",
    "redis://default:redispw@cache.example.test:6379/0",
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop",
    "AIza" + "A" * 35,
    "AQ." + "b" * 40,
    "GET https://generativelanguage.example.test/v1/models?key=abcDEF123456789xyz&alt=sse",
    "Cookie: session=abc123def456",
]
SECRET_FRAGMENTS = [
    "hunter2hunter2",
    "s3cr3t-value",
    "abcdef1234567890abcdef",
    "tkn_live_9f8e7d6c5b4a",
    "sk-test-1234567890abcdef1234",
    "Sup3rSecret",
    "redispw",
    "eyJzdWIiOiIxMjM0NTY3ODkwIn0",
    "A" * 35,
    "b" * 40,
    "abcDEF123456789xyz",
    "session=abc123def456",
]


@pytest.mark.parametrize("raw", SECRETS)
def test_secrets_are_masked_in_text(raw: str) -> None:
    cleaned = sanitize(raw)
    assert not any(fragment in cleaned for fragment in SECRET_FRAGMENTS), cleaned


def test_personal_data_is_masked_in_text() -> None:
    cleaned = sanitize("customer jane.doe@example.com phone +91 98765 43210 asked")
    assert "jane.doe" not in cleaned and "98765" not in cleaned and "asked" in cleaned


def test_structured_values_are_redacted_by_key_and_by_content() -> None:
    value = clean(
        {
            "Authorization": "Bearer abcdef1234567890abcdef",
            "nested": {"api_key": "k-123456", "note": "see postgresql://u:pw@h/db"},
            "items": [{"password": "x"}, "ok"],
            "count": 3,
        }
    )
    blob = json.dumps(value)
    assert "abcdef1234567890" not in blob and "k-123456" not in blob and ":pw@" not in blob
    assert '"count": 3' in blob and "ok" in blob


def test_a_record_with_secret_fields_never_reaches_the_output() -> None:
    log = logging.getLogger("salonos.test.redaction")
    with capture() as out:
        log.info(
            "provider call with %s",
            "api_key=sk-test-1234567890abcdef1234",
            extra={
                "headers": {"Authorization": "Bearer zzzzzzzzzzzzzzzzzz"},
                "db": "postgresql://u:pw@h/d",
            },
        )
    text_out = out.getvalue()
    assert "sk-test-1234567890abcdef1234" not in text_out
    assert "zzzzzzzzzzzzzzzzzz" not in text_out and ":pw@" not in text_out
    record = lines(out)[0]
    assert record["level"] == "INFO" and record["logger"] == "salonos.test.redaction"


# ----------------------------------------------------------------------------------------- log injection
def test_line_breaks_and_control_characters_cannot_forge_log_lines() -> None:
    log = logging.getLogger("salonos.test.injection")
    forged = 'ok\n{"level":"CRITICAL","message":"forged"}\r\x1b[31mred'
    with capture() as out:
        log.info("user said: %s", forged, extra={"field": forged})
    assert len(out.getvalue().splitlines()) == 1
    (record,) = lines(out)
    assert record["level"] == "INFO" and "forged" in record["message"]
    assert "\n" not in record["message"] and "\x1b" not in record["message"] + record["field"]


def test_text_format_is_one_line_per_record_too() -> None:
    log = logging.getLogger("salonos.test.injection.text")
    with capture(TextFormatter()) as out:
        log.warning("bad\ninput %s", "a\nb")
    assert len(out.getvalue().strip().splitlines()) == 1


def test_dates_and_timestamps_stay_readable() -> None:
    assert (
        sanitize("from=2026-11-26&to=2026-11-27 at 2026-11-26T09:12:44")
        == "from=2026-11-26&to=2026-11-27 at 2026-11-26T09:12:44"
    )


def test_overlong_values_are_truncated() -> None:
    assert len(sanitize("x" * 5000)) < 1100


@pytest.mark.parametrize(
    ("value", "kept"),
    [
        ("abc123", True),
        ("a" * 64, True),
        ("a" * 65, False),
        ("ab\ncd", False),
        ("ab cd", False),
        ("<x>", False),
        (None, False),
    ],
)
def test_only_short_alphanumeric_correlation_ids_are_kept(value: Any, kept: bool) -> None:
    assert (safe_id(value) is not None) is kept


# ------------------------------------------------------------------------------------------ request metadata
def test_each_request_logs_method_route_status_duration_and_the_correlation_id(
    client: TestClient, world: World, api6: Api
) -> None:
    url = f"/api/v1/organizations/{world.org_a}/branches"
    with capture() as out:
        response = client.get(
            url, headers={**auth(api6.keys, world.owner_a), "X-Request-ID": "trace0001"}
        )
    assert response.headers["X-Request-ID"] == "trace0001"
    access = [r for r in lines(out) if r["logger"] == "salonos.access"]
    assert len(access) == 1
    entry = access[0]
    assert entry["request_id"] == "trace0001" and entry["method"] == "GET"
    assert entry["status"] == response.status_code and entry["duration_ms"] >= 0
    # the route template, never the real identifiers or a query string
    assert str(world.org_a) not in json.dumps(entry) and "{organization_id}" in entry["route"]
    # no token, no body, no client address in the access record
    assert "Bearer" not in json.dumps(entry) and "testclient" not in json.dumps(entry)


def test_a_hostile_request_id_is_replaced_not_logged(client: TestClient) -> None:
    with capture() as out:
        response = client.get("/api/v1/health", headers={"X-Request-ID": "x" * 200})
    rid = response.headers["X-Request-ID"]
    assert rid != "x" * 200 and len(rid) == 32
    assert any(r.get("request_id") == rid for r in lines(out))
    assert "x" * 100 not in out.getvalue()


def test_every_request_without_an_id_gets_a_fresh_one(client: TestClient) -> None:
    a = client.get("/api/v1/health").headers["X-Request-ID"]
    b = client.get("/api/v1/health").headers["X-Request-ID"]
    assert a != b and safe_id(a) == a


def test_a_rate_limited_request_is_logged_with_its_status(
    client: TestClient, world: World, api6: Api
) -> None:
    url = f"/api/v1/organizations/{world.org_a}/agent-runs/{uuid.uuid4()}/retry"
    with capture() as out:
        for _ in range(61):
            client.post(url, headers=auth(api6.keys, world.owner_a))
    statuses = [r["status"] for r in lines(out) if r["logger"] == "salonos.access"]
    assert statuses.count(429) == 1


# ----------------------------------------------------------------------------------------------- exceptions
def test_an_unhandled_error_is_logged_with_type_and_stack_but_without_secrets_or_a_leaky_response(
    database: Database,
) -> None:
    app = create_app()

    @app.get("/api/v1/boom")
    def boom() -> None:
        raise RuntimeError(
            "connect failed: postgresql://app:Sup3rSecret@db/x password=hunter2hunter2"
        )

    with capture() as out, TestClient(app, raise_server_exceptions=False) as c:
        response = c.get("/api/v1/boom", headers={"X-Request-ID": "boom0001"})
    assert response.status_code == 500
    assert "Sup3rSecret" not in response.text and "hunter2" not in response.text
    assert response.json()["error"]["request_id"] == "boom0001"
    assert "Sup3rSecret" not in out.getvalue() and "hunter2hunter2" not in out.getvalue()
    failures = [r for r in lines(out) if r["message"] == "Unhandled error"]
    assert len(failures) == 1
    detail = failures[0]["exception"]
    assert detail["type"] == "RuntimeError" and any("in boom" in f for f in detail["stack"])
    assert failures[0]["request_id"] == "boom0001"
    access = [r for r in lines(out) if r["logger"] == "salonos.access"]
    assert access[-1]["status"] == 500 and access[-1]["level"] == "ERROR"


def test_database_errors_are_logged_without_sql_text_or_parameters(database: Database) -> None:
    with capture() as out, pytest.raises(SQLAlchemyError), database.transaction(None) as session:
        session.execute(text("SELECT CAST(:secret AS int) / 0"), {"secret": 7})
    (entry,) = [r for r in lines(out) if r["message"].startswith("database error")]
    said = entry["message"] + entry["exception"]["message"]
    assert (
        "SELECT" not in said
        and "parameters" not in said
        and "LINE 1" not in said
        and "7" not in said
    )
    assert "Users" not in out.getvalue() and ":\\" not in out.getvalue()
    assert entry["error_type"] in ("DataError", "DBAPIError", "ProgrammingError", "InternalError")
    assert entry["exception"]["stack"]


# ----------------------------------------------------------------------------- agents and providers
def test_log_records_inside_an_agent_run_carry_its_id() -> None:
    run_id = str(uuid.uuid4())
    log = logging.getLogger("salonos.test.agent")
    with capture() as out:
        log.info("before")
        with bind_agent_run(run_id):
            log.info("inside")
        log.info("after")
    before, inside, after = lines(out)
    assert inside["agent_run_id"] == run_id
    assert "agent_run_id" not in before and "agent_run_id" not in after


def test_a_provider_failure_and_retry_are_logged_without_the_prompt() -> None:
    marker = "PROMPT-MARKER-customer-Jane-Doe-0001"

    def flaky(_r: LLMRequest) -> Any:
        return ProviderError("provider_timeout", retryable=True)

    request = LLMRequest(
        agent_key="inventory", purpose="reason", system="s", user=marker, schema=inline_schema(Out)
    )
    with capture() as out, pytest.raises(LLMUnavailableError):
        make_gateway({"ollama": FakeProvider(responder=flaky)}, llm_max_retries=1).complete(
            request, Out
        )
    failures = [r for r in lines(out) if r["message"] == "llm provider call failed"]
    assert [f["will_retry"] for f in failures] == [True, False]
    assert failures[0]["provider"] == "ollama" and failures[0]["error_code"] == "provider_timeout"
    assert failures[0]["retryable"] is True and failures[0]["model"] == "fake-default"
    assert marker not in out.getvalue() and "Jane" not in out.getvalue()


# ------------------------------------------------------------------------------------------ configuration
@pytest.mark.parametrize(
    ("setting", "environment", "expected"),
    [
        ("auto", "production", "json"),
        ("auto", "staging", "json"),
        ("auto", "local", "text"),
        ("auto", "test", "text"),
        ("json", "local", "json"),
        ("text", "production", "text"),
    ],
)
def test_format_follows_the_environment_unless_set(
    setting: str, environment: str, expected: str
) -> None:
    assert resolve_format(setting, environment) == expected


def test_configuring_twice_installs_one_handler_and_quiets_url_logging() -> None:
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        configure_logging("INFO", "json", "production")
        configure_logging("INFO", "json", "production")
        added = [h for h in root.handlers if h not in before]
        assert len(added) == 1 and isinstance(added[0].formatter, JsonFormatter)
        assert logging.getLogger("httpx").level == logging.WARNING
    finally:
        for h in [h for h in root.handlers if h not in before]:
            root.removeHandler(h)
