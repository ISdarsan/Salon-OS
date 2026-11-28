"""Customer-facing availability, built on the SAME deterministic engine as the receptionist's (`availability.evaluate`).

Only what can be VERIFIED is offered: a start time appears only when the branch time zone, the owner's slot length,
the service duration and at least one stylist's schedule are all known. Otherwise the customer is told the salon will
review the request manually; nothing is guessed. The caller receives start times and stylist ids only, never other
customers' data (the helper functions return time ranges and schedule rows, nothing else).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Branch, OrganizationPortalSettings, Service, ServiceVariant
from app.repositories.scheduling import AppointmentRepository
from app.services.availability import (
    OverrideRow,
    ScheduleRow,
    StaffFacts,
    evaluate,
    evaluate_hours,
    load_timezone,
    total_minutes,
)
from app.services.booking_hours import load_hours


@dataclass
class SlotResult:
    slots: dict[datetime, list[uuid.UUID]] = field(default_factory=dict)
    stylists: list[tuple[uuid.UUID, str]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    minutes: int | None = None
    slot_minutes: int | None = None
    timezone: ZoneInfo | None = None


def minutes_for(lines: Sequence[tuple[Service, ServiceVariant | None]]) -> int | None:
    durations = [
        (
            v.duration_minutes
            if v is not None and v.duration_minutes is not None
            else s.duration_minutes
        )
        for s, v in lines
    ]
    return total_minutes(durations, [s.buffer_minutes for s, _ in lines])


def portal_facts(
    session: Session,
    org: uuid.UUID,
    staff_id: uuid.UUID,
    branch_id: uuid.UUID,
    day: date,
    window_start: datetime,
    window_end: datetime,
) -> StaffFacts:
    """Facts through the narrow helper functions (a customer may not read the tables)."""
    params = {"o": org, "s": staff_id, "b": branch_id}
    rows = session.execute(
        text(
            "SELECT schedule_id, weekday, start_time, end_time, effective_from, effective_to FROM salonos_private.portal_schedule_rows(:o, :s, :b)"
        ),
        params,
    ).all()
    breaks: dict[uuid.UUID, list[tuple[time, time]]] = {}
    for schedule_id, start, end in session.execute(
        text(
            "SELECT schedule_id, start_time, end_time FROM salonos_private.portal_schedule_breaks(:o, :s, :b)"
        ),
        params,
    ):
        breaks.setdefault(schedule_id, []).append((start, end))
    overrides = session.execute(
        text(
            "SELECT on_date, kind, start_time, end_time FROM salonos_private.portal_schedule_overrides(:o, :s, :b, :f, :t)"
        ),
        {**params, "f": day - timedelta(days=1), "t": day + timedelta(days=1)},
    ).all()
    repo = AppointmentRepository(session)
    return StaffFacts(
        schedules=[
            ScheduleRow(
                weekday=r[1],
                start_time=r[2],
                end_time=r[3],
                effective_from=r[4],
                effective_to=r[5],
                breaks=tuple(breaks.get(r[0], [])),
            )
            for r in rows
        ],
        overrides=[
            OverrideRow(
                on_date=o[0],
                kind="day_off" if o[1] == "day_off" else "custom_hours",
                start_time=o[2],
                end_time=o[3],
            )
            for o in overrides
        ],
        approved_leave=repo.approved_leave(org, staff_id, day),
        busy=repo.busy(org, staff_id, window_start, window_end, None),
    )


def candidate_slots(
    session: Session,
    org: uuid.UUID,
    branch: Branch,
    lines: Sequence[tuple[Service, ServiceVariant | None]],
    day: date,
    staff_id: uuid.UUID | None,
    now: datetime | None = None,
) -> SlotResult:
    result = SlotResult()
    settings = session.get(OrganizationPortalSettings, org)
    result.slot_minutes = settings.slot_minutes if settings else None
    result.timezone = load_timezone(branch.timezone)
    result.minutes = minutes_for(lines)
    if result.timezone is None:
        result.reasons.append("branch_timezone_missing")
    if result.minutes is None:
        result.reasons.append("duration_unknown")
    if result.slot_minutes is None:
        result.reasons.append("slot_length_not_set")
    hours = load_hours(session, org, branch.id, day)
    if hours is None and result.timezone is not None:
        result.reasons.append(
            "business_hours_missing"
        )  # nothing is assumed about when the branch is open
    repo = AppointmentRepository(session)
    people = [
        p for p in repo.bookable_staff(org, branch.id) if staff_id is None or p[0] == staff_id
    ]
    result.stylists = [(p[0], p[1]) for p in people]
    if (
        result.reasons
        or result.timezone is None
        or result.minutes is None
        or result.slot_minutes is None
    ):
        return result

    zone, minutes, step = result.timezone, result.minutes, result.slot_minutes
    now = now or datetime.now(UTC)
    day_start = datetime(day.year, day.month, day.day, tzinfo=zone)
    day_end = day_start + timedelta(days=1)
    scheduled = 0
    for sid, _name in result.stylists:
        facts = portal_facts(session, org, sid, branch.id, day, day_start, day_end)
        if not facts.schedules and not facts.overrides:
            continue
        scheduled += 1
        cursor = day_start
        while cursor < day_end:
            start = cursor.astimezone(UTC)
            end = start + timedelta(minutes=minutes)
            if (
                start > now
                and not evaluate_hours(hours, start, end, zone)[0]
                and evaluate(facts, start, end, zone).status == "available"
            ):
                result.slots.setdefault(start, []).append(sid)
            cursor += timedelta(minutes=step)
    if scheduled == 0:
        result.reasons.append("no_schedules")
    return result


def verify_requested_slot(
    session: Session,
    org: uuid.UUID,
    branch: Branch,
    lines: Sequence[tuple[Service, ServiceVariant | None]],
    starts_at: datetime,
    requested_staff_id: uuid.UUID | None,
) -> bool | None:
    """True = verified available, False = verifiably not possible, None = cannot be verified (manual review)."""
    zone = load_timezone(branch.timezone)
    if zone is None:
        return None
    day = starts_at.astimezone(zone).date()
    result = candidate_slots(session, org, branch, lines, day, requested_staff_id)
    if result.reasons:
        return None
    return starts_at.astimezone(UTC) in result.slots
