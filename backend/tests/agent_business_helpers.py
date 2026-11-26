"""Synthetic seed data and assertions for the Phase 12 business-agent tests (no real salon data anywhere)."""

import json
import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from app.services.agents import evaluation
from app.services.agents.registry import AgentDefinition, ToolDefinition, ToolInvocation
from tests.agent_helpers import AG
from tests.helpers import World, legacy_overlaps
from tests.phase4_helpers import P4, at, local, monday


def one(conn: Connection, sql: str, **params: Any) -> uuid.UUID:
    return uuid.UUID(str(conn.execute(text(sql), params).scalar_one()))


# ------------------------------------------------------------------------------------------------ inventory
def product(admin: Connection, world: World, name: str, unit: str = "piece") -> uuid.UUID:
    return one(
        admin,
        "INSERT INTO salonos.products (organization_id, name, base_unit, status) "
        "VALUES (:o, :n, :u, 'active') RETURNING id",
        o=world.org_a,
        n=name,
        u=unit,
    )


def movement(
    admin: Connection,
    world: World,
    branch: uuid.UUID,
    product_id: uuid.UUID,
    kind: str,
    quantity: str,
    *,
    unit: str = "piece",
    reason: str | None = "synthetic test reason",
    days_ago: int = 1,
) -> None:
    """Write a ledger row; the ledger trigger maintains stock_levels."""
    admin.execute(
        text(
            "INSERT INTO salonos.stock_movements (organization_id, branch_id, product_id, movement_type, quantity, unit, "
            "entered_quantity, entered_unit, reason, actor_id, occurred_at, idempotency_key, line_no, request_hash) "
            "VALUES (:o, :b, :p, :t, CAST(:q AS numeric), :u, abs(CAST(:q AS numeric)), :u, :r, :a, now() - make_interval(days => CAST(:d AS integer)), :k, 1, repeat('a', 64))"
        ),
        {
            "o": world.org_a,
            "b": branch,
            "p": product_id,
            "t": kind,
            "q": quantity,
            "u": unit,
            "r": reason,
            "a": world.manager_a1.profile_id,
            "d": days_ago,
            "k": uuid.uuid4().hex,
        },
    )


def threshold(
    admin: Connection, world: World, branch: uuid.UUID, product_id: uuid.UUID, minimum: str
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.branch_stock_settings (organization_id, branch_id, product_id, min_stock) "
            "VALUES (:o, :b, :p, :m)"
        ),
        {"o": world.org_a, "b": branch, "p": product_id, "m": minimum},
    )


def stocked(
    admin: Connection,
    world: World,
    name: str,
    quantity: str,
    minimum: str | None,
    *,
    branch: uuid.UUID | None = None,
    used: str | None = None,
) -> uuid.UUID:
    branch = branch or world.branch_a1
    pid = product(admin, world, name)
    movement(admin, world, branch, pid, "opening", quantity, days_ago=60)
    if minimum is not None:
        threshold(admin, world, branch, pid, minimum)
    if used is not None:
        for day in (2, 4, 6, 8, 10, 12):
            movement(
                admin, world, branch, pid, "consumption", f"-{used}", reason=None, days_ago=day
            )
    admin.commit()
    return pid


# ------------------------------------------------------------------------------------------------ scheduling
def appointment_at(
    admin: Connection,
    world: World,
    p4: P4,
    staff: uuid.UUID | None,
    start_hour: int,
    minutes: int | None = 60,
    *,
    branch: uuid.UUID | None = None,
    status: str = "CONFIRMED",
    week: int = 0,
) -> uuid.UUID:
    day = monday(week)
    start = local(day, start_hour)
    end = start + timedelta(minutes=minutes) if minutes else None
    with legacy_overlaps(
        admin
    ):  # the scheduling agent is tested on conflicting, older data on purpose
        return one(
            admin,
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, starts_at, "
            "ends_at, needs_manual_scheduling, confirmed_at) VALUES (:o, :b, :c, :s, :st, 'internal', :t, :e, :m, "
            "CASE WHEN CAST(:np AS boolean) THEN NULL ELSE now() END) RETURNING id",
            o=world.org_a,
            b=branch or world.branch_a1,
            c=p4.customer,
            s=staff,
            st=status,
            np=status == "PENDING",
            t=start.isoformat(),
            e=end.isoformat() if end else None,
            m=minutes is None,
        )


