"""Turn business events into scenario cases with CODE-computed findings (stored before any model is asked anything).

`dispatch_events` is the handler: idempotent (one case per event, enforced by the database), bounded per cycle, and a
failing event is retried a few times and then marked failed instead of looping. A case never creates events, and agents
cannot create them, so there is no feedback loop. Findings hold ids, names, numbers and dates only: free text written by
customers (complaint or review comments) is never copied in.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.session import Database
from app.models import BusinessEvent
from app.schemas.public import PublicBranch
from app.services import public_booking as pb
from app.services.availability import evaluate, evaluate_hours, load_timezone
from app.services.scenarios.catalogue import EVENT_SCENARIO, ROUTES, TITLES

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
DISPATCH_LIMIT = 50
CAVEAT = "A shelf count is evidence, not total stock: stock kept elsewhere and partly used containers are not on the shelf."


def _plain(value: Decimal | int) -> str:
    """6.000 -> '6', 10 -> '10' (never scientific notation)."""
    return format(Decimal(value).normalize(), "f")


def _s1(session: Session, ev: BusinessEvent, now: datetime) -> dict[str, Any] | None:
    row = session.execute(
        text(
            "SELECT o.counted_units, o.source, o.model_version, o.image_ref, o.observed_at, p.name, p.base_unit, "
            "coalesce(l.quantity, 0) FROM salonos.shelf_observations o "
            "JOIN salonos.products p ON p.organization_id = o.organization_id AND p.id = o.product_id "
            "LEFT JOIN salonos.stock_levels l ON l.organization_id = o.organization_id AND l.branch_id = o.branch_id "
            "AND l.product_id = o.product_id WHERE o.organization_id = :o AND o.id = :i"
        ),
        {"o": ev.organization_id, "i": ev.subject_id},
    ).first()
    if row is None or row[6] != "piece" or row[0] >= row[7]:
        return None  # the discrepancy is gone
    product = session.execute(
        text("SELECT product_id FROM salonos.shelf_observations WHERE id = :i"),
        {"i": ev.subject_id},
    ).scalar_one()
    return {
        "observation_id": str(ev.subject_id),
        "product_id": str(product),
        "product_name": row[5],
        "unit": row[6],
        "counted_units": int(row[0]),
        "ledger_quantity": _plain(row[7]),
        "difference": _plain(Decimal(row[7]) - Decimal(row[0])),
        "source": row[1],
        "model_version": row[2],
        "image_ref": row[3],
        "observed_at": row[4].isoformat(),
        "caveat": CAVEAT,
    }


def _free_stylists(
    session: Session,
    org: uuid.UUID,
    branch: PublicBranch,
    start: datetime,
    end: datetime,
    exclude: uuid.UUID,
) -> list[uuid.UUID]:
    zone = load_timezone(branch.timezone)
    if zone is None:
        return []
    day = start.astimezone(zone).date()
    hours = pb._load_hours(session, org, branch.id, day)  # noqa: SLF001
    if hours is None or evaluate_hours(hours, start, end, zone)[0]:
        return []
    day_start = datetime(day.year, day.month, day.day, tzinfo=zone)
    free: list[uuid.UUID] = []
    for stylist in pb.list_stylists(session, org, branch.id):
        if stylist.id == exclude:
            continue
        facts = pb._staff_facts(  # noqa: SLF001
            session, org, stylist.id, branch.id, day, day_start, day_start + timedelta(days=1)
        )
        if (facts.schedules or facts.overrides) and evaluate(
            facts, start, end, zone
        ).status == "available":
            free.append(stylist.id)
    return free


def _booking_risks(
    session: Session, org: uuid.UUID, candidates: list[uuid.UUID], start: datetime, end: datetime
) -> tuple[list[uuid.UUID], list[str]]:
    """Cross-checks the stylists the scheduling rules found free against two things the free-time rules do not weigh:
    another open booking that overlaps (such a stylist is removed from the candidates) and a leave request that nobody has
    finally approved yet (kept as a candidate, but flagged: the leave may still go through). Facts only; no text of the
    leave request is read."""
    if not candidates:
        return [], []
    ids = [str(c) for c in candidates]
    clashing = {
        str(r[0])
        for r in session.execute(
            text(
                "SELECT DISTINCT staff_id FROM salonos.appointments WHERE organization_id = :o "
                "AND staff_id = ANY(cast(:s as uuid[])) AND status IN ('PENDING','CONFIRMED') "
                "AND starts_at < :e AND ends_at > :b"
            ),
            {"o": org, "s": ids, "b": start, "e": end},
        )
    }
    pending = {
        str(r[0])
        for r in session.execute(
            text(
                "SELECT DISTINCT staff_id FROM salonos.leave_requests WHERE organization_id = :o "
                "AND staff_id = ANY(cast(:s as uuid[])) AND status IN ('PENDING','MANAGER_APPROVED') "
                "AND cast(:d as date) BETWEEN start_date AND end_date"
            ),
            {"o": org, "s": ids, "d": start.date()},
        )
    }
    return [c for c in candidates if str(c) not in clashing], sorted(pending - clashing)


def _s2(session: Session, ev: BusinessEvent, now: datetime) -> dict[str, Any] | None:
    payload = ev.payload
    start, end = payload["from"], payload["to"]
    staff = session.execute(
        text("SELECT full_name FROM salonos.staff_members WHERE organization_id = :o AND id = :s"),
        {"o": ev.organization_id, "s": ev.subject_id},
    ).scalar_one_or_none()
    appts = session.execute(
        text(
            "SELECT id, starts_at, ends_at FROM salonos.appointments WHERE organization_id = :o AND branch_id = :b "
            "AND staff_id = :s AND status IN ('PENDING','CONFIRMED') AND starts_at >= :now "
            "AND (starts_at AT TIME ZONE 'UTC')::date BETWEEN cast(:f as date) AND cast(:t as date) "
            "ORDER BY starts_at LIMIT 20"
        ),
        {
            "o": ev.organization_id,
            "b": ev.branch_id,
            "s": ev.subject_id,
            "now": now,
            "f": start,
            "t": end,
        },
    ).all()
    if staff is None or not appts:
        return None
    branch = pb.require_branch(session, ev.organization_id, ev.branch_id)
    booked: list[dict[str, Any]] = []
    for a_id, s, e in appts:
        free = _free_stylists(session, ev.organization_id, branch, s, e, ev.subject_id)
        kept, leave_pending = _booking_risks(session, ev.organization_id, free, s, e)
        booked.append(
            {
                "id": str(a_id),
                "starts_at": s.isoformat(),
                "candidate_staff_ids": [str(x) for x in kept],
                "clashing_staff_ids": [str(x) for x in free if x not in kept],
                "leave_pending_staff_ids": leave_pending,
            }
        )
    return {
        "staff_id": str(ev.subject_id),
        "staff_name": staff,
        "reason": payload["reason"],
        "from": start,
        "to": end,
        "appointments": booked,
    }


def _s3(session: Session, ev: BusinessEvent, now: datetime) -> dict[str, Any] | None:
    row = session.execute(
        text(
            "SELECT c.review_id, r.rating, cat.name, c.customer_id FROM salonos.complaints c "
            "JOIN salonos.reviews r ON r.organization_id = c.organization_id AND r.id = c.review_id "
            "LEFT JOIN salonos.complaint_categories cat ON cat.organization_id = c.organization_id AND cat.id = c.category_id "
            "WHERE c.organization_id = :o AND c.id = :i AND c.status IN "
            "('SUBMITTED','UNDER_REVIEW','ASSIGNED','IN_PROGRESS','REOPENED')"
        ),
        {"o": ev.organization_id, "i": ev.subject_id},
    ).first()
    if row is None:
        return None  # already resolved
    return {
        "complaint_id": str(ev.subject_id),
        "review_id": str(row[0]),
        "rating": int(row[1]),
        "category": row[2],
        "customer_id": str(row[3]),
    }


def _s4(session: Session, ev: BusinessEvent, now: datetime) -> dict[str, Any] | None:
    p = ev.payload
    row = session.execute(
        text(
            "SELECT p.name, coalesce(l.quantity, 0) FROM salonos.products p LEFT JOIN salonos.stock_levels l "
            "ON l.organization_id = p.organization_id AND l.branch_id = :b AND l.product_id = p.id "
            "WHERE p.organization_id = :o AND p.id = :i"
        ),
        {"o": ev.organization_id, "b": ev.branch_id, "i": ev.subject_id},
    ).first()
    if row is None or Decimal(p["needed"]) <= Decimal(row[1]):
        return None  # stock arrived
    shortfall = Decimal(p["needed"]) - Decimal(row[1])
    # What an order would cost, from the latest purchase line for this product in the same unit (None when there is no
    # such price: nothing is guessed), and the limit the Admin set for a Manager (None = not set).
    cost = session.execute(
        text(
            "SELECT l.unit_cost FROM salonos.purchase_order_lines l WHERE l.organization_id = :o "
            "AND l.product_id = :i AND l.unit = :u AND l.unit_cost IS NOT NULL ORDER BY l.created_at DESC LIMIT 1"
        ),
        {"o": ev.organization_id, "i": ev.subject_id, "u": p["unit"]},
    ).scalar_one_or_none()
    limit = session.execute(
        text(
            "SELECT reorder_manager_limit FROM salonos.finance_settings WHERE organization_id = :o"
        ),
        {"o": ev.organization_id},
    ).scalar_one_or_none()
    return {
        "product_id": str(ev.subject_id),
        "product_name": row[0],
        "unit": p["unit"],
        "needed": p["needed"],
        "on_hand": str(row[1]),
        "shortfall": str(shortfall),
        "last_unit_cost": None if cost is None else str(cost),
        "order_value_estimate": None
        if cost is None
        else str((shortfall * Decimal(cost)).quantize(Decimal("0.01"))),
        "reorder_manager_limit": None if limit is None else str(limit),
        "bookings": p["bookings"],
        "window_days": 7,
    }


def _s5(session: Session, ev: BusinessEvent, now: datetime) -> dict[str, Any] | None:
    rows = session.execute(
        text(
            "SELECT s.customer_id, s.days_since, s.reason, "
            "salonos_private.marketing_consent_ok(s.organization_id, s.customer_id) "
            "FROM salonos.churn_status s JOIN salonos.customers c ON c.organization_id = s.organization_id "
            "AND c.id = s.customer_id WHERE s.organization_id = :o AND s.last_branch_id = :b AND s.at_risk "
            "ORDER BY s.days_since DESC, s.customer_id LIMIT 20"
        ),
        {"o": ev.organization_id, "b": ev.branch_id},
    ).all()
    if not rows:
        return None
    branch = pb.require_branch(session, ev.organization_id, ev.branch_id)
    slots: list[str] = []
    for offset in range(1, 4):  # real open slots: hours, schedules, leave and bookings all checked
        found = pb.day_slots(
            session,
            ev.organization_id,
            branch,
            (now + timedelta(days=offset)).date(),
            60,
            None,
            now,
        )
        slots.extend(s.isoformat() for s in sorted(found)[:3])
    return {
        "batch": ev.dedupe_key,
        "customers": [
            {
                "customer_id": str(cid),
                "days_since": int(days),
                "reason": reason,
                "marketing_consent": bool(consent),
            }
            for cid, days, reason, consent in rows
        ],
        "open_slots": slots[:6],
    }


BUILDERS = {"S1": _s1, "S2": _s2, "S3": _s3, "S4": _s4, "S5": _s5}


def dispatch_events(database: Database, now: datetime, limit: int = DISPATCH_LIMIT) -> int:
    """Turn pending events into cases with their steps. Returns the number of cases created."""
    created = 0
    failed_now: set[uuid.UUID] = (
        set()
    )  # a failing event is retried next cycle, never again within this call
    for _ in range(limit):
        with database.admin_connection() as conn, Session(conn, expire_on_commit=False) as session:
            ev = session.scalars(
                select(BusinessEvent)
                .where(BusinessEvent.status == "pending", BusinessEvent.id.not_in(failed_now))
                .order_by(BusinessEvent.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).first()
            if ev is None:
                return created
            scenario = EVENT_SCENARIO.get(ev.kind)
            try:
                findings = BUILDERS[scenario](session, ev, now) if scenario else None
                if findings is None:
                    ev.status, ev.handled_at = "skipped", now
                else:
                    case_id = session.execute(
                        text(
                            "INSERT INTO salonos.scenario_cases (organization_id, branch_id, event_id, scenario, title, "
                            "findings, detected_at) VALUES (:o, :b, :e, :s, :t, cast(:f as jsonb), :n) RETURNING id"
                        ),
                        {
                            "o": ev.organization_id,
                            "b": ev.branch_id,
                            "e": ev.id,
                            "s": scenario,
                            "t": TITLES[scenario],  # type: ignore[index]
                            "f": json.dumps(findings),
                            "n": now,
                        },
                    ).scalar_one()
                    for position, (agent, why) in enumerate(ROUTES[scenario], start=1):  # type: ignore[index]
                        session.execute(
                            text(
                                "INSERT INTO salonos.scenario_steps (organization_id, branch_id, case_id, position, "
                                "agent_key, reason) VALUES (:o, :b, :c, :p, :a, :r)"
                            ),
                            {
                                "o": ev.organization_id,
                                "b": ev.branch_id,
                                "c": case_id,
                                "p": position,
                                "a": agent,
                                "r": why,
                            },
                        )
                    ev.status, ev.handled_at = "handled", now
                    created += 1
                session.commit()
            except Exception as error:
                session.rollback()
                logger.error("event handling failed: %s", type(error).__name__)
                with database.admin_connection() as conn2:
                    conn2.execute(
                        text(
                            "UPDATE salonos.business_events SET attempts = attempts + 1, "
                            "status = CASE WHEN attempts + 1 >= :m THEN 'failed' ELSE status END WHERE id = :i"
                        ),
                        {"m": MAX_ATTEMPTS, "i": ev.id},
                    )
                    conn2.commit()
                failed_now.add(ev.id)
    return created
