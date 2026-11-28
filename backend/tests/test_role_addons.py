"""Technical permission add-ons (migration 0014): database rules, the Owner-only API, the reception use case, the discount
and refund limits for Managers and Staff, and the staged Manager reporting rollout. Synthetic data only.

The business has exactly three internal roles (Owner, Manager, Staff). Reception duties are Staff plus a branch-scoped
add-on; an add-on needs an active base membership at the SAME branch, is never organization-wide, is assigned by an
Owner only and ends with its base membership, all enforced by the database.
"""

import contextlib
import uuid
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.session import Database
from app.services import manager_report_rollout as rollout
from tests.access_helpers import audit_rows, grant_sql, membership_id, new_person, run_as
from tests.api_helpers import Api
from tests.finance_helpers import Fin
from tests.helpers import Person, World, _grant, _person, legacy_holders, seed_world
from tests.phase4_helpers import P4
from tests.phase6_helpers import P6, configure_tax, inv_body, issue, line, pay, post_with_key
from tests.test_access_api import Cast, api, cast  # noqa: F401  (fixtures)
from tests.test_phase4_migration import _config, scratch_url  # noqa: F401

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")

STAFF = "staff"
MANAGER = "branch_manager"
BILLING = "addon_billing_desk"
BOOKING = "addon_booking_desk"
REPORTS = "addon_financial_reports"
DELEGATE = "delegate_staff_admin"
REPORT_PERMISSIONS = {"report.financial", "report.export", "cash.reconcile", "inventory.report"}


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


def status_of(admin: Connection, person: Person, role: str) -> tuple[str, bool]:
    row = admin.execute(
        text(
            "SELECT m.status, m.suspended_by_parent FROM salonos.memberships m "
            "JOIN salonos.roles r ON r.id = m.role_id WHERE m.user_id = :u AND r.key = :r"
        ),
        {"u": person.profile_id, "r": role},
    ).one()
    return str(row[0]), bool(row[1])


def desk_person(admin: Connection, world: World, label: str, *addons: str) -> Person:
    person = _person(admin, label)
    _grant(admin, person, world.org_a, STAFF, world.branch_a1)
    for addon in addons:
        _grant(admin, person, world.org_a, addon, world.branch_a1)
    admin.commit()
    return person


def set_status(database: Database, actor: Person, membership: uuid.UUID, status: str) -> None:
    run_as(
        database,
        actor,
        "UPDATE salonos.memberships SET status = :s WHERE id = :m",
        s=status,
        m=membership,
    )


# =========================================================================== database rules
def test_an_add_on_gives_exactly_its_permissions_at_its_own_branch_only(
    database: Database, admin: Connection, world: World
) -> None:
    desk = desk_person(admin, world, "desk_exact", BILLING, BOOKING)
    o, a1, a2 = world.org_a, world.branch_a1, world.branch_a2
    for permission in (
        "invoice.create",
        "payment.record",
        "refund.approve",
        "appointment.confirm",
        "customer.link",
    ):
        assert can(database, desk, o, a1, permission), permission
        assert not can(database, desk, o, a2, permission), permission  # another branch: nothing
        assert not can(database, desk, o, None, permission)  # never organization-wide
    for forbidden in (
        "payroll.read",
        "payroll.generate",
        "expense.read",
        "expense.create",
        "advance.approve",
        "report.financial",
        "report.export",
        "cash.reconcile",
        "discount.override",
        "refund.override",
        "invoice.price_override",
        "invoice.cancel",
        "user.manage",
        "user.manage_staff",
    ):
        assert not can(database, desk, o, a1, forbidden), forbidden
    # and a plain Staff member without the add-ons holds none of the desk permissions
    plain = desk_person(admin, world, "desk_plain")
    assert not can(database, plain, o, a1, "invoice.create")


