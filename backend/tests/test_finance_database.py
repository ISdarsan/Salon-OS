"""Phase 8 at the database level, as the restricted application role: RLS, state machines, limits, immutability.

These checks hold even if the API layer were bypassed or had a bug. Synthetic data only.
"""

import uuid
from datetime import date

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.access_helpers import run_as
from tests.api_helpers import add_custom_role
from tests.finance_helpers import Fin, one
from tests.helpers import Person, World


def rows(database: Database, who: Person, sql: str, **params: object) -> list[tuple[object, ...]]:
    with database.transaction(who.auth_user_id) as session:
        return [tuple(r) for r in session.execute(text(sql), params).fetchall()]


def category(admin: Connection, org: uuid.UUID) -> uuid.UUID:
    return uuid.UUID(
        str(
            admin.execute(
                text(
                    "SELECT id FROM salonos.expense_categories WHERE organization_id = :o ORDER BY name LIMIT 1"
                ),
                {"o": org},
            ).scalar_one()
        )
    )


def expense(
    admin: Connection,
    world: World,
    branch: uuid.UUID,
    by: Person,
    amount: str,
    status: str = "SUBMITTED",
) -> uuid.UUID:
    eid = one(
        admin,
        "INSERT INTO salonos.expenses (organization_id, branch_id, category_id, title, amount, expense_date, status, "
        "created_by) VALUES (:o, :b, :c, 'DB test', :a, :d, :s, :p) RETURNING id",
        o=world.org_a,
        b=branch,
        c=category(admin, world.org_a),
        a=amount,
        d=date(2026, 1, 10),
        s=status,
        p=by.profile_id,
    )
    admin.commit()
    return eid


def test_new_organizations_get_settings_and_default_categories(
    admin: Connection, world: World
) -> None:
    org = one(
        admin,
        "INSERT INTO salonos.organizations (name, slug) VALUES ('Fin New Org', :s) RETURNING id",
        s=f"fin-new-{uuid.uuid4().hex[:8]}",
    )
    names = [
        r[0]
        for r in admin.execute(
            text(
                "SELECT name FROM salonos.expense_categories WHERE organization_id = :o ORDER BY name"
            ),
            {"o": org},
        )
    ]
    assert len(names) == 8 and "Rent and Maintenance" in names
    limit = admin.execute(
        text(
            "SELECT manager_expense_limit FROM salonos.finance_settings WHERE organization_id = :o"
        ),
        {"o": org},
    ).scalar_one()
    assert str(limit) == "5000.00"
    admin.rollback()


def state(admin: Connection, expense_id: uuid.UUID) -> str:
    return str(
        admin.execute(
            text("SELECT status FROM salonos.expenses WHERE id = :e"), {"e": expense_id}
        ).scalar_one()
    )


def test_expense_verification_limit_and_self_decision_are_enforced_by_the_database(
    database: Database,
    admin: Connection,
    world: World,
    fin: Fin,
) -> None:
    acct, owner, manager = world.accountant_a_all, world.owner_a, world.manager_a1
    big = expense(admin, world, world.branch_a1, fin.submitter, "7000.00")
    verify = "UPDATE salonos.expenses SET status = 'VERIFIED', decided_by = :p, decided_at = now() WHERE id = :e"
    pay = "UPDATE salonos.expenses SET status = 'PAID', paid_by = :p, paid_at = now() WHERE id = :e"
    # F13: only the Accountant or Admin verifies; the Manager cannot even write the row (RLS), so nothing changes
    run_as(database, manager, verify, p=manager.profile_id, e=big)
    assert state(admin, big) == "SUBMITTED"
    run_as(database, acct, verify, p=acct.profile_id, e=big)
    # above the limit the Admin must approve before payment; nobody else can set that approval
    with pytest.raises(DBAPIError, match="Admin must approve"):
        run_as(database, acct, pay, p=acct.profile_id, e=big)
    approve = "UPDATE salonos.expenses SET admin_approved_by = :p, admin_approved_at = now() WHERE id = :e"
    with pytest.raises(DBAPIError, match="only the Admin"):
        run_as(database, acct, approve, p=acct.profile_id, e=big)
    run_as(database, owner, approve, p=owner.profile_id, e=big)
    with pytest.raises(DBAPIError, match="cannot move from VERIFIED to VERIFIED"):
        run_as(database, owner, approve, p=acct.profile_id, e=big)
    run_as(
        database, manager, pay, p=manager.profile_id, e=big
    )  # the Manager cannot pay: nothing changes
    assert state(admin, big) == "VERIFIED"
    run_as(database, acct, pay, p=acct.profile_id, e=big)
    assert state(admin, big) == "PAID"

    # nobody decides on their own expense; only the Admin, with a reason
    own = expense(admin, world, world.branch_a1, owner, "100.00")
    with pytest.raises(DBAPIError, match="your own expense"):
        run_as(database, owner, verify, p=owner.profile_id, e=own)
    run_as(
        database,
        owner,
        "UPDATE salonos.expenses SET status = 'VERIFIED', decided_by = :p, decided_at = now(), "
        "override_reason = 'sole owner' WHERE id = :e",
        p=owner.profile_id,
        e=own,
    )
    # a verified or paid expense cannot be edited, and PAID cannot go back
    with pytest.raises(DBAPIError, match="only a draft"):
        run_as(database, owner, "UPDATE salonos.expenses SET amount = 1 WHERE id = :e", e=big)
    with pytest.raises(DBAPIError, match="cannot move from PAID"):
        run_as(
            database,
            owner,
            "UPDATE salonos.expenses SET status = 'VERIFIED' WHERE id = :e",
            e=big,
        )
    # nobody can delete financial records
    with pytest.raises(DBAPIError, match="permission denied"):
        run_as(database, owner, "DELETE FROM salonos.expenses WHERE id = :e", e=big)


