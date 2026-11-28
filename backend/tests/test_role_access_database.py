"""Role & access management at the database level (migration 0008), as the restricted application role.

Delegation (D-05/D-06), branch-aware Staff administration, Owner-only access history (D-12), retired roles (D-01) and
branch-limited customers with the minimal exact lookup (D-07). Synthetic data only.
"""

import contextlib
import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.access_helpers import (
    audit_rows,
    grant_sql,
    membership_id,
    new_person,
    person_with,
    run_as,
)
from tests.helpers import Person, World, _grant, _person

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")

DELEGATE = "delegate_staff_admin"


def delegate_manager(
    admin: Connection, world: World, branch: uuid.UUID, label: str = "delegate"
) -> Person:
    """A Manager at `branch` who also holds the Staff-administration delegation there (granted by the operator here;
    the API only lets an Owner do it)."""
    person = _person(admin, label)
    _grant(admin, person, world.org_a, "branch_manager", branch)
    _grant(admin, person, world.org_a, DELEGATE, branch)
    admin.commit()
    return person


def count(admin: Connection, sql: str, **params: Any) -> int:
    return int(admin.execute(text(sql), params).scalar_one())


# =========================================================================== delegated Staff administration
def test_a_delegate_can_add_staff_access_at_their_branch(
    database: Database, admin: Connection, world: World
) -> None:
    helper = delegate_manager(admin, world, world.branch_a1)
    target = new_person(admin, "rac_target")
    run_as(
        database,
        helper,
        grant_sql(),
        o=world.org_a,
        b=world.branch_a1,
        u=target.profile_id,
        r="staff",
    )
    assert (
        count(
            admin,
            "SELECT count(*) FROM salonos.memberships WHERE user_id = :u",
            u=target.profile_id,
        )
        == 1
    )


@pytest.mark.parametrize(
    ("role", "branch_key", "message"),
    [
        ("staff", "other", "row-level security|permission"),  # another branch
        ("branch_manager", "own", "only an owner|permission|row-level"),  # never Managers
        ("owner", "org", "only an owner|row-level|permission"),  # never Owners
        (DELEGATE, "own", "only an owner|row-level|permission"),  # never delegation
        ("staff", "org", "organization-wide|row-level|permission"),  # never organization-wide
    ],
)
def test_a_delegate_cannot_go_beyond_staff_at_their_own_branch(
    database: Database, admin: Connection, world: World, role: str, branch_key: str, message: str
) -> None:
    helper = delegate_manager(admin, world, world.branch_a1)
    target = new_person(admin, f"rac_beyond_{role}")
    branch = {"own": world.branch_a1, "other": world.branch_a2, "org": None}[branch_key]
    with pytest.raises(DBAPIError, match=message):
        run_as(database, helper, grant_sql(), o=world.org_a, b=branch, u=target.profile_id, r=role)
    assert (
        count(
            admin,
            "SELECT count(*) FROM salonos.memberships WHERE user_id = :u",
            u=target.profile_id,
        )
        == 0
    )


def test_a_manager_without_delegation_cannot_write_memberships(
    database: Database, admin: Connection, world: World
) -> None:
    target = new_person(admin, "rac_plain")
    with pytest.raises(DBAPIError):
        run_as(
            database,
            world.manager_a1,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a1,
            u=target.profile_id,
            r="staff",
        )


def test_only_an_owner_can_grant_the_delegation(
    database: Database, admin: Connection, world: World
) -> None:
    helper = delegate_manager(admin, world, world.branch_a1)
    other_manager = person_with(admin, world, "rac_other_mgr", "branch_manager", world.branch_a1)
    with pytest.raises(DBAPIError):
        run_as(
            database,
            helper,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a1,
            u=other_manager.profile_id,
            r=DELEGATE,
        )
    run_as(
        database,
        world.owner_a,
        grant_sql(),
        o=world.org_a,
        b=world.branch_a1,
        u=other_manager.profile_id,
        r=DELEGATE,
    )
    assert (
        count(
            admin,
            "SELECT count(*) FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id WHERE m.user_id = :u AND r.key = :k",
            u=other_manager.profile_id,
            k=DELEGATE,
        )
        == 1
    )