def weekly_hours(
    admin: Connection, world: World, staff: uuid.UUID, start: str = "10:00", end: str = "18:00"
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, end_time, "
            "effective_from) VALUES (:o, :s, :b, 1, :st, :en, '2031-01-01')"
        ),
        {"o": world.org_a, "s": staff, "b": world.branch_a1, "st": start, "en": end},
    )


def approved_leave(admin: Connection, world: World, staff: uuid.UUID) -> None:
    leave_type = one(
        admin,
        "INSERT INTO salonos.leave_types (organization_id, name) VALUES (:o, :n) RETURNING id",
        o=world.org_a,
        n=f"Synthetic leave {uuid.uuid4().hex[:6]}",
    )
    admin.execute(
        text(
            "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, status, "
            "requested_by, reason, decided_by, decided_at) VALUES (:o, :s, :t, '2031-03-03', '2031-03-03', 'APPROVED', :u, "
            "'private reason', :d, now())"
        ),
        {
            "o": world.org_a,
            "s": staff,
            "t": leave_type,
            "u": world.manager_a1.profile_id,
            "d": world.owner_a.profile_id,
        },
    )


MONDAY = monday().date().isoformat()


def schedule_input(**extra: Any) -> dict[str, Any]:
    return {"start_date": MONDAY, "days": 1, **extra}


# ------------------------------------------------------------------------------------------------ feedback
def category(admin: Connection, world: World, name: str) -> uuid.UUID:
    return one(
        admin,
        "SELECT id FROM salonos.complaint_categories WHERE organization_id = :o AND name = :n",
        o=world.org_a,
        n=name,
    )


def complaint(
    admin: Connection,
    world: World,
    p4: P4,
    cat: str = "Service quality",
    *,
    branch: uuid.UUID | None = None,
    status: str = "SUBMITTED",
    priority: str = "normal",
    overdue: bool = False,
    subject: str = "Synthetic subject",
    description: str = "Synthetic private description that must never reach an agent result",
    customer: uuid.UUID | None = None,
    service: uuid.UUID | None = None,
    staff: uuid.UUID | None = None,
    days_ago: int = 3,
) -> uuid.UUID:
    # The complaint guard trigger only lets a NEW complaint start submitted and unassigned. These are synthetic rows for
    # reading tests, so the guard is bypassed for this one statement (and restored straight after).
    admin.execute(text("SET LOCAL session_replication_role = replica"))
    try:
        cid = one(
            admin,
            "INSERT INTO salonos.complaints (organization_id, branch_id, customer_id, category_id, subject, description, "
            "priority, status, submitted_via, due_at, submitted_at, service_id, assigned_staff_id, created_by) "
            "VALUES (:o, :b, :c, :cat, :s, :d, :p, :st, 'staff', :due, now() - make_interval(days => CAST(:ago AS integer)), "
            ":svc, :stf, :u) RETURNING id",
            o=world.org_a,
            b=branch or world.branch_a1,
            c=customer or p4.customer,
            cat=category(admin, world, cat),
            s=subject,
            d=description,
            p=priority,
            st=status,
            due=(datetime.now().astimezone() - timedelta(days=1)).isoformat() if overdue else None,
            ago=days_ago,
            svc=service,
            stf=staff,
            u=world.manager_a1.profile_id,
        )
    finally:
        admin.execute(text("SET LOCAL session_replication_role = origin"))
    return cid


