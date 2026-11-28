"""Branch closures (holidays and one-off closures) and the branch readiness facts function (Stage 2, master prompt 3.1).

Revision ID: 0022_branch_readiness
Revises: 0021_app_role_set_option
Create Date: 2026-12-07

Additive only. Nothing existing is changed or removed:
* `salonos.branch_closures`: a date range on which a branch is closed (holiday or one-off closure) with a reason. Forced
  RLS like `branch_business_hours`: read with `branch.read` at the branch, written with organization-wide `branch.manage`.
  The application role may INSERT and may only change the status columns (a closure is cancelled, never deleted).
* `salonos_private.branch_readiness_facts(org, branch)`: facts the readiness check needs but a branch manager cannot
  read through RLS (active branch managers, bookable staff, whether a GST rate is configured).
* `salonos_private.branch_hours_for_booking` and `branch_closures_for_booking`: the weekly hours and active closures a
  booking is checked against, readable by any organization member (a customer cannot read the tables).
All three are SECURITY DEFINER with a pinned search_path and return nothing to a caller outside the organization.

The retired branch price/availability override table is NOT touched here (rows are kept and reported).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022_branch_readiness"
down_revision: str | None = "0021_app_role_set_option"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"
FN = f"{PRIV}.branch_readiness_facts(uuid, uuid)"
FN_HOURS = f"{PRIV}.branch_hours_for_booking(uuid, uuid)"
FN_CLOSURES = f"{PRIV}.branch_closures_for_booking(uuid, uuid, date, date)"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x("""
        CREATE TABLE salonos.branch_closures (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            starts_on date NOT NULL,
            ends_on date NOT NULL,
            kind text NOT NULL,
            reason text NOT NULL,
            status text NOT NULL DEFAULT 'active',
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            cancelled_by uuid,
            cancelled_at timestamptz,
            CONSTRAINT pk_branch_closures PRIMARY KEY (id),
            CONSTRAINT ck_branch_closures_kind CHECK (kind IN ('holiday', 'closure')),
            CONSTRAINT ck_branch_closures_status CHECK (status IN ('active', 'cancelled')),
            CONSTRAINT ck_branch_closures_dates CHECK (starts_on <= ends_on),
            CONSTRAINT ck_branch_closures_reason CHECK (length(btrim(reason)) >= 3),
            CONSTRAINT fk_branch_closures_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_branch_closures_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_branch_closures_created_by_user_profiles FOREIGN KEY (created_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT,
            CONSTRAINT fk_branch_closures_cancelled_by_user_profiles FOREIGN KEY (cancelled_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x("CREATE INDEX ix_branch_closures_organization_id ON salonos.branch_closures (organization_id)")
    _x(
        "CREATE INDEX ix_branch_closures_branch_dates ON salonos.branch_closures "
        "(branch_id, starts_on, ends_on) WHERE status = 'active'"
    )
    _x("ALTER TABLE salonos.branch_closures ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.branch_closures FORCE ROW LEVEL SECURITY")
    _x(f"""CREATE POLICY branch_closures_select ON salonos.branch_closures
           FOR SELECT TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, branch_id, 'branch.read'))""")
    _x(f"""CREATE POLICY branch_closures_insert ON salonos.branch_closures
           FOR INSERT TO {APP_ROLE}
           WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'branch.manage'))""")
    _x(f"""CREATE POLICY branch_closures_update ON salonos.branch_closures
           FOR UPDATE TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, NULL, 'branch.manage'))
           WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'branch.manage'))""")
    _x(f"GRANT SELECT, INSERT ON salonos.branch_closures TO {APP_ROLE}")
    _x(
        f"GRANT UPDATE (status, cancelled_by, cancelled_at) "
        f"ON salonos.branch_closures TO {APP_ROLE}"
    )
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON salonos.branch_closures FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.branch_readiness_facts(p_org uuid, p_branch uuid)
        RETURNS TABLE (active_managers integer, bookable_staff integer, tax_configured boolean)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT
                (SELECT count(DISTINCT m.user_id)::integer
                   FROM salonos.memberships m
                   JOIN salonos.roles r ON r.id = m.role_id
                   JOIN salonos.user_profiles up ON up.id = m.user_id
                  WHERE m.organization_id = p_org AND m.branch_id = p_branch AND m.status = 'active'
                    AND r.key = 'branch_manager' AND up.status = 'active'),
                (SELECT count(DISTINCT s.id)::integer
                   FROM salonos.staff_members s
                   JOIN salonos.staff_branch_assignments a
                     ON a.staff_id = s.id AND a.organization_id = s.organization_id
                  WHERE s.organization_id = p_org AND s.status = 'active'
                    AND a.branch_id = p_branch AND a.status = 'active'
                    AND EXISTS (SELECT 1 FROM salonos.staff_schedules sc
                                 WHERE sc.organization_id = p_org AND sc.staff_id = s.id
                                   AND sc.branch_id = p_branch AND sc.status = 'active')),
                EXISTS (SELECT 1 FROM salonos.branch_tax_settings t
                         WHERE t.organization_id = p_org AND t.branch_id = p_branch
                           AND t.tax_rate_percent IS NOT NULL)
            WHERE {PRIV}.is_org_member(p_org)
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.branch_hours_for_booking(p_org uuid, p_branch uuid)
        RETURNS TABLE (weekday smallint, is_open boolean, opens_at time, closes_at time)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT h.weekday, h.is_open, h.opens_at, h.closes_at
              FROM salonos.branch_business_hours h
             WHERE h.organization_id = p_org AND h.branch_id = p_branch AND {PRIV}.is_org_member(p_org)
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.branch_closures_for_booking(p_org uuid, p_branch uuid, p_from date, p_to date)
        RETURNS TABLE (starts_on date, ends_on date, kind text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT c.starts_on, c.ends_on, c.kind
              FROM salonos.branch_closures c
             WHERE c.organization_id = p_org AND c.branch_id = p_branch AND c.status = 'active'
               AND c.starts_on <= p_to AND c.ends_on >= p_from AND {PRIV}.is_org_member(p_org)
        $$
    """)
    for fn in (FN, FN_HOURS, FN_CLOSURES):
        _x(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC")
        _x(f"GRANT EXECUTE ON FUNCTION {fn} TO {APP_ROLE}")


def downgrade() -> None:
    for fn in (FN_CLOSURES, FN_HOURS, FN):
        _x(f"DROP FUNCTION IF EXISTS {fn}")
    _x("DROP TABLE IF EXISTS salonos.branch_closures")
