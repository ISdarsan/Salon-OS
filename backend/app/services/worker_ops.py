"""Running the background worker safely, and knowing when it is not healthy (Stage 12, local parts).

* ``run_guarded_cycle``: one worker cycle under a PostgreSQL advisory lock. If another worker process already holds the lock,
  this one skips the cycle (two workers must never process the same outbox or cases at once). Every cycle that runs is
  recorded in ``salonos_private.worker_runs`` (start, finish, counts, the steps that failed; never message text or personal data).
* ``check_alerts``: the questions an operator wants answered by one command, answered from the database only:
  has the worker run recently, did its last cycle have failing steps, is anything stuck in the outbox, is a case stuck running.
  It returns findings; the CLI turns them into an exit code so any scheduler or monitor can alert on it. It sends nothing itself:
  no alert channel is configured, and choosing one (mail, chat, pager) is an owner decision recorded in the release checklist.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.core.config import Settings
from app.db.session import Database
from app.services.agents.registry import AgentRegistry
from app.services.notification_provider import Provider
from app.services.notification_worker import CycleReport, run_cycle
from app.services.vision.detector import Detector

logger = logging.getLogger(__name__)

# One constant, shared by every worker process of this database. (An arbitrary 63-bit number; 'salonos worker'.)
WORKER_LOCK_KEY = 7_414_236_150_203_001


def run_guarded_cycle(
    database: Database,
    settings: Settings,
    provider: Provider,
    *,
    now: datetime | None = None,
    registry: AgentRegistry | None = None,
    detector: Detector | None = None,
) -> CycleReport | None:
    """Run one cycle, or return None when another worker holds the lock. Records the run."""
    started = now or datetime.now(UTC)
    with database.admin_connection() as lock_connection:
        got = lock_connection.execute(
            text("SELECT pg_try_advisory_lock(:k)"), {"k": WORKER_LOCK_KEY}
        ).scalar_one()
        lock_connection.commit()
        if not got:
            logger.warning("another worker holds the lock; skipping this cycle")
            return None
        try:
            report = run_cycle(
                database, settings, provider, now=now, registry=registry, detector=detector
            )
            _record(database, started, report)
            return report
        finally:
            lock_connection.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": WORKER_LOCK_KEY})
            lock_connection.commit()


def _record(database: Database, started: datetime, report: CycleReport) -> None:
    counts = {
        k: v for k, v in dataclasses.asdict(report).items() if k != "errors" and isinstance(v, int)
    }
    try:
        with database.admin_connection() as connection:
            connection.execute(
                text(
                    "INSERT INTO salonos_private.worker_runs (started_at, finished_at, counts, errors) "
                    "VALUES (:s, now(), cast(:c as jsonb), cast(:e as text[]))"
                ),
                {"s": started, "c": json.dumps(counts), "e": report.errors},
            )
            # keep a bounded history: 30 days
            connection.execute(
                text(
                    "DELETE FROM salonos_private.worker_runs WHERE finished_at < now() - interval '30 days'"
                )
            )
            connection.commit()
    except Exception as error:  # noqa: BLE001 - a failed record must not fail the cycle that already ran
        logger.error("could not record the worker run (%s)", type(error).__name__)


@dataclass(frozen=True)
class Alert:
    code: str
    severity: str  # "critical" | "warning"
    message: str


def check_alerts(
    database: Database,
    *,
    now: datetime | None = None,
    worker_max_age: timedelta = timedelta(minutes=10),
    outbox_max_age: timedelta = timedelta(minutes=30),
    case_max_age: timedelta = timedelta(hours=1),
) -> list[Alert]:
    now = now or datetime.now(UTC)
    alerts: list[Alert] = []
    with database.admin_connection() as connection:
        last = connection.execute(
            text(
                "SELECT finished_at, errors FROM salonos_private.worker_runs ORDER BY finished_at DESC LIMIT 1"
            )
        ).first()
        if last is None:
            alerts.append(
                Alert("worker_never_ran", "critical", "The worker has never recorded a cycle.")
            )
        else:
            age = now - last.finished_at
            if age > worker_max_age:
                alerts.append(
                    Alert(
                        "worker_stale",
                        "critical",
                        f"The worker last finished {int(age.total_seconds() // 60)} minutes ago "
                        f"(limit {int(worker_max_age.total_seconds() // 60)}).",
                    )
                )
            if last.errors:
                alerts.append(
                    Alert(
                        "worker_step_failed",
                        "warning",
                        "Last cycle failed steps: " + ", ".join(last.errors),
                    )
                )
        stuck = connection.execute(
            text(
                "SELECT count(*) FROM salonos.notification_outbox WHERE status = 'pending' AND available_at < :t"
            ),
            {"t": now - outbox_max_age},
        ).scalar_one()
        if stuck:
            alerts.append(
                Alert(
                    "outbox_stuck",
                    "warning",
                    f"{stuck} message(s) have been waiting longer than the limit.",
                )
            )
        failed = connection.execute(
            text(
                "SELECT count(*) FROM salonos.notification_outbox WHERE status = 'failed' AND created_at > :t"
            ),
            {"t": now - timedelta(days=1)},
        ).scalar_one()
        if failed:
            alerts.append(
                Alert(
                    "outbox_failed",
                    "warning",
                    f"{failed} message(s) failed delivery in the last day.",
                )
            )
        running = connection.execute(
            text(
                "SELECT count(*) FROM salonos.scenario_cases WHERE status = 'running' AND started_at < :t"
            ),
            {"t": now - case_max_age},
        ).scalar_one()
        if running:
            alerts.append(
                Alert(
                    "case_stuck",
                    "warning",
                    f"{running} case(s) have been running longer than the limit.",
                )
            )
        connection.rollback()
    return alerts
