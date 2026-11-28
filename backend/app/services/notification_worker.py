"""Stage 9 (master 3.9): the background worker. One cycle does the system's recurring jobs, each in its own transaction,
so one failing step never blocks the others:

1. release the slots of expired booking requests,
2. escalate overdue complaints to the Admin (Stage 8 rule, audited),
3. refresh the churn verdicts,
4. queue the single-use review link for every completed, billed visit that has not had one (transactional),
5. hand pending messages to the provider, with retries (`notification_provider.process_outbox`).

It never queues marketing: that always needs a person (Admin) and the customer's recorded consent. It runs as the owner
connection, like the other jobs, with no user identity, so the database accepts its clock and audits it as "system".
Every step is safe to repeat: the review link has a unique key per visit and the provider receives an idempotency key.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import Database
from app.services import public_security as sec
from app.services.agents.registry import AgentRegistry
from app.services.agents.tools import build_default_registry
from app.services.audit_service import record_audit_event
from app.services.notification_provider import Provider, process_outbox
from app.services.scenarios.cases import dispatch_events
from app.services.scenarios.detectors import detect_all
from app.services.scenarios.engine import auto_start_cases, run_queued_cases
from app.services.vision.detector import Detector
from app.services.vision.pipeline import process_photos, purge_expired

logger = logging.getLogger(__name__)

REVIEW_LINK_DAYS = 7  # DEFAULT: only visits from the last 7 days get an automatic link (no mail-out about old visits)
REVIEW_INVITE_DAYS = 14  # same validity as the one staff issue (D-059)
REVIEW_LINK_LIMIT = 200  # per cycle


@dataclass
class CycleReport:
    expired_bookings: int = 0
    escalated: int = 0
    churn_rows: int = 0
    review_links_queued: int = 0
    messages_handled: int = 0
    events_detected: int = 0
    cases_created: int = 0
    cases_auto_started: int = 0
    cases_run: int = 0
    photos_processed: int = 0
    photos_purged: int = 0
    errors: list[str] = field(default_factory=list)


_ORGS_WITH_OPEN_COMPLAINTS = (
    "SELECT o.id FROM salonos.organizations o WHERE o.status = 'active' AND EXISTS ("
    "SELECT 1 FROM salonos.complaints c WHERE c.organization_id = o.id "
    "AND c.status IN ('SUBMITTED','UNDER_REVIEW','ASSIGNED','IN_PROGRESS','REOPENED')) ORDER BY o.id"
)
_ORGS_WITH_VISITS = (
    "SELECT o.id FROM salonos.organizations o WHERE o.status = 'active' AND ("
    "EXISTS (SELECT 1 FROM salonos.appointments a WHERE a.organization_id = o.id AND a.status = 'COMPLETED') "
    "OR EXISTS (SELECT 1 FROM salonos.churn_status s WHERE s.organization_id = o.id)) ORDER BY o.id"
)


def _org_ids(database: Database, query: str) -> list[uuid.UUID]:
    """Active organizations with work to do (the query is one of the fixed statements above)."""
    with database.admin_connection() as connection:
        return [r[0] for r in connection.execute(text(query))]


def escalate_all(database: Database, now: datetime) -> int:
    total = 0
    for org in _org_ids(database, _ORGS_WITH_OPEN_COMPLAINTS):
        with database.admin_connection() as connection, Session(connection) as session:
            rows = session.execute(
                text(
                    "SELECT o_complaint, o_branch, o_level "
                    "FROM salonos_private.escalate_overdue_complaints(:o, :n)"
                ),
                {"o": org, "n": now},
            ).all()
            for complaint_id, branch_id, level in rows:
                record_audit_event(
                    session,
                    actor_user_id=None,
                    action="complaint.escalated",
                    resource_type="complaint",
                    resource_id=complaint_id,
                    organization_id=org,
                    branch_id=branch_id,
                    metadata={"level": int(level), "by": "system"},
                )
            session.commit()
            total += len(rows)
    return total


def refresh_churn_all(database: Database, now: datetime) -> int:
    total = 0
    for org in _org_ids(database, _ORGS_WITH_VISITS):
        with database.admin_connection() as connection:
            total += int(
                connection.execute(
                    text("SELECT salonos_private.refresh_churn(:o, :n)"), {"o": org, "n": now}
                ).scalar_one()
            )
            connection.commit()
    return total


def queue_review_links(
    database: Database, settings: Settings, now: datetime, *, limit: int = REVIEW_LINK_LIMIT
) -> int:
    """One link per completed, billed visit, queued once (the key is the appointment). A staff-issued link is reused."""
    queued = 0
    with database.admin_connection() as connection:
        rows = connection.execute(
            text(
                "SELECT a.organization_id, a.id, a.branch_id, a.customer_id, c.phone_e164 "
                "FROM salonos.appointments a "
                "JOIN salonos.customers c ON c.organization_id = a.organization_id AND c.id = a.customer_id "
                "WHERE a.status = 'COMPLETED' AND c.status = 'active' AND c.phone_e164 IS NOT NULL "
                "AND a.starts_at >= :since AND a.starts_at <= :now "
                "AND EXISTS (SELECT 1 FROM salonos.invoices i WHERE i.organization_id = a.organization_id "
                "            AND i.appointment_id = a.id AND i.status = 'issued') "
                "AND NOT EXISTS (SELECT 1 FROM salonos.notification_outbox n "
                "                WHERE n.organization_id = a.organization_id "
                "                AND n.idempotency_key = 'review_link:' || a.id::text) "
                "ORDER BY a.starts_at LIMIT :n"
            ),
            {"since": now - timedelta(days=REVIEW_LINK_DAYS), "now": now, "n": limit},
        ).all()
        for org, appointment, branch, customer, phone in rows:
            invite = connection.execute(
                text(
                    "SELECT id, expires_at, used_at FROM salonos.review_invites "
                    "WHERE organization_id = :o AND appointment_id = :a"
                ),
                {"o": org, "a": appointment},
            ).one_or_none()
            if invite is not None and invite[2] is not None:
                continue  # already reviewed: nothing to ask for
            if invite is None:
                expires = now + timedelta(days=REVIEW_INVITE_DAYS)
                invite_id = connection.execute(
                    text(
                        "INSERT INTO salonos.review_invites "
                        "(organization_id, branch_id, appointment_id, customer_id, expires_at, created_by) "
                        "VALUES (:o, :b, :a, :c, :e, NULL) RETURNING id"
                    ),
                    {"o": org, "b": branch, "a": appointment, "c": customer, "e": expires},
                ).scalar_one()
            else:
                invite_id, expires = invite[0], invite[1]
                if expires <= now:
                    expires = now + timedelta(days=REVIEW_INVITE_DAYS)
                    connection.execute(
                        text("UPDATE salonos.review_invites SET expires_at = :e WHERE id = :i"),
                        {"e": expires, "i": invite_id},
                    )
            token = sec.sign_review_token(settings, invite_id, expires)
            outcome = connection.execute(
                text(
                    "SELECT o_outcome FROM salonos_private.enqueue_notification("
                    ":o, 'review_link', 'transactional', 'review_link', :c, :p, "
                    "jsonb_build_object('review_token', cast(:t as text), 'appointment_id', cast(:a as text)), "
                    "'review_link:' || cast(:a as text), cast(:a as uuid), NULL)"
                ),
                {"o": org, "c": customer, "p": phone, "t": token, "a": str(appointment)},
            ).scalar_one()
            queued += 1 if outcome == "queued" else 0
        connection.commit()
    return queued


def expire_bookings(database: Database, now: datetime) -> int:
    with database.admin_connection() as connection:
        n = connection.execute(
            text("SELECT salonos_private.expire_pending_bookings(:now)"), {"now": now}
        ).scalar_one()
        connection.commit()
    return int(n)


def run_cycle(
    database: Database,
    settings: Settings,
    provider: Provider,
    *,
    now: datetime | None = None,
    registry: AgentRegistry | None = None,
    detector: Detector | None = None,
) -> CycleReport:
    now = now or datetime.now(UTC)
    report = CycleReport()
    steps: tuple[tuple[str, Callable[[], int], str], ...] = (
        ("expire_bookings", lambda: expire_bookings(database, now), "expired_bookings"),
        ("escalate", lambda: escalate_all(database, now), "escalated"),
        ("churn", lambda: refresh_churn_all(database, now), "churn_rows"),
        (
            "review_links",
            lambda: queue_review_links(database, settings, now),
            "review_links_queued",
        ),
        (
            "vision",
            lambda: process_photos(database, settings, detector),
            "photos_processed",
        ),
        ("photo_retention", lambda: purge_expired(database, settings, now), "photos_purged"),
        ("detect", lambda: detect_all(database, now), "events_detected"),
        ("dispatch", lambda: dispatch_events(database, now), "cases_created"),
        (
            "auto_start",
            lambda: auto_start_cases(database),
            "cases_auto_started",
        ),
        (
            "cases",
            lambda: run_queued_cases(database, registry or build_default_registry()),
            "cases_run",
        ),
        ("outbox", lambda: process_outbox(database, provider, now=now), "messages_handled"),
    )
    for name, step, attribute in steps:
        try:
            setattr(report, attribute, step())
        except Exception as error:  # one failing step must not stop the others; log the class only
            logger.error("worker step failed: %s (%s)", name, type(error).__name__)
            report.errors.append(f"{name}: {type(error).__name__}")
    return report
