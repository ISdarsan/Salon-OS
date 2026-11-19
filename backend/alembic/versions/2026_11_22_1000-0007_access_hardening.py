"""Role rework stage S-1: membership guard rails, database-level access audit, own-record checks.

Revision ID: 0007_access_hardening
Revises: 0006_inventory
Create Date: 2026-11-22

Hardening only. No role, permission, permission bundle, table, column or existing membership changes, and nothing
is migrated. See docs/development/ROLE_REWORK_PROPOSAL.md (stage S-1) and ROLE_REWORK_S1_FINAL_REVIEW.md.

(The date in the file name and above follows the project convention of one day per migration revision, 0003 = 11-18,
 0004 = 11-19 ... 0007 = 11-22; it is not the calendar date and has no effect: Alembic orders revisions by
 `down_revision`, never by file name.)

  1. `guard_membership_change` (BEFORE INSERT/UPDATE on memberships). For an APPLICATION caller (a request running
     with an authenticated identity) it refuses: changing your own access; removing, suspending or demoting the
     last active owner (serialised with an advisory lock so concurrent changes cannot both pass); granting the owner
     role unless you are an owner; creating organization-wide access without holding an organization-wide
     membership; and granting any permission you do not hold at the target scope (the four self-service rights of
     staff and customers are excluded). The restricted role itself can never write without an identity.
     A caller with NO application identity that is not the restricted role (the operator command line, migrations,
     emergency SQL) keeps bootstrap and recovery working, with ONE safety that still applies: the last active owner
     cannot be removed, suspended or demoted unless the operator deliberately sets the transaction-local
     `salonos.allow_last_owner_removal = 'on'` (break-glass). Adding a replacement owner first needs no override.
     The one self-grant that stays legal for application callers is customer self-enrolment.
  2. `audit_membership_change` (AFTER INSERT/UPDATE on memberships) writes immutable `access.*` audit rows with the
     actor, the target, the organization, before/after values and the database login (`session_user`, verified by
     PostgreSQL). The actor is computed inside the database from the transaction-local identity the backend sets: that
     identity is only as honest as the backend (see the S-1 final review). A BEFORE INSERT trigger on audit_logs
     refuses `access.*` rows inserted by the restricted role, however the INSERT is reached (it checks
     `current_user`, which a definer function changes and a caller-created temporary trigger cannot).
  3. `is_own_staff` / `is_own_customer` and the own-row branch of `customers_select` additionally require an ACTIVE
     membership that carries the self-service right of that kind of record (staff: attendance.punch,
     leave.request or appointment.progress; customer: appointment.request), in an active organization with an active
     profile (has_permission_anywhere checks all three). Permission-based, not role-key based, so roles stay data and
     a manager or owner who is also a stylist keeps self-service. Revoking or suspending access ends own-record access
     in the database as well as in the API. Both functions keep their signatures, so every dependent policy is
     untouched.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_access_hardening"
down_revision: str | None = "0006_inventory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    # ------------------------------------------------------------------ own-record checks (same signatures)
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.is_own_staff(p_org uuid, p_staff uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p_staff IS NOT NULL
               AND ({PRIV}.has_permission_anywhere(p_org, 'attendance.punch')
                    OR {PRIV}.has_permission_anywhere(p_org, 'leave.request')
                    OR {PRIV}.has_permission_anywhere(p_org, 'appointment.progress'))
               AND EXISTS (
                SELECT 1 FROM salonos.staff_members s
                WHERE s.id = p_staff AND s.organization_id = p_org AND s.status = 'active'
                  AND s.user_profile_id = {PRIV}.current_profile_id())
        $$
    """)
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.is_own_customer(p_org uuid, p_customer uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p_customer IS NOT NULL
               AND {PRIV}.has_permission_anywhere(p_org, 'appointment.request')
               AND EXISTS (
                SELECT 1 FROM salonos.customers c
                WHERE c.id = p_customer AND c.organization_id = p_org AND c.status = 'active'
                  AND c.user_profile_id = {PRIV}.current_profile_id())
        $$
    """)
    # the customers table carried the same shortcut inline (a person's own row): it follows the same rule
    _x("DROP POLICY customers_select ON salonos.customers")
    _x(f"""
        CREATE POLICY customers_select ON salonos.customers FOR SELECT TO {APP_ROLE}
        USING ({PRIV}.has_permission_anywhere(organization_id, 'appointment.read')
               OR (user_profile_id = {PRIV}.current_profile_id()
                   AND {PRIV}.has_permission_anywhere(organization_id, 'appointment.request'))
               OR {PRIV}.staff_serves_customer(organization_id, id))
    """)

    # ------------------------------------------------------------------ membership guard rails
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_membership_change() RETURNS trigger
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
                -- The restricted application role never changes access without an authenticated identity.
                IF current_setting('role', true) = '{APP_ROLE}' THEN
                    RAISE EXCEPTION 'membership change refused: the restricted role needs an authenticated identity'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                -- Explicit, deliberate break-glass: an operator may orphan an organization only on purpose.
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
                    RETURN NEW;  -- nothing that matters changes
                END IF;
            END IF;

            -- 1. Nobody edits their own access (application callers). The one legal self-grant is customer
            --    self-enrolment.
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

            -- 2. The last active owner can never be removed, suspended or demoted (operators too, unless they
            --    set the break-glass flag above). The advisory lock serialises concurrent changes so two owners
            --    cannot remove each other at the same time.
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

            -- 3. Nobody grants more than they hold (application callers). Granting means creating access,
            --    changing its role or branch, or switching it back on.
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
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.guard_membership_change() FROM PUBLIC")
    _x(f"""
        CREATE TRIGGER trg_memberships_guard BEFORE INSERT OR UPDATE ON salonos.memberships
        FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_membership_change()
    """)

    # ------------------------------------------------------------------ database-level access audit
    _x(f"""
        CREATE FUNCTION {PRIV}.audit_membership_change() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_actor uuid := {PRIV}.current_profile_id();
            v_via text := CASE WHEN {PRIV}.auth_user_id() IS NULL THEN 'operator' ELSE 'application' END;
            v_new_role text;
            v_old_role text;
            v_actions text[] := ARRAY[]::text[];
            v_action text;
        BEGIN
            SELECT r.key INTO v_new_role FROM salonos.roles r WHERE r.id = NEW.role_id;
            IF TG_OP = 'INSERT' THEN
                v_actions := ARRAY['access.granted'::text];
            ELSE
                SELECT r.key INTO v_old_role FROM salonos.roles r WHERE r.id = OLD.role_id;
                IF NEW.status IS DISTINCT FROM OLD.status THEN
                    v_actions := array_append(v_actions, CASE NEW.status
                        WHEN 'suspended' THEN 'access.suspended'
                        WHEN 'revoked' THEN 'access.revoked'
                        ELSE 'access.reactivated' END);
                END IF;
                IF NEW.role_id IS DISTINCT FROM OLD.role_id THEN
                    v_actions := array_append(v_actions, 'access.role_changed'::text);
                END IF;
                IF NEW.branch_id IS DISTINCT FROM OLD.branch_id THEN
                    v_actions := array_append(v_actions, 'access.scope_changed'::text);
                END IF;
            END IF;
            FOREACH v_action IN ARRAY v_actions LOOP
                INSERT INTO salonos.audit_logs
                    (actor_user_id, organization_id, branch_id, action, resource_type, resource_id, metadata)
                VALUES (
                    v_actor, NEW.organization_id, NEW.branch_id, v_action, 'membership', NEW.id::text,
                    jsonb_build_object(
                        'target_user_id', NEW.user_id,
                        'role_before', v_old_role, 'role_after', v_new_role,
                        'branch_before', CASE WHEN TG_OP = 'UPDATE' THEN OLD.branch_id END,
                        'branch_after', NEW.branch_id,
                        'status_before', CASE WHEN TG_OP = 'UPDATE' THEN OLD.status END,
                        'status_after', NEW.status,
                        'via', v_via,
                        'db_user', session_user::text));
            END LOOP;
            RETURN NULL;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.audit_membership_change() FROM PUBLIC")
    _x(f"""
        CREATE TRIGGER trg_memberships_audit AFTER INSERT OR UPDATE ON salonos.memberships
        FOR EACH ROW EXECUTE FUNCTION {PRIV}.audit_membership_change()
    """)

    # `access.*` rows are written by the trigger above (a definer function owned by the schema owner) only. This
    # trigger function is deliberately SECURITY INVOKER: `current_user` is then the role that EXECUTES the INSERT, which
    # is the restricted role for any statement an application caller runs, including one run from a trigger or
    # function the caller created themselves (a temporary object), and is the schema owner for the definer function.
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_access_audit_insert() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.action LIKE 'access.%' AND current_user::text = '{APP_ROLE}' THEN
                RAISE EXCEPTION 'access audit entries are written by the database only'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.guard_access_audit_insert() FROM PUBLIC")
    _x(f"""
        CREATE TRIGGER trg_audit_logs_access_guard BEFORE INSERT ON salonos.audit_logs
        FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_access_audit_insert()
    """)


def downgrade() -> None:
    # Remove exactly what 0007 added and restore the previous definitions. Audit rows already written stay (immutable).
    _x("DROP TRIGGER IF EXISTS trg_audit_logs_access_guard ON salonos.audit_logs")
    _x("DROP TRIGGER IF EXISTS trg_memberships_audit ON salonos.memberships")
    _x("DROP TRIGGER IF EXISTS trg_memberships_guard ON salonos.memberships")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.guard_access_audit_insert()")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.audit_membership_change()")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.guard_membership_change()")

    _x("DROP POLICY customers_select ON salonos.customers")
    _x(f"""
        CREATE POLICY customers_select ON salonos.customers FOR SELECT TO {APP_ROLE}
        USING ({PRIV}.has_permission_anywhere(organization_id, 'appointment.read')
               OR user_profile_id = {PRIV}.current_profile_id()
               OR {PRIV}.staff_serves_customer(organization_id, id))
    """)
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.is_own_staff(p_org uuid, p_staff uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p_staff IS NOT NULL AND EXISTS (
                SELECT 1 FROM salonos.staff_members s
                WHERE s.id = p_staff AND s.organization_id = p_org AND s.status = 'active'
                  AND s.user_profile_id = salonos_private.current_profile_id())
        $$
    """)
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.is_own_customer(p_org uuid, p_customer uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p_customer IS NOT NULL AND EXISTS (
                SELECT 1 FROM salonos.customers c
                WHERE c.id = p_customer AND c.organization_id = p_org AND c.status = 'active'
                  AND c.user_profile_id = salonos_private.current_profile_id())
        $$
    """)
