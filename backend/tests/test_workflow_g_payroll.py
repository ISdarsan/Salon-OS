"""Workflow G: staff attendance, leave, advance, payroll calculation, review, approval, payment record, payslip.

A fixed past month (January 2026, 31 calendar days) keeps every number deterministic. Leave requests and advances go
through the API; attendance for a past month is persisted directly because punching only records "now". Salary,
leave and recovery rules are the ones already implemented (monthly fixed salary, calendar-day divisor, unpaid leave and
unapproved absence deduct one daily rate, approved advances paid and recovered once). No policy is invented here."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests import payroll_flow
from tests.api_helpers import Api
from tests.finance_helpers import PERIOD, Fin, line_for
from tests.helpers import World

D = Decimal
SALARY = D("30000.00")
RESOLVE_DAY = "2026-01-26"  # the one scheduled Monday with no record
DAILY = (SALARY / 31).quantize(
    D("0.01")
)  # 967.74: calendar-day divisor, rounded half-up once per component


@pytest.fixture(autouse=True)
def _bind_payroll_flow(admin: Connection) -> None:
    payroll_flow.bind(admin)


def run_for(api: Api, who: Any, world: World) -> Any:
    return api.post(who, f"/branches/{world.branch_a1}/payroll/runs", {"period": PERIOD})


def rows(admin: Connection, sql: str, **params: Any) -> list[Any]:
    return list(admin.execute(text(sql), params).all())


def seed_attendance(admin: Connection, world: World, fin: Fin) -> None:
    # plain_emp is scheduled on Mondays (5th, 12th, 19th and 26th of January 2026): present on three, absent on the 26th
    admin.execute(
        text(
            "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, end_time, "
            "effective_from) VALUES (:o, :s, :b, 1, '10:00', '18:00', '2025-01-01')"
        ),
        {"o": world.org_a, "s": fin.plain_emp, "b": world.branch_a1},
    )
    for d in (5, 12, 19):
        admin.execute(
            text(
                "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, "
                "punched_in_at, punched_out_at, status, source) VALUES (:o, :s, :b, :d, :t, :u, 'PRESENT', 'manual')"
            ),
            {
                "o": world.org_a,
                "s": fin.plain_emp,
                "b": world.branch_a1,
                "d": date(2026, 1, d),
                "t": datetime(2026, 1, d, 10, 0),
                "u": datetime(2026, 1, d, 18, 0),
            },
        )
    admin.commit()


def test_attendance_and_leave_to_an_approved_paid_payslip(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    seed_attendance(admin, world, fin)

    # leave: the employee asks through the API, a manager decides (unpaid, 2 days)
    leave = api.post(
        fin.emp_login,
        "/leave-requests",
        {
            "leave_type_id": str(fin.unpaid_leave),
            "start_date": "2026-01-20",
            "end_date": "2026-01-21",
            "reason": "test",
        },
    )
    assert leave.status_code == 201, leave.text
    assert api.post(
        fin.emp_login, f"/leave-requests/{leave.json()['id']}/decision", {"decision": "APPROVED"}
    ).status_code in (403, 404)
    decision = f"/leave-requests/{leave.json()['id']}/decision"
    first = api.post(
        world.manager_a1, decision, {"decision": "APPROVED"}
    )  # first step: the Manager
    assert first.status_code == 200 and first.json()["status"] == "MANAGER_APPROVED"
    decided = api.post(
        world.owner_a, decision, {"decision": "APPROVED"}
    )  # final step: HR or the Admin
    assert decided.status_code == 200 and decided.json()["status"] == "APPROVED"

    # calculation (deterministic business logic)
    generated = run_for(api, fin.hr_a1, world)
    assert generated.status_code == 200, generated.text
    assert (
        line_for(generated.json(), fin.plain_emp)["absence_days"] == 0
    )  # Stage 7 (F10): unresolved, not absent
    resolved = api.post(
        world.owner_a,
        f"/branches/{world.branch_a1}/payroll/resolve-day",
        {
            "staff_id": str(fin.plain_emp),
            "work_date": RESOLVE_DAY,
            "resolution": "absent",
            "reason": "Synthetic: no record, confirmed absent",
        },
    )
    assert resolved.status_code == 204, resolved.text
    run = run_for(api, fin.hr_a1, world).json()
    emp = line_for(run, fin.emp)
    plain = line_for(run, fin.plain_emp)
    assert emp["gross_earnings"] == "25000.00"
    assert emp["unpaid_leave_days"] == 2 and emp["advance_recovery"] == "0.00"
    emp_daily = (D("25000.00") / 31).quantize(D("0.01"))
    assert D(emp["unpaid_deduction"]) == (D("25000.00") / 31 * 2).quantize(D("0.01"))
    assert D(emp["net_payable"]) == D("25000.00") - D(emp["unpaid_deduction"])
    assert emp_daily > 0
    assert (
        plain["absence_days"] == 1
        and D(plain["unpaid_deduction"]) == DAILY
        and plain["advance_recovery"] == "0.00"
    )
    assert D(plain["net_payable"]) == SALARY - DAILY
    # the persisted lines equal what the API returned
    stored = rows(
        admin,
        "SELECT staff_id, gross_earnings, net_payable, advance_recovery FROM salonos.payroll_lines WHERE run_id = :r",
        r=run["id"],
    )
    assert {str(r.staff_id): (str(r.net_payable), str(r.advance_recovery)) for r in stored}[
        str(fin.emp)
    ] == (emp["net_payable"], "0.00")

    # review, approval and finalization follow the separation of duties already implemented
    run_id = run["id"]
    payroll_flow.clear(api, world, run_id)
    assert api.post(fin.hr_a1, f"/payroll/runs/{run_id}/submit").json()["status"] == "REVIEWED"
    assert api.post(world.manager_a1, f"/payroll/runs/{run_id}/approve").status_code == 403
    assert payroll_flow.step(api, world, run_id, "approve").json()["status"] == "APPROVED"
    assert payroll_flow.step(api, world, run_id, "finalize").json()["status"] == "FINALIZED"
    assert run_for(api, fin.hr_a1, world).status_code == 409  # no recalculation after finalization
    # payslip: the employee's own finalized line matches the persisted record; nobody else's is visible
    mine = api.get(fin.emp_login, "/payroll/my").json()
    assert [m["net_payable"] for m in mine] == [emp["net_payable"]]
    assert all(m["staff_id"] == str(fin.emp) for m in mine)
    assert not any(
        m["staff_id"] == str(fin.emp) for m in api.get(fin.other_login, "/payroll/my").json()
    )

    # payment record: one payment per employee, run PAID only when everyone is paid in full
    first = line_for(api.get(world.owner_a, f"/payroll/runs/{run_id}").json(), fin.emp)
    one = api.post(
        world.owner_a,
        f"/payroll/lines/{first['id']}/payments",
        {
            "amount": first["net_payable"],
            "payment_date": "2026-02-01",
            "payment_method": "bank_transfer",
            "payment_reference": "G-1",
        },
    )
    assert one.status_code == 201, one.text
    assert one.json()["status"] == "PARTIALLY_PAID"
    everyone = api.post(
        world.owner_a,
        f"/payroll/runs/{run_id}/pay",
        {"payment_date": "2026-02-01", "payment_method": "bank_transfer"},
    )
    assert everyone.json()["status"] == "PAID"
    payments = rows(
        admin, "SELECT staff_id, amount FROM salonos.payroll_payments WHERE run_id = :r", r=run_id
    )
    assert (
        len(payments) == len({p.staff_id for p in payments}) == len(run["lines"])
    )  # exactly one per employee
    assert sum(p.amount for p in payments) == sum(D(line["net_payable"]) for line in run["lines"])


@pytest.mark.parametrize("who", ["front_desk", "emp_login", "manager_a2"])
def test_payroll_is_restricted_by_permission_and_branch(
    fapi: Api, world: World, fin: Fin, admin: Connection, who: str
) -> None:
    person = getattr(fin, who)
    denied = run_for(fapi, person, world)
    assert denied.status_code in (403, 404), denied.text
    assert (
        rows(
            admin,
            "SELECT count(*) FROM salonos.payroll_runs WHERE organization_id = :o",
            o=world.org_a,
        )[0][0]
        == 0
    )


def test_a_failed_payroll_operation_leaves_no_partial_state(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    run = run_for(api, fin.hr_a1, world).json()
    before = rows(
        admin,
        "SELECT (SELECT count(*) FROM salonos.payroll_lines WHERE run_id = :r), (SELECT count(*) FROM salonos.payroll_payments WHERE run_id = :r)",
        r=run["id"],
    )[0]
    # paying a run that was never approved and finalized is refused whole
    refused = api.post(
        world.owner_a,
        f"/payroll/runs/{run['id']}/pay",
        {"payment_date": "2026-02-01", "payment_method": "bank_transfer"},
    )
    assert refused.status_code in (409, 422), refused.text
    # an approval out of order is refused whole too
    assert payroll_flow.step(api, world, run["id"], "finalize").status_code in (409, 422)
    after = rows(
        admin,
        "SELECT (SELECT count(*) FROM salonos.payroll_lines WHERE run_id = :r), (SELECT count(*) FROM salonos.payroll_payments WHERE run_id = :r)",
        r=run["id"],
    )[0]
    assert tuple(after) == tuple(before) and after[1] == 0
    assert (
        rows(admin, "SELECT status FROM salonos.payroll_runs WHERE id = :r", r=run["id"])[0][0]
        == "DRAFT"
    )
    # an unapproved advance is never recovered
    adv = api.post(
        fin.emp_login,
        "/advances",
        {"amount": "1000.00", "reason": "unapproved", "target_period": THIS_MONTH},
    ).json()
    again = run_for(api, fin.hr_a1, world).json()
    assert line_for(again, fin.emp)["advance_recovery"] == "0.00"
    assert (
        rows(
            admin,
            "SELECT count(*) FROM salonos.advance_recoveries WHERE advance_id = :a",
            a=adv["id"],
        )[0][0]
        == 0
    )


def test_another_organization_cannot_see_or_pay_the_run(
    client: Any, keys: Any, fapi: Api, world: World, fin: Fin
) -> None:
    run = run_for(fapi, fin.hr_a1, world).json()
    other = Api(client, keys, world.org_b)
    for call in (
        other.get(world.owner_b, f"/payroll/runs/{run['id']}"),
        other.post(world.owner_b, f"/payroll/runs/{run['id']}/submit"),
        fapi.get(world.owner_b, f"/payroll/runs/{run['id']}"),
    ):
        assert call.status_code in (403, 404), call.text


THIS_MONTH = date.today().strftime(
    "%Y-%m"
)  # the API only takes advances for the current or a future month


def test_advance_request_approval_payment_recovery_and_payslip(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    """The advance leg of workflow G, all through the API. The month is the current one (a past month is refused), so
    only amounts that do not depend on today's date are asserted: full-salary gross and the recovery."""
    api = fapi
    path = f"/branches/{world.branch_a1}/payroll/runs"
    adv = api.post(
        fin.emp_login,
        "/advances",
        {"amount": "2000.00", "reason": "test advance", "target_period": THIS_MONTH},
    )
    assert adv.status_code == 201, adv.text
    advance_id = adv.json()["id"]
    assert api.post(fin.emp_login, f"/advances/{advance_id}/approve", {}).status_code == 403
    assert (
        api.post(
            world.owner_a, f"/advances/{advance_id}/review", {"note": "HR checked it"}
        ).status_code
        == 200
    )
    assert api.post(world.owner_a, f"/advances/{advance_id}/approve", {}).status_code == 200
    unpaid = api.post(fin.hr_a1, path, {"period": THIS_MONTH}).json()
    assert line_for(unpaid, fin.emp)["advance_recovery"] == "0.00"  # approved but not paid
    pay = {"amount": "2000.00", "payment_date": date.today().isoformat(), "payment_method": "cash"}
    assert api.post(world.owner_a, f"/advances/{advance_id}/pay", pay).status_code == 200
    assert api.post(world.owner_a, f"/advances/{advance_id}/pay", pay).status_code == 409

    run = api.post(fin.hr_a1, path, {"period": THIS_MONTH}).json()
    line = line_for(run, fin.emp)
    assert (line["gross_earnings"], line["advance_recovery"]) == ("25000.00", "2000.00")
    assert D(line["net_payable"]) == D("25000.00") - D("2000.00") - D(line["unpaid_deduction"])
    run_id = run["id"]
    payroll_flow.clear(api, world, run_id)
    assert api.post(fin.hr_a1, f"/payroll/runs/{run_id}/submit").status_code == 200
    assert payroll_flow.step(api, world, run_id, "approve").status_code == 200
    assert payroll_flow.step(api, world, run_id, "finalize").status_code == 200

    stored = rows(
        admin,
        "SELECT count(*), COALESCE(sum(amount), 0) FROM salonos.advance_recoveries WHERE advance_id = :a",
        a=advance_id,
    )[0]
    assert (stored[0], stored[1]) == (1, D("2000.00"))
    status = rows(admin, "SELECT status FROM salonos.salary_advances WHERE id = :a", a=advance_id)[
        0
    ][0]
    assert status == "RECOVERED"
    mine = api.get(fin.emp_login, "/payroll/my").json()
    assert [m["advance_recovery"] for m in mine] == ["2000.00"]
    assert mine[0]["net_payable"] == line["net_payable"]
