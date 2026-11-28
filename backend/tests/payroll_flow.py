"""Payroll workflow helpers for tests (Stage 7).

Since Stage 7 a payroll cannot leave DRAFT while a scheduled day is unresolved or a staff member has no salary
structure or schedule, and nobody approves or finalizes a run they prepared unless the Admin overrides with a reason.
Older tests drive the whole workflow with one synthetic Admin and no schedules; these helpers clear what blocks a
run the way a person would (HR resolves each day; here every open day is resolved as 'present' so the amounts the
test asserts stay as they were) and use the Admin override for the one-person workflow. The rules themselves are
tested in `tests/test_payroll_rules.py`, never bypassed there."""

from typing import Any

from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.helpers import World

OVERRIDE = {"override_reason": "Synthetic one-person workflow in a test"}
_admin: list[Connection] = []


def bind(admin: Connection) -> None:
    _admin[:] = [admin]


def clear(api: Api, world: World, run_id: str) -> None:
    admin = _admin[0]
    for _ in range(3):
        detail = api.get(world.owner_a, f"/payroll/runs/{run_id}").json()
        if detail.get("status") != "DRAFT":
            return
        exceptions = detail.get("blocking_exceptions", [])
        unresolved = detail.get("unresolved_days", [])
        if not exceptions and not unresolved:
            return
        for ex in exceptions:
            if ex["kind"] == "no_salary_structure":
                admin.execute(
                    text("UPDATE salonos.staff_members SET status = 'inactive' WHERE id = :s"),
                    {"s": ex["staff_id"]},
                )
            else:
                admin.execute(
                    text(
                        "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, "
                        "end_time, effective_from) SELECT :o, :s, r.branch_id, 1, '09:00', '17:00', DATE '2020-01-01' "
                        "FROM salonos.payroll_runs r WHERE r.id = :r"
                    ),
                    {"o": world.org_a, "s": ex["staff_id"], "r": run_id},
                )
        for day in unresolved:
            admin.execute(
                text(
                    "INSERT INTO salonos.payroll_day_resolutions (organization_id, branch_id, staff_id, work_date, "
                    "resolution, reason, resolved_by) SELECT r.organization_id, r.branch_id, :s, :d, 'present', "
                    "'Synthetic test resolution', :p FROM salonos.payroll_runs r WHERE r.id = :r"
                ),
                {
                    "s": day["staff_id"],
                    "d": day["work_date"],
                    "p": world.owner_a.profile_id,
                    "r": run_id,
                },
            )
        admin.commit()
        if unresolved:  # a day decided after the lines were calculated needs a recalculation (the rule since review C3)
            api.post(
                world.owner_a,
                f"/branches/{detail['branch_id']}/payroll/runs",
                {"period": str(detail["period_start"])[:7]},
            )


def step(api: Api, world: World, run_id: str, name: str, who: Any = None) -> Any:
    """submit / approve / finalize by the synthetic Admin (override reason where the preparer is the same person)."""
    if name == "submit":
        clear(api, world, run_id)
    body = OVERRIDE if name in ("approve", "finalize") else None
    return api.post(who or world.owner_a, f"/payroll/runs/{run_id}/{name}", body)
