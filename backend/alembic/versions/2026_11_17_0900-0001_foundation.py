"""Foundation: tenancy tables, roles/permissions, audit log, row-level security.

Revision ID: 0001_foundation
Revises:
Create Date: 2026-11-17

Security model (see docs/architecture/SECURITY_ARCHITECTURE.md):
  * All objects live in schemas `salonos` (tables) and `salonos_private` (helper functions).
  * Ordinary application queries run as the restricted, NOBYPASSRLS role `salonos_app`
    (the API issues `SET LOCAL ROLE salonos_app` per transaction).
  * Every table has RLS ENABLED and FORCED. Policies identify the caller through the
    transaction-local setting `app.auth_user_id`, which the API sets only after verifying a JWT.
  * Access is decided from verified rows in `memberships`, never from client-supplied values.
  * Supabase-managed schemas (auth, storage, ...) are not touched.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001_foundation"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"

TABLES = [
    "organizations",
    "branches",
    "user_profiles",
    "roles",
    "permissions",
    "role_permissions",
    "memberships",
    "audit_logs",
]

PERMISSIONS = [
    ("organization.read", "View the organization a user belongs to"),
    ("organization.manage", "Edit organization settings"),
    ("branch.read", "View branches"),
    ("branch.manage", "Create and edit branches"),
    ("user.read", "View users and their memberships"),
    ("user.manage", "Grant, change and revoke memberships"),
    ("audit.read", "View the audit log"),
]

# key, name, description, allows_org_wide, allows_branch_scoped, permissions
ROLES = [
    (
        "owner",
        "Owner",
        "Central owner with full access across the organization",
        True,
        False,
        [p[0] for p in PERMISSIONS],
    ),
    (
        "branch_manager",
        "Branch Admin / Manager",
        "Runs one or more assigned branches",
        False,
        True,
        ["organization.read", "branch.read", "user.read", "audit.read"],
    ),
    (
        "accountant",
        "Accountant",
        "Finance access; scope (all branches or assigned) is set per membership",
        True,
        True,
        ["organization.read", "branch.read", "audit.read"],
    ),
    (
        "staff",
        "Staff",
        "Salon staff working in assigned branches",
        False,
        True,
        ["organization.read", "branch.read"],
    ),
    (
        "customer",
        "Customer",
        "Salon customer",
        True,
        False,
        ["organization.read", "branch.read"],
    ),
]


def _exec(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    # ------------------------------------------------------------------ schemas & role
    _exec("CREATE SCHEMA salonos")
    _exec("CREATE SCHEMA salonos_private")
    _exec(f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} NOLOGIN NOBYPASSRLS NOINHERIT;
            END IF;
            -- The connecting (migration/owner) role must be able to SET ROLE to the app role.
            IF NOT pg_has_role(current_user, '{APP_ROLE}', 'MEMBER') THEN
                EXECUTE format('GRANT {APP_ROLE} TO %I', current_user);
            END IF;
        END $$;
    """)

    # ------------------------------------------------------------------ tables
    _exec("""
        CREATE TABLE salonos.organizations (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            name varchar(200) NOT NULL,
            slug varchar(80) NOT NULL,
            status varchar(20) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_organizations PRIMARY KEY (id),
            CONSTRAINT uq_organizations_slug UNIQUE (slug),
            CONSTRAINT ck_organizations_status CHECK (status IN ('active', 'suspended', 'archived')),
            CONSTRAINT ck_organizations_slug_format CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$')
        )
    """)
    _exec("""
        CREATE TABLE salonos.branches (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            name varchar(200) NOT NULL,
            branch_code varchar(40) NOT NULL,
            address varchar(500),
            city varchar(120),
            state varchar(120),
            country varchar(120),
            status varchar(20) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_branches PRIMARY KEY (id),
            CONSTRAINT fk_branches_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT uq_branches_org_code UNIQUE (organization_id, branch_code),
            CONSTRAINT uq_branches_org_id UNIQUE (organization_id, id),
            CONSTRAINT ck_branches_status CHECK (status IN ('active', 'inactive', 'archived'))
        )
    """)
    _exec("CREATE INDEX ix_branches_organization_id ON salonos.branches (organization_id)")

    _exec("""
        CREATE TABLE salonos.user_profiles (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            auth_user_id uuid NOT NULL,
            full_name varchar(200),
            email varchar(320),
            phone varchar(32),
            status varchar(20) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_user_profiles PRIMARY KEY (id),
            CONSTRAINT uq_user_profiles_auth_user_id UNIQUE (auth_user_id),
            CONSTRAINT ck_user_profiles_status CHECK (status IN ('active', 'suspended', 'archived'))
        )
    """)

    _exec("""
        CREATE TABLE salonos.permissions (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            key varchar(80) NOT NULL,
            description varchar(300) NOT NULL,
            CONSTRAINT pk_permissions PRIMARY KEY (id),
            CONSTRAINT uq_permissions_key UNIQUE (key)
        )
    """)
    _exec("""
        CREATE TABLE salonos.roles (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            key varchar(60) NOT NULL,
            name varchar(120) NOT NULL,
            description varchar(300),
            allows_org_wide boolean NOT NULL DEFAULT false,
            allows_branch_scoped boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_roles PRIMARY KEY (id),
            CONSTRAINT uq_roles_key UNIQUE (key),
            CONSTRAINT ck_roles_scope_allowed CHECK (allows_org_wide OR allows_branch_scoped)
        )
    """)
    _exec("""
        CREATE TABLE salonos.role_permissions (
            role_id uuid NOT NULL,
            permission_id uuid NOT NULL,
            CONSTRAINT pk_role_permissions PRIMARY KEY (role_id, permission_id),
            CONSTRAINT fk_role_permissions_role_id_roles
                FOREIGN KEY (role_id) REFERENCES salonos.roles (id) ON DELETE CASCADE,
            CONSTRAINT fk_role_permissions_permission_id_permissions
                FOREIGN KEY (permission_id) REFERENCES salonos.permissions (id) ON DELETE CASCADE
        )
    """)

    _exec("""
        CREATE TABLE salonos.memberships (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid,
            user_id uuid NOT NULL,
            role_id uuid NOT NULL,
            status varchar(20) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_memberships PRIMARY KEY (id),
            CONSTRAINT fk_memberships_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_memberships_org_branch_branches
                FOREIGN KEY (organization_id, branch_id) REFERENCES salonos.branches (organization_id, id)
                ON DELETE RESTRICT,
            CONSTRAINT fk_memberships_user_id_user_profiles
                FOREIGN KEY (user_id) REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT,
            CONSTRAINT fk_memberships_role_id_roles
                FOREIGN KEY (role_id) REFERENCES salonos.roles (id) ON DELETE RESTRICT,
            CONSTRAINT ck_memberships_status CHECK (status IN ('active', 'suspended', 'revoked'))
        )
    """)
    _exec("""
        CREATE UNIQUE INDEX uq_memberships_org_wide
            ON salonos.memberships (user_id, organization_id, role_id) WHERE branch_id IS NULL
    """)
    _exec("""
        CREATE UNIQUE INDEX uq_memberships_branch_scoped
            ON salonos.memberships (user_id, organization_id, branch_id, role_id) WHERE branch_id IS NOT NULL
    """)
    _exec("CREATE INDEX ix_memberships_user_id ON salonos.memberships (user_id)")
    _exec("CREATE INDEX ix_memberships_organization_id ON salonos.memberships (organization_id)")

    _exec("""
        CREATE TABLE salonos.audit_logs (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            occurred_at timestamptz NOT NULL DEFAULT now(),
            actor_user_id uuid,
            organization_id uuid,
            branch_id uuid,
            action varchar(100) NOT NULL,
            resource_type varchar(100) NOT NULL,
            resource_id varchar(100),
            metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
            CONSTRAINT pk_audit_logs PRIMARY KEY (id),
            CONSTRAINT ck_audit_logs_branch_requires_org CHECK (branch_id IS NULL OR organization_id IS NOT NULL),
            CONSTRAINT fk_audit_logs_actor_user_id_user_profiles
                FOREIGN KEY (actor_user_id) REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT,
            CONSTRAINT fk_audit_logs_organization_id_organizations
                FOREIGN KEY (organization_id) REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_audit_logs_org_branch_branches
                FOREIGN KEY (organization_id, branch_id) REFERENCES salonos.branches (organization_id, id)
                ON DELETE RESTRICT
        )
    """)
    _exec("CREATE INDEX ix_audit_logs_org_occurred ON salonos.audit_logs (organization_id, occurred_at)")
    _exec("CREATE INDEX ix_audit_logs_actor ON salonos.audit_logs (actor_user_id)")
    _exec("CREATE INDEX ix_audit_logs_resource ON salonos.audit_logs (resource_type, resource_id)")

    # ------------------------------------------------------------------ trigger functions
    _exec("""
        CREATE FUNCTION salonos_private.set_updated_at() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            NEW.updated_at := now();
            RETURN NEW;
        END $$
    """)
    for table in ("organizations", "branches", "user_profiles", "roles", "memberships"):
        _exec(f"""
            CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON salonos.{table}
            FOR EACH ROW EXECUTE FUNCTION salonos_private.set_updated_at()
        """)

    _exec("""
        CREATE FUNCTION salonos_private.reject_audit_mutation() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only (% not allowed)', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END $$
    """)
    _exec("""
        CREATE TRIGGER trg_audit_logs_immutable BEFORE UPDATE OR DELETE ON salonos.audit_logs
        FOR EACH ROW EXECUTE FUNCTION salonos_private.reject_audit_mutation()
    """)
    _exec("""
        CREATE TRIGGER trg_audit_logs_no_truncate BEFORE TRUNCATE ON salonos.audit_logs
        FOR EACH STATEMENT EXECUTE FUNCTION salonos_private.reject_audit_mutation()
    """)

    # A role only accepts the scopes it declares (e.g. an owner can never be limited to one branch).
    _exec("""
        CREATE FUNCTION salonos_private.check_membership_scope() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE r record;
        BEGIN
            SELECT allows_org_wide, allows_branch_scoped INTO r FROM salonos.roles WHERE id = NEW.role_id;
            IF NEW.branch_id IS NULL AND NOT r.allows_org_wide THEN
                RAISE EXCEPTION 'this role cannot hold an organization-wide membership'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.branch_id IS NOT NULL AND NOT r.allows_branch_scoped THEN
                RAISE EXCEPTION 'this role cannot hold a branch-scoped membership'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    _exec("""
        CREATE TRIGGER trg_memberships_scope BEFORE INSERT OR UPDATE OF role_id, branch_id
        ON salonos.memberships FOR EACH ROW EXECUTE FUNCTION salonos_private.check_membership_scope()
    """)

    # ------------------------------------------------------------------ RLS helper functions
    # SECURITY DEFINER so they can read membership data without recursing into RLS. They take no
    # identity from their arguments: the caller is always derived from `app.auth_user_id`.
    _exec("""
        CREATE FUNCTION salonos_private.auth_user_id() RETURNS uuid
        LANGUAGE sql STABLE SET search_path = '' AS $$
            SELECT nullif(current_setting('app.auth_user_id', true), '')::uuid
        $$
    """)
    _exec("""
        CREATE FUNCTION salonos_private.current_profile_id() RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT up.id FROM salonos.user_profiles up
            WHERE up.auth_user_id = salonos_private.auth_user_id() AND up.status = 'active'
        $$
    """)
    _exec("""
        CREATE FUNCTION salonos_private.is_org_member(p_org uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1
                FROM salonos.memberships m
                JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
                JOIN salonos.organizations o ON o.id = m.organization_id AND o.status = 'active'
                WHERE up.auth_user_id = salonos_private.auth_user_id()
                  AND m.status = 'active'
                  AND m.organization_id = p_org
            )
        $$
    """)
    # p_branch IS NULL  -> organization-level check: only organization-wide memberships qualify.
    # p_branch NOT NULL -> branch-level check: org-wide memberships and a membership for that branch.
    _exec("""
        CREATE FUNCTION salonos_private.has_permission(p_org uuid, p_branch uuid, p_permission text)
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
    """)
    _exec("""
        CREATE FUNCTION salonos_private.can_read_profile(p_profile uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1 FROM salonos.memberships tm
                WHERE tm.user_id = p_profile AND tm.status = 'active'
                  AND salonos_private.has_permission(tm.organization_id, tm.branch_id, 'user.read')
            )
        $$
    """)

    # ------------------------------------------------------------------ privileges
    _exec("REVOKE ALL ON SCHEMA salonos, salonos_private FROM PUBLIC")
    _exec(f"GRANT USAGE ON SCHEMA salonos, salonos_private TO {APP_ROLE}")
    _exec("REVOKE ALL ON ALL TABLES IN SCHEMA salonos FROM PUBLIC")
    _exec("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA salonos_private FROM PUBLIC")
    _exec(f"""
        GRANT EXECUTE ON FUNCTION
            salonos_private.auth_user_id(),
            salonos_private.current_profile_id(),
            salonos_private.is_org_member(uuid),
            salonos_private.has_permission(uuid, uuid, text),
            salonos_private.can_read_profile(uuid)
        TO {APP_ROLE}
    """)
    for table in TABLES:
        _exec(f"GRANT SELECT ON salonos.{table} TO {APP_ROLE}")
    # Column-level UPDATE grants: tenant keys (organization_id, auth_user_id, ...) are immutable
    # for the app role, so a row can never be moved to another tenant by an UPDATE.
    _exec(f"GRANT UPDATE (name, status) ON salonos.organizations TO {APP_ROLE}")
    _exec(f"GRANT INSERT ON salonos.branches TO {APP_ROLE}")
    _exec(f"GRANT UPDATE (name, address, city, state, country, status) ON salonos.branches TO {APP_ROLE}")
    _exec(f"GRANT INSERT ON salonos.user_profiles TO {APP_ROLE}")
    _exec(f"GRANT UPDATE (full_name, email, phone) ON salonos.user_profiles TO {APP_ROLE}")
    _exec(f"GRANT INSERT ON salonos.memberships TO {APP_ROLE}")
    _exec(f"GRANT UPDATE (role_id, branch_id, status) ON salonos.memberships TO {APP_ROLE}")
    _exec(f"GRANT INSERT ON salonos.audit_logs TO {APP_ROLE}")
    # No DELETE (and no UPDATE on audit_logs) is granted to the app role anywhere.

    # Defence in depth for Supabase: never expose these tables to the Data API roles.
    _exec("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON SCHEMA salonos, salonos_private FROM %I', r);
                    EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA salonos FROM %I', r);
                    EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA salonos_private FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)

    # ------------------------------------------------------------------ row-level security
    for table in TABLES:
        _exec(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _exec(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")

    # organizations
    _exec(f"""
        CREATE POLICY organizations_select ON salonos.organizations FOR SELECT TO {APP_ROLE}
        USING (salonos_private.is_org_member(id))
    """)
    _exec(f"""
        CREATE POLICY organizations_update ON salonos.organizations FOR UPDATE TO {APP_ROLE}
        USING (salonos_private.has_permission(id, NULL, 'organization.manage'))
        WITH CHECK (salonos_private.has_permission(id, NULL, 'organization.manage'))
    """)

    # branches
    _exec(f"""
        CREATE POLICY branches_select ON salonos.branches FOR SELECT TO {APP_ROLE}
        USING (salonos_private.has_permission(organization_id, id, 'branch.read'))
    """)
    _exec(f"""
        CREATE POLICY branches_insert ON salonos.branches FOR INSERT TO {APP_ROLE}
        WITH CHECK (salonos_private.has_permission(organization_id, NULL, 'branch.manage'))
    """)
    _exec(f"""
        CREATE POLICY branches_update ON salonos.branches FOR UPDATE TO {APP_ROLE}
        USING (salonos_private.has_permission(organization_id, NULL, 'branch.manage'))
        WITH CHECK (salonos_private.has_permission(organization_id, NULL, 'branch.manage'))
    """)

    # user_profiles
    _exec(f"""
        CREATE POLICY user_profiles_select ON salonos.user_profiles FOR SELECT TO {APP_ROLE}
        USING (
            auth_user_id = salonos_private.auth_user_id()
            OR salonos_private.can_read_profile(id)
        )
    """)
    _exec(f"""
        CREATE POLICY user_profiles_insert ON salonos.user_profiles FOR INSERT TO {APP_ROLE}
        WITH CHECK (auth_user_id = salonos_private.auth_user_id())
    """)
    _exec(f"""
        CREATE POLICY user_profiles_update ON salonos.user_profiles FOR UPDATE TO {APP_ROLE}
        USING (auth_user_id = salonos_private.auth_user_id())
        WITH CHECK (auth_user_id = salonos_private.auth_user_id())
    """)

    # roles / permissions / role_permissions: read-only reference data for authenticated callers
    for table in ("roles", "permissions", "role_permissions"):
        _exec(f"""
            CREATE POLICY {table}_select ON salonos.{table} FOR SELECT TO {APP_ROLE}
            USING (salonos_private.auth_user_id() IS NOT NULL)
        """)

    # memberships: own rows, rows the caller may administer; only org-wide user.manage can write
    _exec(f"""
        CREATE POLICY memberships_select ON salonos.memberships FOR SELECT TO {APP_ROLE}
        USING (
            user_id = salonos_private.current_profile_id()
            OR salonos_private.has_permission(organization_id, branch_id, 'user.read')
        )
    """)
    _exec(f"""
        CREATE POLICY memberships_insert ON salonos.memberships FOR INSERT TO {APP_ROLE}
        WITH CHECK (salonos_private.has_permission(organization_id, NULL, 'user.manage'))
    """)
    _exec(f"""
        CREATE POLICY memberships_update ON salonos.memberships FOR UPDATE TO {APP_ROLE}
        USING (salonos_private.has_permission(organization_id, NULL, 'user.manage'))
        WITH CHECK (salonos_private.has_permission(organization_id, NULL, 'user.manage'))
    """)

    # audit_logs: insert only as yourself inside a tenant you belong to; read with audit.read
    _exec(f"""
        CREATE POLICY audit_logs_select ON salonos.audit_logs FOR SELECT TO {APP_ROLE}
        USING (
            (organization_id IS NULL AND actor_user_id = salonos_private.current_profile_id())
            OR (organization_id IS NOT NULL
                AND salonos_private.has_permission(organization_id, branch_id, 'audit.read'))
        )
    """)
    _exec(f"""
        CREATE POLICY audit_logs_insert ON salonos.audit_logs FOR INSERT TO {APP_ROLE}
        WITH CHECK (
            actor_user_id = salonos_private.current_profile_id()
            AND (organization_id IS NULL OR salonos_private.is_org_member(organization_id))
        )
    """)

    # ------------------------------------------------------------------ reference data
    for key, description in PERMISSIONS:
        _exec(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    for key, name, description, org_wide, branch_scoped, perms in ROLES:
        _exec(f"""
            INSERT INTO salonos.roles (key, name, description, allows_org_wide, allows_branch_scoped)
            VALUES ('{key}', '{name}', '{description}', {str(org_wide).lower()}, {str(branch_scoped).lower()})
        """)
        for perm in perms:
            _exec(f"""
                INSERT INTO salonos.role_permissions (role_id, permission_id)
                SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
                WHERE r.key = '{key}' AND p.key = '{perm}'
            """)


def downgrade() -> None:
    # Drops only objects created by this migration. The app role is left in place because it may
    # own privileges elsewhere; remove it manually with DROP ROLE if desired.
    _exec("DROP SCHEMA IF EXISTS salonos CASCADE")
    _exec("DROP SCHEMA IF EXISTS salonos_private CASCADE")
