"""Phase 8 through the API: advances, payroll, salaries, expenses, settings, dashboards and branch isolation.

Synthetic data only. The end-to-end examples of the brief are tested here as real HTTP flows.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from tests import payroll_flow
from tests.api_helpers import Api, error_code
from tests.finance_helpers import (
    PERIOD,
    Fin,
    approve_leave,
    line_for,
)
from tests.helpers import World

TODAY = date.today()
THIS_MONTH = TODAY.strftime("%Y-%m")


@pytest.fixture(autouse=True)
def _bind_payroll_flow(admin: Connection) -> None:
    payroll_flow.bind(admin)


def audit_actions(admin: Connection, org: Any) -> list[str]:
    return [
        r[0]
        for r in admin.execute(
            text(
                "SELECT action FROM salonos.audit_logs WHERE organization_id = :o ORDER BY occurred_at"
            ),
            {"o": org},
        )
    ]


def generate(api: Api, who: Any, branch: Any, period: str = PERIOD) -> Any:
    return api.post(who, f"/branches/{branch}/payroll/runs", {"period": period})


# =========================================================================== example 1: advance -> payroll -> paid
def test_advance_request_approval_payment_recovery_and_payroll_to_paid(
    fapi: Api,
    world: World,
    fin: Fin,
    admin: Connection,
) -> None:
    api = fapi
    requested = api.post(fin.emp_login, "/advances", {"amount": "5000.00", "reason": "family need"})
    assert requested.status_code == 201, requested.text
    adv = requested.json()
    assert (adv["status"], adv["branch_id"], adv["target_period"]) == (
        "REQUESTED",
        str(world.branch_a1),
        TODAY.replace(day=1).isoformat(),
    )
    assert api.post(fin.emp_login, f"/advances/{adv['id']}/approve", {}).status_code == 403
    assert (
        api.post(
            world.owner_a, f"/advances/{adv['id']}/review", {"note": "HR checked the request"}
        ).status_code
        == 200
    )
    approved = api.post(world.owner_a, f"/advances/{adv['id']}/approve", {})
    assert approved.status_code == 200 and approved.json()["status"] == "APPROVED"

    # approved but not paid: nothing is recovered
    run = generate(api, fin.hr_a1, world.branch_a1, THIS_MONTH)
    assert run.status_code == 200, run.text
    assert line_for(run.json(), fin.emp)["advance_recovery"] == "0.00"

    paid = api.post(
        world.owner_a,
        f"/advances/{adv['id']}/pay",
        {"amount": "5000.00", "payment_date": TODAY.isoformat(), "payment_method": "cash"},
    )
    assert paid.status_code == 200 and paid.json()["status"] == "PAID"
    assert (
        api.post(
            world.owner_a,
            f"/advances/{adv['id']}/pay",
            {"amount": "5000.00", "payment_date": TODAY.isoformat(), "payment_method": "cash"},
        ).status_code
        == 409
    )  # no double payment

    run = generate(
        api, fin.hr_a1, world.branch_a1, THIS_MONTH
    ).json()  # recalculating the same draft
    line = line_for(run, fin.emp)
    assert (line["gross_earnings"], line["advance_recovery"], line["net_payable"]) == (
        "25000.00",
        "5000.00",
        "20000.00",
    )
    run_id = run["id"]
    payroll_flow.clear(api, world, run_id)
    submitted = api.post(fin.hr_a1, f"/payroll/runs/{run_id}/submit")
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "REVIEWED"
    assert api.post(world.manager_a1, f"/payroll/runs/{run_id}/approve").status_code == 403
    assert payroll_flow.step(api, world, run_id, "approve").json()["status"] == "APPROVED"
    assert payroll_flow.step(api, world, run_id, "approve").status_code == 409  # twice
    assert api.post(world.manager_a1, f"/payroll/runs/{run_id}/finalize").status_code == 403
    finalized = payroll_flow.step(api, world, run_id, "finalize")
    assert finalized.status_code == 200 and finalized.json()["status"] == "FINALIZED"
    assert (
        generate(api, fin.hr_a1, world.branch_a1, THIS_MONTH).status_code == 409
    )  # no recalculation

    advance = next(a for a in api.get(fin.hr_a1, "/advances").json() if a["id"] == adv["id"])
    assert (advance["status"], advance["recovered_amount"], advance["outstanding"]) == (
        "RECOVERED",
        "5000.00",
        "0.00",
    )
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.advance_recoveries WHERE advance_id = :a"),
            {"a": adv["id"]},
        ).scalar_one()
        == 1
    )

    # the employee sees their own finalized line; nobody sees another employee's
    mine = api.get(fin.emp_login, "/payroll/my").json()
    assert [m["net_payable"] for m in mine] == ["20000.00"]
    assert all(
        m["staff_id"] != str(fin.emp) for m in api.get(fin.other_login, "/payroll/my").json()
    )
    assert api.get(fin.emp_login, "/payroll/runs").status_code == 403

    assert (
        api.post(
            world.owner_a,
            f"/payroll/runs/{run_id}/pay",
            {"payment_date": TODAY.isoformat(), "payment_method": "bank_transfer"},
        ).json()["status"]
        == "PAID"
    )
    assert (
        api.post(
            world.owner_a,
            f"/payroll/runs/{run_id}/pay",
            {"payment_date": TODAY.isoformat(), "payment_method": "cash"},
        ).status_code
        == 409
    )

    # correction after finalization: an adjustment, the finalized line itself never changes
    adj = api.post(
        world.owner_a,
        f"/payroll/lines/{line['id']}/adjustments",
        {"amount": "500.00", "reason": "missed allowance"},
    )
    assert adj.status_code == 201, adj.text
    after = line_for(adj.json(), fin.emp)
    assert after["net_payable"] == "20000.00" and after["adjustments"][0]["amount"] == "500.00"
    assert (
        api.post(
            world.manager_a1,
            f"/payroll/lines/{line['id']}/adjustments",
            {"amount": "1.00", "reason": "not allowed"},
        ).status_code
        == 403
    )
    with pytest.raises(DBAPIError, match="only change while the payroll is a draft"):
        admin.execute(
            text("UPDATE salonos.payroll_lines SET net_payable = 1 WHERE id = :l"),
            {"l": line["id"]},
        )
    admin.rollback()

    actions = audit_actions(admin, world.org_a)
    for action in (
        "advance.requested",
        "advance.approved",
        "advance.paid",
        "payroll.generated",
        "payroll.regenerated",
        "payroll.reviewed",
        "payroll.approved",
        "advance.recovered",
        "payroll.finalized",
        "payroll.paid",
        "payroll.adjusted",
    ):
        assert action in actions, action

    csv = api.client.get(
        api.url(f"/payroll/runs/{run_id}/export.csv"), headers=_h(api, world.owner_a)
    )
    assert csv.status_code == 200 and "Fin Employee" in csv.text and "20000.00" in csv.text


def _h(api: Api, who: Any) -> dict[str, str]:
    from tests.api_helpers import auth

    return auth(api.keys, who)


def test_partial_recovery_carries_the_rest_and_self_decisions_are_refused(
    fapi: Api,
    world: World,
    fin: Fin,
    admin: Connection,
) -> None:
    api = fapi
    # a paid advance larger than the salary (recorded by the operator for the test)
    admin.execute(
        text(
            "INSERT INTO salonos.salary_advances (organization_id, staff_id, branch_id, requested_by, amount_requested, "
            "amount_approved, reason, target_period, status, decided_by, decided_at, paid_amount, paid_by, paid_at) "
            "VALUES (:o, :s, :b, :r, 20000, 20000, 'large advance', :t, 'PAID', :d, now(), 20000, :d, now())"
        ),
        {
            "o": world.org_a,
            "s": fin.other_emp,
            "b": world.branch_a1,
            "r": fin.other_login.profile_id,
            "t": date(2026, 1, 1),
            "d": world.manager_a1.profile_id,
        },
    )
    admin.commit()
    run = generate(api, world.owner_a, world.branch_a1).json()
    line = line_for(run, fin.other_emp)
    assert (line["gross_earnings"], line["advance_recovery"], line["net_payable"]) == (
        "18000.00",
        "18000.00",
        "0.00",
    )
    assert any("carried" in w for w in run["warnings"])
    for step in ("submit", "approve", "finalize"):
        assert payroll_flow.step(api, world, run["id"], step).status_code == 200
    adv = api.get(world.owner_a, "/advances", staff_id=str(fin.other_emp)).json()[0]
    assert (adv["status"], adv["recovered_amount"], adv["outstanding"]) == (
        "PARTIALLY_RECOVERED",
        "18000.00",
        "2000.00",
    )
    # a manager who requests an advance cannot approve or pay it
    staff_rec = admin.execute(
        text(
            "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id) VALUES (:o, 'Mgr Emp', :p) RETURNING id"
        ),
        {"o": world.org_a, "p": world.manager_a1.profile_id},
    ).scalar_one()
    admin.execute(
        text(
            "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)"
        ),
        {"o": world.org_a, "s": staff_rec, "b": world.branch_a1},
    )
    admin.commit()
    own = api.post(
        world.manager_a1, "/advances", {"amount": "1000.00", "reason": "own request"}
    ).json()
    refused = api.post(world.manager_a1, f"/advances/{own['id']}/approve", {})
    assert (
        refused.status_code == 403
    )  # no advance rights at all since C4 fixes, and never their own
    assert (
        api.post(world.manager_a1, f"/advances/{own['id']}/reject", {"reason": "no"}).status_code
        == 403
    )
    assert (
        api.post(world.owner_a, f"/advances/{own['id']}/approve", {}).status_code == 409
    )  # the Admin still needs HR's review first (or an override reason)
    assert (
        api.post(world.owner_a, f"/advances/{own['id']}/reject", {"reason": "no"}).status_code
        == 422
    )
    assert (
        api.post(
            world.owner_a, f"/advances/{own['id']}/reject", {"reason": "not this month"}
        ).json()["status"]
        == "REJECTED"
    )
    # cancellation by the requester while not paid
    second = api.post(fin.emp_login, "/advances", {"amount": "100.00", "reason": "small"}).json()
    assert (
        api.post(fin.emp_login, f"/advances/{second['id']}/cancel").json()["status"] == "CANCELLED"
    )
    assert api.post(fin.emp_login, f"/advances/{second['id']}/cancel").status_code == 409


def test_unpaid_leave_and_unapproved_absence_reduce_salary_and_reject_returns_to_draft(
    fapi: Api,
    world: World,
    fin: Fin,
    admin: Connection,
) -> None:
    api = fapi
    approve_leave(
        admin,
        world,
        fin.plain_emp,
        fin.unpaid_leave,
        date(2026, 1, 13),
        date(2026, 1, 15),
        world.owner_a,
        world.manager_a1,
    )
    approve_leave(
        admin,
        world,
        fin.other_emp,
        fin.paid_leave,
        date(2026, 1, 20),
        date(2026, 1, 21),
        world.owner_a,
        world.manager_a1,
    )
    # plain_emp works Mondays; present on 5th, 12th and 19th, absent without leave on the 26th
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
    # Stage 7 (F10): the Monday with no record is UNRESOLVED (not deducted); HR decides it, then payroll is recalculated
    first = generate(api, fin.hr_a1, world.branch_a1).json()
    assert line_for(first, fin.plain_emp)["absence_days"] == 0
    resolved = api.post(
        world.owner_a,
        f"/branches/{world.branch_a1}/payroll/resolve-day",
        {
            "staff_id": str(fin.plain_emp),
            "work_date": "2026-01-26",
            "resolution": "absent",
            "reason": "Synthetic: no record, confirmed absent",
        },
    )
    assert resolved.status_code == 204, resolved.text
    run = generate(api, fin.hr_a1, world.branch_a1).json()
    plain = line_for(run, fin.plain_emp)
    assert (
        plain["unpaid_leave_days"],
        plain["absence_days"],
        plain["unpaid_deduction"],
        plain["net_payable"],
    ) == (
        3,
        1,
        "3870.97",
        "26129.03",
    )  # 4 x 30000 / 31
    other = line_for(run, fin.other_emp)
    assert (other["paid_leave_days"], other["unpaid_deduction"]) == (2, "0.00")
    assert {line["staff_id"] for line in run["lines"]} == {
        str(fin.emp),
        str(fin.other_emp),
        str(fin.plain_emp),
    }
    assert run["net_total"] == str(Decimal("25000.00") + Decimal("18000.00") + Decimal("26129.03"))

    payroll_flow.clear(api, world, run["id"])
    api.post(fin.hr_a1, f"/payroll/runs/{run['id']}/submit")
    assert (
        api.post(world.owner_a, f"/payroll/runs/{run['id']}/reject", {}).status_code == 422
    )  # reason required
    rejected = api.post(
        world.owner_a, f"/payroll/runs/{run['id']}/reject", {"reason": "check the absence"}
    ).json()
    assert (rejected["status"], rejected["rejection_reason"]) == ("DRAFT", "check the absence")
    again = generate(api, fin.hr_a1, world.branch_a1).json()
    assert (
        again["id"] == run["id"]
    )  # one payroll per branch and month: recalculated, not duplicated


def test_payroll_is_branch_limited_and_hidden_from_other_roles(
    fapi: Api,
    world: World,
    fin: Fin,
) -> None:
    api = fapi
    a1 = generate(api, world.owner_a, world.branch_a1).json()
    a2 = generate(api, fin.hr_a2, world.branch_a2).json()
    assert [line["staff_id"] for line in a2["lines"]] == [str(fin.emp_a2)]
    assert generate(api, fin.hr_a2, world.branch_a1).status_code == 403
    assert api.get(fin.hr_a2, f"/payroll/runs/{a1['id']}").status_code == 404
    assert api.get(fin.manager_a2, f"/payroll/runs/{a1['id']}").status_code in (403, 404)
    assert api.get(world.accountant_a_a2, f"/payroll/runs/{a1['id']}").status_code == 404
    assert {r["id"] for r in api.get(world.accountant_a_a2, "/payroll/runs").json()} == {a2["id"]}
    assert (
        api.client.get(
            api.url(f"/payroll/runs/{a1['id']}/export.csv"), headers=_h(api, world.accountant_a_a2)
        ).status_code
        == 404
    )
    for blocked in (
        world.staff_a1,
        fin.front_desk,
        world.customer_a,
        world.no_access,
        world.owner_b,
    ):
        assert api.get(blocked, "/payroll/runs").status_code == 403, blocked
        assert api.get(blocked, "/salaries").status_code == 403, blocked
    assert api.get(fin.front_desk, "/advances").status_code == 403
    assert (
        api.post(
            world.accountant_a_a2, f"/branches/{world.branch_a2}/payroll/runs", {"period": PERIOD}
        ).status_code
        == 403
    )  # read-only


def test_salary_changes_keep_history_and_need_salary_manage(
    fapi: Api,
    world: World,
    fin: Fin,
) -> None:
    api = fapi
    body = {
        "staff_id": str(fin.emp),
        "branch_id": str(world.branch_a1),
        "monthly_salary": "27000.00",
        "effective_from": "2026-12-01",
    }
    assert api.post(world.manager_a1, "/salaries", body).status_code == 403
    created = api.post(world.owner_a, "/salaries", body)
    assert created.status_code == 201, created.text
    history = api.get(world.owner_a, "/salaries", staff_id=str(fin.emp)).json()
    assert [(h["monthly_salary"], h["effective_from"], h["effective_to"]) for h in history] == [
        ("27000.00", "2026-12-01", None),
        ("25000.00", "2025-01-01", "2026-11-30"),
    ]
    assert (
        api.post(world.owner_a, "/salaries", {**body, "effective_from": "2026-06-01"}).status_code
        == 409
    )
    assert (
        api.get(world.manager_a1, "/salaries").status_code == 403
    )  # the Manager has no payroll rights (D-055)
    assert {s["branch_id"] for s in api.get(fin.hr_a1, "/salaries").json()} == {
        str(world.branch_a1)
    }
    assert (
        api.post(world.owner_a, "/salaries", {**body, "staff_id": str(fin.emp_a2)}).status_code
        == 422
    )  # not assigned
    ended = api.post(
        world.owner_a,
        f"/salaries/{created.json()['id']}/end",
        {"effective_to": "2027-03-31", "reason": "leaving"},
    )
    assert ended.json()["effective_to"] == "2027-03-31"


# =========================================================================== expenses (examples 2 and 3)
def _category(api: Api, who: Any, name: str = "Salon Supplies") -> str:
    return str(
        next(c["id"] for c in api.get(who, "/expense-categories").json() if c["name"] == name)
    )


def _expense(
    api: Api, who: Any, branch: Any, amount: str, submit: bool = True, **extra: Any
) -> Any:
    return api.post(
        who,
        "/expenses",
        {
            "branch_id": str(branch),
            "category_id": extra.pop("category_id", None) or _category(api, who),
            "title": extra.pop("title", "Towels"),
            "amount": amount,
            "expense_date": TODAY.isoformat(),
            "submit": submit,
            **extra,
        },
    )


def test_expense_within_the_limit_is_verified_by_the_accountant_paid_and_reported(
    fapi: Api,
    world: World,
    fin: Fin,
    admin: Connection,
) -> None:
    api = fapi
    assert (
        len(api.get(world.owner_a, "/expense-categories").json()) == 8
    )  # created with the organization
    created = _expense(api, fin.submitter, world.branch_a1, "3000.00")
    assert created.status_code == 201 and created.json()["status"] == "SUBMITTED"
    exp = created.json()
    acct = world.accountant_a_all
    assert [e["id"] for e in api.get(acct, "/expenses", awaiting_my_decision="true").json()] == [
        exp["id"]
    ]
    # F13: the Manager enters, the Accountant verifies; the Manager can neither verify nor pay
    assert api.post(world.manager_a1, f"/expenses/{exp['id']}/verify").status_code == 403
    verified = api.post(acct, f"/expenses/{exp['id']}/verify")
    assert (verified.json()["status"], verified.json()["approval_basis"]) == (
        "VERIFIED",
        "within_limit",
    )
    pay_body = {
        "payment_date": TODAY.isoformat(),
        "payment_method": "upi",
        "payment_reference": "UPI123",
    }
    assert api.post(world.manager_a1, f"/expenses/{exp['id']}/pay", pay_body).status_code == 403
    assert api.post(acct, f"/expenses/{exp['id']}/pay", pay_body).json()["status"] == "PAID"
    assert api.post(acct, f"/expenses/{exp['id']}/pay", pay_body).status_code == 409
    branch = api.get(
        world.manager_a1, "/finance/summary", month=THIS_MONTH, branch_id=str(world.branch_a1)
    ).json()
    assert (
        branch["expenses"]["paid"] == "3000.00" and branch["can_see"]["payroll"] is False
    )  # the Manager has no payroll rights (D-055)
    owner = api.get(world.owner_a, "/finance/summary", month=THIS_MONTH).json()
    assert any(
        b["branch_id"] == str(world.branch_a1) and b["expenses"] == "3000.00"
        for b in owner["by_branch"]
    )
    assert owner["by_category"][0]["category_name"] == "Salon Supplies"
    actions = audit_actions(admin, world.org_a)
    assert {"expense.created", "expense.submitted", "expense.verified", "expense.paid"} <= set(
        actions
    )


def test_an_expense_above_the_limit_needs_the_admin_before_payment(
    fapi: Api, world: World, fin: Fin
) -> None:
    api = fapi
    acct = world.accountant_a_all
    exp = _expense(api, fin.submitter, world.branch_a1, "7000.00").json()
    assert exp["needs_owner_approval"] is True
    verified = api.post(acct, f"/expenses/{exp['id']}/verify").json()
    assert (verified["status"], verified["approval_basis"]) == ("VERIFIED", "needs_admin")
    pay = {"payment_date": TODAY.isoformat(), "payment_method": "cash"}
    refused = api.post(acct, f"/expenses/{exp['id']}/pay", pay)
    assert (
        refused.status_code == 403
        and refused.json()["error"]["issues"][0]["code"] == "expense_limit_exceeded"
    )
    # only the Admin gives the extra approval; the Manager and the Accountant cannot
    assert api.post(world.manager_a1, f"/expenses/{exp['id']}/admin-approve").status_code == 403
    assert api.post(acct, f"/expenses/{exp['id']}/admin-approve").status_code == 403
    assert [
        e["id"] for e in api.get(world.owner_a, "/expenses", awaiting_my_decision="true").json()
    ] == [exp["id"]]
    approved = api.post(world.owner_a, f"/expenses/{exp['id']}/admin-approve").json()
    assert approved["admin_approved_by"] is not None
    assert api.post(world.owner_a, f"/expenses/{exp['id']}/admin-approve").status_code == 409
    assert api.post(acct, f"/expenses/{exp['id']}/pay", pay).json()["status"] == "PAID"
    # a branch override lowers the limit there only
    assert (
        api.put(
            world.owner_a,
            f"/finance/settings/branches/{world.branch_a1}",
            {"manager_expense_limit": "1000.00"},
        ).status_code
        == 200
    )
    small = _expense(api, fin.submitter, world.branch_a1, "2000.00").json()
    assert (
        api.post(acct, f"/expenses/{small['id']}/verify").json()["approval_basis"] == "needs_admin"
    )
    assert api.post(acct, f"/expenses/{small['id']}/pay", pay).status_code == 403
    within = _expense(api, fin.submitter, world.branch_a1, "500.00").json()
    assert api.post(world.owner_a, f"/expenses/{within['id']}/admin-approve").status_code == 409
    assert api.post(acct, f"/expenses/{within['id']}/verify").json()["status"] == "VERIFIED"
    assert api.post(world.owner_a, f"/expenses/{within['id']}/admin-approve").status_code == 422
    assert (
        api.put(
            fin.manager_a2,
            f"/finance/settings/branches/{world.branch_a1}",
            {"manager_expense_limit": "99999.00"},
        ).status_code
        == 403
    )


def test_self_approval_reasons_drafts_categories_and_cancellation(
    fapi: Api,
    world: World,
    fin: Fin,
) -> None:
    api = fapi
    own = _expense(api, world.owner_a, world.branch_a1, "500.00").json()
    # nobody decides on their own expense; the single Admin needs the audited override with a reason
    assert api.post(world.owner_a, f"/expenses/{own['id']}/verify").status_code == 403
    too_short = api.post(world.owner_a, f"/expenses/{own['id']}/verify", {"override_reason": "x"})
    assert too_short.status_code == 422
    overridden = api.post(
        world.owner_a,
        f"/expenses/{own['id']}/verify",
        {"override_reason": "Sole owner, own expense"},
    )
    assert overridden.status_code == 200, overridden.text
    assert overridden.json()["override_reason"] == "Sole owner, own expense"
    settings = api.get(world.owner_a, "/finance/settings").json()["organization"]
    assert (
        settings["manager_expense_limit"] == "5000.00"
        and settings["payroll_processing_day"] is None
    )
    assert (
        api.put(
            world.owner_a,
            "/finance/settings",
            {
                **{
                    k: settings[k]
                    for k in (
                        "payroll_processing_day",
                        "salary_divisor",
                        "manager_expense_limit",
                        "advance_limit_percent",
                    )
                },
                "allow_self_approval": True,
            },
        ).status_code
        == 422  # Stage 3 rule (D-021): the self-approval switch is gone; it can no longer be turned on
    )
    pay = {"payment_date": TODAY.isoformat(), "payment_method": "cash"}
    assert api.post(world.owner_a, f"/expenses/{own['id']}/pay", pay).status_code == 403
    paid_own = api.post(
        world.owner_a, f"/expenses/{own['id']}/pay", {**pay, "override_reason": "Sole owner"}
    )
    assert paid_own.status_code == 200, paid_own.text

    draft = _expense(api, fin.submitter, world.branch_a1, "800.00", submit=False).json()
    assert draft["status"] == "DRAFT"
    body = {
        "category_id": draft["category_id"],
        "title": "Towels (corrected)",
        "amount": "850.00",
        "expense_date": TODAY.isoformat(),
    }
    assert api.put(world.manager_a1, f"/expenses/{draft['id']}", body).status_code in (
        403,
        404,
    )  # not the creator
    assert api.put(fin.submitter, f"/expenses/{draft['id']}", body).json()["amount"] == "850.00"
    assert (
        api.post(fin.submitter, f"/expenses/{draft['id']}/submit").json()["status"] == "SUBMITTED"
    )
    assert (
        api.put(fin.submitter, f"/expenses/{draft['id']}", body).status_code == 409
    )  # no edits after submit
    assert (
        api.post(
            world.accountant_a_all, f"/expenses/{draft['id']}/reject", {"reason": "x"}
        ).status_code
        == 422
    )
    rejected = api.post(
        world.accountant_a_all, f"/expenses/{draft['id']}/reject", {"reason": "wrong vendor"}
    ).json()
    assert (rejected["status"], rejected["rejection_reason"]) == ("REJECTED", "wrong vendor")
    assert (
        api.put(fin.submitter, f"/expenses/{draft['id']}", body).json()["status"] == "DRAFT"
    )  # revise
    assert (
        api.post(fin.submitter, f"/expenses/{draft['id']}/cancel").json()["status"] == "CANCELLED"
    )

    cat = _category(api, world.owner_a, "Miscellaneous Expenses")
    assert (
        api.put(
            world.manager_a1,
            f"/expense-categories/{cat}",
            {"name": "Miscellaneous Expenses", "is_active": False},
        ).status_code
        == 403
    )
    assert (
        api.put(
            world.owner_a,
            f"/expense-categories/{cat}",
            {"name": "Miscellaneous Expenses", "is_active": False},
        ).json()["is_active"]
        is False
    )
    refused = _expense(api, fin.submitter, world.branch_a1, "10.00", category_id=cat)
    assert refused.status_code == 422
    assert (
        api.post(world.owner_a, "/expense-categories", {"name": "salon supplies"}).status_code
        == 409
    )
    assert api.post(world.owner_a, "/expense-categories", {"name": "Laundry"}).status_code == 201


def test_expenses_are_branch_and_organization_limited(fapi: Api, world: World, fin: Fin) -> None:
    api = fapi
    a1 = _expense(api, fin.submitter, world.branch_a1, "100.00", title="A1 item").json()
    a2 = _expense(api, fin.manager_a2, world.branch_a2, "200.00", title="A2 item").json()
    assert api.get(fin.manager_a2, f"/expenses/{a1['id']}").status_code == 404
    assert api.post(fin.manager_a2, f"/expenses/{a1['id']}/verify").status_code == 403
    assert api.post(world.accountant_a_a2, f"/expenses/{a1['id']}/verify").status_code == 404
    seen = {e["id"] for e in api.get(world.accountant_a_a2, "/expenses").json()}
    assert seen == {a2["id"]}
    csv = api.client.get(api.url("/expenses/export.csv"), headers=_h(api, world.accountant_a_a2))
    assert csv.status_code == 200 and "A2 item" in csv.text and "A1 item" not in csv.text
    assert api.post(world.accountant_a_a2, f"/expenses/{a2['id']}/verify").status_code == 200
    assert (
        _expense(api, fin.submitter, world.branch_a2, "1.00").status_code == 403
    )  # not at that branch
    for blocked in (
        world.owner_b,
        world.no_access,
        world.customer_a,
        world.staff_a1,
        fin.front_desk,
    ):
        assert api.get(blocked, "/expenses").status_code == 403, blocked
    summary = api.get(world.accountant_a_a2, "/finance/summary", month=THIS_MONTH).json()
    assert {b["branch_id"] for b in summary["by_branch"]} <= {str(world.branch_a2)}


def test_settings_payroll_date_and_advance_limit(fapi: Api, world: World, fin: Fin) -> None:
    api = fapi
    base = {
        "salary_divisor": "calendar_days",
        "manager_expense_limit": "5000.00",
        "allow_self_approval": False,
    }
    assert (
        api.put(
            world.manager_a1, "/finance/settings", {**base, "payroll_processing_day": 7}
        ).status_code
        == 403
    )
    assert (
        api.put(
            world.owner_a, "/finance/settings", {**base, "payroll_processing_day": 31}
        ).status_code
        == 422
    )
    assert (
        api.put(
            world.owner_a,
            "/finance/settings",
            {**base, "payroll_processing_day": 7, "advance_limit_percent": "20.00"},
        ).status_code
        == 200
    )
    api.put(
        world.owner_a,
        f"/finance/settings/branches/{world.branch_a2}",
        {"payroll_processing_day": 10},
    )
    run_a1 = generate(api, world.owner_a, world.branch_a1).json()
    run_a2 = generate(api, world.owner_a, world.branch_a2).json()
    assert (run_a1["processing_date"], run_a2["processing_date"]) == ("2026-02-07", "2026-02-10")
    over = api.post(fin.emp_login, "/advances", {"amount": "6000.00", "reason": "too much"})
    assert over.status_code == 422 and "5000.00" in over.json()["error"]["message"]  # 20% of 25,000
    assert (
        api.post(fin.emp_login, "/advances", {"amount": "5000.00", "reason": "within"}).status_code
        == 201
    )
    bundle = api.get(world.owner_a, "/finance/settings").json()
    a2 = next(b for b in bundle["branches"] if b["branch_id"] == str(world.branch_a2))
    assert (a2["effective_payroll_processing_day"], a2["effective_manager_expense_limit"]) == (
        10,
        "5000.00",
    )
    # any member can read the policy of the branches they can see (and only those)
    front = api.get(fin.front_desk, "/finance/settings").json()
    assert [b["branch_id"] for b in front["branches"]] == [str(world.branch_a1)]
    assert front["branches"][0]["effective_payroll_processing_day"] == 7


def test_a_paid_advance_cannot_be_recovered_twice_even_directly(
    fapi: Api,
    world: World,
    fin: Fin,
    admin: Connection,
) -> None:
    api = fapi
    adv = api.post(fin.emp_login, "/advances", {"amount": "1000.00", "reason": "test"}).json()
    api.post(world.owner_a, f"/advances/{adv['id']}/review", {"note": "HR checked the request"})
    api.post(world.owner_a, f"/advances/{adv['id']}/approve", {})
    api.post(
        world.owner_a,
        f"/advances/{adv['id']}/pay",
        {"amount": "800.00", "payment_date": TODAY.isoformat(), "payment_method": "cash"},
    )  # partial payment
    detail = api.get(fin.hr_a1, "/advances", staff_id=str(fin.emp)).json()[0]
    assert (detail["amount_approved"], detail["paid_amount"], detail["outstanding"]) == (
        "1000.00",
        "800.00",
        "800.00",
    )
    with pytest.raises(DBAPIError):
        admin.execute(
            text("UPDATE salonos.salary_advances SET recovered_amount = 900 WHERE id = :a"),
            {"a": adv["id"]},
        )
    admin.rollback()
    assert error_code(api.post(world.owner_a, f"/advances/{adv['id']}/approve", {})) == "conflict"
