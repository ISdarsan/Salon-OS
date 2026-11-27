"""Scheduling Agent: reads one branch's appointments, staff schedules, overrides and approved leave and reports
conflicts, assignments that break the rules, unassigned work, overload and gaps, with SUGGESTIONS only.

It never confirms, cancels or reschedules anything and never overrides a booking rule: the availability rules are the
existing deterministic ones (`app.services.availability`). When a timezone, a schedule or an appointment end time is
missing it says so ("unverified") instead of guessing availability.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import Field
from sqlalchemy import select

from app.core.permissions import Perm
from app.models import (
    Appointment,
    Branch,
    LeaveRequest,
    StaffBranchAssignment,
    StaffMember,
    StaffSchedule,
    StaffScheduleBreak,
    StaffScheduleOverride,
)
from app.services import availability as rules
from app.services.agents.business.case_support import CASE_TOOL_KEY, propose_for_case
from app.services.agents.business.common import (
    MAX_ITEMS,
    AgentReport,
    Confidence,
    Freshness,
    ItemAnalysis,
    Limitation,
    Strict,
    limit_items,
    now,
    tool_or_limitation,
)
from app.services.agents.business.llm_step import (
    Candidate,
    Reasoned,
    ToolSelection,
    attach_and_order,
    plan_tools,
    reason,
)
from app.services.agents.registry import (
    ActionSpec,
    AgentDefinition,
    ToolDefinition,
    ToolInvocation,
)
from app.services.agents.runtime import AgentRuntime

KEY = "scheduling"
ACTIVE_STATUSES = ("PENDING", "CONFIRMED", "IN_PROGRESS", "COMPLETED")


def _tz_of(call: ToolInvocation) -> str | None:
    return call.session.scalar(
        select(Branch.timezone).where(
            Branch.organization_id == call.organization_id, Branch.id == call.branch_id
        )
    )


def _range(call: ToolInvocation) -> tuple[date, int, ZoneInfo | None]:
    zone = rules.load_timezone(_tz_of(call))
    start = date.fromisoformat(str(call.arguments["start_date"]))
    days = max(1, min(int(call.arguments.get("days", 1)), 7))
    return start, days, zone


def _utc_bounds(start: date, days: int, zone: ZoneInfo) -> tuple[datetime, datetime]:
    first = datetime.combine(start, time.min, tzinfo=zone)
    return first.astimezone(UTC), (first + timedelta(days=days)).astimezone(UTC)


# ----------------------------------------------------------------------------------------------- tools (read only)
def appointment_facts(call: ToolInvocation) -> dict[str, Any]:
    start, days, zone = _range(call)
    if zone is None:
        return {"timezone_configured": False, "appointments": []}
    lo, hi = _utc_bounds(start, days, zone)
    rows = call.session.scalars(
        select(Appointment)
        .where(
            Appointment.organization_id == call.organization_id,
            Appointment.branch_id == call.branch_id,
            Appointment.starts_at >= lo,
            Appointment.starts_at < hi,
            Appointment.status.in_(ACTIVE_STATUSES),
        )
        .order_by(Appointment.starts_at)
        .limit(500)
    ).all()
    return {
        "timezone_configured": True,
        "timezone": zone.key,
        "appointments": [
            {
                "id": str(a.id),
                "staff_id": str(a.staff_id) if a.staff_id else None,
                "status": a.status,
                "starts_at": a.starts_at.isoformat(),
                "ends_at": a.ends_at.isoformat() if a.ends_at else None,
                "needs_manual_scheduling": bool(a.needs_manual_scheduling),
            }
            for a in rows
        ],
    }


def staff_facts(call: ToolInvocation) -> dict[str, Any]:
    start, days, _zone = _range(call)
    last = start + timedelta(days=days - 1)
    staff = call.session.execute(
        select(StaffMember.id, StaffMember.display_name, StaffMember.full_name)
        .join(
            StaffBranchAssignment,
            (StaffBranchAssignment.staff_id == StaffMember.id)
            & (StaffBranchAssignment.organization_id == StaffMember.organization_id),
        )
        .where(
            StaffMember.organization_id == call.organization_id,
            StaffMember.status == "active",
            StaffBranchAssignment.branch_id == call.branch_id,
            StaffBranchAssignment.status == "active",
        )
        .limit(200)
    ).all()
    ids = [s[0] for s in staff]
    schedules = (
        call.session.scalars(
            select(StaffSchedule).where(
                StaffSchedule.organization_id == call.organization_id,
                StaffSchedule.branch_id == call.branch_id,
                StaffSchedule.staff_id.in_(ids),
                StaffSchedule.status == "active",
                StaffSchedule.effective_from <= last,
            )
        ).all()
        if ids
        else []
    )
    breaks: dict[Any, list[tuple[str, str]]] = defaultdict(list)
    if schedules:
        for b in call.session.scalars(
            select(StaffScheduleBreak).where(
                StaffScheduleBreak.organization_id == call.organization_id,
                StaffScheduleBreak.schedule_id.in_([s.id for s in schedules]),
                StaffScheduleBreak.is_active.is_(True),
            )
        ):
            breaks[b.schedule_id].append((b.start_time.isoformat(), b.end_time.isoformat()))
    overrides = (
        call.session.scalars(
            select(StaffScheduleOverride).where(
                StaffScheduleOverride.organization_id == call.organization_id,
                StaffScheduleOverride.branch_id == call.branch_id,
                StaffScheduleOverride.staff_id.in_(ids),
                StaffScheduleOverride.status == "active",
                StaffScheduleOverride.on_date >= start,
                StaffScheduleOverride.on_date <= last,
            )
        ).all()
        if ids
        else []
    )
    return {
        "staff": [{"id": str(s[0]), "name": s[1] or s[2]} for s in staff],
        "schedules": [
            {
                "staff_id": str(s.staff_id),
                "weekday": s.weekday,
                "start": s.start_time.isoformat(),
                "end": s.end_time.isoformat(),
                "effective_from": s.effective_from.isoformat(),
                "effective_to": s.effective_to.isoformat() if s.effective_to else None,
                "breaks": breaks.get(s.id, []),
            }
            for s in schedules
        ],
        "overrides": [
            {
                "staff_id": str(o.staff_id),
                "on_date": o.on_date.isoformat(),
                "kind": o.kind,
                "start": o.start_time.isoformat() if o.start_time else None,
                "end": o.end_time.isoformat() if o.end_time else None,
            }
            for o in overrides
        ],
    }


def leave_facts(call: ToolInvocation) -> dict[str, Any]:
    start, days, _zone = _range(call)
    last = start + timedelta(days=days - 1)
    rows = call.session.execute(
        select(LeaveRequest.staff_id, LeaveRequest.start_date, LeaveRequest.end_date)
        .join(
            StaffBranchAssignment,
            (StaffBranchAssignment.staff_id == LeaveRequest.staff_id)
            & (StaffBranchAssignment.organization_id == LeaveRequest.organization_id),
        )
        .where(
            LeaveRequest.organization_id == call.organization_id,
            LeaveRequest.status == "APPROVED",
            LeaveRequest.start_date <= last,
            LeaveRequest.end_date >= start,
            StaffBranchAssignment.branch_id == call.branch_id,
            StaffBranchAssignment.status == "active",
        )
        .limit(300)
    ).all()  # dates only: the reason and attachment are never read
    return {
        "approved_leave": [
            {"staff_id": str(r[0]), "start": r[1].isoformat(), "end": r[2].isoformat()}
            for r in rows
        ]
    }


TOOLS = (
    ToolDefinition(
        "scheduling.appointment_facts",
        "Active appointments of the run's branch in a date range (no customer data).",
        Perm.APPOINTMENT_READ,
        appointment_facts,
    ),
    ToolDefinition(
        "scheduling.staff_facts",
        "Staff assigned to the run's branch with their schedules and overrides.",
        Perm.SCHEDULE_READ,
        staff_facts,
    ),
    ToolDefinition(
        "scheduling.leave_facts",
        "Approved leave dates of staff assigned to the run's branch (no reasons).",
        Perm.LEAVE_READ,
        leave_facts,
    ),
)


# ----------------------------------------------------------------------------------------------- models
class SchedulingInput(Strict):
    case_id: uuid.UUID | None = None  # set when the run belongs to a scenario case
    start_date: date | None = None
    days: int = Field(default=1, ge=1, le=7)
    min_gap_minutes: int = Field(
        default=60,
        ge=15,
        le=480,
        description="Analysis parameter (not a salon policy): idle time between bookings worth mentioning.",
    )
    question: str | None = Field(default=None, max_length=300)


FindingKind = Literal["conflict", "assignment_issue", "unassigned", "overload", "gap", "unverified"]


class Finding(Strict):
    kind: FindingKind
    day: str
    staff_id: str | None = None
    staff_name: str | None = None
    appointment_ids: list[str] = Field(default_factory=list)
    evidence: str
    confidence: Confidence
    suggestion: str
    analysis: ItemAnalysis | None = None  # the model's validated judgement


class StaffDay(Strict):
    staff_id: str
    name: str
    status: Literal["available", "unavailable", "unverified"]
    reasons: list[str]
    scheduled_minutes: int | None
    booked_minutes: int | None


class DaySummary(Strict):
    day: str
    appointments: int
    by_status: dict[str, int]
    unassigned: int
    staff: list[StaffDay]


class SchedulingOutput(AgentReport):
    agent: str = KEY
    days: list[DaySummary]
    findings: list[Finding]
    proposal_ids: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------- handler
def _t(value: str) -> time:
    return time.fromisoformat(value)


def _facts_for(
    staff_id: str, staff: dict[str, Any], leave: dict[str, Any] | None, busy: list[rules.Busy]
) -> rules.StaffFacts:
    schedules = tuple(
        rules.ScheduleRow(
            weekday=s["weekday"],
            start_time=_t(s["start"]),
            end_time=_t(s["end"]),
            effective_from=date.fromisoformat(s["effective_from"]),
            effective_to=date.fromisoformat(s["effective_to"]) if s["effective_to"] else None,
            breaks=tuple((_t(b[0]), _t(b[1])) for b in s["breaks"]),
        )
        for s in staff["schedules"]
        if s["staff_id"] == staff_id
    )
    overrides = tuple(
        rules.OverrideRow(
            on_date=date.fromisoformat(o["on_date"]),
            kind="day_off" if o["kind"] == "day_off" else "custom_hours",
            start_time=_t(o["start"]) if o["start"] else None,
            end_time=_t(o["end"]) if o["end"] else None,
        )
        for o in staff["overrides"]
        if o["staff_id"] == staff_id
    )
    spans = tuple(
        rules.LeaveSpan(date.fromisoformat(item["start"]), date.fromisoformat(item["end"]))
        for item in (leave or {}).get("approved_leave", [])
        if item["staff_id"] == staff_id
    )
    return rules.StaffFacts(
        schedules=schedules, overrides=overrides, approved_leave=spans, busy=tuple(busy)
    )


ROLE = "Scheduling Agent"
DEFAULT_TASK = "Review these schedule findings and decide which a person should look at first."
_KIND_ORDER = {
    "conflict": 0,
    "assignment_issue": 1,
    "unassigned": 2,
    "overload": 3,
    "unverified": 4,
    "gap": 5,
}
_PROPOSABLE = ("conflict", "assignment_issue", "overload", "unassigned", "gap")


def _reason_about(
    rt: AgentRuntime,
    params: SchedulingInput,
    tools: ToolSelection,
    findings: list[Finding],
    total_appointments: int,
) -> tuple[Reasoned, dict[int, str]]:
    ordered = sorted(findings, key=lambda f: _KIND_ORDER[f.kind])
    refs = {f"c{i + 1}": f for i, f in enumerate(ordered)}
    candidates = [
        Candidate(
            ref=ref,
            kind=f.kind,
            facts={
                "day": f.day,
                "staff": f.staff_name,
                "appointments_involved": len(f.appointment_ids),
                "code_finding": f.evidence,
            },
            baseline=f.evidence,
            code_confidence=f.confidence,
            can_propose=f.kind in _PROPOSABLE,
        )
        for ref, f in refs.items()
    ]
    reasoned = reason(
        rt,
        role=ROLE,
        task=params.question or DEFAULT_TASK,
        context={
            "days": params.days,
            "active_appointments": total_appointments,
            "findings_total": len(findings),
            "min_gap_minutes": params.min_gap_minutes,
        },
        candidates=candidates,
        sensitivity="personal",  # staff names are personal data: never sent to a hosted provider by default
        extra_rules=(
            "You are a scheduling analyst. Conflicts, availability and leave are computed by code; do not "
            "re-derive them. NEVER confirm, cancel or move an appointment: recommend only that a person with "
            "assignment rights review it."
        ),
        tools=tools,
    )
    return reasoned, {id(f): ref for ref, f in refs.items()}


def run(rt: AgentRuntime) -> dict[str, Any]:  # noqa: C901, PLR0912, PLR0915
    params = rt.typed_params(SchedulingInput)
    limitations: list[Limitation] = []
    read_at = now()
    branch = str(rt.branch_id)
    start = params.start_date or read_at.date()
    args = {"start_date": start.isoformat(), "days": params.days}
    freshness = Freshness(
        data_read_at=read_at,
        window_start=datetime.combine(start, time.min, tzinfo=UTC),
        window_end=datetime.combine(start + timedelta(days=params.days), time.min, tzinfo=UTC),
        note="Dates are branch-local days; data is as of the read time.",
    )

    def empty(message: str) -> dict[str, Any]:
        return SchedulingOutput(
            branch_id=branch,
            summary=message,
            days=[],
            findings=[],
            limitations=limitations,
            freshness=freshness,
            status="no_data",
        ).model_dump(mode="json")

    tools = plan_tools(
        rt,
        role=ROLE,
        question=params.question,
        required={"scheduling.appointment_facts", "scheduling.staff_facts"},
        optional={
            "scheduling.leave_facts": "approved staff leave; needed to know who is actually available"
        },
    )
    appts = tool_or_limitation(rt, "scheduling.appointment_facts", args, limitations)
    staff = tool_or_limitation(rt, "scheduling.staff_facts", args, limitations)
    leave_wanted = "scheduling.leave_facts" in tools.selected
    leave = (
        tool_or_limitation(rt, "scheduling.leave_facts", args, limitations)
        if leave_wanted
        else None
    )
    if not leave_wanted:
        limitations.append(
            Limitation(
                code="leave_not_requested",
                message="Leave was not needed for this question, so staff on leave may be shown as available.",
            )
        )
    if appts is None:
        return empty("Appointments could not be read, so no scheduling analysis was produced.")
    if not appts["timezone_configured"]:
        limitations.append(
            Limitation(
                code="branch_timezone_missing",
                message="This branch has no timezone configured, so days and working hours cannot be interpreted.",
            )
        )
        return empty("The branch timezone is not configured; availability is unverified.")
    zone = rules.load_timezone(appts["timezone"])
    if staff is None:
        limitations.append(
            Limitation(
                code="no_staff_data",
                message="Staff schedules were unavailable: availability, assignments and overload are unverified.",
            )
        )
    if leave is None and leave_wanted:
        limitations.append(
            Limitation(
                code="no_leave_data",
                message="Approved leave was unavailable: staff on leave may be shown as available.",
            )
        )

    names = {s["id"]: s["name"] for s in (staff or {"staff": []})["staff"]}
    findings: list[Finding] = []
    day_summaries: list[DaySummary] = []
    appointments = appts["appointments"]
    parsed: list[tuple[dict[str, Any], datetime, datetime | None]] = [
        (
            a,
            datetime.fromisoformat(a["starts_at"]),
            datetime.fromisoformat(a["ends_at"]) if a["ends_at"] else None,
        )
        for a in appointments
    ]
    no_schedule: set[str] = set()
    for offset in range(params.days):
        day = start + timedelta(days=offset)
        today = [(a, s, e) for (a, s, e) in parsed if zone and s.astimezone(zone).date() == day]
        by_status: dict[str, int] = defaultdict(int)
        for a, _s, _e in today:
            by_status[a["status"]] += 1
        unassigned = [a for a, _s, _e in today if a["staff_id"] is None]
        if unassigned:
            findings.append(
                Finding(
                    kind="unassigned",
                    day=day.isoformat(),
                    appointment_ids=[a["id"] for a in unassigned[:10]],
                    evidence=f"{len(unassigned)} appointment(s) have no staff member assigned.",
                    confidence="high",
                    suggestion="A person with assignment rights should choose a staff member.",
                )
            )
        per_staff: dict[str, list[tuple[dict[str, Any], datetime, datetime | None]]] = defaultdict(
            list
        )
        for item in today:
            if item[0]["staff_id"]:
                per_staff[item[0]["staff_id"]].append(item)
        staff_rows: list[StaffDay] = []
        for sid, name in sorted(names.items(), key=lambda kv: kv[1]):
            mine = per_staff.get(sid, [])
            facts = _facts_for(sid, staff or {"schedules": [], "overrides": []}, leave, [])
            noon = datetime.combine(day, time(12, 0), tzinfo=zone)
            day_status = rules.evaluate(facts, noon, None, zone)
            windows = [
                (s_["start"], s_["end"])
                for s_ in (staff or {"schedules": []})["schedules"]
                if s_["staff_id"] == sid
                and date.fromisoformat(s_["effective_from"]) <= day
                and (s_["effective_to"] is None or day <= date.fromisoformat(s_["effective_to"]))
                and s_["weekday"] == day.isoweekday()
            ]
            scheduled = sum(
                int(
                    (datetime.combine(day, _t(b)) - datetime.combine(day, _t(a_))).total_seconds()
                    // 60
                )
                for a_, b in windows
            )
            reasons = [r for r in day_status.reasons if r != "duration_unknown"]
            on_leave = "on_approved_leave" in reasons
            off = {"day_off_override", "not_working_day"} & set(reasons)
            if on_leave or off:
                state: Literal["available", "unavailable", "unverified"] = "unavailable"
            elif {"no_schedule_configured", "branch_timezone_missing"} & set(reasons):
                state = "unverified"
                if "no_schedule_configured" in reasons:
                    no_schedule.add(name)
            else:
                state = "available"
            known = [(s, e) for _a, s, e in mine if e is not None]
            booked = int(sum((e - s).total_seconds() for s, e in known) // 60) if known else 0
            staff_rows.append(
                StaffDay(
                    staff_id=sid,
                    name=name,
                    status=state,
                    reasons=reasons,
                    scheduled_minutes=scheduled if windows else None,
                    booked_minutes=booked,
                )
            )
            # --- conflicts (same person, overlapping bookings)
            ordered = sorted(mine, key=lambda x: x[1])
            for i, (a1, s1, e1) in enumerate(ordered):
                for a2, s2, e2 in ordered[i + 1 :]:
                    if rules.overlaps(s1, e1, s2, e2):
                        findings.append(
                            Finding(
                                kind="conflict",
                                day=day.isoformat(),
                                staff_id=sid,
                                staff_name=name,
                                appointment_ids=[a1["id"], a2["id"]],
                                evidence="Two active appointments overlap for the same staff member.",
                                confidence="high" if e1 and e2 else "medium",
                                suggestion="Review which appointment should move; this agent does not reschedule.",
                            )
                        )
            # --- assignment issues (booked while the rules say the person cannot work)
            for a, s, e in mine:
                verdict = rules.evaluate(
                    _facts_for(sid, staff or {"schedules": [], "overrides": []}, leave, []),
                    s,
                    e,
                    zone,
                )
                hard = [r for r in verdict.reasons if r in rules.HARD_REASONS]
                if hard and verdict.status == "unavailable":
                    findings.append(
                        Finding(
                            kind="assignment_issue",
                            day=day.isoformat(),
                            staff_id=sid,
                            staff_name=name,
                            appointment_ids=[a["id"]],
                            evidence="Booked outside the staff member's recorded availability: "
                            + ", ".join(sorted(hard))
                            + ".",
                            confidence="high",
                            suggestion="Confirm the schedule or reassign; availability rules are not overridden here.",
                        )
                    )
            # --- overload / gaps (only when a schedule is known)
            if windows and booked > scheduled:
                findings.append(
                    Finding(
                        kind="overload",
                        day=day.isoformat(),
                        staff_id=sid,
                        staff_name=name,
                        appointment_ids=[a["id"] for a, _s, _e in mine][:10],
                        evidence=f"{booked} booked minutes exceed {scheduled} scheduled minutes.",
                        confidence="high" if all(e for _a, _s, e in mine) else "medium",
                        suggestion="Consider spreading some bookings to available colleagues.",
                    )
                )
            for (a1, _s1, e1), (a2, s2, _e2) in zip(ordered, ordered[1:], strict=False):
                if e1 is not None and (s2 - e1) >= timedelta(minutes=params.min_gap_minutes):
                    findings.append(
                        Finding(
                            kind="gap",
                            day=day.isoformat(),
                            staff_id=sid,
                            staff_name=name,
                            appointment_ids=[a1["id"], a2["id"]],
                            evidence=f"{int((s2 - e1).total_seconds() // 60)} idle minutes between bookings.",
                            confidence="medium",
                            suggestion="Possible capacity for walk-ins or moved bookings; breaks are not subtracted.",
                        )
                    )
        if any(a["needs_manual_scheduling"] for a, _s, _e in today):
            findings.append(
                Finding(
                    kind="unverified",
                    day=day.isoformat(),
                    evidence="Some appointments have no duration, so their end time is unknown.",
                    confidence="insufficient_data",
                    suggestion="Add durations before relying on conflict checks for these.",
                )
            )
        day_summaries.append(
            DaySummary(
                day=day.isoformat(),
                appointments=len(today),
                by_status=dict(by_status),
                unassigned=len(unassigned),
                staff=staff_rows,
            )
        )
    if no_schedule:
        limitations.append(
            Limitation(
                code="no_schedule_configured",
                message=f"{len(no_schedule)} staff member(s) have no schedule configured: their availability is unverified.",
            )
        )
    findings = [f for f in findings if f.kind != "gap"][: MAX_ITEMS * 2] + [
        f for f in findings if f.kind == "gap"
    ][:MAX_ITEMS]
    shown, _cut = limit_items(findings, MAX_ITEMS * 3)
    total = sum(d.appointments for d in day_summaries)
    reasoned, item_ref = _reason_about(rt, params, tools, shown, total)
    proposal_ids: list[str] = list(propose_for_case(rt, params.case_id))
    for f in shown:
        if item_ref.get(id(f)) not in reasoned.proposals:
            continue  # a proposal needs the model's validated judgement that a person should act
        if f.kind in ("conflict", "assignment_issue", "overload", "unassigned"):
            action, text = "scheduling.rebalance_review", "Review assignment"
        elif f.kind == "gap":
            action, text = "scheduling.capacity_note", "Note spare capacity"
        else:
            continue
        proposal = rt.propose(
            action,
            f"{text} on {f.day}: {f.evidence}"[:280],
            {
                "kind": f.kind,
                "day": f.day,
                "staff_id": f.staff_id,
                "appointment_ids": f.appointment_ids,
            },
            dedupe_key=f"{f.kind}:{f.day}:{f.staff_id}:{','.join(f.appointment_ids)}"[:100],
        )
        proposal_ids.append(str(proposal.id))
    partial = staff is None or (leave is None and leave_wanted)
    limitations.extend(reasoned.limitations)
    return SchedulingOutput(
        branch_id=branch,
        summary=reasoned.summary
        or f"{total} active appointment(s) over {params.days} day(s); {len(shown)} finding(s).",
        days=day_summaries,
        findings=attach_and_order(shown, item_ref, reasoned),
        limitations=limitations,
        freshness=freshness,
        status="partial" if partial else ("ok" if total or names else "no_data"),
        proposal_ids=proposal_ids,
        reasoning=reasoned.meta,
    ).model_dump(mode="json")


AGENT = AgentDefinition(
    key=KEY,
    name="Scheduling Agent",
    description=(
        "Analyses appointments, staff schedules and approved leave for one branch and suggests fixes for conflicts, "
        "gaps and overload. It never confirms, cancels or reschedules."
    ),
    version="1.0.0",
    handler=run,
    allowed_tools=frozenset({t.key for t in TOOLS} | {CASE_TOOL_KEY}),
    data_permissions=(Perm.APPOINTMENT_READ, Perm.SCHEDULE_READ),
    input_model=SchedulingInput,
    output_model=SchedulingOutput,
    proposable_actions={
        "scheduling.reassign_booking": ActionSpec(Perm.APPOINTMENT_ASSIGN, "consequential"),
        "scheduling.rebalance_review": ActionSpec(Perm.APPOINTMENT_ASSIGN, "consequential"),
        "scheduling.capacity_note": ActionSpec(None, "advisory"),
    },
)
