"""Delegation lifecycle: a Staff-administration delegation lives and dies with its parent Manager membership.

Revision ID: 0009_delegation_lifecycle
Revises: 0008_role_access_management
Create Date: 2026-11-24

Pre-commit review finding: suspending or revoking only the Manager membership of a person left the separate
`delegate_staff_admin` membership active, so the person kept Staff-administration authority (`user.manage_staff`,
`user.read`) in that branch although the Manager access that justified it was gone.

Rules (database-enforced, so they hold for every code path that reaches the restricted role):

  * A delegation is valid only while the SAME person holds an ACTIVE `branch_manager` membership in the SAME
    organization and branch (the "parent"). A delegation is always limited to one branch.
  * Parent suspended   -> its active delegations become suspended in the same transaction and are marked
                          `suspended_by_parent`. Nothing is left that can authorize a delegated action.
  * Parent reactivated -> only delegations that were suspended BY the parent return to active. A delegation that was
                          suspended on its own, or revoked, stays as it is.
  * Parent revoked, or its role/branch/person changed -> every dependent delegation is permanently revoked.
  * A delegation cannot be created or reactivated without an active parent, and cannot be moved to another person,
    branch or organization (no transfer, no reuse).

The cascade is an AFTER UPDATE trigger on `memberships`, so the parent change and the delegation change commit or roll
back together: there is no committed state in which a suspended or revoked parent still has an active delegation.
Trigger names sort after the S-1 triggers on purpose, so the S-1 guard still decides first and its messages are unchanged.
Existing S-1 protections (membership guard, audit trigger, forgery guard) are not changed; the cascaded updates pass
through them like any other membership change and are audited as `access.*` rows.

Also adds the composite foreign key `customer_branch_links (organization_id, customer_id) -> customers (organization_id,
id)` the review asked for (the existing single-column key stays), so a link can never mix organizations.

Backfill: any delegation that already has no active parent is suspended (parent suspended) or revoked (no parent or
parent revoked). On a database where no delegation exists nothing changes.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_delegation_lifecycle"
down_revision: str | None = "0008_role_access_management"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
DELEGATE = "delegate_staff_admin"
PARENT = "branch_manager"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x(
        "ALTER TABLE salonos.memberships "
        "ADD COLUMN suspended_by_parent boolean NOT NULL DEFAULT false"
    )

    # ---- backfill (operator path: no application identity; the S-1 audit trigger records these changes)
    _x(f"""
        UPDATE salonos.memberships d SET status = 'revoked', suspended_by_parent = false
        FROM salonos.roles dr
        WHERE dr.id = d.role_id AND dr.key = '{DELEGATE}' AND d.status <> 'revoked'
          AND NOT EXISTS (
              SELECT 1 FROM salonos.memberships p JOIN salonos.roles pr ON pr.id = p.role_id AND pr.key = '{PARENT}'
              WHERE p.organization_id = d.organization_id AND p.user_id = d.user_id AND p.branch_id = d.branch_id
                AND p.status IN ('active', 'suspended'))
    """)
    _x(f"""
        UPDATE salonos.memberships d SET status = 'suspended', suspended_by_parent = true
        FROM salonos.roles dr
        WHERE dr.id = d.role_id AND dr.key = '{DELEGATE}' AND d.status = 'active'
          AND NOT EXISTS (
              SELECT 1 FROM salonos.memberships p JOIN salonos.roles pr ON pr.id = p.role_id AND pr.key = '{PARENT}'
              WHERE p.organization_id = d.organization_id AND p.user_id = d.user_id AND p.branch_id = d.branch_id
                AND p.status = 'active')
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.delegation_parent_active(p_org uuid, p_user uuid, p_branch uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1 FROM salonos.memberships m
                JOIN salonos.roles r ON r.id = m.role_id AND r.key = '{PARENT}'
                WHERE m.organization_id = p_org AND m.user_id = p_user AND m.branch_id = p_branch
                  AND m.status = 'active')
        $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.delegation_parent_active(uuid, uuid, uuid) FROM PUBLIC")

    # ---- BEFORE: what a delegation may be
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_delegation_membership() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_new_role text;
            v_old_role text;
        BEGIN
            -- the cascade marker is written by the cascade trigger only (trigger depth 2), never by a caller
            IF pg_trigger_depth() = 1 THEN
                IF TG_OP = 'INSERT' THEN
                    NEW.suspended_by_parent := false;
                ELSE
                    NEW.suspended_by_parent := OLD.suspended_by_parent;
                END IF;
            END IF;

            SELECT r.key INTO v_new_role FROM salonos.roles r WHERE r.id = NEW.role_id;
            IF TG_OP = 'UPDATE' THEN
                SELECT r.key INTO v_old_role FROM salonos.roles r WHERE r.id = OLD.role_id;
                IF v_old_role = '{DELEGATE}' AND (NEW.role_id <> OLD.role_id OR NEW.user_id <> OLD.user_id
                       OR NEW.organization_id <> OLD.organization_id
                       OR NEW.branch_id IS DISTINCT FROM OLD.branch_id) THEN
                    RAISE EXCEPTION 'a delegation cannot be moved to another person, branch or role'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;

            IF v_new_role = '{DELEGATE}' THEN
                IF NEW.branch_id IS NULL THEN
                    RAISE EXCEPTION 'a delegation is limited to one branch' USING ERRCODE = 'check_violation';
                END IF;
                IF NEW.status = 'active' AND (TG_OP = 'INSERT' OR OLD.status <> 'active'
                       OR NEW.role_id <> OLD.role_id) THEN
                    IF NOT {PRIV}.delegation_parent_active(NEW.organization_id, NEW.user_id, NEW.branch_id) THEN
                        RAISE EXCEPTION 'a delegation needs an active Manager access in the same branch'
                            USING ERRCODE = 'check_violation';
                    END IF;
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.guard_delegation_membership() FROM PUBLIC")
    _x("""
        CREATE TRIGGER trg_memberships_lifecycle_guard
        BEFORE INSERT OR UPDATE ON salonos.memberships
        FOR EACH ROW EXECUTE FUNCTION salonos_private.guard_delegation_membership()
    """)

    # ---- AFTER: the lifecycle follows the parent, in the same transaction
    _x(f"""
        CREATE FUNCTION {PRIV}.cascade_delegation_lifecycle() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_old_role text;
        BEGIN
            SELECT r.key INTO v_old_role FROM salonos.roles r WHERE r.id = OLD.role_id;
            IF v_old_role IS DISTINCT FROM '{PARENT}' OR OLD.branch_id IS NULL THEN
                RETURN NULL;
            END IF;
            IF NEW.status = 'revoked' OR NEW.role_id <> OLD.role_id OR NEW.user_id <> OLD.user_id
               OR NEW.organization_id <> OLD.organization_id OR NEW.branch_id IS DISTINCT FROM OLD.branch_id THEN
                -- the parent is gone: dependents end permanently
                UPDATE salonos.memberships d SET status = 'revoked', suspended_by_parent = false
                FROM salonos.roles dr
                WHERE dr.id = d.role_id AND dr.key = '{DELEGATE}' AND d.status <> 'revoked'
                  AND d.organization_id = OLD.organization_id AND d.user_id = OLD.user_id
                  AND d.branch_id = OLD.branch_id;
            ELSIF NEW.status = 'suspended' AND OLD.status <> 'suspended' THEN
                UPDATE salonos.memberships d SET status = 'suspended', suspended_by_parent = true
                FROM salonos.roles dr
                WHERE dr.id = d.role_id AND dr.key = '{DELEGATE}' AND d.status = 'active'
                  AND d.organization_id = OLD.organization_id AND d.user_id = OLD.user_id
                  AND d.branch_id = OLD.branch_id;
            ELSIF NEW.status = 'active' AND OLD.status = 'suspended' THEN
                -- only what the parent's own suspension suspended comes back
                UPDATE salonos.memberships d SET status = 'active', suspended_by_parent = false
                FROM salonos.roles dr
                WHERE dr.id = d.role_id AND dr.key = '{DELEGATE}' AND d.status = 'suspended'
                  AND d.suspended_by_parent
                  AND d.organization_id = OLD.organization_id AND d.user_id = OLD.user_id
                  AND d.branch_id = OLD.branch_id;
            END IF;
            RETURN NULL;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.cascade_delegation_lifecycle() FROM PUBLIC")
    _x("""
        CREATE TRIGGER trg_memberships_lifecycle_cascade
        AFTER UPDATE ON salonos.memberships
        FOR EACH ROW EXECUTE FUNCTION salonos_private.cascade_delegation_lifecycle()
    """)

    # ---- review follow-up: a customer link can never mix organizations
    _x("""
        ALTER TABLE salonos.customer_branch_links
        ADD CONSTRAINT fk_customer_branch_links_org_customer_composite
        FOREIGN KEY (organization_id, customer_id) REFERENCES salonos.customers (organization_id, id)
        ON DELETE RESTRICT
    """)


def downgrade() -> None:
    _x(
        "ALTER TABLE salonos.customer_branch_links "
        "DROP CONSTRAINT fk_customer_branch_links_org_customer_composite"
    )
    _x("DROP TRIGGER trg_memberships_lifecycle_cascade ON salonos.memberships")
    _x("DROP TRIGGER trg_memberships_lifecycle_guard ON salonos.memberships")
    _x(f"DROP FUNCTION {PRIV}.cascade_delegation_lifecycle()")
    _x(f"DROP FUNCTION {PRIV}.guard_delegation_membership()")
    _x(f"DROP FUNCTION {PRIV}.delegation_parent_active(uuid, uuid, uuid)")
    # Delegations that the parent suspended stay suspended (the safe direction); only the marker is dropped.
    _x("ALTER TABLE salonos.memberships DROP COLUMN suspended_by_parent")
