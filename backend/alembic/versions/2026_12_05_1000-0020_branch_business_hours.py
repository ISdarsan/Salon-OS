"""Branch business hours (workflow A: configure business hours).

Revision ID: 0020_branch_business_hours
Revises: 0019_agent_proposal_execution
Create Date: 2026-12-05

One row per (branch, weekday, 0 = Monday ... 6 = Sunday): either open with `opens_at < closes_at` (local branch time, no
overnight span, one interval per day) or explicitly closed (both times NULL). A weekday with NO row means "not
configured", which is different from "closed". Hours are recorded configuration only: nothing in availability, booking or
billing reads them yet, because whether they should override staff schedules is an owner decision.

Reading follows `branch.read` at the branch; writing needs the organization-wide `branch.manage` (owners by default), exactly
like the branch timezone. There is no DELETE: a day is changed by updating it or marking it closed.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0020_branch_business_hours"
down_revision: str | None = "0019_agent_proposal_execution"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x("""
        CREATE TABLE salonos.branch_business_hours (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            weekday smallint NOT NULL,
            is_open boolean NOT NULL,
            opens_at time,
            closes_at time,
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_branch_business_hours PRIMARY KEY (id),
            CONSTRAINT uq_branch_business_hours_branch_weekday UNIQUE (branch_id, weekday),
            CONSTRAINT ck_branch_business_hours_weekday CHECK (weekday BETWEEN 0 AND 6),
            CONSTRAINT ck_branch_business_hours_times CHECK (
                (is_open AND opens_at IS NOT NULL AND closes_at IS NOT NULL AND opens_at < closes_at)
                OR (NOT is_open AND opens_at IS NULL AND closes_at IS NULL)),
            CONSTRAINT fk_branch_business_hours_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_branch_business_hours_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_branch_business_hours_updated_by_user_profiles FOREIGN KEY (updated_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x(
        "CREATE INDEX ix_branch_business_hours_organization_id "
        "ON salonos.branch_business_hours (organization_id)"
    )
    _x("ALTER TABLE salonos.branch_business_hours ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.branch_business_hours FORCE ROW LEVEL SECURITY")
    _x(f"""CREATE POLICY branch_business_hours_select ON salonos.branch_business_hours
           FOR SELECT TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, branch_id, 'branch.read'))""")
    _x(f"""CREATE POLICY branch_business_hours_insert ON salonos.branch_business_hours
           FOR INSERT TO {APP_ROLE}
           WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'branch.manage'))""")
    _x(f"""CREATE POLICY branch_business_hours_update ON salonos.branch_business_hours
           FOR UPDATE TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, NULL, 'branch.manage'))
           WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'branch.manage'))""")
    _x(f"GRANT SELECT, INSERT ON salonos.branch_business_hours TO {APP_ROLE}")
    _x(
        f"GRANT UPDATE (is_open, opens_at, closes_at, updated_by, updated_at) "
        f"ON salonos.branch_business_hours TO {APP_ROLE}"
    )
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON salonos.branch_business_hours FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)


def downgrade() -> None:
    _x("DROP TABLE IF EXISTS salonos.branch_business_hours")