def test_branch_and_organization_isolation_of_financial_rows(
    database: Database,
    admin: Connection,
    world: World,
    fin: Fin,
) -> None:
    a1 = expense(admin, world, world.branch_a1, fin.submitter, "100.00")
    a2 = expense(admin, world, world.branch_a2, fin.manager_a2, "200.00")
    sql = "SELECT id FROM salonos.expenses WHERE organization_id = :o"
    assert {r[0] for r in rows(database, world.manager_a1, sql, o=world.org_a)} == {a1}
    assert {r[0] for r in rows(database, world.accountant_a_a2, sql, o=world.org_a)} == {a2}
    assert rows(database, world.owner_b, sql, o=world.org_a) == []
    assert rows(database, fin.front_desk, sql, o=world.org_a) == []
    assert {r[0] for r in rows(database, fin.submitter, sql, o=world.org_a)} == {a1}  # own only
    # salaries: HR sees its branch (the Manager none since C4 fixes), employees and the front desk see none
    sal = "SELECT staff_id FROM salonos.salary_structures WHERE organization_id = :o"
    assert rows(database, world.manager_a1, sal, o=world.org_a) == []
    assert {r[0] for r in rows(database, fin.hr_a1, sal, o=world.org_a)} == {
        fin.emp,
        fin.other_emp,
        fin.plain_emp,
    }
    assert rows(database, fin.emp_login, sal, o=world.org_a) == []
    assert rows(database, fin.front_desk, sal, o=world.org_a) == []
    # a manager cannot write a salary or record an expense at another branch
    with pytest.raises(DBAPIError):
        run_as(
            database,
            world.manager_a1,
            "INSERT INTO salonos.expenses (organization_id, branch_id, category_id, title, amount, expense_date, "
            "created_by) VALUES (:o, :b, :c, 'x', 1, '2026-01-01', :p)",
            o=world.org_a,
            b=world.branch_a2,
            c=category(admin, world.org_a),
            p=world.manager_a1.profile_id,
        )
    # composite keys: a category of another organization can never be used
    other_cat = category(admin, world.org_b)
    with pytest.raises(DBAPIError):
        admin.execute(
            text(
                "INSERT INTO salonos.expenses (organization_id, branch_id, category_id, title, amount, expense_date, created_by) "
                "VALUES (:o, :b, :c, 'x', 1, '2026-01-01', :p)"
            ),
            {"o": world.org_a, "b": world.branch_a1, "c": other_cat, "p": world.owner_a.profile_id},
        )
    admin.rollback()