def test_a_delegate_can_suspend_staff_but_never_a_manager_or_owner(
    database: Database, admin: Connection, world: World
) -> None:
    helper = delegate_manager(admin, world, world.branch_a1)
    staff = person_with(admin, world, "rac_staff", "staff", world.branch_a1)
    other_manager = person_with(admin, world, "rac_mgr2", "branch_manager", world.branch_a1)
    staff_id = membership_id(admin, staff, world.org_a)
    manager_id = membership_id(admin, other_manager, world.org_a)
    owner_id = membership_id(admin, world.owner_a, world.org_a)
    run_as(
        database,
        helper,
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        m=staff_id,
    )
    assert (
        count(
            admin,
            "SELECT count(*) FROM salonos.memberships WHERE id = :m AND status = 'suspended'",
            m=staff_id,
        )
        == 1
    )
    for target in (manager_id, owner_id):
        result = None
        with contextlib.suppress(DBAPIError):
            result = run_as(
                database,
                helper,
                "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
                m=target,
            )
        assert result is None or result.rowcount == 0
        assert (
            count(
                admin,
                "SELECT count(*) FROM salonos.memberships WHERE id = :m AND status = 'active'",
                m=target,
            )
            == 1
        )


def test_a_delegate_at_one_branch_cannot_touch_another_branchs_staff(
    database: Database, admin: Connection, world: World
) -> None:
    helper = delegate_manager(admin, world, world.branch_a1)
    staff_a2 = person_with(admin, world, "rac_staff_a2", "staff", world.branch_a2)
    target = membership_id(admin, staff_a2, world.org_a)
    result = run_as(
        database,
        helper,
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        m=target,
    )
    assert result.rowcount == 0  # invisible and unwritable from branch A1


def test_a_multi_branch_manager_is_delegated_per_branch(
    database: Database, admin: Connection, world: World
) -> None:
    """D-08: one membership per branch; a delegation at A1 does not reach A2."""
    person = _person(admin, "rac_multi")
    for branch in (world.branch_a1, world.branch_a2):
        _grant(admin, person, world.org_a, "branch_manager", branch)
    _grant(admin, person, world.org_a, DELEGATE, world.branch_a1)
    admin.commit()
    ok, bad = new_person(admin, "rac_multi_ok"), new_person(admin, "rac_multi_bad")
    run_as(
        database, person, grant_sql(), o=world.org_a, b=world.branch_a1, u=ok.profile_id, r="staff"
    )
    with pytest.raises(DBAPIError):
        run_as(
            database,
            person,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a2,
            u=bad.profile_id,
            r="staff",
        )


def test_delegates_never_edit_their_own_access(
    database: Database, admin: Connection, world: World
) -> None:
    helper = delegate_manager(admin, world, world.branch_a1)
    with pytest.raises(DBAPIError):
        run_as(
            database,
            helper,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a1,
            u=helper.profile_id,
            r="staff",
        )


def test_a_revoked_or_suspended_delegation_stops_working(
    database: Database, admin: Connection, world: World
) -> None:
    helper = delegate_manager(admin, world, world.branch_a1)
    admin.execute(
        text(
            "UPDATE salonos.memberships SET status = 'suspended' WHERE user_id = :u AND role_id = (SELECT id FROM salonos.roles WHERE key = :k)"
        ),
        {"u": helper.profile_id, "k": DELEGATE},
    )
    admin.commit()
    target = new_person(admin, "rac_after_revoke")
    with pytest.raises(DBAPIError):
        run_as(
            database,
            helper,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a1,
            u=target.profile_id,
            r="staff",
        )


# =========================================================================== staff records (branch-aware)
def staff_sql() -> str:
    return "INSERT INTO salonos.staff_members (id, organization_id, full_name) VALUES (:i, :o, :n)"


