"""Let the migration/owner role SET ROLE to the restricted application role (PostgreSQL 16+ membership option).

Revision ID: 0021_app_role_set_option
Revises: 0020_branch_business_hours
Create Date: 2026-12-06

Why this exists. The API runs `SET LOCAL ROLE salonos_app` at the start of every request transaction (app/db/session.py),
which needs the connecting role to be a member of `salonos_app` WITH THE `SET` OPTION. Migration 0001 grants membership
only when `pg_has_role(current_user, 'salonos_app', 'MEMBER')` is false. On PostgreSQL 16+ with a role that is not a
superuser (Supabase's `postgres`), creating the role gives its creator an implicit membership with ADMIN OPTION but with
`SET` and `INHERIT` FALSE. `pg_has_role(..., 'MEMBER')` is true for that implicit membership, so 0001 skips its GRANT and
the role switch later fails with "permission denied to set role". A superuser (local and CI test databases) is
unaffected, which is why the test suite did not see it. Found on the first hosted migration (2026-11-26).

What it does. On PostgreSQL 16 or later, when the migrating role cannot SET ROLE to the app role, it grants that
membership explicitly `WITH SET TRUE`. Nothing else changes: no table, policy, privilege or data is touched. PostgreSQL
records the new membership row with the member role's default `INHERIT`; that only lets the owner use the app role's
privileges, which are a subset of what the owner already holds on these objects, and the app role itself stays NOINHERIT.
Idempotent: a role that already has the `SET` option (a superuser, or a database that was fixed by hand) is not touched.
On PostgreSQL before 16 the membership has no options, so migration 0001's own grant is already sufficient.

Downgrade is deliberately a no-op: the grant is a prerequisite of every earlier revision as well, and revoking it would
break the API on a database that is merely rolled back one step. Historical migrations are not modified.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0021_app_role_set_option"
down_revision: str | None = "0020_branch_business_hours"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"


def grant_set_option_sql(role: str = APP_ROLE) -> str:
    """The statement the migration runs. A function so the regression tests can run exactly this SQL for any role name."""
    return f"""
        DO $$
        BEGIN
            -- nested on purpose: the 'SET' privilege name does not exist before PostgreSQL 16, and SQL does not
            -- promise left-to-right evaluation of AND
            IF current_setting('server_version_num')::int >= 160000 THEN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                    IF NOT pg_has_role(current_user, '{role}', 'SET') THEN
                        EXECUTE format('GRANT %I TO %I WITH SET TRUE', '{role}', current_user);
                    END IF;
                END IF;
            END IF;
        END $$;
    """


def upgrade() -> None:
    op.execute(grant_set_option_sql())


def downgrade() -> None:
    # Intentionally empty, see the module docstring.
    pass