def test_payroll_state_machine_permissions_and_immutability_in_the_database(
    database: Database,
    admin: Connection,
    world: World,
    fin: Fin,
) -> None:
    run = one(
        admin,
        "INSERT INTO salonos.payroll_runs (organization_id, branch_id, period_start, period_end, "
        "salary_divisor, generated_by) VALUES (:o, :b, '2026-01-01', '2026-01-31', 'calendar_days', :p) "
        "RETURNING id",
        o=world.org_a,
        b=world.branch_a1,
        p=fin.hr_a1.profile_id,
    )
    admin.commit()
    with pytest.raises(DBAPIError, match="cannot move from DRAFT to PAID"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.payroll_runs SET status = 'PAID', paid_at = now() WHERE id = :r",
            r=run,
        )
    run_as(
        database,
        fin.hr_a1,
        "UPDATE salonos.payroll_runs SET status = 'REVIEWED' WHERE id = :r",
        r=run,
    )
    with pytest.raises(DBAPIError, match="payroll.approve"):
        run_as(
            database,
            fin.hr_a1,
            "UPDATE salonos.payroll_runs SET status = 'APPROVED' WHERE id = :r",
            r=run,
        )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.payroll_runs SET status = 'APPROVED' WHERE id = :r",
        r=run,
    )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.payroll_runs SET status = 'FINALIZED', finalized_at = now() WHERE id = :r",
        r=run,
    )
    with pytest.raises(DBAPIError, match="cannot be changed"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.payroll_runs SET net_total = 1 WHERE id = :r",
            r=run,
        )
    with pytest.raises(DBAPIError, match="only change while the payroll is a draft"):
        run_as(
            database,
            world.owner_a,
            "INSERT INTO salonos.payroll_lines (organization_id, run_id, staff_id, branch_id, period_start, "
            "monthly_salary, period_days, employed_days, gross_earnings, net_payable) "
            "VALUES (:o, :r, :s, :b, '2026-01-01', 1, 31, 31, 1, 1)",
            o=world.org_a,
            r=run,
            s=fin.emp,
            b=world.branch_a1,
        )
    # an employee never sees another employee's line, nor their own before finalization
    assert (
        rows(
            database,
            fin.other_login,
            "SELECT id FROM salonos.payroll_lines WHERE staff_id = :s",
            s=fin.emp,
        )
        == []
    )


def test_advances_cannot_be_self_approved_or_over_recovered(
    database: Database,
    admin: Connection,
    world: World,
    fin: Fin,
) -> None:
    adv = one(
        admin,
        "INSERT INTO salonos.salary_advances (organization_id, staff_id, branch_id, requested_by, "
        "amount_requested, reason, target_period) VALUES (:o, :s, :b, :p, 1000, 'db test', '2026-01-01') "
        "RETURNING id",
        o=world.org_a,
        s=fin.emp,
        b=world.branch_a1,
        p=fin.emp_login.profile_id,
    )
    admin.commit()
    # the employee can see their own advance, a colleague cannot
    sql = "SELECT id FROM salonos.salary_advances WHERE id = :a"
    assert rows(database, fin.emp_login, sql, a=adv) == [(adv,)]
    assert rows(database, fin.other_login, sql, a=adv) == []
    # employees cannot approve (not even their own) or pay
    with pytest.raises(DBAPIError):
        run_as(
            database,
            fin.emp_login,
            "UPDATE salonos.salary_advances SET status = 'APPROVED', amount_approved = 1000, "
            "decided_by = :p WHERE id = :a",
            p=fin.emp_login.profile_id,
            a=adv,
        )
    # skipping approval is refused
    with pytest.raises(DBAPIError, match="cannot move from REQUESTED to PAID"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.salary_advances SET status = 'PAID', amount_approved = 1000, "
            "paid_amount = 1000 WHERE id = :a",
            a=adv,
        )
    # Stage 7: approving an advance HR has not reviewed is refused by the database (only an Admin override reason lifts it)
    with pytest.raises(DBAPIError, match="HR has not reviewed"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.salary_advances SET status = 'APPROVED', amount_approved = 1000, "
            "decided_by = :p, decided_at = now() WHERE id = :a",
            p=world.owner_a.profile_id,
            a=adv,
        )
    # D-067 (b): even WITH a reason, skipping HR's review needs salary.manage (the Admin) in the database itself
    approver = add_custom_role(
        admin,
        world,
        key="fin_advance_approver_only",
        permissions=["advance.approve", "advance.read", "organization.read"],
        branch=world.branch_a1,
        label="fin_adv_approver",
    )
    with pytest.raises(DBAPIError, match="only the Admin"):
        run_as(
            database,
            approver,
            "UPDATE salonos.salary_advances SET status = 'APPROVED', amount_approved = 1000, "
            "decided_by = :p, decided_at = now(), override_reason = 'urgent' WHERE id = :a",
            p=approver.profile_id,
            a=adv,
        )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.salary_advances SET status = 'REVIEWED', reviewed_by = :p, reviewed_at = now(), "
        "review_note = 'HR checked' WHERE id = :a",
        p=world.owner_a.profile_id,
        a=adv,
    )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.salary_advances SET status = 'APPROVED', amount_approved = 1000, "
        "decided_by = :p, decided_at = now() WHERE id = :a",
        p=world.owner_a.profile_id,
        a=adv,
    )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.salary_advances SET status = 'PAID', paid_amount = 600, "
        "paid_by = :p, paid_at = now() WHERE id = :a",
        p=world.owner_a.profile_id,
        a=adv,
    )
    with pytest.raises(DBAPIError):  # more than paid
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.salary_advances SET status = 'RECOVERED', recovered_amount = 700 "
            "WHERE id = :a",
            a=adv,
        )
    with pytest.raises(DBAPIError, match="re-paid"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.salary_advances SET paid_amount = 900 WHERE id = :a",
            a=adv,
        )