def test_an_add_on_needs_an_active_base_at_the_same_branch_and_is_never_organization_wide(
    database: Database, admin: Connection, world: World
) -> None:
    o, a1, a2 = world.org_a, world.branch_a1, world.branch_a2
    owner = world.owner_a
    nobase = new_person(admin, "addon_nobase")
    with pytest.raises(DBAPIError, match="needs an active staff access"):
        run_as(database, owner, grant_sql(), o=o, b=a1, u=nobase.profile_id, r=BILLING)
    wrong_branch = new_person(admin, "addon_wrong_branch")
    _grant(admin, wrong_branch, o, STAFF, a2)
    admin.commit()
    with pytest.raises(DBAPIError, match="needs an active staff access"):
        run_as(database, owner, grant_sql(), o=o, b=a1, u=wrong_branch.profile_id, r=BILLING)
    manager = new_person(admin, "addon_manager_base")
    _grant(admin, manager, o, MANAGER, a1)
    admin.commit()
    with pytest.raises(
        DBAPIError, match="needs an active staff access"
    ):  # billing desk needs STAFF, not Manager
        run_as(database, owner, grant_sql(), o=o, b=a1, u=manager.profile_id, r=BILLING)
    with pytest.raises(
        DBAPIError, match="needs an active branch_manager access"
    ):  # reports need a Manager
        run_as(database, owner, grant_sql(), o=o, b=a1, u=nobase.profile_id, r=REPORTS)
    staff = desk_person(admin, world, "addon_org_wide")
    with pytest.raises(DBAPIError, match="limited to one branch"):
        run_as(database, owner, grant_sql(), o=o, b=None, u=staff.profile_id, r=BILLING)
    # the valid grants work
    run_as(database, owner, grant_sql(), o=o, b=a1, u=staff.profile_id, r=BILLING)
    run_as(database, owner, grant_sql(), o=o, b=a1, u=manager.profile_id, r=REPORTS)
    assert status_of(admin, staff, BILLING) == ("active", False)


def test_only_an_owner_can_assign_an_add_on_not_a_manager_nor_a_delegate(
    database: Database,
    admin: Connection,
    world: World,
    cast: Cast,  # noqa: F811
) -> None:
    o, a1 = world.org_a, world.branch_a1
    target = desk_person(admin, world, "addon_target")
    for actor in (cast.manager_a1, cast.delegate_a1):
        with pytest.raises(DBAPIError):
            run_as(database, actor, grant_sql(), o=o, b=a1, u=target.profile_id, r=BILLING)
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id "
                "WHERE m.user_id = :u AND r.key = :r"
            ),
            {"u": target.profile_id, "r": BILLING},
        ).scalar_one()
        == 0
    )


def test_an_add_on_follows_its_base_membership_in_the_same_transaction(
    database: Database, admin: Connection, world: World
) -> None:
    owner = world.owner_a
    desk = desk_person(admin, world, "addon_life", BILLING, BOOKING)
    base = membership_id(admin, desk, world.org_a, STAFF)
    set_status(database, owner, base, "suspended")
    assert status_of(admin, desk, BILLING) == ("suspended", True)
    assert status_of(admin, desk, BOOKING) == ("suspended", True)
    assert not can(
        database, desk, world.org_a, world.branch_a1, "invoice.create"
    )  # nothing left to authorize it
    set_status(database, owner, base, "active")
    assert status_of(admin, desk, BILLING) == ("active", False)
    assert status_of(admin, desk, BOOKING) == ("active", False)
    # an add-on the Owner suspended on its own does NOT come back with the base
    booking = membership_id(admin, desk, world.org_a, BOOKING)
    set_status(database, owner, booking, "suspended")
    set_status(database, owner, base, "suspended")
    set_status(database, owner, base, "active")
    assert status_of(admin, desk, BOOKING) == ("suspended", False)
    assert status_of(admin, desk, BILLING) == ("active", False)
    # revoking the base ends the add-ons for good
    set_status(database, owner, base, "revoked")
    assert status_of(admin, desk, BILLING)[0] == "revoked"
    assert status_of(admin, desk, BOOKING)[0] == "revoked"
    with pytest.raises(
        DBAPIError, match="needs an active staff access"
    ):  # and they cannot be switched back on
        set_status(database, owner, membership_id(admin, desk, world.org_a, BILLING), "active")


def test_a_delegate_who_suspends_staff_also_suspends_the_add_ons_but_cannot_touch_one_directly(
    database: Database,
    admin: Connection,
    world: World,
    cast: Cast,  # noqa: F811
) -> None:
    delegate = cast.delegate_a1
    desk = desk_person(admin, world, "addon_delegate_target", BILLING)
    base = membership_id(admin, desk, world.org_a, STAFF)
    addon = membership_id(admin, desk, world.org_a, BILLING)
    # directly: a delegate neither sees nor may change an add-on (row-level security hides it, the guard would refuse it)
    with contextlib.suppress(DBAPIError):
        set_status(database, delegate, addon, "suspended")
    assert status_of(admin, desk, BILLING) == ("active", False)
    set_status(
        database, delegate, base, "suspended"
    )  # the Staff membership: allowed, and the add-on follows
    assert status_of(admin, desk, STAFF)[0] == "suspended"
    assert status_of(admin, desk, BILLING) == ("suspended", True)
    set_status(database, delegate, base, "active")
    assert status_of(admin, desk, BILLING) == ("active", False)


