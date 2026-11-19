"""Role & access management: role flags, delegation, branch-aware staff administration, branch-limited customers.

Revision ID: 0008_role_access_management
Revises: 0007_access_hardening
Create Date: 2026-11-23

Implements the approved decisions D-01 .. D-17 (docs/development/ROLE_REWORK_OWNER_DECISIONS.md). Additive: no table,
role, permission or membership is deleted and no existing membership is changed. 0007 is untouched.

  * roles.is_assignable (D-01): Receptionist and Accountant are retired from NEW assignment (flag false); existing
    memberships keep working. roles.grantable_by_delegate: only `staff` (a non-owner may only grant or change
    memberships of roles carrying this flag; everything else is Owner-only).
  * Permissions: `user.manage_staff` (Staff administration in a branch, Owner + the delegation role) and
    `staff.contact.read` (D-13, Owner + Manager). Fixed technical role `delegate_staff_admin` (D-06; branch-scoped;
    only an Owner can assign it because it is not grantable by delegates).
  * Guard (replaces the 0007 body, keeping every 0007 rule): retired roles cannot be newly assigned by application
    callers; non-owners can only touch memberships of delegate-grantable roles (also when suspending or revoking).
  * RLS: memberships, staff members, assignments and skills gain a branch-scoped path for `user.manage_staff`
    (Owner path unchanged); unassigned staff records are visible to delegates so a record can be created and then
    assigned in one transaction.
  * Audit (D-12): `access.*` and CLI `membership.granted` audit rows are visible only to organization-wide user
    administrators (Owners); Managers keep operational audit of their branches.
  * Customers (D-07): customer_branch_links + `customer_in_my_branches`; `customers_select/update` become branch-limited
    (own record, customers with an appointment or invoice at the caller's branches, explicit links, customers the
    caller created, organization-wide holders). `customer_lookup` returns only the minimum needed to recognise an
    existing customer by an EXACT phone or e-mail.
  * `find_profile_by_email`: exact lookup of an already signed-in account for access assignment (user administrators
    only; no invitation or credential is created here).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_role_access_management"
down_revision: str | None = "0007_access_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"


def _x(sql: str) -> None:
    op.execute(sql)


def _guard_sql(extended: bool) -> str:
    """The membership guard. `extended=False` is exactly the 0007 body (used by the downgrade)."""
    retired = (
        f"""
            -- 0. Retired roles cannot be newly assigned (application callers). Existing memberships keep working.
            IF NOT v_operator AND (TG_OP = 'INSERT' OR NEW.role_id IS DISTINCT FROM OLD.role_id) THEN
                IF EXISTS (SELECT 1 FROM salonos.roles r WHERE r.id = NEW.role_id AND NOT r.is_assignable) THEN
                    RAISE EXCEPTION 'that role is retired and can no longer be assigned'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
"""
        if extended
        else ""
    )
    delegate = (
        f"""
            -- 4. Non-owners (delegates) only ever touch memberships of roles delegates may grant (Staff). This also
            --    covers suspending and revoking, so a delegate can never reduce a Manager's or an Owner's access.
            IF NOT v_operator THEN
                IF NOT EXISTS (
                    SELECT 1 FROM salonos.memberships m
                    JOIN salonos.roles r ON r.id = m.role_id AND r.key = 'owner'
                    WHERE m.user_id = v_actor AND m.organization_id = NEW.organization_id
                      AND m.branch_id IS NULL AND m.status = 'active'
                ) THEN
                    IF NOT EXISTS (SELECT 1 FROM salonos.roles r WHERE r.id = NEW.role_id AND r.grantable_by_delegate)
                       OR (TG_OP = 'UPDATE' AND NOT EXISTS (
                            SELECT 1 FROM salonos.roles r WHERE r.id = OLD.role_id AND r.grantable_by_delegate)) THEN
                        RAISE EXCEPTION 'only an owner can change this kind of access'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                END IF;
            END IF;
