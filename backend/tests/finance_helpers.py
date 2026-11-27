"""Phase 8 fixtures: employees with salaries, logins for each finance persona. Synthetic data only."""

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, add_custom_role
from tests.helpers import KeyPair, Person, World, _grant, _person

PERIOD = "2026-01"  # a past, complete month (31 days)
JAN_1 = date(2026, 1, 1)


@dataclass(frozen=True)
class Fin:
    manager_a2: Person  # Manager at A2
    hr_a1: Person  # Staff + HR add-on at A1: prepares payroll, reviews advances (C4 fixes: not the Manager)
    hr_a2: Person  # the same at A2
    front_desk: Person  # Staff + billing-desk add-on (the reception duties) at A1
    emp_login: Person  # staff login at A1, linked to employee `emp`
    other_login: Person  # another staff login at A1, linked to `other_emp`
    submitter: Person  # custom role: expense.create at A1 only
    emp: uuid.UUID  # employee at A1 with a login (25,000 / month)
    other_emp: uuid.UUID  # employee at A1 with a login (18,000 / month)
    plain_emp: uuid.UUID  # employee at A1 without a login (30,000 / month)
    emp_a2: uuid.UUID  # employee at A2 (20,000 / month)
    paid_leave: uuid.UUID
    unpaid_leave: uuid.UUID


def one(conn: Connection, sql: str, **params: Any) -> uuid.UUID:
    return uuid.UUID(str(conn.execute(text(sql), params).scalar_one()))


def staff_member(
    admin: Connection, org: uuid.UUID, name: str, branch: uuid.UUID, login: Person | None = None
) -> uuid.UUID:
    sid = one(
        admin,
        "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id) VALUES (:o, :n, :p) RETURNING id",
        o=org,
        n=name,
        p=login.profile_id if login else None,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id, is_primary) "
            "VALUES (:o, :s, :b, true)"
        ),
        {"o": org, "s": sid, "b": branch},
    )
    return sid


def salary(
    admin: Connection,
    org: uuid.UUID,
    staff: uuid.UUID,
    branch: uuid.UUID,
    amount: str,
    start: date = date(2025, 1, 1),
    end: date | None = None,
    by: Person | None = None,
) -> uuid.UUID:
    creator = (
        by.profile_id
        if by
        else admin.execute(
            text("SELECT id FROM salonos.user_profiles ORDER BY created_at LIMIT 1")
        ).scalar_one()
    )
    return one(
        admin,
        "INSERT INTO salonos.salary_structures (organization_id, staff_id, branch_id, monthly_salary, effective_from, "
        "effective_to, created_by) VALUES (:o, :s, :b, :m, :f, :t, :c) RETURNING id",
        o=org,
        s=staff,
        b=branch,
        m=amount,
        f=start,
        t=end,
        c=creator,
    )


@pytest.fixture
def fin(admin: Connection, world: World) -> Fin:
    a = world.org_a
    manager_a2 = _person(admin, "fin_manager_a2")
    _grant(admin, manager_a2, a, "branch_manager", world.branch_a2)
    hr_a1 = _person(admin, "fin_hr_a1")
    _grant(admin, hr_a1, a, "staff", world.branch_a1)
    _grant(admin, hr_a1, a, "addon_hr", world.branch_a1)
    hr_a2 = _person(admin, "fin_hr_a2")
    _grant(admin, hr_a2, a, "staff", world.branch_a2)
    _grant(admin, hr_a2, a, "addon_hr", world.branch_a2)
    front_desk = _person(admin, "fin_front_desk")
    # Reception work is Staff plus the technical billing-desk add-on (role consolidation, migration 0014).
    _grant(admin, front_desk, a, "staff", world.branch_a1)
    _grant(admin, front_desk, a, "addon_billing_desk", world.branch_a1)
    emp_login = _person(admin, "fin_emp")
    _grant(admin, emp_login, a, "staff", world.branch_a1)
    other_login = _person(admin, "fin_other")
    _grant(admin, other_login, a, "staff", world.branch_a1)
    emp = staff_member(admin, a, "Fin Employee", world.branch_a1, emp_login)
    other_emp = staff_member(admin, a, "Fin Other Employee", world.branch_a1, other_login)
    plain_emp = staff_member(admin, a, "Fin Plain Employee", world.branch_a1)
    emp_a2 = staff_member(admin, a, "Fin A2 Employee", world.branch_a2)
    for sid, amount, branch in (
        (emp, "25000.00", world.branch_a1),
        (other_emp, "18000.00", world.branch_a1),
        (plain_emp, "30000.00", world.branch_a1),
        (emp_a2, "20000.00", world.branch_a2),
    ):
        salary(admin, a, sid, branch, amount, by=world.owner_a)
    paid = one(
        admin,
        "INSERT INTO salonos.leave_types (organization_id, name, is_paid) VALUES (:o, 'Fin Paid Leave', true) RETURNING id",
        o=a,
    )
    unpaid = one(
        admin,
        "INSERT INTO salonos.leave_types (organization_id, name, is_paid) VALUES (:o, 'Fin Unpaid Leave', false) RETURNING id",
        o=a,
    )
    admin.commit()
    submitter = add_custom_role(
        admin,
        world,
        key="fin_expense_submitter",
        permissions=["expense.create", "organization.read"],
        branch=world.branch_a1,
        label="fin_submitter",
    )
    return Fin(
        manager_a2=manager_a2,
        hr_a1=hr_a1,
        hr_a2=hr_a2,
        front_desk=front_desk,
        emp_login=emp_login,
        other_login=other_login,
        submitter=submitter,
        emp=emp,
        other_emp=other_emp,
        plain_emp=plain_emp,
        emp_a2=emp_a2,
        paid_leave=paid,
        unpaid_leave=unpaid,
    )


@pytest.fixture
def fapi(client: TestClient, keys: KeyPair, world: World) -> Api:
    return Api(client, keys, world.org_a)


def approve_leave(
    admin: Connection,
    world: World,
    staff: uuid.UUID,
    leave_type: uuid.UUID,
    start: date,
    end: date,
    requester: Person,
    decider: Person,
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, "
            "status, requested_by, decided_by, decided_at) VALUES (:o, :s, :t, :a, :b, 'APPROVED', :r, :d, now())"
        ),
        {
            "o": world.org_a,
            "s": staff,
            "t": leave_type,
            "a": start,
            "b": end,
            "r": requester.profile_id,
            "d": decider.profile_id,
        },
    )
    admin.commit()


def line_for(run: dict[str, Any], staff: uuid.UUID) -> dict[str, Any]:
    return next(line for line in run["lines"] if line["staff_id"] == str(staff))
