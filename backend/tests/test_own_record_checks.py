"""Own-record authorization (Role rework stage S-1, finding F-07).

`is_own_staff` / `is_own_customer` (and the customers_select own-row shortcut) must only recognise a person's own
staff or customer record while that person STILL holds an active, matching membership, in an active organization,
with an active profile. Revoking or suspending access must therefore end own-record access at the database layer too,
without breaking legitimate staff or customer self-service.

Everything runs through the restricted application role with a transaction-local identity (the real request path).
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text

from app.db.session import Database
from tests.api_helpers import add_custom_role
from tests.helpers import Person, World, _grant, _person

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")

PRIV = "salonos_private"


def _staff(
    admin: Connection, world: World, label: str, *, role: str = "staff"
) -> tuple[Person, uuid.UUID]:
    person = _person(admin, label)
    _grant(
        admin, person, world.org_a, role, None if role == "owner" else world.branch_a1
    )  # owner is organization-wide only
    staff_id = admin.execute(
        text(
            "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id) "
            "VALUES (:o, :n, :p) RETURNING id"
        ),
        {"o": world.org_a, "n": label, "p": person.profile_id},
    ).scalar_one()
    admin.commit()
    return person, staff_id


def _customer(admin: Connection, world: World, label: str) -> tuple[Person, uuid.UUID]:
    person = _person(admin, label)
    _grant(admin, person, world.org_a, "customer")
    customer_id = admin.execute(
        text(
            "INSERT INTO salonos.customers (organization_id, full_name, user_profile_id) "
            "VALUES (:o, :n, :p) RETURNING id"
        ),
        {"o": world.org_a, "n": label, "p": person.profile_id},
    ).scalar_one()
    admin.commit()
    return person, customer_id


def _as(database: Database, person: Person, sql: str, **params: Any) -> Any:
    with database.transaction(person.auth_user_id) as session:
        return session.execute(text(sql), params).scalar_one()


def _set(admin: Connection, sql: str, **params: Any) -> None:
    admin.execute(text(sql), params)
    admin.commit()


def _is_own_staff(database: Database, who: Person, world: World, staff_id: uuid.UUID) -> bool:
    return bool(
        _as(database, who, f"SELECT {PRIV}.is_own_staff(:o, :s)", o=world.org_a, s=staff_id)
    )


def _is_own_customer(database: Database, who: Person, world: World, customer_id: uuid.UUID) -> bool:
    return bool(
        _as(database, who, f"SELECT {PRIV}.is_own_customer(:o, :c)", o=world.org_a, c=customer_id)
    )


# --------------------------------------------------------------------------- staff


def test_active_staff_keeps_self_service(
    database: Database, admin: Connection, world: World
) -> None:
    person, staff_id = _staff(admin, world, "own_staff_ok")
    assert _is_own_staff(database, person, world, staff_id) is True
    # the real policy path: a staff member sees their own staff record
    assert _as(database, person, "SELECT count(*) FROM salonos.staff_members") == 1


@pytest.mark.parametrize("status", ["suspended", "revoked"])
def test_staff_loses_own_record_when_membership_is_not_active(
    database: Database, admin: Connection, world: World, status: str
) -> None:
    person, staff_id = _staff(admin, world, f"own_staff_{status}")
    _set(
        admin,
        "UPDATE salonos.memberships SET status = :s WHERE user_id = :u",
        s=status,
        u=person.profile_id,
    )
    assert _is_own_staff(database, person, world, staff_id) is False
    assert _as(database, person, "SELECT count(*) FROM salonos.staff_members") == 0


def test_staff_loses_own_record_when_profile_is_deactivated(
    database: Database, admin: Connection, world: World
) -> None:
    person, staff_id = _staff(admin, world, "own_staff_profile")
    _set(
        admin,
        "UPDATE salonos.user_profiles SET status = 'suspended' WHERE id = :u",
        u=person.profile_id,
    )
    assert _is_own_staff(database, person, world, staff_id) is False


def test_staff_loses_own_record_when_organization_is_suspended(
    database: Database, admin: Connection, world: World
) -> None:
    person, staff_id = _staff(admin, world, "own_staff_org")
    _set(
        admin, "UPDATE salonos.organizations SET status = 'suspended' WHERE id = :o", o=world.org_a
    )
    assert _is_own_staff(database, person, world, staff_id) is False


def test_staff_record_needs_a_membership_that_carries_staff_self_service(
    database: Database, admin: Connection, world: World
) -> None:
    """A login linked to a staff record but holding only an unrelated role (here: accountant) is not that staff member."""
    person, staff_id = _staff(admin, world, "own_staff_wrong_role", role="accountant")
    assert _is_own_staff(database, person, world, staff_id) is False


@pytest.mark.parametrize("role", ["branch_manager", "receptionist", "owner"])
def test_a_manager_receptionist_or_owner_who_is_also_a_stylist_keeps_staff_self_service(
    database: Database, admin: Connection, world: World, role: str
) -> None:
    """RR-01: the staff record is recognised through the permissions the membership carries (roles are data), so a
    person who is both a stylist and a manager does not need a second, separate `staff` membership."""
    person, staff_id = _staff(admin, world, f"own_staff_also_{role}", role=role)
    assert _is_own_staff(database, person, world, staff_id) is True


def test_a_custom_role_that_carries_a_staff_right_keeps_self_service(
    database: Database, admin: Connection, world: World
) -> None:
    """Roles are data: a role someone defines with a staff self-service right works exactly like the built-in one."""
    person = add_custom_role(
        admin, world, key="s1_senior_stylist", permissions=["attendance.punch", "branch.read"],
        branch=world.branch_a1, label="own_staff_custom",
    )  # fmt: skip
    staff_id = admin.execute(
        text(
            "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id) VALUES (:o, 'c', :p) RETURNING id"
        ),
        {"o": world.org_a, "p": person.profile_id},
    ).scalar_one()
    admin.commit()
    assert _is_own_staff(database, person, world, staff_id) is True
    _set(
        admin,
        "UPDATE salonos.memberships SET status = 'revoked' WHERE user_id = :u",
        u=person.profile_id,
    )
    assert _is_own_staff(database, person, world, staff_id) is False


def test_nobody_else_is_the_owner_of_a_staff_record(
    database: Database, admin: Connection, world: World
) -> None:
    _person_a, staff_a = _staff(admin, world, "own_staff_a")
    person_b, _staff_b = _staff(admin, world, "own_staff_b")
    assert _is_own_staff(database, person_b, world, staff_a) is False
    assert _is_own_staff(database, world.owner_a, world, staff_a) is False


# --------------------------------------------------------------------------- customers


def test_active_customer_keeps_self_service(
    database: Database, admin: Connection, world: World
) -> None:
    person, customer_id = _customer(admin, world, "own_cust_ok")
    assert _is_own_customer(database, person, world, customer_id) is True
    # the real policy path: a customer sees their own customer record
    assert _as(database, person, "SELECT count(*) FROM salonos.customers") == 1


@pytest.mark.parametrize("status", ["suspended", "revoked"])
def test_customer_loses_own_record_when_membership_is_not_active(
    database: Database, admin: Connection, world: World, status: str
) -> None:
    person, customer_id = _customer(admin, world, f"own_cust_{status}")
    _set(
        admin,
        "UPDATE salonos.memberships SET status = :s WHERE user_id = :u",
        s=status,
        u=person.profile_id,
    )
    assert _is_own_customer(database, person, world, customer_id) is False
    # the customers_select policy has its own inline own-row shortcut: it must follow the same rule
    assert _as(database, person, "SELECT count(*) FROM salonos.customers") == 0


def test_customer_loses_own_record_when_profile_is_deactivated(
    database: Database, admin: Connection, world: World
) -> None:
    person, customer_id = _customer(admin, world, "own_cust_profile")
    _set(
        admin,
        "UPDATE salonos.user_profiles SET status = 'suspended' WHERE id = :u",
        u=person.profile_id,
    )
    assert _is_own_customer(database, person, world, customer_id) is False
    assert _as(database, person, "SELECT count(*) FROM salonos.customers") == 0


def test_customer_loses_own_record_when_organization_is_suspended(
    database: Database, admin: Connection, world: World
) -> None:
    person, customer_id = _customer(admin, world, "own_cust_org")
    _set(
        admin, "UPDATE salonos.organizations SET status = 'suspended' WHERE id = :o", o=world.org_a
    )
    assert _is_own_customer(database, person, world, customer_id) is False


def test_customer_record_needs_a_matching_customer_membership(
    database: Database, admin: Connection, world: World
) -> None:
    """A login linked to a customer record but holding only an unrelated role is not acting as that customer."""
    person = _person(admin, "own_cust_wrong_role")
    _grant(admin, person, world.org_a, "branch_manager", world.branch_a1)
    customer_id = admin.execute(
        text(
            "INSERT INTO salonos.customers (organization_id, full_name, user_profile_id) "
            "VALUES (:o, 'x', :p) RETURNING id"
        ),
        {"o": world.org_a, "p": person.profile_id},
    ).scalar_one()
    admin.commit()
    assert _is_own_customer(database, person, world, customer_id) is False


def test_a_customer_cannot_see_another_customers_record(
    database: Database, admin: Connection, world: World
) -> None:
    person_a, customer_a = _customer(admin, world, "own_cust_a")
    _person_b, _customer_b = _customer(admin, world, "own_cust_b")
    assert _is_own_customer(database, person_a, world, customer_a) is True
    assert _as(database, person_a, "SELECT count(*) FROM salonos.customers") == 1  # only their own


def test_deactivated_customer_record_is_not_self_service(
    database: Database, admin: Connection, world: World
) -> None:
    person, customer_id = _customer(admin, world, "own_cust_inactive")
    _set(admin, "UPDATE salonos.customers SET status = 'inactive' WHERE id = :c", c=customer_id)
    assert _is_own_customer(database, person, world, customer_id) is False


# --------------------------------------------------------------------------- RR-01: API and database agree
STAFF_SELF_SERVICE = ("attendance.punch", "leave.request", "appointment.progress")
ALL_ROLES = ["owner", "branch_manager", "receptionist", "accountant", "staff", "customer"]


def _bundle(admin: Connection, role: str) -> tuple[set[str], bool]:
    permissions = {
        r[0]
        for r in admin.execute(
            text(
                "SELECT p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
                "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = :k"
            ),
            {"k": role},
        )
    }
    branch_ok = bool(
        admin.execute(
            text("SELECT allows_branch_scoped FROM salonos.roles WHERE key = :k"), {"k": role}
        ).scalar_one()
    )
    return permissions, branch_ok


@pytest.mark.parametrize("role", ALL_ROLES)
def test_database_own_staff_rule_equals_the_permission_rule_the_api_enforces(
    database: Database, admin: Connection, world: World, role: str
) -> None:
    """The API lets a login use staff self-service (punch, request leave, progress own appointments) only through the
    permissions attendance.punch / leave.request / appointment.progress. The database rule for 'my staff record'
    uses exactly those permissions, so the two layers cannot disagree for any current role (and roles are data)."""
    permissions, branch_ok = _bundle(admin, role)
    person = _person(admin, f"consistency_staff_{role}")
    _grant(admin, person, world.org_a, role, world.branch_a1 if branch_ok else None)
    staff_id = admin.execute(
        text(
            "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id) VALUES (:o, 'x', :p) RETURNING id"
        ),
        {"o": world.org_a, "p": person.profile_id},
    ).scalar_one()
    admin.commit()
    assert _is_own_staff(database, person, world, staff_id) is any(
        p in permissions for p in STAFF_SELF_SERVICE
    )


@pytest.mark.parametrize("role", ALL_ROLES)
def test_database_own_customer_rule_equals_the_permission_rule_the_api_enforces(
    database: Database, admin: Connection, world: World, role: str
) -> None:
    """Customer self-service in the portal needs appointment.request (every /portal route); the database rule for 'my
    customer record' is the same permission."""
    permissions, branch_ok = _bundle(admin, role)
    person = _person(admin, f"consistency_cust_{role}")
    _grant(admin, person, world.org_a, role, world.branch_a1 if branch_ok else None)
    customer_id = admin.execute(
        text(
            "INSERT INTO salonos.customers (organization_id, full_name, user_profile_id) VALUES (:o, 'x', :p) RETURNING id"
        ),
        {"o": world.org_a, "p": person.profile_id},
    ).scalar_one()
    admin.commit()
    assert _is_own_customer(database, person, world, customer_id) is (
        "appointment.request" in permissions
    )