def review(
    admin: Connection,
    world: World,
    p4: P4,
    appointment_id: uuid.UUID,
    rating: int,
    *,
    status: str = "PUBLISHED",
    service: uuid.UUID | None = None,
    text_: str | None = "Synthetic feedback text",
    branch: uuid.UUID | None = None,
) -> uuid.UUID:
    admin.execute(
        text("SET LOCAL session_replication_role = replica")
    )  # synthetic row: skip the new-review guard
    try:
        return one(
            admin,
            "INSERT INTO salonos.reviews (organization_id, branch_id, customer_id, appointment_id, service_id, rating, "
            "feedback, original_rating, original_feedback, status, created_by) "
            "VALUES (:o, :b, :c, :a, :svc, :r, :f, :r, :f, :st, :u) RETURNING id",
            o=world.org_a,
            b=branch or world.branch_a1,
            c=p4.customer_login,
            a=appointment_id,
            svc=service or p4.svc_known,
            r=rating,
            f=text_,
            st=status,
            u=world.manager_a1.profile_id,
        )
    finally:
        admin.execute(text("SET LOCAL session_replication_role = origin"))


def done_appointment(
    admin: Connection, world: World, p4: P4, day: int, *, branch: uuid.UUID | None = None
) -> uuid.UUID:
    """A COMPLETED appointment (a review needs one) on a distinct synthetic day."""
    from tests.feedback_helpers import appointment

    return appointment(
        admin,
        world,
        branch or world.branch_a1,
        p4.customer_login,
        p4.self_staff,
        p4.svc_known,
        "COMPLETED",
        f"2026-03-{day:02d}",
    )


# ------------------------------------------------------------------------------------------------ run + assertions
def run_agent(
    ag: AG, who: Any, agent: str, input_data: dict[str, Any] | None = None, **kw: Any
) -> dict[str, Any]:
    run = ag.start(who, agent, input_data=input_data or {}, **kw)
    return run


def checked(run: dict[str, Any]) -> dict[str, Any]:
    """A completed run's result, after the shared quality gate (the evaluation framework's invariants)."""
    assert run["status"] == "completed", run
    result: dict[str, Any] = run["result"]
    problems = evaluation.invariant_violations(result)
    assert problems == [], problems
    return result


def table_counts(admin: Connection, *tables: str) -> dict[str, int]:
    return {
        t: int(admin.execute(text(f"SELECT count(*) FROM salonos.{t}")).scalar_one())
        for t in tables
    }


BUSINESS_TABLES = (
    "stock_movements",
    "stock_levels",
    "purchase_orders",
    "appointments",
    "complaints",
    "reviews",
    "notifications",
    "customers",
    "leave_requests",
    "staff_schedules",
)


def snapshot(admin: Connection) -> dict[str, Any]:
    """A fingerprint of the business data an agent must never change."""
    counts = table_counts(admin, *BUSINESS_TABLES)
    digest = {
        "levels": admin.execute(
            text("SELECT coalesce(sum(quantity), 0) FROM salonos.stock_levels")
        ).scalar_one(),
        "appointments": admin.execute(
            text(
                "SELECT string_agg(id::text || status || starts_at::text, ',' ORDER BY id) FROM salonos.appointments"
            )
        ).scalar_one(),
        "complaints": admin.execute(
            text(
                "SELECT string_agg(id::text || status || priority, ',' ORDER BY id) FROM salonos.complaints"
            )
        ).scalar_one(),
    }
    return {"counts": counts, "digest": json.dumps(digest, default=str)}


def break_tool(ag: AG, tool_key: str) -> None:
    """Make one registered tool raise (a tool outage); the registry belongs to this test only."""
    tool = ag.registry.tool(tool_key)
    assert tool is not None

    def boom(call: ToolInvocation) -> dict[str, Any]:
        raise RuntimeError("synthetic outage password=hunter2")

    ag.registry._tools[tool_key] = replace(tool, handler=boom)  # noqa: SLF001


def break_agent(ag: AG, agent_key: str) -> None:
    agent = ag.registry.agent(agent_key)
    assert isinstance(agent, AgentDefinition)

    def boom(rt: Any) -> dict[str, Any]:
        raise RuntimeError("synthetic agent crash")

    ag.registry._agents[agent_key] = replace(agent, handler=boom)  # noqa: SLF001


_unused = (ToolDefinition, at)
