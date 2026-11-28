"""Role model (Stage 3, master prompt section 2): HR and Accountant roles, single holders, one branch per staff member,
permission switches.

Revision ID: 0023_role_model
Revises: 0022_branch_readiness
Create Date: 2026-12-08

Additive. Nothing existing is rewritten and no membership is changed:
* Labels only: `owner` is shown as "Admin" (`branch_manager` is already "Manager"). Role keys are reused (no churn).
* New role `hr` (organization-wide only, standalone). The retired `accountant` role is assignable again (the service assigns it organization-wide only). Both can view operational data in all branches. The add-on roles `addon_hr` / `addon_accountant` stay for the
  accounts that hold them today; the dry-run report (`GET /access/role-mapping`) lists what would map where.
* `salonos_private.enforce_single_holder` (trigger on memberships): at most one active organization-wide `hr` and one
  active organization-wide `accountant` per organization (older branch-scoped accountant rows are legacy, see the dry run) and one active `branch_manager` per branch. It checks only rows being written, so existing rows are
  never touched; conflicts already present are reported by the dry run.
* `uq_staff_one_active_branch`: one active branch per staff member. The migration refuses (changing nothing) if a staff
  member already has several active branches; resolve those first, as an Admin transfer.
* `salonos.role_permission_switches`: per organization, the Admin switches a permission on or off for a role. Never
  delegable permissions cannot be switched on, `owner` cannot be switched, and a trigger enforces both. The
  permission functions read `salonos_private.effective_permissions(org)` (role bundle plus switches).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0023_role_model"
down_revision: str | None = "0022_branch_readiness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"

# View permissions every organization-wide HR / Accountant holds by default (master prompt 2.1).
VIEW_ALL = [
    "branch.read",
    "catalogue.read",
    "appointment.read",
    "schedule.read",
    "attendance.read",
    "leave.read",
    "staff.read",
    "invoice.read",
    "inventory.read",
    "expense.read",
    "complaint.read",
    "review.read",
    "notification.read",
    "organization.read",
    "mapping.read",
]
HR_EXTRA = [
    "attendance.correct",
    "leave.approve",
    "advance.read",
    "payroll.read",
    "payroll.generate",
    "payroll.review",
    "report.staff",
    "staff.contact.read",
]
ACCOUNTANT_EXTRA = [
    "cash.reconcile",
    "advance.read",
    "payroll.read",
    "report.financial",
    "report.export",
    "inventory.report",
    "product.read",
]
# Never delegable (master prompt 2.1): nobody can have these switched on.
NEVER_DELEGABLE = [
    "user.manage",
    "user.manage_staff",
    "organization.manage",
    "branch.manage",
    "catalogue.manage",
    "billing.configure",
    "invoice.price_override",
]
SWITCHABLE_ROLES = ["hr", "accountant", "branch_manager", "staff"]


def _x(sql: str) -> None:
    op.execute(sql)


def _in(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


# ---- original function bodies (exactly as created in 0001, 0002 and 0003) for the downgrade
ORIGINAL_HAS_PERMISSION = """
    CREATE OR REPLACE FUNCTION salonos_private.has_permission(p_org uuid, p_branch uuid, p_permission text)
    RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
        SELECT EXISTS (
            SELECT 1
            FROM salonos.memberships m
            JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
            JOIN salonos.organizations o ON o.id = m.organization_id AND o.status = 'active'
            JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
            JOIN salonos.permissions p ON p.id = rp.permission_id
            WHERE up.auth_user_id = salonos_private.auth_user_id()
              AND m.status = 'active'
              AND m.organization_id = p_org
              AND p.key = p_permission
              AND (
                    (p_branch IS NULL AND m.branch_id IS NULL)
                 OR (p_branch IS NOT NULL AND (m.branch_id IS NULL OR m.branch_id = p_branch))
              )
        )
    $$
"""
ORIGINAL_ANYWHERE = """
    CREATE OR REPLACE FUNCTION salonos_private.has_permission_anywhere(p_org uuid, p_permission text) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
        SELECT EXISTS (
            SELECT 1
            FROM salonos.memberships m
            JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
            JOIN salonos.organizations o ON o.id = m.organization_id AND o.status = 'active'
            JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
            JOIN salonos.permissions p ON p.id = rp.permission_id
            WHERE up.auth_user_id = salonos_private.auth_user_id()
              AND m.status = 'active' AND m.organization_id = p_org AND p.key = p_permission
        )
    $$