def test_an_add_on_cannot_be_moved_or_forged(
    database: Database, admin: Connection, world: World
) -> None:
    owner = world.owner_a
    desk = desk_person(admin, world, "addon_move", BILLING)
    addon = membership_id(admin, desk, world.org_a, BILLING)
    other = desk_person(admin, world, "addon_move_other")
    with pytest.raises(DBAPIError, match="cannot be moved"):
        run_as(
            database,
            owner,
            "UPDATE salonos.memberships SET branch_id = :b WHERE id = :m",
            b=world.branch_a2,
            m=addon,
        )
    with pytest.raises(DBAPIError, match="cannot be moved"):
        run_as(
            database,
            owner,
            "UPDATE salonos.memberships SET role_id = (SELECT id FROM salonos.roles WHERE key = :r) WHERE id = :m",
            r=BOOKING,
            m=addon,
        )
    with pytest.raises(DBAPIError):
        run_as(
            database,
            owner,
            "UPDATE salonos.memberships SET user_id = :u WHERE id = :m",
            u=other.profile_id,
            m=addon,
        )
    # an ordinary membership cannot be turned into an add-on either
    staff_membership = membership_id(admin, other, world.org_a, STAFF)
    with pytest.raises(DBAPIError, match="cannot be moved"):
        run_as(
            database,
            owner,
            "UPDATE salonos.memberships SET role_id = (SELECT id FROM salonos.roles WHERE key = :r) WHERE id = :m",
            r=BILLING,
            m=staff_membership,
        )


def test_every_add_on_change_is_in_the_immutable_access_audit(
    database: Database, admin: Connection, world: World
) -> None:
    desk = desk_person(admin, world, "addon_audit", BILLING)
    base = membership_id(admin, desk, world.org_a, STAFF)
    addon = membership_id(admin, desk, world.org_a, BILLING)
    set_status(database, world.owner_a, base, "suspended")  # the cascade is audited too
    rows = audit_rows(admin, addon)
    assert rows, "the add-on grant and its cascaded suspension must be audited"
    actions = {r[0] for r in rows}
    assert any(a.startswith("access.") for a in actions)
    after = [r[6].get("status_after") for r in rows]
    assert "suspended" in after


# =========================================================================== the Owner-only API
def test_the_add_ons_are_not_business_roles_and_cannot_be_assigned_as_roles(
    api: Api,  # noqa: F811
    world: World,
    cast: Cast,  # noqa: F811
) -> None:
    roles = api.get(cast.owner, "/access/roles").json()
    keys = {r["key"] for r in roles}
    assert not keys & {BILLING, BOOKING, REPORTS, "addon_hr", "addon_accountant"}
    assert {"owner", "branch_manager", "staff"} <= keys
    # the three business roles are the only ASSIGNABLE ones (retired and technical roles are shown for information)
    assignable = {r["key"] for r in roles if r["assignable"] and r["kind"] == "business"}
    # (other tests of the shared database create ad-hoc custom roles as data; only the product roles are checked)
    assert {"owner", "branch_manager", "staff"} <= assignable
    assert not assignable & {
        "front_desk",
        "receptionist",
        "delegate_staff_admin",
        "customer",
    }
    assert next(r for r in roles if r["key"] == "front_desk")["assignable"] is False
    refused = api.post(
        cast.owner,
        "/access/memberships",
        {
            "user_id": str(cast.staff_a1.profile_id),
            "role_key": BILLING,
            "branch_ids": [str(world.branch_a1)],
        },
    )
    assert refused.status_code == 422