def test_a_delegate_can_create_and_assign_staff_in_their_branch_only(
    database: Database, admin: Connection, world: World
) -> None:
    helper = delegate_manager(admin, world, world.branch_a1)
    staff_id = uuid.uuid4()
    with database.transaction(helper.auth_user_id) as session:
        session.execute(text(staff_sql()), {"i": staff_id, "o": world.org_a, "n": "Delegated Hire"})
        session.execute(
            text(
                "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)"
            ),
            {"o": world.org_a, "s": staff_id, "b": world.branch_a1},
        )
    assert (
        count(
            admin,
            "SELECT count(*) FROM salonos.staff_branch_assignments WHERE staff_id = :s",
            s=staff_id,
        )
        == 1
    )
    with pytest.raises(DBAPIError):  # not another branch
        run_as(
            database, helper,
            "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)",
            o=world.org_a, s=staff_id, b=world.branch_a2,
        )  # fmt: skip


def test_a_manager_without_delegation_cannot_create_or_edit_staff(
    database: Database, admin: Connection, world: World
) -> None:
    with pytest.raises(DBAPIError):
        run_as(database, world.manager_a1, staff_sql(), i=uuid.uuid4(), o=world.org_a, n="Nope")


def test_a_delegate_cannot_edit_staff_of_another_branch(
    database: Database, admin: Connection, world: World
) -> None:
    helper = delegate_manager(admin, world, world.branch_a1)
    theirs = admin.execute(
        text(
            "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, 'Mine') RETURNING id"
        ),
        {"o": world.org_a},
    ).scalar_one()
    other = admin.execute(
        text(
            "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, 'Theirs') RETURNING id"
        ),
        {"o": world.org_a},
    ).scalar_one()
    for staff_id, branch in ((theirs, world.branch_a1), (other, world.branch_a2)):
        admin.execute(
            text(
                "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)"
            ),
            {"o": world.org_a, "s": staff_id, "b": branch},
        )
    admin.commit()
    assert (
        run_as(
            database,
            helper,
            "UPDATE salonos.staff_members SET phone = '99999' WHERE id = :s",
            s=theirs,
        ).rowcount
        == 1
    )
    assert (
        run_as(
            database,
            helper,
            "UPDATE salonos.staff_members SET phone = '88888' WHERE id = :s",
            s=other,
        ).rowcount
        == 0
    )


# =========================================================================== D-12 access history is Owner-only
def test_access_history_rows_are_visible_to_the_owner_but_not_to_managers(
    database: Database, admin: Connection, world: World
) -> None:
    target = person_with(admin, world, "rac_hist", "staff", world.branch_a1)
    mid = membership_id(admin, target, world.org_a)

    def seen(who: Person) -> int:
        with database.transaction(who.auth_user_id) as s:
            return int(
                s.execute(
                    text(
                        "SELECT count(*) FROM salonos.audit_logs WHERE resource_id = :m AND action LIKE 'access.%'"
                    ),
                    {"m": str(mid)},
                ).scalar_one()
            )

    assert seen(world.owner_a) == 1
    assert seen(world.manager_a1) == 0
    delegate = delegate_manager(admin, world, world.branch_a1, "rac_hist_delegate")
    assert seen(delegate) == 0  # even a delegate: access history is for Owners
    assert audit_rows(admin, mid)  # the rows exist; they are simply hidden


def test_managers_still_see_operational_audit_of_their_branch(
    database: Database, admin: Connection, world: World
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.audit_logs (organization_id, branch_id, action, resource_type) VALUES (:o, :b, 'invoice.created', 'invoice')"
        ),
        {"o": world.org_a, "b": world.branch_a1},
    )
    admin.commit()
    with database.transaction(world.manager_a1.auth_user_id) as s:
        n = int(
            s.execute(
                text("SELECT count(*) FROM salonos.audit_logs WHERE action = 'invoice.created'")
            ).scalar_one()
        )
    assert n >= 1