"""
        if extended
        else ""
    )
    return f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_membership_change() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_operator boolean := ({PRIV}.auth_user_id() IS NULL);
            v_actor uuid := {PRIV}.current_profile_id();
            v_new_role text;
            v_old_role text;
            v_is_owner boolean;
            v_missing text;
        BEGIN
            IF v_operator THEN
                IF current_setting('role', true) = '{APP_ROLE}' THEN
                    RAISE EXCEPTION 'membership change refused: the restricted role needs an authenticated identity'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF coalesce(current_setting('salonos.allow_last_owner_removal', true), '') = 'on' THEN
                    RETURN NEW;
                END IF;
            ELSIF v_actor IS NULL THEN
                RAISE EXCEPTION 'membership change refused: the acting account is not active'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;

            SELECT r.key INTO v_new_role FROM salonos.roles r WHERE r.id = NEW.role_id;
            IF TG_OP = 'UPDATE' THEN
                SELECT r.key INTO v_old_role FROM salonos.roles r WHERE r.id = OLD.role_id;
                IF NEW.role_id IS NOT DISTINCT FROM OLD.role_id AND NEW.branch_id IS NOT DISTINCT FROM OLD.branch_id
                   AND NEW.status IS NOT DISTINCT FROM OLD.status AND NEW.user_id IS NOT DISTINCT FROM OLD.user_id
                   AND NEW.organization_id IS NOT DISTINCT FROM OLD.organization_id THEN
                    RETURN NEW;
                END IF;
            END IF;
{retired}
            IF NOT v_operator THEN
                IF TG_OP = 'INSERT' THEN
                    IF NEW.user_id = v_actor THEN
                        IF v_new_role = 'customer' AND NEW.branch_id IS NULL THEN
                            RETURN NEW;
                        END IF;
                        RAISE EXCEPTION 'you cannot grant yourself access' USING ERRCODE = 'insufficient_privilege';
                    END IF;
                ELSIF OLD.user_id = v_actor OR NEW.user_id = v_actor THEN
                    RAISE EXCEPTION 'you cannot change your own access' USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;

            IF TG_OP = 'UPDATE' AND v_old_role = 'owner' AND OLD.status = 'active'
               AND (NEW.status <> 'active' OR NEW.role_id <> OLD.role_id) THEN
                PERFORM pg_advisory_xact_lock(hashtextextended('salonos.last_owner:' || OLD.organization_id::text, 0));
                IF NOT EXISTS (
                    SELECT 1 FROM salonos.memberships m
                    JOIN salonos.roles r ON r.id = m.role_id AND r.key = 'owner'
                    JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
                    WHERE m.organization_id = OLD.organization_id AND m.status = 'active' AND m.id <> OLD.id
                ) THEN
                    RAISE EXCEPTION 'the organization must keep at least one active owner'
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;

            IF NOT v_operator AND (TG_OP = 'INSERT' OR NEW.role_id IS DISTINCT FROM OLD.role_id
               OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
               OR (NEW.status = 'active' AND OLD.status <> 'active')) THEN
                SELECT EXISTS (
                    SELECT 1 FROM salonos.memberships m
                    JOIN salonos.roles r ON r.id = m.role_id AND r.key = 'owner'
                    WHERE m.user_id = v_actor AND m.organization_id = NEW.organization_id
                      AND m.branch_id IS NULL AND m.status = 'active'
                ) INTO v_is_owner;
                IF v_new_role = 'owner' AND NOT v_is_owner THEN
                    RAISE EXCEPTION 'only an owner can grant the owner role' USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NOT v_is_owner THEN
                    IF NEW.branch_id IS NULL AND NOT EXISTS (
                        SELECT 1 FROM salonos.memberships m
                        WHERE m.user_id = v_actor AND m.organization_id = NEW.organization_id
                          AND m.branch_id IS NULL AND m.status = 'active'
                    ) THEN
                        RAISE EXCEPTION 'a branch-scoped user cannot create organization-wide access'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                    SELECT string_agg(p.key, ', ' ORDER BY p.key) INTO v_missing
                    FROM salonos.role_permissions rp
                    JOIN salonos.permissions p ON p.id = rp.permission_id
                    WHERE rp.role_id = NEW.role_id
                      AND p.key NOT IN ('appointment.request', 'attendance.punch', 'leave.request', 'privacy.request')
                      AND NOT {PRIV}.has_permission(NEW.organization_id, NEW.branch_id, p.key);
                    IF v_missing IS NOT NULL THEN
                        RAISE EXCEPTION 'you cannot grant permissions you do not hold: %', v_missing
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                END IF;
            END IF;
{delegate}
            RETURN NEW;
        END $$
    """