def test_the_owner_lists_grants_and_revokes_add_ons_and_nobody_else_can(
    api: Api,  # noqa: F811
    admin: Connection,
    world: World,
    cast: Cast,  # noqa: F811
) -> None:
    listed = api.get(cast.owner, "/access/addons")
    assert listed.status_code == 200
    by_key = {a["key"]: a for a in listed.json()}
    assert set(by_key) == {BILLING, BOOKING, REPORTS, "addon_hr", "addon_accountant"}
    assert set(by_key[REPORTS]["permissions"]) == REPORT_PERMISSIONS
    assert by_key[REPORTS]["base_role_key"] == MANAGER and by_key[BILLING]["base_role_key"] == STAFF
    body = {
        "user_id": str(cast.staff_a1.profile_id),
        "branch_id": str(world.branch_a1),
        "addon_key": BILLING,
    }
    for actor in (
        cast.manager_a1,
        cast.delegate_a1,
        cast.staff_a1,
        cast.accountant,
        cast.reception,
        cast.customer,
    ):
        assert api.get(actor, "/access/addons").status_code == 403
        assert api.post(actor, "/access/addons", body).status_code == 403
        assert api.post(actor, "/access/addons/revoke", body).status_code == 403
    created = api.post(cast.owner, "/access/addons", body)
    assert created.status_code == 201 and len(created.json()["changed"]) == 1
    again = api.post(cast.owner, "/access/addons", body)
    assert (
        again.status_code == 201
        and again.json()["changed"] == []
        and again.json()["message"] == "Already granted."
    )
    users = api.get(cast.owner, "/access/users").json()["items"]
    me = next(u for u in users if u["profile_id"] == str(cast.staff_a1.profile_id))
    assert {m["kind"] for m in me["memberships"]} == {"business", "addon"}
    # a person without the base membership at that branch is refused, with a clear message
    nobase = api.post(cast.owner, "/access/addons", {**body, "branch_id": str(world.branch_a2)})
    assert nobase.status_code == 422 and "active Staff" in nobase.json()["error"]["message"]
    revoked = api.post(cast.owner, "/access/addons/revoke", body)
    assert revoked.status_code == 200 and len(revoked.json()["changed"]) == 1
    assert status_of(admin, cast.staff_a1, BILLING)[0] == "revoked"
    # the Owner cannot grant an add-on to themselves
    own = {**body, "user_id": str(cast.owner.profile_id)}
    assert api.post(cast.owner, "/access/addons", own).status_code == 403
    # a Manager-only add-on cannot go to a Staff member
    wrong = api.post(cast.owner, "/access/addons", {**body, "addon_key": REPORTS})
    assert wrong.status_code == 422


# =========================================================================== the reception use case (Staff + add-on)
def test_reception_staff_bill_within_limits_but_reach_no_payroll_salary_expense_report_or_other_branch(
    api6: Api, world: World, p4: P4, p6: P6, fin: Fin, admin: Connection
) -> None:
    http = api6
    configure_tax(http, world)
    http.put(
        world.owner_a,
        f"/finance/settings/branches/{world.branch_a1}",
        {"discount_limit_percent": "10.00"},
    )
    desk = fin.front_desk  # Staff + addon_billing_desk at A1
    body = inv_body(
        p4.customer,
        [line(p6.short, discount_percent="10", discount_reason="regular")],
        [pay("cash", "1350.00")],
    )
    created = issue(http, desk, world.branch_a1, body)
    assert created.status_code == 201, created.text  # the permitted billing function works
    # nothing financial beyond billing: every forced call is refused
    for path in (
        "/payroll/runs",
        "/expenses",
        "/advances",
        "/reports/financial/summary",
        "/reports/financial/receivables",
        "/reports/financial/profitability",
        "/access/users",
        "/access/addons",
    ):
        assert http.get(desk, path).status_code in (403, 404), path
    export = http.get(
        desk, "/reports/financial.summary/export.csv"
    )  # report export is a separate permission
    assert export.status_code in (403, 404)
    # another branch: no billing at all
    other = issue(
        http,
        desk,
        world.branch_a2,
        inv_body(p4.customer, [line(p6.short)], [pay("cash", "1500.00")]),
        expect=None,
    )
    assert other.status_code == 403


