"""Who can say who did what: actor identity and audit integrity (Role rework stage S-1 final review).

Three clearly separated layers, each tested as the RESTRICTED application role:

  A. What PostgreSQL itself prevents (privileges, DDL, trigger-function calls, immutable audit rows).
  B. What the S-1 triggers prevent (forged `access.*` rows by any route, writing memberships with no identity, a
     caller supplying the actor of an audit row).
  C. What depends on the backend honestly setting the transaction-local identity after JWT verification. The restricted
     role CAN choose that setting, so the database does NOT independently verify who a caller is. Section C asserts that
     limitation as it is today (it is the documented known limitation 4 in SECURITY_ARCHITECTURE.md), so that any
     future hardening has to update these tests consciously.
"""

import uuid

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.access_helpers import audit_rows, ensure_test_roles, membership_id, person_with, run_as
from tests.helpers import World, affected_rows

FORGE = (
    "INSERT INTO salonos.audit_logs (actor_user_id, organization_id, action, resource_type, resource_id) "
    "VALUES (:a, :o, 'access.granted', 'membership', :r)"
)


@pytest.fixture(autouse=True)
def _roles(admin: Connection) -> None:
    ensure_test_roles(admin)


def forged_rows(admin: Connection, marker: str) -> int:
    return int(
        admin.execute(
            text("SELECT count(*) FROM salonos.audit_logs WHERE resource_id = :r"), {"r": marker}
        ).scalar_one()
    )


# =========================================================================== A. what PostgreSQL prevents
def test_a_the_restricted_role_cannot_create_triggers_or_functions_on_protected_objects(
    database: Database, world: World
) -> None:
    for statement in (
        "CREATE TRIGGER x AFTER INSERT ON salonos.memberships FOR EACH ROW EXECUTE FUNCTION salonos_private.audit_membership_change()",
        "CREATE TRIGGER x BEFORE INSERT ON salonos.audit_logs FOR EACH ROW EXECUTE FUNCTION salonos_private.guard_access_audit_insert()",
        "CREATE FUNCTION salonos_private.evil() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "DROP TRIGGER trg_memberships_guard ON salonos.memberships",
        "ALTER TABLE salonos.memberships DISABLE TRIGGER trg_memberships_guard",
        "ALTER TABLE salonos.memberships DISABLE TRIGGER ALL",
    ):
        with pytest.raises(DBAPIError):
            run_as(database, world.owner_a, statement)


def test_a_trigger_functions_cannot_be_called_directly(database: Database, world: World) -> None:
    for function in (
        "audit_membership_change",
        "guard_membership_change",
        "guard_access_audit_insert",
    ):
        with pytest.raises(DBAPIError):
            run_as(database, world.owner_a, f"SELECT salonos_private.{function}()")


def test_a_audit_rows_are_immutable_for_everyone(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.manager_a1, world.org_a)
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        m=mid,
    )
    for statement in (
        "UPDATE salonos.audit_logs SET actor_user_id = NULL",
        "DELETE FROM salonos.audit_logs",
        "TRUNCATE salonos.audit_logs",
    ):
        with pytest.raises(DBAPIError):
            run_as(database, world.owner_a, statement)
        with pytest.raises(DBAPIError):
            admin.execute(text(statement))
        admin.rollback()
    assert any(row[0] == "access.suspended" for row in audit_rows(admin, mid))


def test_a_claiming_to_be_another_actor_in_a_direct_audit_insert_is_refused(
    database: Database, admin: Connection, world: World
) -> None:
    marker = f"claim-{uuid.uuid4().hex}"
    with pytest.raises(DBAPIError):
        run_as(
            database, world.owner_a, FORGE, a=world.manager_a1.profile_id, o=world.org_a, r=marker
        )
    assert forged_rows(admin, marker) == 0


# =========================================================================== B. what the S-1 triggers prevent
def test_b_direct_insert_of_an_access_row_is_refused_even_as_yourself(
    database: Database, admin: Connection, world: World
) -> None:
    marker = f"direct-{uuid.uuid4().hex}"
    with pytest.raises(DBAPIError, match="written by the database only"):
        run_as(database, world.owner_a, FORGE, a=world.owner_a.profile_id, o=world.org_a, r=marker)
    assert forged_rows(admin, marker) == 0


