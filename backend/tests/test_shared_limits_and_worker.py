"""Stage 12 (local): the rate limit shared through PostgreSQL, the guarded worker cycle, its run record and the alert check."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core import ratelimit
from app.core.config import Settings
from app.core.ratelimit import PostgresBackend
from app.db.session import Database
from app.services import worker_ops
from app.services.notification_provider import FakeProvider
from app.services.worker_ops import WORKER_LOCK_KEY, check_alerts, run_guarded_cycle


@pytest.fixture
def shared(database: Database) -> PostgresBackend:
    backend = PostgresBackend(database)
    backend.reset()
    return backend


# ------------------------------------------------------------------------------------------- shared rate limit
def test_the_shared_counter_allows_the_limit_then_refuses_with_a_retry_time(
    shared: PostgresBackend,
) -> None:
    verdicts = [shared.hit("t:basic", 3, 60, now=1_000_000.0) for _ in range(5)]
    assert [v.allowed for v in verdicts] == [True, True, True, False, False]
    assert verdicts[3].retry_after >= 1


def test_refused_hits_are_not_counted_and_the_window_slides(shared: PostgresBackend) -> None:
    for _ in range(3):
        shared.hit("t:slide", 3, 60, now=600.0)
    for _ in range(10):
        assert not shared.hit("t:slide", 3, 60, now=601.0).allowed
    # two windows later nothing of the old window counts any more
    assert shared.hit("t:slide", 3, 60, now=600.0 + 130).allowed


def test_two_backend_instances_share_one_allowance(
    database: Database, shared: PostgresBackend
) -> None:
    other = PostgresBackend(database)  # a second API worker process
    assert shared.hit("t:two", 2, 60, now=5000.0).allowed
    assert other.hit("t:two", 2, 60, now=5000.0).allowed
    assert not shared.hit("t:two", 2, 60, now=5000.0).allowed
    assert not other.hit("t:two", 2, 60, now=5000.0).allowed


def test_concurrent_hits_never_exceed_the_limit(
    database: Database, shared: PostgresBackend
) -> None:
    allowed: list[bool] = []
    lock = threading.Lock()

    def work() -> None:
        backend = PostgresBackend(database)
        for _ in range(5):
            verdict = backend.hit("t:race", 10, 60, now=9000.0)
            with lock:
                allowed.append(verdict.allowed)

    threads = [threading.Thread(target=work) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(allowed) == 30 and sum(allowed) == 10


def test_the_application_role_can_call_the_function_but_not_read_the_counters(
    database: Database, shared: PostgresBackend
) -> None:
    shared.hit("t:grant", 5, 60, now=100.0)
    with database.transaction(None) as session, pytest.raises(Exception, match="permission denied"):
        session.execute(text("SELECT * FROM salonos_private.rate_limit_counters"))


def test_the_counter_holds_only_the_opaque_key(database: Database, shared: PostgresBackend) -> None:
    shared.hit("ip:203.0.113.9", 5, 60, now=100.0)
    with database.admin_connection() as connection:
        columns = {
            r[0]
            for r in connection.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'salonos_private' AND table_name = 'rate_limit_counters'"
                )
            )
        }
    assert columns == {"bucket", "window_start", "hits"}


def test_when_the_database_fails_the_limiter_fails_open_and_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Broken:
        def transaction(self, _user: object) -> object:
            raise RuntimeError("database down")

    backend = PostgresBackend(Broken())  # type: ignore[arg-type]
    with caplog.at_level("ERROR"):
        assert all(backend.hit("t:open", 1, 60).allowed for _ in range(3))
    assert (
        sum("shared rate limit unavailable" in r.message for r in caplog.records) == 1
    )  # logged once a minute


def test_the_middleware_limits_through_the_shared_store(
    database: Database, shared: PostgresBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ratelimit, "_backend", ratelimit._backend)  # restored after the test
    monkeypatch.setattr(PostgresBackend, "_db", lambda self: database)
    settings = Settings(_env_file=None, rate_limit_backend="postgres", rate_limit_ip_per_minute=3)
    app = FastAPI()
    ratelimit.install(app, settings)

    @app.get("/api/v1/things")
    def things() -> dict[str, str]:
        return {"ok": "yes"}

    client = TestClient(app)
    assert [client.get("/api/v1/things").status_code for _ in range(3)] == [200, 200, 200]
    refused = client.get("/api/v1/things")
    assert refused.status_code == 429 and int(refused.headers["Retry-After"]) >= 1
    # a second app instance (another API worker) sees the same counter
    app2 = FastAPI()
    ratelimit.install(app2, settings)
    app2.get("/api/v1/things")(things)
    assert TestClient(app2).get("/api/v1/things").status_code == 429


# --------------------------------------------------------------------------------------- guarded worker cycle
def _settings() -> Settings:
    return Settings(_env_file=None, environment="test", public_booking_enabled=True)


def test_a_guarded_cycle_records_the_run_and_releases_the_lock(database: Database) -> None:
    before = datetime.now(UTC)
    report = run_guarded_cycle(database, _settings(), FakeProvider())
    assert report is not None
    with database.admin_connection() as connection:
        row = connection.execute(
            text(
                "SELECT started_at, finished_at, counts, errors FROM salonos_private.worker_runs "
                "ORDER BY id DESC LIMIT 1"
            )
        ).one()
        free = connection.execute(
            text("SELECT pg_try_advisory_lock(:k)"), {"k": WORKER_LOCK_KEY}
        ).scalar_one()
        connection.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": WORKER_LOCK_KEY})
        connection.commit()
    assert row.finished_at >= row.started_at >= before - timedelta(seconds=1)
    assert "messages_handled" in row.counts and row.errors == []
    assert free is True  # the cycle did not leave the lock behind


def test_a_second_worker_skips_the_cycle_while_the_first_holds_the_lock(database: Database) -> None:
    with database.admin_connection() as holder:
        assert holder.execute(
            text("SELECT pg_try_advisory_lock(:k)"), {"k": WORKER_LOCK_KEY}
        ).scalar_one()
        holder.commit()
        try:
            assert run_guarded_cycle(database, _settings(), FakeProvider()) is None
        finally:
            holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": WORKER_LOCK_KEY})
            holder.commit()
    assert run_guarded_cycle(database, _settings(), FakeProvider()) is not None


def test_a_failing_step_is_recorded_and_the_lock_is_still_released(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import notification_worker as worker

    def boom(*_a: object, **_k: object) -> int:
        raise RuntimeError("synthetic")

    monkeypatch.setattr(worker, "escalate_all", boom)
    report = run_guarded_cycle(database, _settings(), FakeProvider())
    assert report is not None and report.errors == ["escalate: RuntimeError"]
    with database.admin_connection() as connection:
        errors = connection.execute(
            text("SELECT errors FROM salonos_private.worker_runs ORDER BY id DESC LIMIT 1")
        ).scalar_one()
    assert errors == ["escalate: RuntimeError"]
    assert any(a.code == "worker_step_failed" for a in check_alerts(database))
    assert run_guarded_cycle(database, _settings(), FakeProvider()) is not None


# ---------------------------------------------------------------------------------------------------- alerts
def test_alerts_report_a_missing_or_stale_worker_and_clear_after_a_cycle(
    database: Database,
) -> None:
    with database.admin_connection() as connection:
        connection.execute(text("DELETE FROM salonos_private.worker_runs"))
        connection.execute(
            text("DELETE FROM salonos.notification_outbox")
        )  # other tests share this database
        connection.commit()
    assert [a.code for a in check_alerts(database)] == ["worker_never_ran"]
    assert run_guarded_cycle(database, _settings(), FakeProvider()) is not None
    assert not [a for a in check_alerts(database) if a.severity == "critical"]
    later = datetime.now(UTC) + timedelta(hours=1)
    assert "worker_stale" in [a.code for a in check_alerts(database, now=later)]


def test_alerts_report_stuck_and_failed_messages(database: Database, world: object) -> None:
    from tests.helpers import World

    assert isinstance(world, World)
    now = datetime.now(UTC)
    with database.admin_connection() as connection:
        for status, available in (("pending", now - timedelta(hours=2)), ("failed", now)):
            connection.execute(
                text(
                    "INSERT INTO salonos.notification_outbox (organization_id, kind, status, available_at) "
                    "VALUES (:o, 'reminder', :s, :a)"
                ),
                {"o": world.org_a, "s": status, "a": available},
            )
        connection.commit()
    codes = {a.code for a in check_alerts(database, now=now)}
    assert {"outbox_stuck", "outbox_failed"} <= codes


def test_the_cli_alert_command_uses_exit_codes(
    database: Database, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app import cli

    monkeypatch.setattr(cli, "get_database", lambda: database)
    monkeypatch.setattr(
        worker_ops,
        "check_alerts",
        lambda _db: [worker_ops.Alert("worker_stale", "critical", "too old")],
    )
    assert cli.main(["alerts"]) == 2
    assert "CRITICAL worker_stale" in capsys.readouterr().out
    monkeypatch.setattr(worker_ops, "check_alerts", lambda _db: [])
    assert cli.main(["alerts"]) == 0