# =========================================================================== limits apply to Managers and Staff
def test_discount_limits_bind_managers_and_desk_staff_but_not_the_owner(
    api6: Api, world: World, p4: P4, p6: P6, fin: Fin
) -> None:
    http = api6
    configure_tax(http, world)
    http.put(
        world.owner_a,
        f"/finance/settings/branches/{world.branch_a1}",
        {"discount_limit_percent": "10.00"},
    )
    above = inv_body(
        p4.customer,
        [line(p6.short, discount_percent="20", discount_reason="goodwill")],
        [pay("cash", "1200.00")],
    )
    within = inv_body(
        p4.customer,
        [line(p6.short, discount_percent="10", discount_reason="goodwill")],
        [pay("cash", "1350.00")],
    )
    for who in (world.manager_a1, fin.front_desk):
        refused = issue(http, who, world.branch_a1, above, expect=None)
        assert refused.status_code in (403, 422), (who, refused.text)
        assert "discount_limit_exceeded" in refused.text
        assert issue(http, who, world.branch_a1, within).status_code == 201
    assert (
        issue(http, world.owner_a, world.branch_a1, above).status_code == 201
    )  # the Owner keeps the override


def test_without_a_configured_limit_non_owners_cannot_discount_or_refund(
    api6: Api, world: World, p4: P4, p6: P6, fin: Fin
) -> None:
    http = api6
    configure_tax(http, world)
    some = inv_body(
        p4.customer,
        [line(p6.short, discount_percent="5", discount_reason="goodwill")],
        [pay("cash", "1425.00")],
    )
    for who in (world.manager_a1, fin.front_desk):
        refused = issue(http, who, world.branch_a1, some, expect=None)
        assert (
            refused.status_code in (403, 422) and "discount_limit_not_configured" in refused.text
        ), who
    assert issue(http, world.owner_a, world.branch_a1, some).status_code == 201
    invoice = issue(
        http,
        world.owner_a,
        world.branch_a1,
        inv_body(p4.customer, [line(p6.short)], [pay("cash", "1500.00")]),
    ).json()
    path = f"/invoices/{invoice['id']}/refunds"
    request: dict[str, Any] = {"method": "cash", "amount": "100.00", "reason": "no limit set"}
    for who in (world.manager_a1, fin.front_desk):
        blocked = post_with_key(http, who, path, request)
        assert blocked.status_code == 403 and "refund_limit_not_configured" in blocked.text, who
    assert post_with_key(http, world.owner_a, path, request).status_code == 201


def test_refund_limits_bind_managers_and_desk_staff_but_not_the_owner(
    api6: Api, world: World, p4: P4, p6: P6, fin: Fin
) -> None:
    http = api6
    configure_tax(http, world)
    http.put(
        world.owner_a,
        f"/finance/settings/branches/{world.branch_a1}",
        {"refund_limit_amount": "50.00"},
    )
    invoice = issue(
        http,
        world.owner_a,
        world.branch_a1,
        inv_body(p4.customer, [line(p6.short)], [pay("cash", "1500.00")]),
    ).json()
    path = f"/invoices/{invoice['id']}/refunds"
    big = {"method": "cash", "amount": "200.00", "reason": "above the limit"}
    for who in (world.manager_a1, fin.front_desk):
        refused = post_with_key(http, who, path, big)
        assert refused.status_code == 403 and "refund_limit_exceeded" in refused.text, who
    small = {"method": "cash", "amount": "50.00", "reason": "within the limit"}
    assert post_with_key(http, world.manager_a1, path, small).status_code == 201
    assert post_with_key(http, world.owner_a, path, big).status_code == 201


def test_the_manager_bundle_no_longer_holds_any_override_and_the_owner_still_does(
    admin: Connection,
) -> None:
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

    overrides = {"discount.override", "refund.override", "invoice.price_override"}
    assert not overrides & bundle(MANAGER)
    assert overrides <= bundle("owner")
    assert not any(p.endswith(".override") or p == "invoice.price_override" for p in bundle(STAFF))


# =========================================================================== the staged Manager reporting rollout
@pytest.fixture
def lab(scratch_url: str) -> Any:  # noqa: F811
    """A migrated scratch database with one synthetic world, so the GLOBAL rollout step is tested in isolation."""
    command.upgrade(_config(scratch_url), "head")
    engine = create_engine(scratch_url)
    database = Database(scratch_url, app_role="salonos_app", pool_size=2, max_overflow=2)
    with engine.begin() as connection:
        world = seed_world(connection)
        managers = []
        with legacy_holders(connection):  # older-data shape: several managers at one branch
            for label, branches in (
                ("lab_mgr_one", [world.branch_a1]),
                ("lab_mgr_both", [world.branch_a1, world.branch_a2]),
            ):
                person = _person(connection, label)
                for branch in branches:
                    _grant(connection, person, world.org_a, MANAGER, branch)
                managers.append(person)
    yield engine, database, world, managers
    database.dispose()
    engine.dispose()