def upgrade() -> None:
    # ------------------------------------------------------------------ role flags (D-01, D-05, D-06)
    _x("ALTER TABLE salonos.roles ADD COLUMN is_assignable boolean NOT NULL DEFAULT true")
    _x("ALTER TABLE salonos.roles ADD COLUMN grantable_by_delegate boolean NOT NULL DEFAULT false")
    _x("UPDATE salonos.roles SET is_assignable = false WHERE key IN ('receptionist', 'accountant')")
    _x("UPDATE salonos.roles SET grantable_by_delegate = true WHERE key = 'staff'")
    _x("UPDATE salonos.roles SET name = 'Manager' WHERE key = 'branch_manager'")  # D-03: label only, the key stays

    # ------------------------------------------------------------------ permissions and the fixed delegation role
    _x("""
        INSERT INTO salonos.permissions (key, description) VALUES
          ('user.manage_staff', 'Administer Staff-role logins and staff records in the branches where this is held'),
          ('staff.contact.read', 'See phone and e-mail of staff assigned to the branches where this is held')
    """)
    _x("""
        INSERT INTO salonos.role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
        WHERE (r.key = 'owner' AND p.key IN ('user.manage_staff', 'staff.contact.read'))
           OR (r.key = 'branch_manager' AND p.key = 'staff.contact.read')
    """)
    _x("""
        INSERT INTO salonos.roles (key, name, description, allows_org_wide, allows_branch_scoped, is_assignable, grantable_by_delegate)
        VALUES ('delegate_staff_admin', 'Staff administration (delegated)',
                'Technical role: lets a Manager administer Staff logins and records in one branch. Granted by an Owner only.',
                false, true, true, false)
    """)
    _x("""
        INSERT INTO salonos.role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
        WHERE r.key = 'delegate_staff_admin' AND p.key IN ('user.manage_staff', 'user.read')
    """)

    # ------------------------------------------------------------------ helpers
    _x(f"""
        CREATE FUNCTION {PRIV}.role_grantable_by_delegate(p_role uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT coalesce((SELECT r.grantable_by_delegate FROM salonos.roles r WHERE r.id = p_role), false)
        $$
    """)
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.role_grantable_by_delegate(uuid) TO {APP_ROLE}")
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.role_grantable_by_delegate(uuid) FROM PUBLIC")

    # ------------------------------------------------------------------ profiles of suspended/revoked members stay readable
    # (an Owner must be able to see a suspended person to reactivate them). Still requires user.read at that membership.
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.can_read_profile(p_profile uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1 FROM salonos.memberships tm
                WHERE tm.user_id = p_profile
                  AND {PRIV}.has_permission(tm.organization_id, tm.branch_id, 'user.read')
            )
        $$
    """)

    # ------------------------------------------------------------------ guard (0007 rules kept, new rules added)
    _x(_guard_sql(True))

    # ------------------------------------------------------------------ memberships: branch-scoped Staff administration
    _x("DROP POLICY memberships_insert ON salonos.memberships")
    _x("DROP POLICY memberships_update ON salonos.memberships")
    delegated = (
        f"(branch_id IS NOT NULL AND {PRIV}.has_permission(organization_id, branch_id, 'user.manage_staff') "
        f"AND {PRIV}.role_grantable_by_delegate(role_id))"
    )
    _x(f"""
        CREATE POLICY memberships_insert ON salonos.memberships FOR INSERT TO {APP_ROLE}
        WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'user.manage') OR {delegated})
    """)
    _x(f"""
        CREATE POLICY memberships_update ON salonos.memberships FOR UPDATE TO {APP_ROLE}
        USING ({PRIV}.has_permission(organization_id, NULL, 'user.manage') OR {delegated})
        WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'user.manage') OR {delegated})
    """)

    # ------------------------------------------------------------------ staff records: branch-scoped administration
    org = f"{PRIV}.has_permission(organization_id, NULL, 'staff.manage')"
    for table, key in (("staff_members", "id"), ("staff_service_skills", "staff_id")):
        _x(f"DROP POLICY {table}_update ON salonos.{table}")
        _x(f"""
            CREATE POLICY {table}_update ON salonos.{table} FOR UPDATE TO {APP_ROLE}
            USING ({org} OR {PRIV}.can_access_staff(organization_id, {key}, 'user.manage_staff'))
            WITH CHECK ({org} OR {PRIV}.can_access_staff(organization_id, {key}, 'user.manage_staff'))
        """)
    _x("DROP POLICY staff_members_insert ON salonos.staff_members")
    _x(f"""
        CREATE POLICY staff_members_insert ON salonos.staff_members FOR INSERT TO {APP_ROLE}
        WITH CHECK ({org} OR {PRIV}.has_permission_anywhere(organization_id, 'user.manage_staff'))
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.staff_is_unassigned(p_staff uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT NOT EXISTS (SELECT 1 FROM salonos.staff_branch_assignments a WHERE a.staff_id = p_staff)
        $$
    """)
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.staff_is_unassigned(uuid) TO {APP_ROLE}")
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.staff_is_unassigned(uuid) FROM PUBLIC")
    _x(f"""
        CREATE POLICY staff_members_select_unassigned ON salonos.staff_members FOR SELECT TO {APP_ROLE}
        USING ({PRIV}.has_permission_anywhere(organization_id, 'user.manage_staff')
               AND {PRIV}.staff_is_unassigned(id))
    """)
    _x("DROP POLICY staff_service_skills_insert ON salonos.staff_service_skills")
    _x(f"""
        CREATE POLICY staff_service_skills_insert ON salonos.staff_service_skills FOR INSERT TO {APP_ROLE}
        WITH CHECK ({org} OR {PRIV}.can_access_staff(organization_id, staff_id, 'user.manage_staff'))
    """)
    _x("DROP POLICY staff_branch_assignments_insert ON salonos.staff_branch_assignments")
    _x("DROP POLICY staff_branch_assignments_update ON salonos.staff_branch_assignments")
    _x(f"""
        CREATE POLICY staff_branch_assignments_insert ON salonos.staff_branch_assignments FOR INSERT TO {APP_ROLE}
        WITH CHECK ({org} OR {PRIV}.has_permission(organization_id, branch_id, 'user.manage_staff'))
    """)
    _x(f"""
        CREATE POLICY staff_branch_assignments_update ON salonos.staff_branch_assignments FOR UPDATE TO {APP_ROLE}
        USING ({org} OR {PRIV}.has_permission(organization_id, branch_id, 'user.manage_staff'))
        WITH CHECK ({org} OR {PRIV}.has_permission(organization_id, branch_id, 'user.manage_staff'))
    """)

    # ------------------------------------------------------------------ access history is Owner-only (D-12)
    _x("DROP POLICY audit_logs_select ON salonos.audit_logs")
    _x(f"""
        CREATE POLICY audit_logs_select ON salonos.audit_logs FOR SELECT TO {APP_ROLE}
        USING ((organization_id IS NULL AND actor_user_id = {PRIV}.current_profile_id())
               OR (organization_id IS NOT NULL AND {PRIV}.has_permission(organization_id, branch_id, 'audit.read')
                   AND ((action NOT LIKE 'access.%' AND action <> 'membership.granted')
                        OR {PRIV}.has_permission(organization_id, NULL, 'user.manage'))))
    """)

    # ------------------------------------------------------------------ branch-limited customers (D-07)
    _x("""
        CREATE TABLE salonos.customer_branch_links (
            customer_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            organization_id uuid NOT NULL,
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_customer_branch_links PRIMARY KEY (customer_id, branch_id),
            CONSTRAINT fk_customer_branch_links_org_customer_customers FOREIGN KEY (customer_id)
                REFERENCES salonos.customers (id) ON DELETE RESTRICT,
            CONSTRAINT fk_customer_branch_links_org_branch_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_customer_branch_links_created_by_user_profiles FOREIGN KEY (created_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x("CREATE INDEX ix_customer_branch_links_branch ON salonos.customer_branch_links (organization_id, branch_id)")
    _x("ALTER TABLE salonos.customer_branch_links ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.customer_branch_links FORCE ROW LEVEL SECURITY")
    _x(f"GRANT SELECT, INSERT ON salonos.customer_branch_links TO {APP_ROLE}")
    _x(f"""
        CREATE POLICY customer_branch_links_select ON salonos.customer_branch_links FOR SELECT TO {APP_ROLE}
        USING ({PRIV}.has_permission(organization_id, branch_id, 'appointment.read'))
    """)
    _x(f"""
        CREATE POLICY customer_branch_links_insert ON salonos.customer_branch_links FOR INSERT TO {APP_ROLE}
        WITH CHECK ({PRIV}.has_permission(organization_id, branch_id, 'appointment.create')
                    AND created_by = {PRIV}.current_profile_id())
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.customer_in_my_branches(p_org uuid, p_customer uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (SELECT 1 FROM salonos.customers c
                           WHERE c.id = p_customer AND c.organization_id = p_org
                             AND c.created_by = {PRIV}.current_profile_id()
                             AND {PRIV}.has_permission_anywhere(p_org, 'appointment.read'))
                OR EXISTS (SELECT 1 FROM salonos.appointments a
                           WHERE a.organization_id = p_org AND a.customer_id = p_customer
                             AND {PRIV}.has_permission(p_org, a.branch_id, 'appointment.read'))
                OR EXISTS (SELECT 1 FROM salonos.invoices i
                           WHERE i.organization_id = p_org AND i.customer_id = p_customer
                             AND {PRIV}.has_permission(p_org, i.branch_id, 'invoice.read'))
                OR EXISTS (SELECT 1 FROM salonos.customer_branch_links l
                           WHERE l.organization_id = p_org AND l.customer_id = p_customer
                             AND {PRIV}.has_permission(p_org, l.branch_id, 'appointment.read'))
        $$
    """)
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.customer_in_my_branches(uuid, uuid) TO {APP_ROLE}")
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.customer_in_my_branches(uuid, uuid) FROM PUBLIC")
    _x("DROP POLICY customers_select ON salonos.customers")
    _x("DROP POLICY customers_update ON salonos.customers")
    _x(f"""
        CREATE POLICY customers_select ON salonos.customers FOR SELECT TO {APP_ROLE}
        USING ({PRIV}.has_permission(organization_id, NULL, 'appointment.read')
               OR (user_profile_id = {PRIV}.current_profile_id()
                   AND {PRIV}.has_permission_anywhere(organization_id, 'appointment.request'))
               OR {PRIV}.staff_serves_customer(organization_id, id)
               OR (created_by = {PRIV}.current_profile_id()
                   AND {PRIV}.has_permission_anywhere(organization_id, 'appointment.read'))
               OR {PRIV}.customer_in_my_branches(organization_id, id))
    """)
    _x(f"""
        CREATE POLICY customers_update ON salonos.customers FOR UPDATE TO {APP_ROLE}
        USING ({PRIV}.has_permission_anywhere(organization_id, 'appointment.update')
               AND ({PRIV}.has_permission(organization_id, NULL, 'appointment.update')
                    OR {PRIV}.customer_in_my_branches(organization_id, id)))
        WITH CHECK ({PRIV}.has_permission_anywhere(organization_id, 'appointment.update'))
    """)
    # minimal exact lookup across the organization: the only cross-branch path, and it returns the minimum
    _x(f"""
        CREATE FUNCTION {PRIV}.customer_lookup(p_org uuid, p_phone_digits text, p_email text)
        RETURNS TABLE (customer_id uuid, display_name text, phone_tail text, in_my_branches boolean)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT c.id,
                   split_part(btrim(c.full_name), ' ', 1)
                     || CASE WHEN position(' ' IN btrim(c.full_name)) > 0
                             THEN ' ' || left(regexp_replace(btrim(c.full_name), '^.* ', ''), 1) || '.' ELSE '' END,
                   CASE WHEN c.phone IS NULL THEN NULL
                        ELSE right(regexp_replace(c.phone, '\\D', '', 'g'), 3) END,
                   {PRIV}.customer_in_my_branches(p_org, c.id) OR {PRIV}.has_permission(p_org, NULL, 'appointment.read')
            FROM salonos.customers c
            WHERE {PRIV}.has_permission_anywhere(p_org, 'appointment.create')
              AND c.organization_id = p_org AND c.status = 'active'
              AND ((length(coalesce(p_phone_digits, '')) >= 6
                    AND regexp_replace(coalesce(c.phone, ''), '\\D', '', 'g') = p_phone_digits)
                OR (coalesce(p_email, '') <> '' AND lower(btrim(coalesce(c.email, ''))) = lower(btrim(p_email))))
            LIMIT 3
        $$
    """)
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.customer_lookup(uuid, text, text) TO {APP_ROLE}")
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.customer_lookup(uuid, text, text) FROM PUBLIC")

    # exact lookup of an ALREADY signed-in account for access assignment (no invitation is created)
    _x(f"""
        CREATE FUNCTION {PRIV}.find_profile_by_email(p_org uuid, p_email text)
        RETURNS TABLE (profile_id uuid, full_name text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT up.id, up.full_name FROM salonos.user_profiles up
            WHERE ({PRIV}.has_permission(p_org, NULL, 'user.manage')
                   OR {PRIV}.has_permission_anywhere(p_org, 'user.manage_staff'))
              AND up.status = 'active' AND coalesce(p_email, '') <> ''
              AND lower(btrim(up.email)) = lower(btrim(p_email))
            LIMIT 1
        $$
    """)
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.find_profile_by_email(uuid, text) TO {APP_ROLE}")
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.find_profile_by_email(uuid, text) FROM PUBLIC")


def downgrade() -> None:
    # Everything 0008 added is removed and the 0007 definitions are restored. Fails loudly if delegation is in use.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id
                       WHERE r.key = 'delegate_staff_admin') THEN
                RAISE EXCEPTION 'downgrade refused: memberships still use the delegate_staff_admin role; revoke them first';
            END IF;
            IF EXISTS (SELECT 1 FROM salonos.customer_branch_links) THEN
                RAISE EXCEPTION 'downgrade refused: customer_branch_links hold data; export or remove it deliberately first';
            END IF;
        END $$
    """)
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.can_read_profile(p_profile uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1 FROM salonos.memberships tm
                WHERE tm.user_id = p_profile AND tm.status = 'active'
                  AND salonos_private.has_permission(tm.organization_id, tm.branch_id, 'user.read')
            )
        $$
    """)
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.find_profile_by_email(uuid, text)")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.customer_lookup(uuid, text, text)")
    _x("DROP POLICY customers_select ON salonos.customers")
    _x("DROP POLICY customers_update ON salonos.customers")
    _x(f"""
        CREATE POLICY customers_select ON salonos.customers FOR SELECT TO {APP_ROLE}
        USING ({PRIV}.has_permission_anywhere(organization_id, 'appointment.read')
               OR (user_profile_id = {PRIV}.current_profile_id()
                   AND {PRIV}.has_permission_anywhere(organization_id, 'appointment.request'))
               OR {PRIV}.staff_serves_customer(organization_id, id))
    """)
    _x(f"""
        CREATE POLICY customers_update ON salonos.customers FOR UPDATE TO {APP_ROLE}
        USING ({PRIV}.has_permission_anywhere(organization_id, 'appointment.update'))
        WITH CHECK ({PRIV}.has_permission_anywhere(organization_id, 'appointment.update'))
    """)
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.customer_in_my_branches(uuid, uuid)")
    _x("DROP TABLE salonos.customer_branch_links")

    _x("DROP POLICY audit_logs_select ON salonos.audit_logs")
    _x(f"""
        CREATE POLICY audit_logs_select ON salonos.audit_logs FOR SELECT TO {APP_ROLE}
        USING ((organization_id IS NULL AND actor_user_id = {PRIV}.current_profile_id())
               OR (organization_id IS NOT NULL AND {PRIV}.has_permission(organization_id, branch_id, 'audit.read')))
    """)

    org = f"{PRIV}.has_permission(organization_id, NULL, 'staff.manage')"
    _x("DROP POLICY staff_branch_assignments_insert ON salonos.staff_branch_assignments")
    _x("DROP POLICY staff_branch_assignments_update ON salonos.staff_branch_assignments")
    _x(f"CREATE POLICY staff_branch_assignments_insert ON salonos.staff_branch_assignments FOR INSERT TO {APP_ROLE} WITH CHECK ({org})")
    _x(f"CREATE POLICY staff_branch_assignments_update ON salonos.staff_branch_assignments FOR UPDATE TO {APP_ROLE} USING ({org}) WITH CHECK ({org})")
    _x("DROP POLICY staff_service_skills_insert ON salonos.staff_service_skills")
    _x(f"CREATE POLICY staff_service_skills_insert ON salonos.staff_service_skills FOR INSERT TO {APP_ROLE} WITH CHECK ({org})")
    _x("DROP POLICY staff_members_select_unassigned ON salonos.staff_members")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.staff_is_unassigned(uuid)")
    _x("DROP POLICY staff_members_insert ON salonos.staff_members")
    _x(f"CREATE POLICY staff_members_insert ON salonos.staff_members FOR INSERT TO {APP_ROLE} WITH CHECK ({org})")
    for table in ("staff_members", "staff_service_skills"):
        _x(f"DROP POLICY {table}_update ON salonos.{table}")
        _x(f"CREATE POLICY {table}_update ON salonos.{table} FOR UPDATE TO {APP_ROLE} USING ({org}) WITH CHECK ({org})")

    _x("DROP POLICY memberships_insert ON salonos.memberships")
    _x("DROP POLICY memberships_update ON salonos.memberships")
    _x(f"CREATE POLICY memberships_insert ON salonos.memberships FOR INSERT TO {APP_ROLE} WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'user.manage'))")
    _x(f"""
        CREATE POLICY memberships_update ON salonos.memberships FOR UPDATE TO {APP_ROLE}
        USING ({PRIV}.has_permission(organization_id, NULL, 'user.manage'))
        WITH CHECK ({PRIV}.has_permission(organization_id, NULL, 'user.manage'))
    """)
    _x(_guard_sql(False))
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.role_grantable_by_delegate(uuid)")

    _x("DELETE FROM salonos.role_permissions WHERE role_id IN (SELECT id FROM salonos.roles WHERE key = 'delegate_staff_admin')")
    _x("DELETE FROM salonos.roles WHERE key = 'delegate_staff_admin'")
    _x("""
        DELETE FROM salonos.role_permissions WHERE permission_id IN
            (SELECT id FROM salonos.permissions WHERE key IN ('user.manage_staff', 'staff.contact.read'))
    """)
    _x("DELETE FROM salonos.permissions WHERE key IN ('user.manage_staff', 'staff.contact.read')")
    _x("UPDATE salonos.roles SET name = 'Branch Admin / Manager' WHERE key = 'branch_manager'")
    _x("ALTER TABLE salonos.roles DROP COLUMN grantable_by_delegate")
    _x("ALTER TABLE salonos.roles DROP COLUMN is_assignable")