# =========================================================================== D-01 retired roles
def test_the_role_flags_match_the_decisions(admin: Connection) -> None:
    flags = {
        r[0]: (r[1], r[2])
        for r in admin.execute(
            text("SELECT key, is_assignable, grantable_by_delegate FROM salonos.roles")
        )
    }
    assert flags["owner"] == (True, False) and flags["branch_manager"] == (True, False)
    assert flags["staff"] == (True, True) and flags[DELEGATE] == (True, False)
    assert flags["receptionist"][0] is False
    assert flags["accountant"][0] is True  # Stage 3: the Accountant is a current role again
    assert (
        admin.execute(
            text("SELECT name FROM salonos.roles WHERE key = 'branch_manager'")
        ).scalar_one()
        == "Manager"
    )  # D-03


# =========================================================================== D-07 branch-limited customers
def make_customer(
    admin: Connection,
    world: World,
    name: str,
    *,
    phone: str | None = None,
    email: str | None = None,
) -> uuid.UUID:
    return uuid.UUID(
        str(
            admin.execute(
                text(
                    "INSERT INTO salonos.customers (organization_id, full_name, phone, email) VALUES (:o, :n, :p, :e) RETURNING id"
                ),
                {"o": world.org_a, "n": name, "p": phone, "e": email},
            ).scalar_one()
        )
    )


def visible_customers(database: Database, who: Person) -> set[uuid.UUID]:
    with database.transaction(who.auth_user_id) as s:
        return {r[0] for r in s.execute(text("SELECT id FROM salonos.customers"))}


def test_a_manager_only_sees_customers_of_their_branches(
    database: Database, admin: Connection, world: World
) -> None:
    mine = make_customer(admin, world, "Asha Nair")
    theirs = make_customer(admin, world, "Ravi Menon")
    nobody = make_customer(admin, world, "Unlinked Person")
    for cust, branch in ((mine, world.branch_a1), (theirs, world.branch_a2)):
        admin.execute(
            text(
                "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) VALUES (:c, :b, :o)"
            ),
            {"c": cust, "b": branch, "o": world.org_a},
        )
    admin.commit()
    seen = visible_customers(database, world.manager_a1)
    assert mine in seen and theirs not in seen and nobody not in seen
    owner = visible_customers(database, world.owner_a)
    assert {mine, theirs, nobody} <= owner  # the Owner sees the whole organization


def test_a_customer_created_by_a_manager_is_visible_to_them(
    database: Database, admin: Connection, world: World
) -> None:
    cid = uuid.uuid4()
    with database.transaction(world.manager_a1.auth_user_id) as s:
        s.execute(
            text(
                "INSERT INTO salonos.customers (id, organization_id, full_name, created_by) VALUES (:i, :o, 'Walk In', :p)"
            ),
            {"i": cid, "o": world.org_a, "p": world.manager_a1.profile_id},
        )
    assert cid in visible_customers(database, world.manager_a1)
    # Stage 3 rule (2.1): the organization-wide Accountant views operational data, so sees the customer too
    assert cid in visible_customers(database, world.accountant_a_all)


def lookup(
    database: Database, who: Person, org: uuid.UUID, phone: str = "", email: str = ""
) -> list[Any]:
    with database.transaction(who.auth_user_id) as s:
        return list(
            s.execute(
                text(
                    "SELECT customer_id, display_name, phone_tail, in_my_branches FROM salonos_private.customer_lookup(:o, :p, :e)"
                ),
                {"o": org, "p": phone, "e": email},
            )
        )


def test_the_exact_lookup_finds_other_branch_customers_with_the_minimum_only(
    database: Database, admin: Connection, world: World
) -> None:
    other = make_customer(
        admin, world, "Meera Krishnan Pillai", phone="+91 98765 43210", email="Meera@Example.test"
    )
    admin.execute(
        text("UPDATE salonos.customers SET notes = 'allergic to dye' WHERE id = :c"), {"c": other}
    )
    admin.execute(
        text(
            "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) VALUES (:c, :b, :o)"
        ),
        {"c": other, "b": world.branch_a2, "o": world.org_a},
    )
    admin.commit()
    assert other not in visible_customers(
        database, world.manager_a1
    )  # the directory is branch-limited ...
    by_phone = lookup(database, world.manager_a1, world.org_a, phone="919876543210")
    by_mail = lookup(database, world.manager_a1, world.org_a, email="  meera@example.test ")
    for rows in (by_phone, by_mail):
        assert [r[0] for r in rows] == [other]
        assert rows[0][1] == "Meera P."  # first name + last initial only
        assert rows[0][2] == "210"  # last three digits only
        assert rows[0][3] is False  # not in this manager's branches yet
    assert len(by_phone[0]) == 4  # nothing else (no notes, email, id of history, money)