def test_the_manager_reports_removal_is_refused_until_every_manager_holds_the_add_on_then_applies_and_restores(
    lab: Any,
) -> None:
    engine, database, world, (one, both) = lab
    o, a1, a2 = world.org_a, world.branch_a1, world.branch_a2

    def reports_ok(person: Person, branch: uuid.UUID) -> bool:
        return can(database, person, o, branch, "report.financial") and can(
            database, person, o, branch, "report.export"
        )

    # step 1 changes nothing: every Manager still has the four reporting permissions
    assert reports_ok(one, a1) and reports_ok(both, a2)
    with Session(engine) as session:
        state = rollout.dry_run(session, o)
    assert state.bundle_still_has_reports and not state.ready
    assert state.missing >= 3  # one at A1, both at A1 and A2 (the seeded Manager of A1 counts too)
    assert all(set(r.would_lose) == REPORT_PERMISSIONS for r in state.rows if not r.has_addon)
    # the explicit apply step refuses and changes nothing
    with (
        Session(engine) as session,
        session.begin(),
        pytest.raises(Exception, match="do not hold the financial reports add-on"),
    ):
        rollout.apply_removal(session)
    assert reports_ok(one, a1)
    # the Owner grants the add-on branch by branch (through the guarded path); a half-granted rollout still refuses
    owner = world.owner_a
    for person, branch in ((one, a1), (both, a1), (world.manager_a1, a1)):
        run_as(database, owner, grant_sql(), o=o, b=branch, u=person.profile_id, r=REPORTS)
    with (
        Session(engine) as session,
        session.begin(),
        pytest.raises(Exception, match="do not hold the financial reports add-on"),
    ):
        rollout.apply_removal(session)  # `both` still lacks it at A2
    run_as(database, owner, grant_sql(), o=o, b=a2, u=both.profile_id, r=REPORTS)
    with Session(engine) as session:
        assert rollout.dry_run(session, o).ready
    # step 2: the explicit operator apply
    with Session(engine) as session, session.begin():
        assert rollout.apply_removal(session) == 4
    # with the add-on: reports work AT THAT BRANCH only; the other grants of the Manager role are untouched
    assert reports_ok(one, a1) and not reports_ok(one, a2)
    assert reports_ok(both, a1) and reports_ok(both, a2)
    assert can(
        database, both, o, a1, "invoice.create"
    )  # unrelated Manager permissions are untouched
    assert not can(
        database, both, o, a1, "payroll.read"
    )  # the Manager has no payroll rights (C4 fixes, D-055)
    assert not can(database, both, o, None, "report.financial")  # never organization-wide
    # a Manager WITHOUT the add-on is now refused (a Manager created later, or one whose add-on was revoked)
    late = None
    with engine.begin() as connection:
        late = _person(connection, "lab_late_manager")
        with legacy_holders(connection):  # older-data shape: a second Manager at the branch
            _grant(connection, late, o, MANAGER, a1)
    assert not reports_ok(late, a1) and not can(database, late, o, a1, "cash.reconcile")
    assert can(database, late, o, a1, "report.operations")  # non-financial reports are not affected
    # revoking the add-on takes the reports away again, the Owner is never affected
    run_as(
        database,
        owner,
        "UPDATE salonos.memberships SET status = 'revoked' WHERE user_id = :u AND role_id = "
        "(SELECT id FROM salonos.roles WHERE key = :r)",
        u=one.profile_id,
        r=REPORTS,
    )
    assert not reports_ok(one, a1)
    assert can(database, owner, o, None, "report.financial")
    # the rollback restores the bundle exactly
    with Session(engine) as session, session.begin():
        assert rollout.restore(session) == 4
        assert rollout.restore(session) == 0  # idempotent
    assert reports_ok(late, a1)
    with engine.connect() as connection:
        actions = {
            r[0]
            for r in connection.execute(
                text(
                    "SELECT action FROM salonos.audit_logs WHERE action LIKE 'access.manager_reports_%'"
                )
            )
        }
    assert actions == {"access.manager_reports_removed", "access.manager_reports_restored"}