@pytest.mark.parametrize("definer", [False, True])
def test_b_a_caller_created_temporary_trigger_cannot_forge_an_access_row(
    database: Database, admin: Connection, world: World, definer: bool
) -> None:
    """The restricted role may create TEMP objects. A trigger it creates runs its INSERT as the restricted role, so
    the guard (which looks at the role executing the INSERT, not at trigger nesting) still refuses."""
    marker = f"temp-{uuid.uuid4().hex}"
    security = "SECURITY DEFINER" if definer else ""
    with (
        pytest.raises(DBAPIError, match="written by the database only"),
        database.transaction(world.owner_a.auth_user_id) as session,
    ):
        session.execute(text("CREATE TEMP TABLE probe_t (x int)"))
        session.execute(
            text(
                f"CREATE FUNCTION pg_temp.forge() RETURNS trigger LANGUAGE plpgsql {security} AS $$ BEGIN "
                f"INSERT INTO salonos.audit_logs (actor_user_id, organization_id, action, resource_type, resource_id) "
                f"VALUES ('{world.owner_a.profile_id}', '{world.org_a}', 'access.granted', 'membership', '{marker}'); "
                f"RETURN NEW; END $$"
            )
        )
        session.execute(
            text(
                "CREATE TRIGGER forge AFTER INSERT ON pg_temp.probe_t FOR EACH ROW EXECUTE FUNCTION pg_temp.forge()"
            )
        )
        session.execute(text("INSERT INTO probe_t VALUES (1)"))
    assert forged_rows(admin, marker) == 0


def test_b_an_access_row_cannot_be_forged_with_no_identity_either(
    database: Database, admin: Connection, world: World
) -> None:
    marker = f"blank-{uuid.uuid4().hex}"
    with pytest.raises(DBAPIError), database.transaction(None) as session:
        session.execute(text(FORGE), {"a": world.owner_a.profile_id, "o": world.org_a, "r": marker})
    assert forged_rows(admin, marker) == 0


def test_b_the_actor_of_a_membership_audit_row_is_computed_by_the_database(
    database: Database, admin: Connection, world: World
) -> None:
    """There is no way to pass an actor into the membership audit row: it is whoever the identity setting names at the
    moment of the change, and the PostgreSQL login that made the change is recorded next to it."""
    mid = membership_id(admin, world.manager_a1, world.org_a)
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        m=mid,
    )
    row = [r for r in audit_rows(admin, mid) if r[0] == "access.suspended"][0]
    assert row[1] == world.owner_a.profile_id
    assert (
        row[6]["via"] == "application" and row[6]["db_user"]
    )  # the verified connection login is recorded too


def test_b_operator_changes_have_no_actor_and_record_the_database_login(
    admin: Connection, world: World
) -> None:
    helper = person_with(admin, world, "s1_ident_operator", "staff", world.branch_a1)
    row = [
        r
        for r in audit_rows(admin, membership_id(admin, helper, world.org_a))
        if r[0] == "access.granted"
    ][0]
    assert row[1] is None  # an operator has no application identity ...
    assert (
        row[6]["via"] == "operator" and row[6]["db_user"]
    )  # ... but the PostgreSQL login that did it is on the record


# =========================================================================== C. depends on the backend being honest
def test_c_known_limitation_the_restricted_role_can_choose_its_own_identity_setting(
    database: Database, admin: Connection, world: World
) -> None:
    """KNOWN LIMITATION (SECURITY_ARCHITECTURE.md, limitation 4). The identity the database uses is a transaction-local
    setting that the backend sets after verifying the JWT. PostgreSQL does not stop the restricted role from changing
    it, so the database does NOT verify identity independently: code (or SQL injection) running inside a request
    could act as another profile, and the audit row would then name that profile. The S-1 guards assume an honest
    backend. If identity is ever bound cryptographically, this test must be rewritten to expect refusal."""
    mid = membership_id(admin, world.manager_a1, world.org_a)
    with database.transaction(
        world.staff_a1.auth_user_id
    ) as session:  # the request is authenticated as STAFF
        session.execute(
            text("SELECT set_config('app.auth_user_id', :o, true)"),
            {"o": str(world.owner_a.auth_user_id)},
        )
        changed = affected_rows(
            session.execute(
                text("UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m"),
                {"m": mid},
            )
        )
    assert changed == 1  # the staff session acted with the owner's authority
    row = [r for r in audit_rows(admin, mid) if r[0] == "access.suspended"][0]
    assert (
        row[1] == world.owner_a.profile_id
    )  # and the audit row names the owner, not the staff member


def test_c_impersonation_only_ever_grants_the_impersonated_persons_own_authority(
    database: Database, admin: Connection, world: World
) -> None:
    """What the limitation does NOT allow: acting as somebody without authority gains nothing, and the S-1 guards
    still bind the impersonated identity (self-edit, last owner, ceiling)."""
    with database.transaction(world.owner_a.auth_user_id) as session:
        session.execute(
            text("SELECT set_config('app.auth_user_id', :s, true)"),
            {"s": str(world.staff_a1.auth_user_id)},
        )
        assert (
            affected_rows(
                session.execute(
                    text(
                        "UPDATE salonos.memberships SET status = 'suspended' WHERE organization_id = :o"
                    ),
                    {"o": world.org_a},
                )
            )
            == 0
        )
    owner_mid = membership_id(admin, world.owner_a, world.org_a)
    with (
        pytest.raises(DBAPIError, match="cannot change your own access"),
        database.transaction(world.staff_a1.auth_user_id) as session,
    ):
        session.execute(
            text("SELECT set_config('app.auth_user_id', :o, true)"),
            {"o": str(world.owner_a.auth_user_id)},
        )
        session.execute(
            text("UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m"),
            {"m": owner_mid},
        )