"""
ORIGINAL_WITH_PERMISSION = f"""
    CREATE OR REPLACE FUNCTION {PRIV}.profiles_with_permission(p_org uuid, p_branch uuid, p_permission text) RETURNS SETOF uuid
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
        SELECT DISTINCT m.user_id
        FROM salonos.memberships m
        JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
        JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
        JOIN salonos.permissions p ON p.id = rp.permission_id
        WHERE salonos_private.is_org_member(p_org) AND m.organization_id = p_org AND m.status = 'active'
          AND p.key = p_permission AND (m.branch_id IS NULL OR m.branch_id = p_branch)
    $$
"""
ORIGINAL_FOR_STAFF = f"""
    CREATE OR REPLACE FUNCTION {PRIV}.profiles_for_staff_permission(p_org uuid, p_staff uuid, p_permission text) RETURNS SETOF uuid
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
        SELECT DISTINCT m.user_id
        FROM salonos.memberships m
        JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
        JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
        JOIN salonos.permissions p ON p.id = rp.permission_id
        WHERE salonos_private.is_org_member(p_org) AND m.organization_id = p_org AND m.status = 'active'
          AND p.key = p_permission
          AND (m.branch_id IS NULL OR EXISTS (
                SELECT 1 FROM salonos.staff_branch_assignments a
                WHERE a.organization_id = p_org AND a.staff_id = p_staff AND a.status = 'active'
                  AND a.branch_id = m.branch_id))
    $$
"""
ORIGINALS = (
    ORIGINAL_HAS_PERMISSION,
    ORIGINAL_ANYWHERE,
    ORIGINAL_WITH_PERMISSION,
    ORIGINAL_FOR_STAFF,
)

SIGNATURES = (
    f"{PRIV}.has_permission(uuid, uuid, text)",
    f"{PRIV}.has_permission_anywhere(uuid, text)",
    f"{PRIV}.profiles_with_permission(uuid, uuid, text)",
    f"{PRIV}.profiles_for_staff_permission(uuid, uuid, text)",
)


_ALLOWED = """(
                EXISTS (SELECT 1 FROM salonos.role_permissions rp
                          JOIN salonos.permissions p ON p.id = rp.permission_id
                         WHERE rp.role_id = m.role_id AND p.key = p_permission
                           AND NOT EXISTS (SELECT 1 FROM salonos.role_permission_switches s
                                            WHERE s.organization_id = m.organization_id AND s.role_id = rp.role_id
                                              AND s.permission_id = rp.permission_id AND NOT s.enabled))
                OR EXISTS (SELECT 1 FROM salonos.role_permission_switches s
                             JOIN salonos.permissions p ON p.id = s.permission_id
                            WHERE s.organization_id = m.organization_id AND s.role_id = m.role_id
                              AND p.key = p_permission AND s.enabled)
              )"""

INLINE_HAS_PERMISSION = f"""
    CREATE OR REPLACE FUNCTION salonos_private.has_permission(p_org uuid, p_branch uuid, p_permission text)
    RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
        SELECT EXISTS (
            SELECT 1
            FROM salonos.memberships m
            JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
            JOIN salonos.organizations o ON o.id = m.organization_id AND o.status = 'active'
            WHERE up.auth_user_id = salonos_private.auth_user_id()
              AND m.status = 'active'
              AND m.organization_id = p_org
              AND {_ALLOWED}
              AND (
                    (p_branch IS NULL AND m.branch_id IS NULL)
                 OR (p_branch IS NOT NULL AND (m.branch_id IS NULL OR m.branch_id = p_branch))
              )
        )
    $$
"""
INLINE_ANYWHERE = f"""
    CREATE OR REPLACE FUNCTION salonos_private.has_permission_anywhere(p_org uuid, p_permission text) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
        SELECT EXISTS (
            SELECT 1
            FROM salonos.memberships m
            JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
            JOIN salonos.organizations o ON o.id = m.organization_id AND o.status = 'active'
            WHERE up.auth_user_id = salonos_private.auth_user_id()
              AND m.status = 'active' AND m.organization_id = p_org
              AND {_ALLOWED}
        )
    $$
