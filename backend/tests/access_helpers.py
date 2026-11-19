"""Helpers for the membership guard / audit tests (Role rework stage S-1). Synthetic data only."""

import uuid
from typing import Any

from sqlalchemy import Connection, text

from app.db.session import Database
from tests.helpers import Person, World, _grant, _person

SELF_SERVICE = ("appointment.request", "attendance.punch", "leave.request", "privacy.request")

# Test-only roles, defined as pure data (the application cannot create roles; the operator/migrations do).
USER_ADMIN = "s1_user_admin"  # may manage memberships but holds almost nothing else
STAFF_ADMIN = "s1_staff_admin"  # user admin + exactly the staff bundle (minus self-service rights)
OWNER_CLONE = "s1_owner_clone"  # every owner permission, but NOT the owner role


def ensure_role(admin: Connection, key: str, permissions: list[str]) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.roles (key, name, allows_org_wide, allows_branch_scoped) "
            "VALUES (:k, :k, true, true) ON CONFLICT (key) DO NOTHING"
        ),
        {"k": key},
    )
    for permission in permissions:
        admin.execute(
            text(
                "INSERT INTO salonos.role_permissions (role_id, permission_id) "
                "SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p WHERE r.key = :k AND p.key = :p "
                "ON CONFLICT DO NOTHING"
            ),
            {"k": key, "p": permission},
        )


def role_permissions(admin: Connection, role: str) -> list[str]:
    return [
        r[0]
        for r in admin.execute(
            text(
                "SELECT p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
                "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = :k ORDER BY p.key"
            ),
            {"k": role},
        )
    ]


def ensure_test_roles(admin: Connection) -> None:
    ensure_role(admin, USER_ADMIN, ["user.manage", "user.read", "branch.read", "organization.read"])
    staff = [p for p in role_permissions(admin, "staff") if p not in SELF_SERVICE]
    ensure_role(admin, STAFF_ADMIN, ["user.manage", "user.read", *staff])
    ensure_role(admin, OWNER_CLONE, role_permissions(admin, "owner"))
    admin.commit()


def person_with(
    admin: Connection, world: World, label: str, role: str, branch: uuid.UUID | None = None
) -> Person:
    person = _person(admin, label)
    _grant(admin, person, world.org_a, role, branch)
    admin.commit()
    return person


def new_person(admin: Connection, label: str) -> Person:
    person = _person(admin, label)
    admin.commit()
    return person


def membership_id(
    admin: Connection, person: Person, org: uuid.UUID, role: str | None = None
) -> uuid.UUID:
    sql = "SELECT m.id FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id WHERE m.user_id = :u AND m.organization_id = :o"
    params: dict[str, Any] = {"u": person.profile_id, "o": org}
    if role:
        sql += " AND r.key = :r"
        params["r"] = role
    return uuid.UUID(str(admin.execute(text(sql), params).scalar_one()))


def grant_sql() -> str:
    return (
        "INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id) "
        "SELECT :o, :b, :u, id FROM salonos.roles WHERE key = :r"
    )


def run_as(database: Database, who: Person, sql: str, **params: Any) -> Any:
    """Execute one statement as the restricted application role with `who`'s identity; commits on success."""
    with database.transaction(who.auth_user_id) as session:
        return session.execute(text(sql), params)


def audit_rows(
    admin: Connection, resource_id: uuid.UUID | str | None = None, **where: Any
) -> list[Any]:
    sql = (
        "SELECT action, actor_user_id, organization_id, branch_id, resource_type, resource_id, metadata "
        "FROM salonos.audit_logs WHERE action LIKE 'access.%'"
    )
    params: dict[str, Any] = {}
    if resource_id is not None:
        sql += " AND resource_id = :rid"
        params["rid"] = str(resource_id)
    sql += " ORDER BY occurred_at, action"
    return list(admin.execute(text(sql), params).fetchall())
