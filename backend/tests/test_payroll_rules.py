"""Stage 7 (master prompt 3.5, 3.6; F10, F11, F12): unresolved days, blocking exceptions, the workflow roles, separation
of duties, advances on outstanding plus pending, and payroll examples calculated by hand to the paisa."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from app.services import payroll_calc as calc
from tests.api_helpers import Api
from tests.finance_helpers import PERIOD, Fin, line_for
from tests.helpers import Person, World, _grant, _person
from tests.test_phase4_migration import _config, scratch_url  # noqa: F401

D = Decimal
MONDAYS = (5, 12, 19, 26)  # January 2026


@pytest.fixture
def hr(admin: Connection, world: World) -> Person:
    person = _person(admin, "hr_person")
    _grant(admin, person, world.org_a, "hr")
    admin.commit()
    return person


def schedule_mondays(admin: Connection, world: World, staff: uuid.UUID) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, end_time, "
            "effective_from) VALUES (:o, :s, :b, 1, '10:00', '18:00', '2025-01-01')"
        ),
        {"o": world.org_a, "s": staff, "b": world.branch_a1},
    )


def present(admin: Connection, world: World, staff: uuid.UUID, days: tuple[int, ...]) -> None:
    for d in days:
        admin.execute(
            text(
                "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, "
                "punched_in_at, punched_out_at, status, source) VALUES (:o, :s, :b, :d, :t, :u, 'PRESENT', 'manual')"
            ),
            {
                "o": world.org_a,
                "s": staff,
                "b": world.branch_a1,
                "d": date(2026, 1, d),
                "t": datetime(2026, 1, d, 10, 0),
                "u": datetime(2026, 1, d, 18, 0),
            },
        )


def all_ready_except_one_day(admin: Connection, world: World, fin: Fin) -> None:
    """Everyone has a schedule and is present on every Monday of January 2026, except `emp` on the 26th."""
    for staff in (fin.emp, fin.other_emp, fin.plain_emp):
        schedule_mondays(admin, world, staff)
    present(admin, world, fin.emp, MONDAYS[:3])
    present(admin, world, fin.other_emp, MONDAYS)
    present(admin, world, fin.plain_emp, MONDAYS)
    admin.commit()


def generate(api: Api, who: Person, world: World) -> dict[str, Any]:
    made = api.post(who, f"/branches/{world.branch_a1}/payroll/runs", {"period": PERIOD})
    assert made.status_code == 200, made.text
    return dict(made.json())


def resolve(api: Api, who: Person, world: World, staff: uuid.UUID, day: str, how: str) -> Any:
    return api.post(
        who,
        f"/branches/{world.branch_a1}/payroll/resolve-day",
        {
            "staff_id": str(staff),
            "work_date": day,
            "resolution": how,
            "reason": "Synthetic: decided from the notebook",
        },
    )


# --------------------------------------------------------------------------- F10: unresolved days
def test_a_scheduled_day_with_no_record_is_unresolved_and_blocks_the_payroll(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
    admin: Connection,
) -> None:
    api = fapi
    all_ready_except_one_day(admin, world, fin)
    run = generate(api, hr, world)
    assert [(d["staff_id"], d["work_date"]) for d in run["unresolved_days"]] == [
        (str(fin.emp), "2026-01-26")
    ]
    assert run["blocking_exceptions"] == []
    emp = line_for(run, fin.emp)
    assert emp["absence_days"] == 0 and emp["unpaid_deduction"] == "0.00"  # not absent: undecided
    refused = api.post(hr, f"/payroll/runs/{run['id']}/submit")
    assert refused.status_code == 422 and "unresolved" in refused.text
    # only someone who may correct attendance decides, with a reason
    assert resolve(api, fin.emp_login, world, fin.emp, "2026-01-26", "present").status_code in (
        403,
        404,
    )
    assert (
        api.post(
            hr,
            f"/branches/{world.branch_a1}/payroll/resolve-day",
            {
                "staff_id": str(fin.emp),
                "work_date": "2026-01-26",
                "resolution": "present",
                "reason": "",
            },
        ).status_code
        == 422
    )
    assert resolve(api, hr, world, fin.emp, "2026-01-26", "unpaid_leave").status_code == 204
    run = generate(api, hr, world)  # recalculated while still a draft
    assert run["unresolved_days"] == []
    emp = line_for(run, fin.emp)
    # hand calculation: 25000 / 31 days = 806.4516... -> 806.45 for the one unpaid day; 25000 - 806.45 = 24193.55
    assert (emp["unpaid_leave_days"], emp["unpaid_deduction"], emp["net_payable"]) == (
        1,
        "806.45",
        "24193.55",
    )
    assert api.post(hr, f"/payroll/runs/{run['id']}/submit").json()["status"] == "REVIEWED"


@pytest.mark.parametrize(
    ("how", "deduction", "net"),
    [
        ("present", "0.00", "25000.00"),
        ("paid_leave", "0.00", "25000.00"),
        ("unpaid_leave", "806.45", "24193.55"),
        ("absent", "806.45", "24193.55"),
    ],
)
def test_each_resolution_changes_the_pay_exactly_as_calculated(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
    admin: Connection,
    how: str,
    deduction: str,
    net: str,
) -> None:
    all_ready_except_one_day(admin, world, fin)
    assert resolve(fapi, hr, world, fin.emp, "2026-01-26", how).status_code == 204
    line = line_for(generate(fapi, hr, world), fin.emp)
    assert (line["unpaid_deduction"], line["net_payable"]) == (deduction, net)


def test_a_decision_can_be_replaced_and_the_latest_wins(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
    admin: Connection,
) -> None:
    all_ready_except_one_day(admin, world, fin)
    resolve(fapi, hr, world, fin.emp, "2026-01-26", "absent")
    resolve(fapi, hr, world, fin.emp, "2026-01-26", "paid_leave")
    assert line_for(generate(fapi, hr, world), fin.emp)["unpaid_deduction"] == "0.00"
    count = admin.execute(
        text("SELECT count(*) FROM salonos.payroll_day_resolutions WHERE staff_id = :s"),
        {"s": fin.emp},
    ).scalar_one()
    assert count == 2  # history is kept


def test_a_day_with_attendance_is_not_open_for_resolution(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
    admin: Connection,
) -> None:
    all_ready_except_one_day(admin, world, fin)
    assert resolve(fapi, hr, world, fin.emp, "2026-01-05", "absent").status_code == 409
    assert (
        resolve(fapi, hr, world, fin.emp, "2026-01-06", "absent").status_code == 409
    )  # not scheduled


def test_staff_without_a_schedule_or_a_salary_structure_are_blocking_exceptions(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
    admin: Connection,
) -> None:
    api = fapi
    run = generate(api, hr, world)
    kinds = {(e["staff_id"], e["kind"]) for e in run["blocking_exceptions"]}
    assert {(str(s), "no_schedule") for s in (fin.emp, fin.other_emp, fin.plain_emp)} <= kinds
    # an assigned, active person with no salary structure also blocks
    nobody = admin.execute(
        text(
            "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, 'Fin Unpaid Person') RETURNING id"
        ),
        {"o": world.org_a},
    ).scalar_one()
    admin.execute(
        text(
            "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id, is_primary) "
            "VALUES (:o, :s, :b, true)"
        ),
        {"o": world.org_a, "s": nobody, "b": world.branch_a1},
    )
    admin.commit()
    run = generate(api, hr, world)
    assert (str(nobody), "no_salary_structure") in {
        (e["staff_id"], e["kind"]) for e in run["blocking_exceptions"]
    }
    assert api.post(hr, f"/payroll/runs/{run['id']}/submit").status_code == 422


def test_the_statutory_deductions_note_is_shown(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
) -> None:
    run = generate(fapi, hr, world)
    assert "NOT calculated" in run["statutory_deductions"]
    assert "not calculated" in line_for(run, fin.emp)["breakdown"]["statutory_deductions"]


# --------------------------------------------------------------------------- F11: workflow roles and separation
def test_hr_prepares_the_accountant_checks_finalizes_and_pays(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
    admin: Connection,
) -> None:
    api = fapi
    all_ready_except_one_day(admin, world, fin)
    resolve(api, hr, world, fin.emp, "2026-01-26", "present")
    run = generate(api, hr, world)
    accountant = world.accountant_a_all
    assert api.post(hr, f"/payroll/runs/{run['id']}/submit").json()["status"] == "REVIEWED"
    # HR cannot approve, finalize or pay; the Accountant cannot prepare
    for denied in (hr, fin.emp_login):
        assert api.post(denied, f"/payroll/runs/{run['id']}/approve").status_code in (403, 404)
    assert api.post(
        accountant, f"/branches/{world.branch_a1}/payroll/runs", {"period": PERIOD}
    ).status_code in (403, 404)
    assert api.post(accountant, f"/payroll/runs/{run['id']}/approve").json()["status"] == "APPROVED"
    assert api.post(hr, f"/payroll/runs/{run['id']}/finalize").status_code in (403, 404)
    assert (
        api.post(accountant, f"/payroll/runs/{run['id']}/finalize").json()["status"] == "FINALIZED"
    )
    emp_line = line_for(run, fin.emp)
    paid = api.post(
        accountant,
        f"/payroll/lines/{emp_line['id']}/payments",
        {
            "amount": "25000.00",
            "payment_date": "2026-02-01",
            "payment_method": "bank_transfer",
            "payment_reference": "SYN-1",
        },
    )
    assert paid.status_code in (200, 201), paid.text


def test_a_day_resolved_after_the_lines_were_calculated_blocks_the_submit_until_recalculated(
    fapi: Api, world: World, fin: Fin, hr: Person, admin: Connection
) -> None:
    all_ready_except_one_day(admin, world, fin)
    run = generate(fapi, hr, world)  # the 26th is still open: no deduction in the lines
    assert resolve(fapi, hr, world, fin.emp, "2026-01-26", "unpaid_leave").status_code == 204
    stale = fapi.post(hr, f"/payroll/runs/{run['id']}/submit")
    assert stale.status_code == 409 and "Recalculate" in stale.text
    run = generate(fapi, hr, world)
    assert line_for(run, fin.emp)["unpaid_deduction"] == "806.45"
    assert fapi.post(hr, f"/payroll/runs/{run['id']}/submit").json()["status"] == "REVIEWED"


def test_nobody_decides_a_day_for_an_employee_of_another_branch(
    fapi: Api, world: World, fin: Fin, hr: Person, admin: Connection, p4: Any
) -> None:
    all_ready_except_one_day(admin, world, fin)
    assert resolve(fapi, hr, world, p4.stylist_a2, "2026-01-26", "absent").status_code == 404


def test_nobody_records_the_payment_of_their_own_salary(
    fapi: Api, world: World, fin: Fin, hr: Person, admin: Connection
) -> None:
    all_ready_except_one_day(admin, world, fin)
    resolve(fapi, hr, world, fin.emp, "2026-01-26", "present")
    run = generate(fapi, hr, world)
    fapi.post(hr, f"/payroll/runs/{run['id']}/submit")
    accountant = world.accountant_a_all
    fapi.post(accountant, f"/payroll/runs/{run['id']}/approve")
    fapi.post(accountant, f"/payroll/runs/{run['id']}/finalize")
    admin.execute(
        text("UPDATE salonos.staff_members SET user_profile_id = :p WHERE id = :s"),
        {"p": accountant.profile_id, "s": fin.emp},
    )
    admin.commit()
    body = {
        "amount": "25000.00",
        "payment_date": "2026-02-01",
        "payment_method": "bank_transfer",
        "payment_reference": "SYN-OWN",
    }
    emp_line = line_for(run, fin.emp)
    assert (
        fapi.post(accountant, f"/payroll/lines/{emp_line['id']}/payments", body).status_code == 403
    )
    assert (
        fapi.post(
            accountant,
            f"/payroll/runs/{run['id']}/pay",
            {k: v for k, v in body.items() if k != "amount"},
        ).status_code
        == 403
    )


def test_whoever_prepared_a_payroll_cannot_approve_or_finalize_it_without_an_admin_reason(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
    admin: Connection,
) -> None:
    api = fapi
    all_ready_except_one_day(admin, world, fin)
    resolve(api, hr, world, fin.emp, "2026-01-26", "present")
    run = generate(api, world.owner_a, world)  # the Admin prepares this one
    assert api.post(world.owner_a, f"/payroll/runs/{run['id']}/submit").status_code == 200
    assert api.post(world.owner_a, f"/payroll/runs/{run['id']}/approve").status_code == 403
    blank = api.post(world.owner_a, f"/payroll/runs/{run['id']}/approve", {"override_reason": "  "})
    assert blank.status_code in (403, 422)  # a blank reason is no reason
    ok = api.post(
        world.owner_a,
        f"/payroll/runs/{run['id']}/approve",
        {"override_reason": "Only one Admin is available this month"},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "APPROVED"
    # the Accountant, who did not prepare it, finalizes without any override
    assert (
        api.post(world.accountant_a_all, f"/payroll/runs/{run['id']}/finalize").status_code == 200
    )
    audited = admin.execute(
        text(
            "SELECT count(*) FROM salonos.audit_logs WHERE action = 'payroll.separation_override' AND resource_id = :r"
        ),
        {"r": run["id"]},
    ).scalar_one()
    assert audited == 1


def test_the_database_refuses_a_preparer_approving_without_an_override(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
    admin: Connection,
    database: Database,
) -> None:
    all_ready_except_one_day(admin, world, fin)
    resolve(fapi, hr, world, fin.emp, "2026-01-26", "present")
    run = generate(fapi, world.owner_a, world)
    assert fapi.post(world.owner_a, f"/payroll/runs/{run['id']}/submit").status_code == 200
    with (
        pytest.raises(DBAPIError, match="ck_payroll_runs_separation"),
        database.transaction(world.owner_a.auth_user_id) as s,
    ):
        s.execute(
            text(
                "UPDATE salonos.payroll_runs SET status = 'APPROVED', approved_by = :p, approved_at = now() WHERE id = :r"
            ),
            {"p": world.owner_a.profile_id, "r": run["id"]},
        )


# --------------------------------------------------------------------------- F12: advances
def advance(api: Api, who: Person, amount: str) -> Any:
    return api.post(who, "/advances", {"amount": amount, "reason": "Synthetic need"})


def test_an_advance_goes_request_hr_review_admin_approval_accountant_payment(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
) -> None:
    api = fapi
    made = advance(api, fin.emp_login, "5000.00").json()
    path = f"/advances/{made['id']}"
    assert api.post(world.owner_a, f"{path}/approve", {}).status_code == 409  # not reviewed yet
    assert api.post(fin.emp_login, f"{path}/review", {"note": "my own request"}).status_code in (
        403,
        404,
    )
    assert (
        api.post(hr, f"{path}/review", {"note": "Checked the request with the employee"}).json()[
            "status"
        ]
        == "REVIEWED"
    )
    assert api.post(world.owner_a, f"{path}/approve", {}).json()["status"] == "APPROVED"
    pay = {"amount": "5000.00", "payment_date": "2026-01-10", "payment_method": "cash"}
    assert api.post(hr, f"{path}/pay", pay).status_code in (403, 404)
    assert api.post(world.accountant_a_all, f"{path}/pay", pay).json()["status"] == "PAID"


def test_only_the_admin_may_skip_the_review_and_only_with_a_reason(
    fapi: Api,
    world: World,
    fin: Fin,
) -> None:
    made = advance(fapi, fin.emp_login, "1000.00").json()
    path = f"/advances/{made['id']}/approve"
    assert fapi.post(world.owner_a, path, {"override_reason": "   "}).status_code == 409
    done = fapi.post(
        world.owner_a, path, {"override_reason": "HR is on leave; urgent medical need"}
    )
    assert done.status_code == 200 and done.json()["status"] == "APPROVED"


def test_the_limit_counts_what_is_outstanding_and_pending_not_each_request(
    fapi: Api,
    world: World,
    fin: Fin,
    hr: Person,
) -> None:
    api = fapi
    assert (
        api.put(world.owner_a, "/finance/settings", {"advance_limit_percent": "40"}).status_code
        == 200
    )
    # 40 percent of 25,000 = 10,000 in total
    first = advance(api, fin.emp_login, "6000.00")
    assert first.status_code == 201, first.text
    second = advance(api, fin.emp_login, "5000.00")  # 6,000 pending + 5,000 > 10,000
    assert second.status_code == 422 and "outstanding plus pending" in second.text
    assert advance(api, fin.emp_login, "4000.00").status_code == 201  # exactly the rest
    assert advance(api, fin.emp_login, "1.00").status_code == 422
    # a rejected request frees its share
    api.post(world.owner_a, f"/advances/{first.json()['id']}/reject", {"reason": "Not this month"})
    assert advance(api, fin.emp_login, "6000.00").status_code == 201


def test_advance_dates_follow_the_branch_clock_not_utc(
    fapi: Api,
    world: World,
    fin: Fin,
    admin: Connection,
) -> None:
    admin.execute(
        text("UPDATE salonos.branches SET timezone = 'Pacific/Kiritimati' WHERE id = :b"),
        {"b": world.branch_a1},
    )  # UTC+14: its date is ahead of UTC for most of the day
    admin.commit()
    made = advance(fapi, fin.emp_login, "100.00")
    assert made.status_code == 201, made.text
    branch_today = admin.execute(
        text("SELECT (now() AT TIME ZONE timezone)::date FROM salonos.branches WHERE id = :b"),
        {"b": world.branch_a1},
    ).scalar_one()
    assert made.json()["request_date"] == branch_today.isoformat()


# --------------------------------------------------------------------------- hand-calculated examples (no database)
def structure(salary: str) -> calc.Structure:
    return calc.Structure(uuid.uuid4(), uuid.uuid4(), D(salary), date(2026, 1, 1), None)


def run_calc(
    salary: str,
    facts: dict[date, calc.DayFacts],
    *,
    divisor: str = "calendar_days",
    advances: Any = (),
) -> Any:
    return calc.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        divisor=divisor,
        structures=[structure(salary)],
        employed_from=None,
        facts=facts,
        cutoff=date(2026, 1, 31),
        advances=list(advances),
    )


def test_hand_example_one_absence_one_unpaid_day_and_a_half_day_on_a_30_day_divisor() -> None:
    # 45,000 / 30 = 1,500 a day. 1 absent (1,500) + 1 unpaid leave (1,500) + 1 half day (750) = 3,750. Net 41,250.00
    facts = {
        date(2026, 1, 5): calc.DayFacts(scheduled=True, attendance={"ABSENT"}),
        date(2026, 1, 6): calc.DayFacts(scheduled=True, leave="unpaid"),
        date(2026, 1, 7): calc.DayFacts(scheduled=True, attendance={"HALF_DAY"}),
    }
    r = run_calc("45000.00", facts, divisor="fixed_30")
    assert (r.unpaid_deduction, r.half_day_deduction, r.net_payable) == (
        D("3750.00"),
        D("750.00"),
        D("41250.00"),
    )


def test_hand_example_the_paisa_is_rounded_once_per_component() -> None:
    # 20,000 / 31 = 645.16129...; 3 full days = 1,935.48387... -> 1,935.48 (not 3 x 645.16 = 1,935.48 by luck);
    # 1 half day = 322.58064... -> 322.58; total deduction 2,258.06; net 17,741.94
    facts = {
        date(2026, 1, 5): calc.DayFacts(scheduled=True, attendance={"ABSENT"}),
        date(2026, 1, 6): calc.DayFacts(scheduled=True, attendance={"ABSENT"}),
        date(2026, 1, 7): calc.DayFacts(scheduled=True, attendance={"ABSENT"}),
        date(2026, 1, 8): calc.DayFacts(scheduled=True, attendance={"HALF_DAY"}),
    }
    r = run_calc("20000.00", facts)
    assert (r.unpaid_deduction, r.net_payable) == (D("2258.06"), D("17741.94"))


def test_hand_example_advance_recovery_never_makes_pay_negative_and_the_rest_carries() -> None:
    # 10,000 salary, 1 absent day of 31 = 322.58 -> 9,677.42 payable; advance outstanding 12,000 -> recovers 9,677.42,
    # net 0.00, 2,322.58 carried forward
    facts = {date(2026, 1, 5): calc.DayFacts(scheduled=True, attendance={"ABSENT"})}
    r = run_calc("10000.00", facts, advances=[calc.Advance(uuid.uuid4(), D("12000.00"))])
    assert (r.unpaid_deduction, r.advance_recovery, r.net_payable) == (
        D("322.58"),
        D("9677.42"),
        D("0.00"),
    )
    assert any("2322.58" in w for w in r.breakdown["warnings"])


def test_hand_example_incentive_free_unresolved_days_are_never_deducted() -> None:
    facts = {date(2026, 1, d): calc.DayFacts(scheduled=True) for d in (5, 12, 19, 26)}
    r = run_calc("31000.00", facts)
    assert (r.unresolved_days, r.absence_days, r.unpaid_deduction, r.net_payable) == (
        4,
        0,
        D("0.00"),
        D("31000.00"),
    )


# --------------------------------------------------------------------------- migration
def test_0028_round_trip(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0027_cash_closing_verify")
    command.upgrade(config, "0028_workforce_payroll")
    engine = create_engine(scratch_url)
    with engine.connect() as c:
        assert (
            c.execute(text("SELECT count(*) FROM salonos.payroll_day_resolutions")).scalar_one()
            == 0
        )
        holders = {
            r[0]
            for r in c.execute(
                text(
                    "SELECT r.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                    "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE p.key = 'payroll.finalize'"
                )
            )
        }
        assert "accountant" in holders and "owner" in holders
    command.downgrade(config, "0027_cash_closing_verify")
    with engine.connect() as c:
        assert c.execute(
            text("SELECT to_regclass('salonos.payroll_day_resolutions') IS NULL")
        ).scalar_one()
        holders = {
            r[0]
            for r in c.execute(
                text(
                    "SELECT r.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                    "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE p.key = 'payroll.finalize'"
                )
            )
        }
        assert "accountant" not in holders
    command.upgrade(config, "head")
    engine.dispose()