def test_the_lookup_is_exact_and_needs_the_right_to_book(
    database: Database, admin: Connection, world: World
) -> None:
    make_customer(admin, world, "Exact Person", phone="9876500000", email="exact@example.test")
    admin.commit()
    assert (
        lookup(database, world.manager_a1, world.org_a, phone="98765") == []
    )  # too short / partial
    assert lookup(database, world.manager_a1, world.org_a, phone="987650000") == []  # not exact
    assert lookup(database, world.manager_a1, world.org_a, email="exact@example") == []
    for blocked in (
        world.staff_a1,
        world.customer_a,
        world.accountant_a_all,
        world.no_access,
        world.owner_b,
    ):
        assert (
            lookup(database, blocked, world.org_a, phone="9876500000") == []
        )  # nothing for people who cannot book
    assert len(lookup(database, world.owner_a, world.org_a, phone="9876500000")) == 1


def test_a_link_makes_the_customer_visible_to_that_branch(
    database: Database, admin: Connection, world: World
) -> None:
    other = make_customer(admin, world, "Link Me", phone="9123400000")
    admin.commit()
    assert other not in visible_customers(database, world.manager_a1)
    run_as(
        database, world.manager_a1,
        "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id, created_by) VALUES (:c, :b, :o, :p)",
        c=other, b=world.branch_a1, o=world.org_a, p=world.manager_a1.profile_id,
    )  # fmt: skip
    assert other in visible_customers(database, world.manager_a1)
    with pytest.raises(
        DBAPIError
    ):  # not for a branch you cannot book at, and never as somebody else
        run_as(
            database, world.manager_a1,
            "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id, created_by) VALUES (:c, :b, :o, :p)",
            c=other, b=world.branch_a2, o=world.org_a, p=world.manager_a1.profile_id,
        )  # fmt: skip


def test_customers_of_another_organization_are_never_visible_or_findable(
    database: Database, admin: Connection, world: World
) -> None:
    foreign = admin.execute(
        text(
            "INSERT INTO salonos.customers (organization_id, full_name, phone) VALUES (:o, 'Foreign', '9000011111') RETURNING id"
        ),
        {"o": world.org_b},
    ).scalar_one()
    admin.commit()
    assert foreign not in visible_customers(database, world.owner_a)
    assert lookup(database, world.owner_a, world.org_a, phone="9000011111") == []
    assert (
        lookup(database, world.owner_a, world.org_b, phone="9000011111") == []
    )  # not even naming the other organization


# =========================================================================== profile lookup for access assignment
def test_profile_lookup_is_for_user_administrators_only(
    database: Database, admin: Connection, world: World
) -> None:
    person = new_person(admin, "rac_find")
    email = admin.execute(
        text("SELECT email FROM salonos.user_profiles WHERE id = :p"), {"p": person.profile_id}
    ).scalar_one()

    def find(who: Person) -> list[Any]:
        with database.transaction(who.auth_user_id) as s:
            return list(
                s.execute(
                    text("SELECT profile_id FROM salonos_private.find_profile_by_email(:o, :e)"),
                    {"o": world.org_a, "e": email.upper()},
                )
            )

    assert len(find(world.owner_a)) == 1
    assert len(find(delegate_manager(admin, world, world.branch_a1, "rac_find_delegate"))) == 1
    for blocked in (
        world.manager_a1,
        world.staff_a1,
        world.customer_a,
        world.accountant_a_all,
        world.owner_b,
        world.no_access,
    ):
        assert find(blocked) == []
