"""Individual employee payroll payments: partial and full payments, run status, caps, isolation, immutability.

Owner policy (Phase 8 reconciliation): a payroll run can hold several payment records, one or more per employee; a run
is PARTIALLY_PAID until EVERY employee balance is zero and only then PAID; a payment can never exceed what is still
payable to that employee; finalized payroll stays immutable (corrections are adjustments). Synthetic data only.
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests import payroll_flow
from tests.access_helpers import run_as
from tests.api_helpers import Api, add_custom_role, auth
from tests.finance_helpers import PERIOD, Fin, approve_leave, line_for, one
from tests.helpers import Person, World

D = Decimal
TODAY = date.today().isoformat()


@pytest.fixture(autouse=True)
def _bind_payroll_flow(admin: Connection) -> None:
    payroll_flow.bind(admin)


def pay_body(
    amount: str, method: str = "bank_transfer", reference: str | None = None
) -> dict[str, Any]:
    body: dict[str, Any] = {"amount": amount, "payment_date": TODAY, "payment_method": method}
    if reference is not None:
        body["payment_reference"] = reference
    return body


def finalize_branch(api: Api, world: World, branch: Any, period: str = PERIOD) -> dict[str, Any]:
    run = api.post(world.owner_a, f"/branches/{branch}/payroll/runs", {"period": period}).json()
    for step in ("submit", "approve", "finalize"):
        response = payroll_flow.step(api, world, run["id"], step)
        assert response.status_code == 200, response.text
    return dict(api.get(world.owner_a, f"/payroll/runs/{run['id']}").json())


def pay_line(api: Api, who: Person, line_id: str, body: dict[str, Any]) -> Any:
    return api.post(who, f"/payroll/lines/{line_id}/payments", body)


# =========================================================================== workflow
def test_partial_and_full_payments_drive_the_run_to_paid_only_when_everyone_is_paid(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    assert run["status"] == "FINALIZED" and run["paid_total"] == "0.00"
    assert (run["payable_total"], run["outstanding_total"]) == ("73000.00", "73000.00")
    emp, other, plain = (line_for(run, s) for s in (fin.emp, fin.other_emp, fin.plain_emp))
    assert (emp["payment_status"], emp["outstanding_amount"]) == ("unpaid", "25000.00")

    # a first, partial payment to ONE employee: the run is partially paid, not paid
    first = pay_line(api, world.owner_a, emp["id"], pay_body("10000.00", reference="UTR-1"))
    assert first.status_code == 201, first.text
    detail = first.json()
    assert detail["status"] == "PARTIALLY_PAID" and detail["paid_total"] == "10000.00"
    assert detail["outstanding_total"] == "63000.00" and detail["paid_by"] is None
    after_emp = line_for(detail, fin.emp)
    assert (
        after_emp["payment_status"],
        after_emp["paid_amount"],
        after_emp["outstanding_amount"],
    ) == (
        "partially_paid",
        "10000.00",
        "15000.00",
    )

    # more than what is still payable, zero and negative amounts are refused
    assert pay_line(api, world.owner_a, emp["id"], pay_body("15000.01")).status_code == 409
    assert pay_line(api, world.owner_a, emp["id"], pay_body("0.00")).status_code == 422
    assert pay_line(api, world.owner_a, emp["id"], pay_body("-5.00")).status_code == 422

    # the rest to the same employee, with a different reference: that employee is paid in full, the run is not
    second = pay_line(api, world.owner_a, emp["id"], pay_body("15000.00", "cash", "CASH-1")).json()
    assert (
        line_for(second, fin.emp)["payment_status"] == "paid"
        and second["status"] == "PARTIALLY_PAID"
    )
    assert (second["employees_paid"], second["employees_outstanding"]) == (1, 2)
    assert (
        pay_line(api, world.owner_a, emp["id"], pay_body("0.01")).status_code == 409
    )  # already in full
    assert (
        api.post(
            world.owner_a,
            f"/payroll/runs/{run['id']}/pay",
            {"payment_date": TODAY, "payment_method": "upi"},
        ).status_code
        == 200
    )  # noqa: E501  (pays the others, see below)

    final = api.get(world.owner_a, f"/payroll/runs/{run['id']}").json()
    assert final["status"] == "PAID" and final["outstanding_total"] == "0.00"
    assert final["paid_total"] == final["payable_total"] == "73000.00"
    assert final["paid_by"] == str(world.owner_a.profile_id) and final["paid_at"] is not None
    assert final["payment_date"] == TODAY

    # every payment is a record with employee, run, line, amount, date, method, reference and who recorded it
    payments = api.get(world.owner_a, f"/payroll/runs/{run['id']}/payments").json()
    assert (
        len(payments) == 4
    )  # 10,000 + 15,000 to emp; the bulk step added one each for other_emp and plain_emp
    first_payment = payments[0]
    assert (
        first_payment["staff_id"],
        first_payment["line_id"],
        first_payment["run_id"],
        first_payment["amount"],
        first_payment["payment_date"],
        first_payment["payment_method"],
        first_payment["payment_reference"],
        first_payment["recorded_by"],
    ) == (
        str(fin.emp),
        emp["id"],
        run["id"],
        "10000.00",
        TODAY,
        "bank_transfer",
        "UTR-1",
        str(world.owner_a.profile_id),
    )
    assert first_payment["staff_name"] == "Fin Employee" and first_payment["created_at"]
    assert sum(D(p["amount"]) for p in payments) == D("73000.00")
    assert {p["staff_id"] for p in payments} == {
        str(fin.emp),
        str(fin.other_emp),
        str(fin.plain_emp),
    }
    assert other["id"] in {p["line_id"] for p in payments} and plain["id"] in {
        p["line_id"] for p in payments
    }

    # nothing more can be paid, in either form
    assert pay_line(api, world.owner_a, plain["id"], pay_body("1.00")).status_code == 409
    assert (
        api.post(
            world.owner_a,
            f"/payroll/runs/{run['id']}/pay",
            {"payment_date": TODAY, "payment_method": "cash"},
        ).status_code
        == 409
    )  # noqa: E501

    actions = [
        r[0]
        for r in admin.execute(
            text(
                "SELECT action FROM salonos.audit_logs WHERE organization_id = :o ORDER BY occurred_at"
            ),
            {"o": world.org_a},
        )
    ]
    assert actions.count("payroll.payment_recorded") == 4
    assert "payroll.partially_paid" in actions and actions.count("payroll.paid") == 1
    audited = admin.execute(
        text(
            "SELECT metadata FROM salonos.audit_logs WHERE action = 'payroll.payment_recorded' "
            "AND organization_id = :o ORDER BY occurred_at LIMIT 1"
        ),
        {"o": world.org_a},
    ).scalar_one()
    assert audited["amount"] == "10000.00" and audited["payment_reference"] == "UTR-1"


def test_a_run_is_never_marked_paid_while_a_balance_remains(
    fapi: Api, world: World, fin: Fin
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    for who in (fin.emp, fin.other_emp):
        pay_line(
            api,
            world.owner_a,
            line_for(run, who)["id"],
            pay_body(str(line_for(run, who)["net_payable"])),
        )
    current = api.get(world.owner_a, f"/payroll/runs/{run['id']}").json()
    assert current["status"] == "PARTIALLY_PAID" and current["outstanding_total"] == "30000.00"
    assert (current["employees_paid"], current["employees_outstanding"]) == (2, 1)
    last = pay_line(api, world.owner_a, line_for(run, fin.plain_emp)["id"], pay_body("30000.00"))
    assert last.json()["status"] == "PAID" and last.json()["outstanding_total"] == "0.00"


def test_the_whole_run_payment_creates_one_record_per_employee_for_what_is_outstanding(
    fapi: Api, world: World, fin: Fin
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    pay_line(
        api, world.owner_a, line_for(run, fin.other_emp)["id"], pay_body("8000.00", "cash", "ADV-1")
    )
    paid = api.post(
        world.owner_a,
        f"/payroll/runs/{run['id']}/pay",
        {"payment_date": TODAY, "payment_method": "bank_transfer", "payment_reference": "BATCH-7"},
    )
    assert paid.status_code == 200 and paid.json()["status"] == "PAID"
    payments = api.get(world.owner_a, f"/payroll/runs/{run['id']}/payments").json()
    by_staff: dict[str, list[Decimal]] = {}
    for p in payments:
        by_staff.setdefault(p["staff_id"], []).append(D(p["amount"]))
    assert by_staff[str(fin.other_emp)] == [
        D("8000.00"),
        D("10000.00"),
    ]  # the rest, not the whole again
    assert by_staff[str(fin.emp)] == [D("25000.00")] and by_staff[str(fin.plain_emp)] == [
        D("30000.00")
    ]
    assert {p["payment_reference"] for p in payments} == {"ADV-1", "BATCH-7"}


def test_payments_need_a_finalized_payroll_and_the_pay_permission_at_that_branch(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    draft = api.post(
        world.owner_a, f"/branches/{world.branch_a1}/payroll/runs", {"period": PERIOD}
    ).json()
    emp_line = line_for(draft, fin.emp)
    assert (
        pay_line(api, world.owner_a, emp_line["id"], pay_body("100.00")).status_code == 409
    )  # draft
    payroll_flow.step(api, world, draft["id"], "submit")
    assert (
        pay_line(api, world.owner_a, emp_line["id"], pay_body("100.00")).status_code == 409
    )  # reviewed
    payroll_flow.step(api, world, draft["id"], "approve")
    assert (
        pay_line(api, world.owner_a, emp_line["id"], pay_body("100.00")).status_code == 409
    )  # approved
    payroll_flow.step(api, world, draft["id"], "finalize")
    for blocked in (
        world.manager_a1,  # prepares payroll but cannot pay it
        fin.manager_a2,
        world.accountant_a_a2,  # read-only
        fin.front_desk,
        fin.emp_login,  # an employee cannot pay themselves
        world.owner_b,  # another organization
    ):
        assert pay_line(api, blocked, emp_line["id"], pay_body("100.00")).status_code in (
            403,
            404,
        ), blocked
        assert api.post(
            blocked,
            f"/payroll/runs/{draft['id']}/pay",
            {"payment_date": TODAY, "payment_method": "cash"},
        ).status_code in (403, 404)  # noqa: E501
    assert api.get(fin.emp_login, f"/payroll/runs/{draft['id']}/payments").status_code == 403
    # a person who may pay at branch A1 cannot pay at A2 (the A2 payroll is not visible to them at all)
    payer_a1 = add_custom_role(
        admin,
        world,
        key="fin_payroll_payer_a1",
        permissions=["payroll.pay", "payroll.read", "organization.read"],
        branch=world.branch_a1,
        label="fin_payer_a1",
    )
    a2_run = finalize_branch(api, world, world.branch_a2)
    a2_line = line_for(a2_run, fin.emp_a2)
    assert pay_line(api, payer_a1, a2_line["id"], pay_body("100.00")).status_code == 404
    assert api.get(payer_a1, f"/payroll/runs/{a2_run['id']}/payments").status_code == 404
    assert (
        pay_line(api, payer_a1, emp_line["id"], pay_body("100.00", reference="P-1")).status_code
        == 201
    )
    assert pay_line(api, world.owner_a, a2_line["id"], pay_body("100.00")).status_code == 201


def test_the_same_payment_reference_is_refused_twice_for_one_employee(
    fapi: Api, world: World, fin: Fin
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    target = line_for(run, fin.emp)["id"]
    assert (
        pay_line(api, world.owner_a, target, pay_body("1000.00", reference="UTR-9")).status_code
        == 201
    )
    duplicate = pay_line(api, world.owner_a, target, pay_body("1000.00", reference=" utr-9 "))
    assert duplicate.status_code == 409
    assert len(api.get(world.owner_a, f"/payroll/runs/{run['id']}/payments").json()) == 1
    # another employee may use the same reference (one transfer reference per employee line)
    assert (
        pay_line(
            api,
            world.owner_a,
            line_for(run, fin.other_emp)["id"],
            pay_body("1000.00", reference="UTR-9"),
        ).status_code
        == 201
    )


def test_concurrent_payments_cannot_exceed_what_is_payable(
    fapi: Api, world: World, fin: Fin
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    target = line_for(run, fin.emp)["id"]
    barrier = threading.Barrier(4)

    def attempt(i: int) -> int:
        barrier.wait()
        return int(
            pay_line(
                api, world.owner_a, target, pay_body("25000.00", reference=f"R-{i}")
            ).status_code
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(attempt, range(4)))
    assert sorted(codes).count(201) == 1 and all(c in (201, 409) for c in codes), codes
    payments = api.get(world.owner_a, f"/payroll/runs/{run['id']}/payments").json()
    assert sum(D(p["amount"]) for p in payments if p["staff_id"] == str(fin.emp)) == D("25000.00")


# =========================================================================== adjustments after payment
def test_adjustments_after_payment_reopen_the_run_and_never_go_below_what_was_paid(
    fapi: Api, world: World, fin: Fin
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    target = line_for(run, fin.emp)
    assert (
        api.post(
            world.owner_a,
            f"/payroll/runs/{run['id']}/pay",
            {"payment_date": TODAY, "payment_method": "cash"},
        ).json()["status"]
        == "PAID"
    )
    # +500 after everything was paid: the run is reopened as partially paid with exactly that balance outstanding
    adjusted = api.post(
        world.owner_a,
        f"/payroll/lines/{target['id']}/adjustments",
        {"amount": "500.00", "reason": "missed allowance"},
    )
    assert adjusted.status_code == 201, adjusted.text
    body = adjusted.json()
    assert body["status"] == "PARTIALLY_PAID" and body["paid_by"] is None
    assert (body["outstanding_total"], body["paid_total"], body["employees_outstanding"]) == (
        "500.00",
        "73000.00",
        1,
    )
    line = line_for(body, fin.emp)
    assert (line["net_payable"], line["payable_amount"], line["outstanding_amount"]) == (
        "25000.00",
        "25500.00",
        "500.00",
    )
    # the finalized figures themselves never change
    assert body["net_total"] == run["net_total"] and body["gross_total"] == run["gross_total"]
    assert pay_line(api, world.owner_a, target["id"], pay_body("500.01")).status_code == 409
    done = pay_line(api, world.owner_a, target["id"], pay_body("500.00", reference="ADJ-1"))
    assert done.json()["status"] == "PAID"
    # a correction below what was already paid is refused by the database
    refused = api.post(
        world.owner_a,
        f"/payroll/lines/{target['id']}/adjustments",
        {"amount": "-1000.00", "reason": "wrong sign"},
    )
    assert (
        refused.status_code == 409
        and "below what was already paid" in refused.json()["error"]["message"]
    )


def test_employees_see_their_own_payments_and_adjustments_only(
    fapi: Api, world: World, fin: Fin
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    mine, theirs = line_for(run, fin.emp), line_for(run, fin.other_emp)
    pay_line(api, world.owner_a, mine["id"], pay_body("4000.00", "upi", "UPI-1"))
    pay_line(api, world.owner_a, theirs["id"], pay_body("2000.00", "cash"))
    api.post(
        world.owner_a,
        f"/payroll/lines/{mine['id']}/adjustments",
        {"amount": "250.00", "reason": "bonus"},
    )
    own = api.get(fin.emp_login, "/payroll/my").json()
    assert [
        (m["paid_amount"], m["adjustment_total"], m["payable_amount"], m["outstanding_amount"])
        for m in own
    ] == [("4000.00", "250.00", "25250.00", "21250.00")]
    assert [p["payment_reference"] for p in own[0]["payments"]] == ["UPI-1"]
    assert [a["amount"] for a in own[0]["adjustments"]] == ["250.00"]
    others = api.get(fin.other_login, "/payroll/my").json()
    assert [m["paid_amount"] for m in others] == ["2000.00"] and others[0]["staff_id"] == str(
        fin.other_emp
    )
    # the payment list of a run is for payroll readers, not for employees
    assert api.get(fin.emp_login, f"/payroll/runs/{run['id']}/payments").status_code == 403


def test_the_dashboard_and_the_run_list_show_paid_and_outstanding_amounts(
    fapi: Api, world: World, fin: Fin
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    pay_line(api, world.owner_a, line_for(run, fin.emp)["id"], pay_body("5000.00"))
    listed = api.get(
        world.owner_a, "/payroll/runs", branch_id=str(world.branch_a1), period=PERIOD
    ).json()
    assert [(r["status"], r["paid_total"], r["outstanding_total"]) for r in listed] == [
        ("PARTIALLY_PAID", "5000.00", "68000.00")
    ]
    assert (
        api.get(world.owner_a, "/payroll/runs", status="PARTIALLY_PAID").json()[0]["id"]
        == run["id"]
    )
    summary = api.get(world.owner_a, "/finance/summary", month=PERIOD).json()["payroll"]
    assert (summary["paid_total"], summary["outstanding_total"]) == ("5000.00", "68000.00")
    assert summary["by_status"]["PARTIALLY_PAID"] == 1 and summary["by_status"]["PAID"] == 0
    # the accountant of branch A2 sees none of A1's numbers
    other = api.get(world.accountant_a_a2, "/finance/summary", month=PERIOD).json()["payroll"]
    assert (other["paid_total"], other["outstanding_total"], other["runs"]) == ("0.00", "0.00", 0)
    csv = api.client.get(
        api.url(f"/payroll/runs/{run['id']}/export.csv"), headers=auth(api.keys, world.owner_a)
    )
    header = csv.text.split("\n")[0]
    assert "outstanding" in header and "payment_status" in header and "partially_paid" in csv.text


# =========================================================================== half days through the API
def test_half_day_deductions_reach_the_payslip_and_paid_half_day_leave_does_not(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    approve_leave(
        admin,
        world,
        fin.other_emp,
        fin.paid_leave,
        date(2026, 1, 7),
        date(2026, 1, 7),
        world.owner_a,
        world.manager_a1,
    )
    for staff, day in ((fin.plain_emp, 7), (fin.plain_emp, 8), (fin.other_emp, 7)):
        admin.execute(
            text(
                "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, "
                "punched_in_at, punched_out_at, status, source) VALUES (:o, :s, :b, :d, :t, :u, 'HALF_DAY', 'manual')"
            ),
            {
                "o": world.org_a,
                "s": staff,
                "b": world.branch_a1,
                "d": date(2026, 1, day),
                "t": datetime(2026, 1, day, 10, 0),
                "u": datetime(2026, 1, day, 14, 0),
            },
        )
    admin.commit()
    run = finalize_branch(api, world, world.branch_a1)
    plain = line_for(run, fin.plain_emp)
    # 30,000 / 31 = 967.7419...; two half days = one daily rate = 967.74
    assert (plain["half_days"], plain["unpaid_deduction"], plain["net_payable"]) == (
        2,
        "967.74",
        "29032.26",
    )
    assert (
        plain["breakdown"]["half_day_deduction"] == "967.74"
        and plain["breakdown"]["half_days"] == 2
    )
    kinds = [
        (d["date"], d["kind"], d["fraction"], d["deduction"])
        for d in plain["breakdown"]["unpaid_dates"]
    ]
    assert kinds == [
        ("2026-01-07", "half_day", "0.5", "483.87"),
        ("2026-01-08", "half_day", "0.5", "483.87"),
    ]
    # paid leave covering the half day: no deduction and it is not counted as a half day
    other = line_for(run, fin.other_emp)
    assert (other["paid_leave_days"], other["half_days"], other["unpaid_deduction"]) == (
        1,
        0,
        "0.00",
    )
    # the employee sees the same figures on their payslip once finalized
    payslip = [m for m in api.get(fin.other_login, "/payroll/my").json()][0]
    assert payslip["breakdown"]["half_day_deduction"] == "0.00"
    csv = api.client.get(
        api.url(f"/payroll/runs/{run['id']}/export.csv"), headers=auth(api.keys, world.owner_a)
    )
    assert "half_day_deduction" in csv.text.split("\n")[0] and "967.74" in csv.text


# =========================================================================== the database, as the restricted role
def _db_rows(database: Database, who: Person, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    with database.transaction(who.auth_user_id) as session:
        return [tuple(r) for r in session.execute(text(sql), params).fetchall()]


INSERT = (
    "INSERT INTO salonos.payroll_payments (organization_id, branch_id, run_id, line_id, staff_id, amount, "
    "payment_date, payment_method, recorded_by) VALUES (:o, :b, :r, :l, :s, :a, current_date, 'cash', :p)"
)


def test_the_database_refuses_excess_early_foreign_and_unauthorized_payments(
    fapi: Api, database: Database, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    draft = api.post(
        world.owner_a, f"/branches/{world.branch_a1}/payroll/runs", {"period": PERIOD}
    ).json()
    emp_line = line_for(draft, fin.emp)
    args = {
        "o": world.org_a,
        "b": world.branch_a1,
        "r": draft["id"],
        "l": emp_line["id"],
        "s": fin.emp,
        "a": "100.00",
        "p": world.owner_a.profile_id,
    }
    with pytest.raises(DBAPIError, match="only be recorded for a finalized payroll"):
        run_as(database, world.owner_a, INSERT, **args)
    for step in ("submit", "approve", "finalize"):
        payroll_flow.step(api, world, draft["id"], step)
    # excess over the net payable (25,000), also across several payments
    with pytest.raises(DBAPIError, match="more than the amount still payable"):
        run_as(database, world.owner_a, INSERT, **{**args, "a": "25000.01"})
    run_as(database, world.owner_a, INSERT, **{**args, "a": "24000.00"})
    with pytest.raises(
        DBAPIError, match=r"more than the amount still payable \(1000.00 remaining\)"
    ):
        run_as(database, world.owner_a, INSERT, **{**args, "a": "1000.01"})
    # a payment must match the line's employee and branch
    with pytest.raises(DBAPIError, match="does not match an included line"):
        run_as(database, world.owner_a, INSERT, **{**args, "s": fin.other_emp, "a": "1.00"})
    with pytest.raises(DBAPIError, match="does not match an included line"):
        run_as(database, world.owner_a, INSERT, **{**args, "b": world.branch_a2, "a": "1.00"})
    # amount must be positive (check constraint) and the payer must hold payroll.pay at the branch
    with pytest.raises(DBAPIError):
        run_as(database, world.owner_a, INSERT, **{**args, "a": "0.00"})
    for blocked in (world.manager_a1, world.accountant_a_a2, fin.front_desk, fin.emp_login):
        with pytest.raises(DBAPIError):
            run_as(database, blocked, INSERT, **{**args, "a": "1.00", "p": blocked.profile_id})
    # recording a payment in somebody else's name is refused
    with pytest.raises(DBAPIError):
        run_as(
            database,
            world.owner_a,
            INSERT,
            **{**args, "a": "1.00", "p": world.manager_a1.profile_id},
        )


def test_payments_are_append_only_and_the_run_cannot_be_paid_with_a_balance(
    fapi: Api, database: Database, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    pay_line(api, world.owner_a, line_for(run, fin.emp)["id"], pay_body("1000.00", reference="X-1"))
    payment = one(admin, "SELECT id FROM salonos.payroll_payments LIMIT 1")
    admin.commit()
    with pytest.raises(DBAPIError, match="permission denied"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.payroll_payments SET amount = 1 WHERE id = :i",
            i=payment,
        )
    with pytest.raises(DBAPIError, match="permission denied"):
        run_as(
            database, world.owner_a, "DELETE FROM salonos.payroll_payments WHERE id = :i", i=payment
        )
    # even the table owner (the operator) is stopped by the trigger
    with pytest.raises(DBAPIError, match="cannot be changed or deleted"):
        admin.execute(
            text("UPDATE salonos.payroll_payments SET amount = 1 WHERE id = :i"), {"i": payment}
        )
    admin.rollback()
    with pytest.raises(DBAPIError, match="cannot be changed or deleted"):
        admin.execute(text("DELETE FROM salonos.payroll_payments WHERE id = :i"), {"i": payment})
    admin.rollback()
    # the run cannot be marked PAID by a direct update while employees are still owed
    with pytest.raises(DBAPIError, match="outstanding"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.payroll_runs SET status = 'PAID', paid_at = now(), paid_by = :p WHERE id = :r",
            p=world.owner_a.profile_id,
            r=run["id"],
        )
    # ... and a finalized run's money never changes
    with pytest.raises(DBAPIError, match="cannot be changed"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.payroll_runs SET net_total = net_total + 1 WHERE id = :r",
            r=run["id"],
        )
    # PARTIALLY_PAID needs at least one payment: a second, untouched run cannot be flagged
    other = finalize_branch(api, world, world.branch_a2)
    with pytest.raises(DBAPIError, match="no payment has been recorded"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.payroll_runs SET status = 'PARTIALLY_PAID' WHERE id = :r",
            r=other["id"],
        )


def test_payment_rows_are_isolated_by_branch_organization_and_employee(
    fapi: Api, database: Database, world: World, fin: Fin
) -> None:
    api = fapi
    a1 = finalize_branch(api, world, world.branch_a1)
    a2 = finalize_branch(api, world, world.branch_a2)
    pay_line(api, world.owner_a, line_for(a1, fin.emp)["id"], pay_body("100.00"))
    pay_line(api, world.owner_a, line_for(a1, fin.other_emp)["id"], pay_body("200.00"))
    pay_line(api, world.owner_a, line_for(a2, fin.emp_a2)["id"], pay_body("300.00"))
    sql = "SELECT amount FROM salonos.payroll_payments WHERE organization_id = :o ORDER BY amount"

    def amounts(who: Person) -> list[str]:
        return [str(r[0]) for r in _db_rows(database, who, sql, o=world.org_a)]

    assert amounts(world.owner_a) == ["100.00", "200.00", "300.00"]
    assert amounts(fin.hr_a1) == ["100.00", "200.00"]  # payroll.read at A1 only (HR)
    assert (
        amounts(world.manager_a1) == []
    )  # the Manager has no payroll rights since C4 fixes (D-055)
    assert amounts(world.accountant_a_a2) == ["300.00"]
    assert amounts(fin.emp_login) == ["100.00"]  # an employee: their own payments only
    assert amounts(fin.other_login) == ["200.00"]
    assert amounts(fin.hr_a2) == ["300.00"]  # HR of A2 sees A2 only
    assert amounts(fin.manager_a2) == []
    assert amounts(fin.front_desk) == []
    assert amounts(world.owner_b) == []


# =========================================================================== final security verification
def _audit_count(admin: Connection, org: Any, action: str) -> int:
    return int(
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.audit_logs WHERE organization_id = :o AND action = :a"
            ),
            {"o": org, "a": action},
        ).scalar_one()
    )


def _payment_rows(admin: Connection, run_id: Any) -> list[tuple[Any, ...]]:
    return [
        tuple(r)
        for r in admin.execute(
            text(
                "SELECT staff_id, amount FROM salonos.payroll_payments WHERE run_id = :r ORDER BY created_at"
            ),
            {"r": run_id},
        )
    ]


def test_payroll_payments_rls_is_enabled_forced_and_grants_are_select_and_insert_only(
    fapi: Api, database: Database, world: World, fin: Fin, admin: Connection
) -> None:
    flags = admin.execute(
        text(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE oid = 'salonos.payroll_payments'::regclass"
        )
    ).one()
    assert tuple(flags) == (True, True)
    policies = {
        r[0]: (r[1], r[2])
        for r in admin.execute(
            text(
                "SELECT cmd, roles::text, coalesce(qual, '') || ' | ' || coalesce(with_check, '') "
                "FROM pg_policies WHERE schemaname = 'salonos' AND tablename = 'payroll_payments'"
            )
        )
    }
    assert set(policies) == {"SELECT", "INSERT"}  # no UPDATE or DELETE policy at all
    assert "salonos_app" in policies["SELECT"][0] and "salonos_app" in policies["INSERT"][0]
    assert "payroll.pay" in policies["INSERT"][1] and "current_profile_id" in policies["INSERT"][1]
    assert "payroll.read" in policies["SELECT"][1] and "fin_own_staff" in policies["SELECT"][1]
    grants = {
        (r[0], r[1])
        for r in admin.execute(
            text(
                "SELECT grantee, privilege_type FROM information_schema.role_table_grants "
                "WHERE table_schema = 'salonos' AND table_name = 'payroll_payments' "
                "AND grantee IN ('salonos_app', 'anon', 'authenticated', 'service_role', 'PUBLIC')"
            )
        )
    }
    assert grants == {("salonos_app", "SELECT"), ("salonos_app", "INSERT")}
    # as the restricted role: the privileges really are what the catalog says
    run = finalize_branch(fapi, world, world.branch_a1)
    pay_line(
        fapi, world.owner_a, line_for(run, fin.emp)["id"], pay_body("10.00", reference="RLS-1")
    )
    with database.transaction(world.owner_a.auth_user_id) as session:
        assert session.execute(text("SELECT current_user")).scalar_one() == "salonos_app"
        assert (
            session.execute(text("SELECT count(*) FROM salonos.payroll_payments")).scalar_one() == 1
        )
    for statement in (
        "UPDATE salonos.payroll_payments SET payment_reference = 'x'",
        "DELETE FROM salonos.payroll_payments",
        "TRUNCATE salonos.payroll_payments",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            run_as(database, world.owner_a, statement)


def test_a_payment_cannot_be_written_across_organizations_or_by_the_wrong_person(
    fapi: Api, database: Database, world: World, fin: Fin, admin: Connection
) -> None:
    run = finalize_branch(fapi, world, world.branch_a1)
    target = line_for(run, fin.emp)
    args = {
        "o": world.org_a,
        "b": world.branch_a1,
        "r": run["id"],
        "l": target["id"],
        "s": fin.emp,
        "a": "1.00",
    }
    # the owner of ANOTHER organization cannot write into this one, not even under their own identity
    with pytest.raises(DBAPIError):
        run_as(database, world.owner_b, INSERT, **args, p=world.owner_b.profile_id)
    # another tenant's identifier combined with this tenant's rows is refused by the composite keys
    with pytest.raises(DBAPIError):
        run_as(
            database,
            world.owner_b,
            INSERT,
            **{**args, "o": world.org_b},
            p=world.owner_b.profile_id,
        )
    # the employee being paid cannot record their own payment
    with pytest.raises(DBAPIError):
        run_as(database, fin.emp_login, INSERT, **args, p=fin.emp_login.profile_id)
    assert _payment_rows(admin, run["id"]) == []
    assert _audit_count(admin, world.org_a, "payroll.payment_recorded") == 0


# --------------------------------------------------------------------------- concurrency
def test_two_open_transactions_cannot_both_pay_the_same_balance(
    fapi: Api, database: Database, world: World, fin: Fin, admin: Connection
) -> None:
    """Deterministic: transaction A has inserted (not committed) 20,000 of 25,000. B starts, must WAIT for A, and after
    A commits is refused because only 5,000 remain. Without the per-line lock B would have succeeded."""
    run = finalize_branch(fapi, world, world.branch_a1)
    target = line_for(run, fin.emp)
    args = {
        "o": world.org_a,
        "b": world.branch_a1,
        "r": run["id"],
        "l": target["id"],
        "s": fin.emp,
        "p": world.owner_a.profile_id,
    }
    first_inserted, release = threading.Event(), threading.Event()
    outcome: dict[str, str] = {}

    def first() -> None:
        with database.transaction(world.owner_a.auth_user_id) as session:
            session.execute(text(INSERT), {**args, "a": "20000.00"})
            first_inserted.set()
            release.wait(30)
        outcome["first"] = "committed"

    def second() -> None:
        first_inserted.wait(30)
        try:
            with database.transaction(world.owner_a.auth_user_id) as session:
                session.execute(text(INSERT), {**args, "a": "6000.00"})
            outcome["second"] = "inserted"
        except DBAPIError as exc:
            outcome["second"] = str(exc.orig)

    t1, t2 = threading.Thread(target=first), threading.Thread(target=second)
    t1.start()
    t2.start()
    assert first_inserted.wait(30)
    t2.join(timeout=2)
    assert t2.is_alive(), "the second payment must wait for the first transaction (per-line lock)"
    release.set()
    t1.join(30)
    t2.join(30)
    assert outcome["first"] == "committed"
    assert "more than the amount still payable (5000.00 remaining)" in outcome["second"]
    assert [str(a) for _, a in _payment_rows(admin, run["id"])] == ["20000.00"]


def _race(count: int, work: Any) -> list[Any]:
    barrier = threading.Barrier(count)

    def run(i: int) -> Any:
        barrier.wait()
        return work(i)

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(run, range(count)))


def test_simultaneous_requests_never_overpay_and_failures_leave_no_records_or_audit_rows(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    target = line_for(run, fin.emp)["id"]

    def attempt(i: int) -> int:
        return int(
            pay_line(
                api, world.owner_a, target, pay_body("25000.00", reference=f"OVER-{i}")
            ).status_code
        )

    codes = _race(6, attempt)
    assert sorted(codes) == [201, 409, 409, 409, 409, 409], codes
    rows = _payment_rows(admin, run["id"])
    assert [(str(s), str(a)) for s, a in rows] == [(str(fin.emp), "25000.00")]
    # exactly one audit row per stored payment, none for the refused requests
    assert _audit_count(admin, world.org_a, "payroll.payment_recorded") == 1
    assert _audit_count(admin, world.org_a, "payroll.partially_paid") == 1
    assert _audit_count(admin, world.org_a, "payroll.paid") == 0
    detail = api.get(world.owner_a, f"/payroll/runs/{run['id']}").json()
    assert detail["status"] == "PARTIALLY_PAID" and detail["paid_total"] == "25000.00"


def test_simultaneous_duplicate_references_for_one_employee_store_exactly_one_payment(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    target = line_for(run, fin.emp)["id"]

    def attempt(i: int) -> int:
        reference = " Dup-Ref " if i % 2 else "DUP-REF"
        return int(
            pay_line(
                api, world.owner_a, target, pay_body("100.00", reference=reference)
            ).status_code
        )

    codes = _race(6, attempt)
    assert sorted(codes) == [201, 409, 409, 409, 409, 409], codes
    assert len(_payment_rows(admin, run["id"])) == 1
    assert _audit_count(admin, world.org_a, "payroll.payment_recorded") == 1


def test_simultaneous_final_payments_end_paid_exactly_once_with_every_balance_zero(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    """Three employees paid in full at the same moment: the run is PAID once, only after the last balance is zero."""
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    lines = [line_for(run, s) for s in (fin.emp, fin.other_emp, fin.plain_emp)]

    def attempt(i: int) -> int:
        body = pay_body(str(lines[i]["net_payable"]))
        return int(pay_line(api, world.owner_a, lines[i]["id"], body).status_code)

    assert _race(3, attempt) == [201, 201, 201]
    detail = api.get(world.owner_a, f"/payroll/runs/{run['id']}").json()
    assert detail["status"] == "PAID" and detail["outstanding_total"] == "0.00"
    assert detail["paid_total"] == detail["payable_total"] == "73000.00"
    assert len(_payment_rows(admin, run["id"])) == 3
    assert _audit_count(admin, world.org_a, "payroll.payment_recorded") == 3
    assert _audit_count(admin, world.org_a, "payroll.paid") == 1
    assert _audit_count(admin, world.org_a, "payroll.partially_paid") == 1  # the first one only


def test_a_whole_run_payment_racing_a_single_payment_never_pays_anyone_twice(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    emp = line_for(run, fin.emp)["id"]

    def work(i: int) -> int:
        if i == 0:
            body = {"payment_date": TODAY, "payment_method": "cash"}
            return int(api.post(world.owner_a, f"/payroll/runs/{run['id']}/pay", body).status_code)
        return int(
            pay_line(api, world.owner_a, emp, pay_body("25000.00", reference="RACE")).status_code
        )

    codes = _race(2, work)
    assert all(c in (200, 201, 409) for c in codes), codes
    per_staff: dict[str, Decimal] = {}
    for staff, amount in _payment_rows(admin, run["id"]):
        per_staff[str(staff)] = per_staff.get(str(staff), Decimal(0)) + Decimal(amount)
    assert per_staff[str(fin.emp)] == Decimal("25000.00")  # never 50,000
    assert sum(per_staff.values()) <= Decimal("73000.00")
    detail = api.get(world.owner_a, f"/payroll/runs/{run['id']}").json()
    # PAID exactly when nothing is outstanding, in either order of the two requests
    assert (detail["status"] == "PAID") == (Decimal(detail["outstanding_total"]) == 0)


# =========================================================================== legacy runs paid under 0010
LEGACY_PAID_AT = "2026-02-03 10:00:00+00"


def make_legacy_paid(admin: Connection, run_id: Any, paid_by: Any) -> None:
    """Put a finalized run into the state migration 0010 left behind: PAID at run level, no payment rows.

    The state is written exactly as the 0010 application wrote it (run-level date, method, reference, paid_by and
    paid_at) and flagged the way migration 0011 flags existing PAID runs. Nothing else is invented.
    """
    admin.execute(text("ALTER TABLE salonos.payroll_runs DISABLE TRIGGER USER"))
    admin.execute(
        text(
            "UPDATE salonos.payroll_runs SET status = 'PAID', paid_by = :p, paid_at = :t, "
            "payment_date = '2026-02-03', payment_method = 'bank_transfer', payment_reference = 'LEGACY-1', "
            "paid_before_payment_records = true WHERE id = :r"
        ),
        {"p": paid_by, "t": LEGACY_PAID_AT, "r": run_id},
    )
    admin.execute(text("ALTER TABLE salonos.payroll_runs ENABLE TRIGGER USER"))
    admin.commit()


def test_a_run_paid_before_payment_records_stays_paid_and_owes_nothing(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    make_legacy_paid(admin, run["id"], world.owner_a.profile_id)
    detail = api.get(world.owner_a, f"/payroll/runs/{run['id']}").json()
    # historical state is shown as it was recorded: paid, nothing outstanding, no invented payment records
    assert detail["status"] == "PAID" and detail["paid_before_payment_records"] is True
    assert (detail["outstanding_total"], detail["employees_outstanding"]) == ("0.00", 0)
    assert detail["paid_total"] == detail["payable_total"] == "73000.00"
    assert (detail["payment_method"], detail["payment_reference"], detail["payment_date"]) == (
        "bank_transfer",
        "LEGACY-1",
        "2026-02-03",
    )
    assert all(line["payments"] == [] for line in detail["lines"])
    assert {line["payment_status"] for line in detail["lines"]} == {"paid"}
    assert api.get(world.owner_a, f"/payroll/runs/{run['id']}/payments").json() == []
    listed = api.get(world.owner_a, "/payroll/runs", period=PERIOD).json()
    assert [(r["status"], r["outstanding_total"]) for r in listed] == [("PAID", "0.00")]
    summary = api.get(world.owner_a, "/finance/summary", month=PERIOD).json()["payroll"]
    assert (summary["outstanding_total"], summary["by_status"]["PAID"]) == ("0.00", 1)
    # the employee's payslip shows the same: paid in full, nothing outstanding
    own = api.get(fin.emp_login, "/payroll/my").json()
    assert [(m["payment_status"], m["outstanding_amount"], m["payments"]) for m in own] == [
        ("paid", "0.00", [])
    ]
    # nothing more can be paid, in either form (no double payment of a historical salary)
    emp_line = line_for(detail, fin.emp)
    assert pay_line(api, world.owner_a, emp_line["id"], pay_body("1.00")).status_code == 409
    assert (
        api.post(
            world.owner_a,
            f"/payroll/runs/{run['id']}/pay",
            {"payment_date": TODAY, "payment_method": "cash"},
        ).status_code
        == 409
    )
    # no payment rows and no audit entries were fabricated
    assert _payment_rows(admin, run["id"]) == []
    assert _audit_count(admin, world.org_a, "payroll.payment_recorded") == 0
    assert _audit_count(admin, world.org_a, "payroll.paid") == 0


def test_an_adjustment_after_a_legacy_paid_run_owes_only_the_adjustment_and_keeps_history(
    fapi: Api, database: Database, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1)
    make_legacy_paid(admin, run["id"], world.owner_a.profile_id)
    target = line_for(run, fin.emp)
    # +500: the run is reopened, but only the 500 is owed, never the salary that was already paid
    adjusted = api.post(
        world.owner_a,
        f"/payroll/lines/{target['id']}/adjustments",
        {"amount": "500.00", "reason": "late allowance"},
    ).json()
    assert adjusted["status"] == "PARTIALLY_PAID"
    assert (adjusted["outstanding_total"], adjusted["employees_outstanding"]) == ("500.00", 1)
    assert adjusted["paid_total"] == "73000.00" and adjusted["payable_total"] == "73500.00"
    line = line_for(adjusted, fin.emp)
    assert (line["payable_amount"], line["paid_amount"], line["outstanding_amount"]) == (
        "25500.00",
        "25000.00",
        "500.00",
    )
    # the historical run-level record is untouched by the reopening
    assert (
        adjusted["paid_by"],
        adjusted["payment_date"],
        adjusted["payment_method"],
        adjusted["payment_reference"],
    ) == (
        str(world.owner_a.profile_id),
        "2026-02-03",
        "bank_transfer",
        "LEGACY-1",
    )
    assert adjusted["paid_at"] is not None and adjusted["paid_before_payment_records"] is True
    # a payment above the 500 is refused (the database as well as the API)
    assert pay_line(api, world.owner_a, target["id"], pay_body("500.01")).status_code == 409
    with pytest.raises(
        DBAPIError, match=r"more than the amount still payable \(500.00 remaining\)"
    ):
        run_as(
            database,
            world.owner_a,
            INSERT,
            o=world.org_a,
            b=world.branch_a1,
            r=run["id"],
            l=target["id"],
            s=fin.emp,
            a="500.01",
            p=world.owner_a.profile_id,
        )
    # a correction below what was already paid in the past is refused
    below = api.post(
        world.owner_a,
        f"/payroll/lines/{line_for(run, fin.other_emp)['id']}/adjustments",
        {"amount": "-1.00", "reason": "wrong sign"},
    )
    assert (
        below.status_code == 409
        and "below what was already paid" in below.json()["error"]["message"]
    )
    # the new partial-payment behaviour works on top of the legacy run
    first = pay_line(api, world.owner_a, target["id"], pay_body("200.00", reference="NEW-1")).json()
    assert first["status"] == "PARTIALLY_PAID" and first["outstanding_total"] == "300.00"
    done = pay_line(api, world.owner_a, target["id"], pay_body("300.00", reference="NEW-2")).json()
    assert done["status"] == "PAID" and done["outstanding_total"] == "0.00"
    assert (done["paid_by"], done["payment_date"], done["payment_reference"]) == (
        str(world.owner_a.profile_id),
        "2026-02-03",
        "LEGACY-1",
    )
    assert [str(a) for _, a in _payment_rows(admin, run["id"])] == [
        "200.00",
        "300.00",
    ]  # only the real new ones
    assert _audit_count(admin, world.org_a, "payroll.payment_recorded") == 2
    # the employee sees the history and the new payments consistently
    mine = api.get(fin.emp_login, "/payroll/my").json()[0]
    assert (
        mine["paid_amount"],
        mine["payable_amount"],
        mine["outstanding_amount"],
        mine["payment_status"],
    ) == (
        "25500.00",
        "25500.00",
        "0.00",
        "paid",
    )
    assert [p["amount"] for p in mine["payments"]] == ["200.00", "300.00"]