"""


def _switched(sql: str) -> str:
    """The same function reading role bundle + switches instead of the bare bundle."""
    return sql.replace(
        "JOIN salonos.role_permissions rp ON rp.role_id = m.role_id",
        f"JOIN {PRIV}.effective_permissions(m.organization_id) rp ON rp.role_id = m.role_id",
    )


def upgrade() -> None:
    # ---- staff: one active branch (refuse, changing nothing, if existing data breaks it)
    _x("""
        DO $$
        DECLARE v_bad integer;
        BEGIN
            SELECT count(*) INTO v_bad FROM (
                SELECT staff_id FROM salonos.staff_branch_assignments WHERE status = 'active'
                GROUP BY staff_id HAVING count(*) > 1) t;
            IF v_bad > 0 THEN
                RAISE EXCEPTION 'migration 0023 refused: % staff member(s) have several active branches; transfer them to one branch first (GET /access/role-mapping lists them)', v_bad;
            END IF;
        END $$
    """)
    _x(
        "CREATE UNIQUE INDEX uq_staff_one_active_branch ON salonos.staff_branch_assignments (staff_id) "
        "WHERE status = 'active'"
    )

    # ---- labels (keys are reused)
    _x("UPDATE salonos.roles SET name = 'Admin' WHERE key = 'owner'")

    # ---- roles: HR (new, standalone, organization-wide) and Accountant (assignable again, organization-wide)
    _x("""
        INSERT INTO salonos.roles (key, name, description, allows_org_wide, allows_branch_scoped,
                                   is_assignable, grantable_by_delegate, addon_base_role)
        VALUES ('hr', 'HR', 'The one active HR person: staff, attendance, leave and payroll preparation in every branch.',
                true, false, true, false, NULL)
    """)
    _x("""
        UPDATE salonos.roles SET is_assignable = true, allows_org_wide = true,
               name = 'Accountant',
               description = 'The one active Accountant: finance, payroll checks and reconciliation in every branch.'
         WHERE key = 'accountant'
    """)
    for role, extra in (("hr", HR_EXTRA), ("accountant", ACCOUNTANT_EXTRA)):
        wanted = sorted(set(VIEW_ALL + extra))
        _x(f"""
            INSERT INTO salonos.role_permissions (role_id, permission_id)
            SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
             WHERE r.key = '{role}' AND p.key IN ({_in(wanted)})
            ON CONFLICT DO NOTHING
        """)

    # ---- one holder (rows being written only; existing rows are reported, never changed)
    _x(f"""
        CREATE FUNCTION {PRIV}.enforce_single_holder() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_key text;
        BEGIN
            IF NEW.status <> 'active' THEN
                RETURN NEW;
            END IF;
            SELECT r.key INTO v_key FROM salonos.roles r WHERE r.id = NEW.role_id;
            IF v_key IN ('hr', 'accountant') AND NEW.branch_id IS NULL THEN
                PERFORM pg_advisory_xact_lock(hashtextextended('holder:' || NEW.organization_id || ':' || v_key, 0));
                IF EXISTS (
                    SELECT 1 FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id
                     WHERE m.organization_id = NEW.organization_id AND r.key = v_key AND m.status = 'active'
                       AND m.branch_id IS NULL AND m.id <> NEW.id AND m.user_id <> NEW.user_id) THEN
                    RAISE EXCEPTION 'only one active % is allowed per organization', v_key
                        USING ERRCODE = 'unique_violation';
                END IF;
            ELSIF v_key = 'branch_manager' AND NEW.branch_id IS NOT NULL THEN
                PERFORM pg_advisory_xact_lock(hashtextextended('holder:' || NEW.branch_id || '/manager', 0));
                IF EXISTS (
                    SELECT 1 FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id
                     WHERE m.branch_id = NEW.branch_id AND r.key = 'branch_manager' AND m.status = 'active'
                       AND m.id <> NEW.id AND m.user_id <> NEW.user_id) THEN
                    RAISE EXCEPTION 'only one active manager is allowed per branch'
                        USING ERRCODE = 'unique_violation';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.enforce_single_holder() FROM PUBLIC")
    _x(f"""
        CREATE TRIGGER trg_memberships_single_holder
        BEFORE INSERT OR UPDATE OF role_id, branch_id, status, user_id ON salonos.memberships
        FOR EACH ROW EXECUTE FUNCTION {PRIV}.enforce_single_holder()
    """)

    # ---- permission switches
    _x("""
        CREATE TABLE salonos.role_permission_switches (
            organization_id uuid NOT NULL,
            role_id uuid NOT NULL,
            permission_id uuid NOT NULL,
            enabled boolean NOT NULL,
            reason text NOT NULL,
            changed_by uuid,
            changed_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_role_permission_switches PRIMARY KEY (organization_id, role_id, permission_id),
            CONSTRAINT ck_role_permission_switches_reason CHECK (length(btrim(reason)) >= 3),
            CONSTRAINT fk_role_permission_switches_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_role_permission_switches_role_id_roles FOREIGN KEY (role_id)
                REFERENCES salonos.roles (id) ON DELETE RESTRICT,
            CONSTRAINT fk_role_permission_switches_permission_id_permissions FOREIGN KEY (permission_id)
                REFERENCES salonos.permissions (id) ON DELETE RESTRICT,
            CONSTRAINT fk_role_permission_switches_changed_by_user_profiles FOREIGN KEY (changed_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x(
        "CREATE INDEX ix_role_permission_switches_organization_id ON salonos.role_permission_switches (organization_id)"
    )
    _x("ALTER TABLE salonos.role_permission_switches ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.role_permission_switches FORCE ROW LEVEL SECURITY")
    _x(f"""CREATE POLICY role_permission_switches_select ON salonos.role_permission_switches
           FOR SELECT TO {APP_ROLE} USING ({PRIV}.is_org_member(organization_id))""")
    _x(f"""CREATE POLICY role_permission_switches_insert ON salonos.role_permission_switches
           FOR INSERT TO {APP_ROLE} WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'user.manage'))""")
    _x(f"""CREATE POLICY role_permission_switches_update ON salonos.role_permission_switches
           FOR UPDATE TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, NULL, 'user.manage'))
           WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'user.manage'))""")
    _x(f"GRANT SELECT, INSERT ON salonos.role_permission_switches TO {APP_ROLE}")
    _x(
        f"GRANT UPDATE (enabled, reason, changed_by, changed_at) ON salonos.role_permission_switches TO {APP_ROLE}"
    )
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON salonos.role_permission_switches FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_permission_switch() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_role text; v_perm text;
        BEGIN
            SELECT r.key INTO v_role FROM salonos.roles r WHERE r.id = NEW.role_id;
            SELECT p.key INTO v_perm FROM salonos.permissions p WHERE p.id = NEW.permission_id;
            IF v_role NOT IN ({_in(SWITCHABLE_ROLES)}) THEN
                RAISE EXCEPTION 'permissions of the role % cannot be switched', v_role
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF NEW.enabled AND v_perm IN ({_in(NEVER_DELEGABLE)}) THEN
                RAISE EXCEPTION 'the permission % is never delegable', v_perm
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.guard_permission_switch() FROM PUBLIC")
    _x(f"""
        CREATE TRIGGER trg_role_permission_switches_guard
        BEFORE INSERT OR UPDATE ON salonos.role_permission_switches
        FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_permission_switch()
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.effective_permissions(p_org uuid) RETURNS TABLE (role_id uuid, permission_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT rp.role_id, rp.permission_id FROM salonos.role_permissions rp
             WHERE NOT EXISTS (
                SELECT 1 FROM salonos.role_permission_switches s
                 WHERE s.organization_id = p_org AND s.role_id = rp.role_id
                   AND s.permission_id = rp.permission_id AND NOT s.enabled)
            UNION
            SELECT s.role_id, s.permission_id FROM salonos.role_permission_switches s
             WHERE s.organization_id = p_org AND s.enabled
        $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.effective_permissions(uuid) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.effective_permissions(uuid) TO {APP_ROLE}")
    # The two hot-path checks inline the switches (no per-row function call): the bundle minus switched-off rows, plus
    # switched-on rows. The two notification helpers read the same rule through effective_permissions().
    _x(INLINE_HAS_PERMISSION)
    _x(INLINE_ANYWHERE)
    for original in (ORIGINAL_WITH_PERMISSION, ORIGINAL_FOR_STAFF):
        _x(_switched(original))


def downgrade() -> None:
    for original in ORIGINALS:
        _x(original)
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.effective_permissions(uuid)")
    _x("DROP TABLE IF EXISTS salonos.role_permission_switches")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.guard_permission_switch()")
    _x("DROP TRIGGER IF EXISTS trg_memberships_single_holder ON salonos.memberships")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.enforce_single_holder()")
    # Refuses while any membership of the new HR role exists: the record of who held what is kept.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id
                       WHERE r.key = 'hr') THEN
                RAISE EXCEPTION 'downgrade refused: HR memberships exist';
            END IF;
        END $$
    """)
    _x(
        "DELETE FROM salonos.role_permissions WHERE role_id IN (SELECT id FROM salonos.roles WHERE key = 'hr')"
    )
    _x("DELETE FROM salonos.roles WHERE key = 'hr'")
    # The accountant's added view permissions stay (they cannot be told apart from the earlier bundle); harmless.
    _x(
        "UPDATE salonos.roles SET is_assignable = false, "
        "description = 'Finance access; scope (all branches or assigned) is set per membership' "
        "WHERE key = 'accountant'"
    )
    _x("UPDATE salonos.roles SET name = 'Owner' WHERE key = 'owner'")
    _x("DROP INDEX IF EXISTS salonos.uq_staff_one_active_branch")
