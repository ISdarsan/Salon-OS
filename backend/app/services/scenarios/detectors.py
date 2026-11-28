"""Detectors: look at facts and write ONE business event per fact (a unique key per fact makes every run safe to repeat).

Detectors only read and emit. They run in the worker as the system (owner connection, no user identity), never in a
request. A detector never starts an agent and never writes anything but the event.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from app.db.session import Database

logger = logging.getLogger(__name__)
PER_DETECTOR_LIMIT = (
    100  # per cycle: a flood of facts is spread over cycles, never processed at once
)


def _emit(
    conn: Connection,
    org: uuid.UUID,
    branch: uuid.UUID,
    kind: str,
    subject_type: str,
    subject: uuid.UUID,
    key: str,
    payload: dict[str, Any] | None = None,
) -> bool:
    import json

    row = conn.execute(
        text(
            "INSERT INTO salonos.business_events (organization_id, branch_id, kind, subject_type, subject_id, "
            "payload, dedupe_key) VALUES (:o, :b, :k, :t, :s, cast(:p as jsonb), :d) "
            "ON CONFLICT (organization_id, dedupe_key) DO NOTHING RETURNING id"
        ),
        {
            "o": org,
            "b": branch,
            "k": kind,
            "t": subject_type,
            "s": subject,
            "p": json.dumps(payload or {}),
            "d": key,
        },
    ).first()
    return row is not None


def shelf_discrepancies(conn: Connection, now: datetime) -> int:
    """S1: a recent shelf count (pieces) below what the ledger holds for that branch and product."""
    rows = conn.execute(
        text(
            "SELECT o.organization_id, o.branch_id, o.id FROM salonos.shelf_observations o "
            "JOIN salonos.products p ON p.organization_id = o.organization_id AND p.id = o.product_id "
            "JOIN salonos.stock_levels l ON l.organization_id = o.organization_id AND l.branch_id = o.branch_id "
            "AND l.product_id = o.product_id "
            "WHERE p.base_unit = 'piece' AND o.counted_units < l.quantity AND o.observed_at >= :since "
            "AND o.observed_at <= :now AND NOT EXISTS (SELECT 1 FROM salonos.business_events e "
            "WHERE e.organization_id = o.organization_id AND e.dedupe_key = 'shelf:' || o.id::text) "
            "ORDER BY o.observed_at LIMIT :n"
        ),
        {"since": now - timedelta(days=3), "now": now, "n": PER_DETECTOR_LIMIT},
    ).all()
    return sum(
        _emit(conn, o, b, "shelf_discrepancy", "shelf_observation", i, f"shelf:{i}")
        for o, b, i in rows
    )


def stylists_unavailable(conn: Connection, now: datetime) -> int:
    """S2: approved leave, or an absence today, for a stylist who still has pending or confirmed bookings."""
    emitted = 0
    leave = conn.execute(
        text(
            "SELECT lr.id, lr.organization_id, a.branch_id, lr.staff_id, lr.start_date, lr.end_date "
            "FROM salonos.leave_requests lr JOIN salonos.appointments a "
            "ON a.organization_id = lr.organization_id AND a.staff_id = lr.staff_id "
            "AND a.status IN ('PENDING','CONFIRMED') AND a.starts_at >= :now "
            "JOIN salonos.branches b ON b.organization_id = a.organization_id AND b.id = a.branch_id "
            "AND (a.starts_at AT TIME ZONE b.timezone)::date BETWEEN lr.start_date AND lr.end_date "
            "WHERE lr.status = 'APPROVED' AND lr.end_date >= (now() AT TIME ZONE b.timezone)::date AND NOT EXISTS ("
            "SELECT 1 FROM salonos.business_events e WHERE e.organization_id = lr.organization_id "
            "AND e.dedupe_key = 'leave:' || lr.id::text || ':' || a.branch_id::text) "
            "GROUP BY lr.id, lr.organization_id, a.branch_id, lr.staff_id, lr.start_date, lr.end_date LIMIT :n"
        ),
        {"now": now, "today": now.date(), "n": PER_DETECTOR_LIMIT},
    ).all()
    for lid, org, branch, staff, start, end in leave:
        emitted += _emit(
            conn, org, branch, "stylist_unavailable", "staff_member", staff, f"leave:{lid}:{branch}",
            {"reason": "approved_leave", "from": start.isoformat(), "to": end.isoformat()},
        )  # fmt: skip
    absent = conn.execute(
        text(
            "SELECT DISTINCT r.organization_id, a.branch_id, r.staff_id, r.attendance_date "
            "FROM salonos.attendance_records r JOIN salonos.appointments a "
            "ON a.organization_id = r.organization_id AND a.staff_id = r.staff_id "
            "AND a.status IN ('PENDING','CONFIRMED') AND a.starts_at >= :now "
            "JOIN salonos.branches b ON b.organization_id = a.organization_id AND b.id = a.branch_id "
            "AND (a.starts_at AT TIME ZONE b.timezone)::date = r.attendance_date "
            "WHERE r.status = 'ABSENT' AND r.attendance_date = (now() AT TIME ZONE b.timezone)::date AND NOT EXISTS ("
            "SELECT 1 FROM salonos.business_events e WHERE e.organization_id = r.organization_id "
            "AND e.dedupe_key = 'absent:' || r.staff_id::text || ':' || r.attendance_date::text || ':' || a.branch_id::text) "
            "LIMIT :n"
        ),
        {"now": now, "today": now.date(), "n": PER_DETECTOR_LIMIT},
    ).all()
    for org, branch, staff, day in absent:
        emitted += _emit(
            conn, org, branch, "stylist_unavailable", "staff_member", staff, f"absent:{staff}:{day}:{branch}",
            {"reason": "absent", "from": day.isoformat(), "to": day.isoformat()},
        )  # fmt: skip
    return emitted


def low_ratings(conn: Connection, now: datetime) -> int:
    """S3: the complaint the system opened for a rating of 3 or below (Stage 8)."""
    rows = conn.execute(
        text(
            "SELECT c.organization_id, c.branch_id, c.id FROM salonos.complaints c "
            "JOIN salonos.reviews r ON r.organization_id = c.organization_id AND r.id = c.review_id "
            "WHERE c.submitted_via = 'system' AND r.rating <= 3 "
            "AND c.status IN ('SUBMITTED','UNDER_REVIEW','ASSIGNED','IN_PROGRESS','REOPENED') "
            "AND NOT EXISTS (SELECT 1 FROM salonos.business_events e WHERE e.organization_id = c.organization_id "
            "AND e.dedupe_key = 'low_rating:' || c.id::text) ORDER BY c.submitted_at LIMIT :n"
        ),
        {"n": PER_DETECTOR_LIMIT},
    ).all()
    return sum(
        _emit(conn, o, b, "low_rating", "complaint", c, f"low_rating:{c}") for o, b, c in rows
    )


def product_shortfalls(conn: Connection, now: datetime) -> int:
    """S4: what the pending and confirmed bookings of the next 7 days need (fixed quantities from active mappings, in
    the product's own unit) against what the ledger holds. One event per product and week."""
    rows = conn.execute(
        text(
            "SELECT a.organization_id, a.branch_id, m.product_id, p.base_unit, sum(m.quantity) AS needed, "
            "coalesce(l.quantity, 0) AS on_hand, count(DISTINCT a.id) AS bookings "
            "FROM salonos.appointments a "
            "JOIN salonos.appointment_services x ON x.organization_id = a.organization_id AND x.appointment_id = a.id "
            "JOIN salonos.service_product_mappings m ON m.organization_id = a.organization_id "
            "AND m.service_id = x.service_id AND (m.variant_id IS NULL OR m.variant_id = x.variant_id) "
            "AND (m.branch_id IS NULL OR m.branch_id = a.branch_id) AND m.status = 'active' "
            "AND m.quantity_mode = 'fixed' AND m.product_id IS NOT NULL AND m.quantity IS NOT NULL "
            "AND m.effective_from <= (a.starts_at AT TIME ZONE 'UTC')::date "
            "AND (m.effective_to IS NULL OR m.effective_to >= (a.starts_at AT TIME ZONE 'UTC')::date) "
            "JOIN salonos.products p ON p.organization_id = a.organization_id AND p.id = m.product_id "
            "AND m.unit = p.base_unit "
            "LEFT JOIN salonos.stock_levels l ON l.organization_id = a.organization_id "
            "AND l.branch_id = a.branch_id AND l.product_id = m.product_id "
            "WHERE a.status IN ('PENDING','CONFIRMED') AND a.starts_at >= :now AND a.starts_at < :until "
            "GROUP BY a.organization_id, a.branch_id, m.product_id, p.base_unit, l.quantity "
            "HAVING sum(m.quantity) > coalesce(l.quantity, 0) AND NOT EXISTS ("
            "SELECT 1 FROM salonos.business_events e WHERE e.organization_id = a.organization_id "
            "AND e.dedupe_key = 'shortfall:' || a.branch_id::text || ':' || m.product_id::text || ':' || :wk) LIMIT :n"
        ),
        {
            "now": now,
            "until": now + timedelta(days=7),
            "n": PER_DETECTOR_LIMIT,
            "wk": f"{now.isocalendar().year}-W{now.isocalendar().week:02d}",
        },
    ).all()
    week = now.isocalendar()
    return sum(
        _emit(
            conn,
            org,
            branch,
            "product_shortfall",
            "product",
            product,
            f"shortfall:{branch}:{product}:{week.year}-W{week.week:02d}",
            {
                "needed": str(needed),
                "on_hand": str(on_hand),
                "unit": unit,
                "bookings": int(bookings),
            },
        )  # fmt: skip
        for org, branch, product, unit, needed, on_hand, bookings in rows
    )


def churn_batches(conn: Connection, now: datetime) -> int:
    """S5: customers at risk of churn (Stage 9 verdicts), one batch per branch of the last visit and week."""
    rows = conn.execute(
        text(
            "SELECT organization_id, last_branch_id, count(*) FROM salonos.churn_status "
            "WHERE at_risk GROUP BY organization_id, last_branch_id LIMIT :n"
        ),
        {"n": PER_DETECTOR_LIMIT},
    ).all()
    week = now.isocalendar()
    return sum(
        _emit(
            conn,
            org,
            branch,
            "churn_at_risk",
            "branch",
            branch,
            f"churn:{branch}:{week.year}-W{week.week:02d}",
            {"customers": int(n)},
        )  # fmt: skip
        for org, branch, n in rows
    )


DETECTORS = (
    shelf_discrepancies,
    stylists_unavailable,
    low_ratings,
    product_shortfalls,
    churn_batches,
)


def detect_all(database: Database, now: datetime) -> int:
    """Run every detector, each in its own transaction (one failing never blocks the rest). Returns events written."""
    total = 0
    for detector in DETECTORS:
        try:
            with database.admin_connection() as conn:
                total += detector(conn, now)
                conn.commit()
        except (
            Exception
        ) as error:  # one failing detector must not block the others; the class only is logged
            logger.error("detector %s failed: %s", detector.__name__, type(error).__name__)
    return total
