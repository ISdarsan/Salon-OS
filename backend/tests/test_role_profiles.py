# ruff: noqa: F811
"""The five internal profiles (Owner, Manager, HR, Accountant, Staff) and what each may do, branch by branch.

HR and Accountant are technical add-ons on a Staff membership (migration 0015, owner decisions T-101..T-105). This file is
the executable form of `docs/requirements/ROLE_PERMISSION_MATRIX.md`: a database-level matrix (the same function the
row-level-security policies use), the cross-branch boundary, the lifecycle of HR and Accountant, and what each can reach
through the API. Synthetic data only.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.access_helpers import grant_sql, membership_id, run_as
from tests.api_helpers import Api
from tests.helpers import Person, World, _grant, _person
from tests.test_access_api import Cast, api, cast  # noqa: F401  (fixtures)

HR = "addon_hr"
ACCOUNTANT = "addon_accountant"
ROLES = ("owner", "manager", "hr", "accountant", "staff")

# permission -> the profiles that hold it at their own branch (Owner everywhere). Y = granted, anything else is refused.
# A Manager still holds the four reporting permissions until the staged rollout (manager-reports-apply) is applied.
MATRIX: dict[str, set[str]] = {
    "invoice.read": {"owner", "manager", "accountant"},
    "invoice.create": {"owner", "manager"},
    "invoice.cancel": {"owner", "manager"},
    "payment.record": {"owner", "manager"},
    "refund.approve": {"owner", "manager"},
    "discount.apply": {"owner", "manager"},
    "discount.override": {"owner"},
    "refund.override": {"owner"},
    "invoice.price_override": {"owner"},
    "report.financial": {"owner", "manager", "accountant"},
    "report.export": {"owner", "manager", "accountant"},
    "cash.reconcile": {"owner", "manager", "accountant"},
    "report.staff": {"owner", "manager", "hr"},
    "report.operations": {"owner", "manager"},
    "report.insights": {"owner", "manager"},
    "report.read_own": {"owner", "manager", "hr", "accountant", "staff"},
    "expense.read": {"owner", "manager", "accountant"},
    "expense.create": {"owner", "manager"},
    # Stage 8: the (legacy-named) Accountant role verifies and pays; the old add-on stays as it was
    "expense.verify": {"owner"},
    "expense.pay": {"owner"},
    # C4 fixes (D-055): the Manager has NO payroll or advance rights (master 2.1)
    "payroll.read": {"owner", "hr", "accountant"},
    "payroll.generate": {"owner", "hr"},
    "payroll.review": {"owner", "hr"},
    "payroll.resolve_day": {"owner", "hr"},
    "schedule.read": {"owner", "manager", "hr"},  # HR reads schedules to prepare payroll (C4 fixes)
    "salary.draft": {"hr"},
    "leave.final": {"owner", "hr"},
    "payroll.approve": {"owner"},
    "payroll.finalize": {"owner"},
    "payroll.pay": {"owner"},
    "payroll.read_own": set(ROLES),
    "salary.manage": {"owner"},
    "staff.manage": {"owner"},
    "staff.read": {"owner", "manager", "hr", "accountant"},
    "staff.contact.read": {"owner", "manager", "hr"},
    "attendance.read": {"owner", "manager", "hr"},
    "attendance.correct": {"owner", "manager", "hr"},
    "attendance.punch": {"hr", "accountant", "staff"},  # Staff self-service, through the Staff base
    "leave.approve": {"owner", "manager", "hr"},
    "leave.read": {"owner", "manager", "hr"},
    "advance.read": {"owner", "hr", "accountant"},
    "advance.approve": {"owner"},
    "advance.pay": {"owner"},
    "complaint.read": {"owner", "manager"},
    "complaint.manage": {"owner", "manager"},
    "review.read": {"owner", "manager"},
    "inventory.read": {"owner", "manager", "accountant"},
    "inventory.report": {"owner", "manager", "accountant"},
    "inventory.adjust": {"owner", "manager"},
    "inventory.receive": {"owner", "manager"},
    "inventory.purchase.create": {"owner", "manager"},
    "user.manage": {"owner"},
    "user.manage_staff": {"owner"},
    "user.read": {"owner", "manager"},
    "customer.link": {"owner", "manager"},
}


def can(
    database: Database, who: Person, org: uuid.UUID, branch: uuid.UUID | None, permission: str
) -> bool:
    with database.transaction(who.auth_user_id) as session:
        return bool(
            session.execute(
                text("SELECT salonos_private.has_permission(:o, :b, :p)"),
                {"o": org, "b": branch, "p": permission},
            ).scalar_one()
        )


def profile(
    admin: Connection, world: World, label: str, *addons: str, branch: uuid.UUID | None = None
) -> Person:
    person = _person(admin, label)
    at = branch or world.branch_a1
    _grant(admin, person, world.org_a, "staff", at)
    for addon in addons:
        _grant(admin, person, world.org_a, addon, at)
    admin.commit()
    return person


@pytest.fixture
def five(admin: Connection, world: World) -> dict[str, Person]:
    return {
        "owner": world.owner_a,
        "manager": world.manager_a1,
        "hr": profile(admin, world, "prof_hr", HR),
        "accountant": profile(admin, world, "prof_accountant", ACCOUNTANT),
        "staff": profile(admin, world, "prof_staff"),
    }


def test_the_database_permission_matrix_of_the_five_profiles_at_their_own_branch(
    database: Database, world: World, five: dict[str, Person]
) -> None:
    for permission, holders in MATRIX.items():
        for role in ROLES:
            expected = role in holders
            actual = can(database, five[role], world.org_a, world.branch_a1, permission)
            assert actual is expected, f"{role} / {permission}: expected {expected}"


def test_no_profile_but_the_owner_reaches_another_branch_or_the_whole_organization(
    database: Database, world: World, five: dict[str, Person]
) -> None:
    for role in ("manager", "hr", "accountant", "staff"):
        for permission in MATRIX:
            assert not can(database, five[role], world.org_a, world.branch_a2, permission), (
                role,
                permission,
            )
            assert not can(database, five[role], world.org_a, None, permission), (role, permission)
    assert can(database, five["owner"], world.org_a, world.branch_a2, "report.financial")


def test_hr_and_accountant_at_one_branch_get_nothing_at_the_other_even_with_the_staff_base_there(
    admin: Connection, database: Database, world: World
) -> None:
    hr = profile(admin, world, "prof_hr_a2", HR, branch=world.branch_a2)
    assert can(database, hr, world.org_a, world.branch_a2, "attendance.correct")
    assert not can(database, hr, world.org_a, world.branch_a1, "attendance.correct")
    # a Staff base at A1 plus an HR add-on at A2 is refused by the database: the add-on needs its base at ITS branch
    split = _person(admin, "prof_split")
    _grant(admin, split, world.org_a, "staff", world.branch_a1)
    admin.commit()
    with pytest.raises(DBAPIError, match="needs an active staff access"):
        run_as(
            database,
            world.owner_a,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a2,
            u=split.profile_id,
            r=HR,
        )


def test_hr_and_accountant_are_assigned_by_an_owner_only_and_never_organization_wide(
    admin: Connection,
    database: Database,
    world: World,
    cast: Cast,  # noqa: F811
) -> None:
    target = profile(admin, world, "prof_target")
    for actor in (cast.manager_a1, cast.delegate_a1):
        for addon in (HR, ACCOUNTANT):
            with pytest.raises(DBAPIError):
                run_as(
                    database,
                    actor,
                    grant_sql(),
                    o=world.org_a,
                    b=world.branch_a1,
                    u=target.profile_id,
                    r=addon,
                )
    with pytest.raises(DBAPIError, match="limited to one branch"):
        run_as(
            database, world.owner_a, grant_sql(), o=world.org_a, b=None, u=target.profile_id, r=HR
        )
    run_as(
        database,
        world.owner_a,
        grant_sql(),
        o=world.org_a,
        b=world.branch_a1,
        u=target.profile_id,
        r=HR,
    )
    run_as(
        database,
        world.owner_a,
        grant_sql(),
        o=world.org_a,
        b=world.branch_a1,
        u=target.profile_id,
        r=ACCOUNTANT,
    )
    assert can(database, target, world.org_a, world.branch_a1, "report.financial")
    assert can(database, target, world.org_a, world.branch_a1, "attendance.correct")


def test_suspending_or_revoking_the_staff_base_ends_hr_and_accountant_in_the_same_transaction(
    admin: Connection, database: Database, world: World
) -> None:
    both = profile(admin, world, "prof_both", HR, ACCOUNTANT)
    o, a1 = world.org_a, world.branch_a1
    assert can(database, both, o, a1, "report.financial") and can(
        database, both, o, a1, "attendance.correct"
    )
    base = membership_id(admin, both, o, "staff")
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        m=base,
    )
    assert not can(database, both, o, a1, "report.financial") and not can(
        database, both, o, a1, "attendance.correct"
    )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'active' WHERE id = :m",
        m=base,
    )
    assert can(database, both, o, a1, "report.financial") and can(
        database, both, o, a1, "attendance.correct"
    )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'revoked' WHERE id = :m",
        m=base,
    )
    assert not can(database, both, o, a1, "report.financial") and not can(
        database, both, o, a1, "attendance.correct"
    )
    statuses = {
        r[0]
        for r in admin.execute(
            text(
                "SELECT m.status FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id "
                "WHERE m.user_id = :u AND r.addon_base_role IS NOT NULL"
            ),
            {"u": both.profile_id},
        )
    }
    assert statuses == {"revoked"}


def test_the_legacy_accountant_is_untouched_and_not_offered_for_conversion(
    api: Api,
    cast: Cast,
    admin: Connection,
    world: World,  # noqa: F811
) -> None:
    legacy = admin.execute(
        text(
            "SELECT m.status FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id "
            "WHERE m.user_id = :u AND r.key = 'accountant'"
        ),
        {"u": cast.accountant.profile_id},
    ).scalar_one()
    assert legacy == "active"
    rows = {r["user_id"]: r for r in api.get(cast.owner, "/access/legacy").json()["rows"]}
    assert rows[str(cast.accountant.profile_id)]["convertible"] is False

    # the retired legacy bundle is exactly as before (17 permissions) and the new add-on is narrower than it
    def bundle(role: str) -> set[str]:
        return {
            r[0]
            for r in admin.execute(
                text(
                    "SELECT p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
                    "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = :k"
                ),
                {"k": role},
            )
        }

    legacy_permissions, addon = bundle("accountant"), bundle(ACCOUNTANT)
    # Stage 3 (2.1): the Accountant now also views operations in every branch: six read permissions were added
    assert (
        len(legacy_permissions) == 30
    )  # +cash.verify (Stage 6), +4 payroll/advance rights (Stage 7), +verify and pay expenses (Stage 8)
    assert addon <= legacy_permissions | bundle("staff")  # nothing beyond the old Accountant
    assert (
        legacy_permissions - addon - bundle("staff")
        == {
            "audit.read",  # the one deliberate difference, documented
            "cash.verify",  # Stage 6: the Accountant verifies the daily cash closing
            "payroll.approve",  # Stage 7 (2.1): the Accountant checks, finalizes and pays payroll, and pays advances
            "payroll.finalize",
            "payroll.pay",
            "advance.pay",
            "expense.verify",  # Stage 8 (2.1, F13): the Accountant verifies and pays expenses
            "expense.pay",
            "appointment.read",
            "attendance.read",
            "complaint.read",
            "leave.read",
            "review.read",
            "schedule.read",
        }
    )


def _status(api: Api, who: Person, path: str, **params: Any) -> int:
    return int(api.get(who, path, **params).status_code)


def test_what_hr_and_the_accountant_can_reach_through_the_api(
    api: Api,
    admin: Connection,
    world: World,
    five: dict[str, Person],  # noqa: F811
) -> None:
    hr, acc, staff = five["hr"], five["accountant"], five["staff"]
    a1, a2 = world.branch_a1, world.branch_a2
    # reports need each branch's time zone (a branch without one is excluded and listed, never guessed)
    admin.execute(
        text("UPDATE salonos.branches SET timezone = 'Asia/Kolkata' WHERE id IN (:a, :b)"),
        {"a": a1, "b": a2},
    )
    admin.commit()
    window = {"from": "2026-01-01", "to": "2026-12-31"}
    # HR: staff and people reports yes; money, billing, expenses, complaints, inventory, administration no
    assert _status(api, hr, "/reports/staff/performance", **window) == 200
    assert _status(api, hr, "/payroll/runs") == 200
    assert _status(api, hr, "/reports/financial/summary", **window) == 403
    assert _status(api, hr, "/reports/financial/receivables", **window) == 403
    assert _status(api, hr, "/reports/appointments/summary", **window) == 403
    assert _status(api, hr, "/expenses") == 403
    assert _status(api, hr, "/access/users") == 403
    assert _status(api, hr, "/access/addons") == 403
    assert _status(api, hr, f"/branches/{a1}/billing/summary") == 403
    assert _status(api, hr, "/reports/inventory/summary", **window) == 403
    # Accountant: financial reports, exports, payroll and expense records yes; staff performance, people data no
    assert _status(api, acc, "/reports/financial/summary", **window) == 200
    assert _status(api, acc, "/reports/financial/receivables", **window) == 200
    assert _status(api, acc, "/reports/financial/summary/export.csv", **window) in (200, 404)
    assert _status(api, acc, "/expenses") == 200
    assert _status(api, acc, "/payroll/runs") == 200
    assert _status(api, acc, "/reports/staff/performance", **window) == 403
    assert _status(api, acc, "/reports/appointments/summary", **window) == 403
    assert _status(api, acc, "/access/users") == 403
    assert _status(api, acc, "/access/addons") == 403
    assert _status(api, acc, f"/branches/{a1}/payroll/runs") in (403, 404, 405)
    # plain Staff: nothing of the above
    for path in (
        "/reports/financial/summary",
        "/reports/staff/performance",
        "/expenses",
        "/payroll/runs",
    ):
        assert _status(api, staff, path, **window) in (403, 404), path
    # the other branch is closed to both, even when they ask for it explicitly
    for who in (hr, acc):
        assert _status(api, who, "/reports/financial/summary", **window, branch_id=str(a2)) in (
            403,
            422,
        )
    assert _status(api, acc, "/reports/financial/summary", **window, branch_id=str(a2)) == 403
    # the Accountant's reports are scoped to the Accountant's own branch only
    scope = api.get(acc, "/reports/financial/summary", **window).json()["branches"]
    assert {b["id"] for b in scope} == {str(a1)}


def test_the_accountant_cannot_create_pay_refund_or_approve_anything(
    api: Api,
    world: World,
    five: dict[str, Person],  # noqa: F811
) -> None:
    acc, hr = five["accountant"], five["hr"]
    for who in (acc, hr):
        refund = api.client.post(
            api.url(f"/invoices/{uuid.uuid4()}/refunds"),
            headers={
                **__import__("tests.api_helpers", fromlist=["auth"]).auth(api.keys, who),
                "Idempotency-Key": uuid.uuid4().hex,
            },
            json={"method": "cash", "amount": "1.00", "reason": "must be refused"},
        )
        assert refund.status_code in (403, 404)
        assert api.post(who, f"/expenses/{uuid.uuid4()}/verify", {}).status_code in (403, 404, 422)
        assert api.post(
            who, "/expenses", {"category_id": str(uuid.uuid4()), "amount": "1.00"}
        ).status_code in (403, 404, 422)
