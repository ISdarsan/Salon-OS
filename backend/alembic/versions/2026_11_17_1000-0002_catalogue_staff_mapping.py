"""Phase 3: service catalogue, staff, product master and service-product mapping.

Revision ID: 0002_catalogue_staff_mapping
Revises: 0001_foundation
Create Date: 2026-11-17

Design notes (see docs/architecture/PHASE3_DESIGN.md):
  * Nothing business-specific is seeded: only the new permission keys and their role bundles.
  * Every table carries organization_id; branch-scoped rows also carry branch_id. Composite foreign keys
    guarantee a child row can never reference a parent from another organization.
  * Every table has RLS enabled and forced; the application role gets column-level UPDATE grants and no DELETE.
    "Removal" is a status change (or is_active=false on pure join tables).
  * Values the owner has not decided yet stay NULLABLE (durations, prices, default quantities) rather than
    being guessed.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_catalogue_staff_mapping"
down_revision: str | None = "0001_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
NIL = "'00000000-0000-0000-0000-000000000000'::uuid"

NEW_PERMISSIONS = [
    ("catalogue.read", "View the service catalogue and prices"),
    ("catalogue.manage", "Create and edit services, variants, prices and branch overrides"),
    ("staff.read", "View staff members and their branch assignments"),
    ("staff.manage", "Create and edit staff members, designations, assignments and skills"),
    ("product.read", "View the product master and product groups"),
    ("product.manage", "Create and edit products and product groups"),
    ("mapping.read", "View service-product consumption mappings"),
    ("mapping.manage", "Create, edit and approve service-product consumption mappings"),
]
ROLE_GRANTS = {
    "owner": [p[0] for p in NEW_PERMISSIONS],
    "branch_manager": ["catalogue.read", "staff.read", "product.read", "mapping.read"],
    "accountant": ["catalogue.read", "staff.read", "product.read", "mapping.read"],
    "staff": ["catalogue.read", "product.read", "mapping.read"],
    "customer": ["catalogue.read"],
}

TABLES = [
    "service_categories",
    "services",
    "service_variants",
    "branch_variant_overrides",
    "staff_designations",
    "staff_members",
    "staff_branch_assignments",
    "staff_service_skills",
    "products",
    "product_groups",
    "product_group_members",
    "service_product_mappings",
]

# table -> (read permission, manage permission) for tables whose rows are organization-level reference data
ORG_LEVEL = {
    "service_categories": ("catalogue.read", "catalogue.manage", True),
    "services": ("catalogue.read", "catalogue.manage", True),
    "service_variants": ("catalogue.read", "catalogue.manage", True),
    "staff_designations": ("staff.read", "staff.manage", True),
    "products": ("product.read", "product.manage", True),
    "product_groups": ("product.read", "product.manage", True),
    "product_group_members": ("product.read", "product.manage", False),  # no status column
}

UPDATE_COLUMNS = {
    "service_categories": "name, sort_order, status",
    "services": "category_id, name, audience, description, duration_minutes, buffer_minutes, is_best_seller, status, source_reference",
    "service_variants": "label, variant_type, sort_order, regular_price, member_price, member_available, is_starting_price, duration_minutes, status",
    "branch_variant_overrides": "is_available, regular_price, member_price, status",
    "staff_designations": "name, sort_order, status",
    "staff_members": "full_name, display_name, designation_id, user_profile_id, phone, email, joined_on, status",
    "staff_branch_assignments": "is_primary, status",
    "staff_service_skills": "is_active",
    "products": "name, brand, product_line, kind, base_unit, pack_size, sku, barcode, shade_code, status, source_reference",
    "product_groups": "name, description, base_unit, status, source_reference",
    "product_group_members": "is_active",
    "service_product_mappings": "variant_id, quantity_mode, quantity, quantity_min, quantity_max, unit, effective_from, effective_to, status, source_text, notes, approved_by, approved_at",
}

TIMESTAMPED = [t for t in TABLES if t not in ("staff_service_skills", "product_group_members")]


def _x(sql: str) -> None:
    op.execute(sql)


def _org_fk(table: str) -> str:
    return (
        f"CONSTRAINT fk_{table}_organization_id_organizations FOREIGN KEY (organization_id) "
        "REFERENCES salonos.organizations (id) ON DELETE RESTRICT"
    )


def _comp_fk(table: str, column: str, parent: str, short: str | None = None) -> str:
    name = f"fk_{table}_org_{short or column}_{parent}"
    return (
        f"CONSTRAINT {name} FOREIGN KEY (organization_id, {column}) "
        f"REFERENCES salonos.{parent} (organization_id, id) ON DELETE RESTRICT"
    )


def upgrade() -> None:
    # ------------------------------------------------------------------ helper functions
    _x("""
        CREATE FUNCTION salonos_private.has_permission_anywhere(p_org uuid, p_permission text) RETURNS boolean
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
    """)

    # Does this branch belong to this organization? Used after a grant has already been verified, so a role that
    # holds a branch-scoped permission (but not branch.read) can still address its own branch.
    _x("""
        CREATE FUNCTION salonos_private.branch_belongs_to_org(p_org uuid, p_branch uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (SELECT 1 FROM salonos.branches b WHERE b.id = p_branch AND b.organization_id = p_org)
        $$
    """)

    # ------------------------------------------------------------------ tables
    _x(f"""
        CREATE TABLE salonos.service_categories (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            name varchar(120) NOT NULL,
            sort_order integer NOT NULL DEFAULT 0,
            status varchar(20) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_service_categories PRIMARY KEY (id),
            CONSTRAINT uq_service_categories_org_id UNIQUE (organization_id, id),
            {_org_fk("service_categories")},
            CONSTRAINT ck_service_categories_status CHECK (status IN ('active','inactive','archived'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_service_categories_name ON salonos.service_categories
          (organization_id, lower(name)) WHERE status <> 'archived'""")

    _x(f"""
        CREATE TABLE salonos.services (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            category_id uuid,
            name varchar(200) NOT NULL,
            audience varchar(10) NOT NULL DEFAULT 'all',
            description text,
            duration_minutes integer,
            buffer_minutes integer NOT NULL DEFAULT 0,
            is_best_seller boolean NOT NULL DEFAULT false,
            status varchar(20) NOT NULL DEFAULT 'draft',
            source varchar(20) NOT NULL DEFAULT 'manual',
            source_reference text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_services PRIMARY KEY (id),
            CONSTRAINT uq_services_org_id UNIQUE (organization_id, id),
            {_org_fk("services")},
            {_comp_fk("services", "category_id", "service_categories")},
            CONSTRAINT ck_services_audience CHECK (audience IN ('all','women','men')),
            CONSTRAINT ck_services_status CHECK (status IN ('draft','active','inactive','archived')),
            CONSTRAINT ck_services_source CHECK (source IN ('manual','import')),
            CONSTRAINT ck_services_duration CHECK (duration_minutes IS NULL OR (duration_minutes > 0 AND duration_minutes <= 1440)),
            CONSTRAINT ck_services_buffer CHECK (buffer_minutes >= 0 AND buffer_minutes <= 240)
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_services_name ON salonos.services
          (organization_id, audience, lower(name)) WHERE status <> 'archived'""")
    _x("CREATE INDEX ix_services_category_id ON salonos.services (organization_id, category_id)")

    _x(f"""
        CREATE TABLE salonos.service_variants (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            service_id uuid NOT NULL,
            label varchar(80),
            variant_type varchar(20) NOT NULL DEFAULT 'standard',
            sort_order integer NOT NULL DEFAULT 0,
            regular_price numeric(12,2),
            member_price numeric(12,2),
            member_available boolean NOT NULL DEFAULT true,
            is_starting_price boolean NOT NULL DEFAULT false,
            duration_minutes integer,
            status varchar(20) NOT NULL DEFAULT 'draft',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_service_variants PRIMARY KEY (id),
            CONSTRAINT uq_service_variants_org_id UNIQUE (organization_id, id),
            CONSTRAINT uq_service_variants_service_id UNIQUE (service_id, id),
            {_org_fk("service_variants")},
            {_comp_fk("service_variants", "service_id", "services")},
            CONSTRAINT ck_service_variants_type CHECK (variant_type IN ('standard','hair_length','area','quantity','other')),
            CONSTRAINT ck_service_variants_status CHECK (status IN ('draft','active','inactive','archived')),
            CONSTRAINT ck_service_variants_prices CHECK (
                (regular_price IS NULL OR regular_price >= 0) AND (member_price IS NULL OR member_price >= 0)),
            CONSTRAINT ck_service_variants_member CHECK (member_available OR member_price IS NULL),
            CONSTRAINT ck_service_variants_duration CHECK (duration_minutes IS NULL OR (duration_minutes > 0 AND duration_minutes <= 1440))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_service_variants_label ON salonos.service_variants
          (service_id, lower(label)) WHERE label IS NOT NULL AND status <> 'archived'""")
    _x("""CREATE UNIQUE INDEX ux_service_variants_standard ON salonos.service_variants
          (service_id) WHERE label IS NULL AND status <> 'archived'""")

    _x(f"""
        CREATE TABLE salonos.branch_variant_overrides (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            variant_id uuid NOT NULL,
            is_available boolean NOT NULL DEFAULT true,
            regular_price numeric(12,2),
            member_price numeric(12,2),
            status varchar(20) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_branch_variant_overrides PRIMARY KEY (id),
            CONSTRAINT uq_branch_variant_overrides_pair UNIQUE (branch_id, variant_id),
            {_org_fk("branch_variant_overrides")},
            {_comp_fk("branch_variant_overrides", "branch_id", "branches")},
            {_comp_fk("branch_variant_overrides", "variant_id", "service_variants")},
            CONSTRAINT ck_branch_variant_overrides_status CHECK (status IN ('active','archived')),
            CONSTRAINT ck_branch_variant_overrides_prices CHECK (
                (regular_price IS NULL OR regular_price >= 0) AND (member_price IS NULL OR member_price >= 0))
        )
    """)

    _x(f"""
        CREATE TABLE salonos.staff_designations (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            name varchar(120) NOT NULL,
            sort_order integer NOT NULL DEFAULT 0,
            status varchar(20) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_staff_designations PRIMARY KEY (id),
            CONSTRAINT uq_staff_designations_org_id UNIQUE (organization_id, id),
            {_org_fk("staff_designations")},
            CONSTRAINT ck_staff_designations_status CHECK (status IN ('active','inactive','archived'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_staff_designations_name ON salonos.staff_designations
          (organization_id, lower(name)) WHERE status <> 'archived'""")

    _x(f"""
        CREATE TABLE salonos.staff_members (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            full_name varchar(200) NOT NULL,
            display_name varchar(120),
            designation_id uuid,
            user_profile_id uuid,
            phone varchar(32),
            email varchar(320),
            joined_on date,
            status varchar(20) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_staff_members PRIMARY KEY (id),
            CONSTRAINT uq_staff_members_org_id UNIQUE (organization_id, id),
            {_org_fk("staff_members")},
            {_comp_fk("staff_members", "designation_id", "staff_designations")},
            CONSTRAINT fk_staff_members_user_profile_id_user_profiles FOREIGN KEY (user_profile_id)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT,
            CONSTRAINT ck_staff_members_status CHECK (status IN ('active','inactive','archived'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_staff_members_user ON salonos.staff_members
          (organization_id, user_profile_id) WHERE user_profile_id IS NOT NULL""")

    _x(f"""
        CREATE TABLE salonos.staff_branch_assignments (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            staff_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            is_primary boolean NOT NULL DEFAULT false,
            status varchar(20) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_staff_branch_assignments PRIMARY KEY (id),
            CONSTRAINT uq_staff_branch_assignments_pair UNIQUE (staff_id, branch_id),
            {_org_fk("staff_branch_assignments")},
            {_comp_fk("staff_branch_assignments", "staff_id", "staff_members")},
            {_comp_fk("staff_branch_assignments", "branch_id", "branches")},
            CONSTRAINT ck_staff_branch_assignments_status CHECK (status IN ('active','ended'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_staff_branch_assignments_primary ON salonos.staff_branch_assignments
          (staff_id) WHERE is_primary AND status = 'active'""")
    _x("CREATE INDEX ix_staff_branch_assignments_branch ON salonos.staff_branch_assignments (organization_id, branch_id)")

    _x(f"""
        CREATE TABLE salonos.staff_service_skills (
            organization_id uuid NOT NULL,
            staff_id uuid NOT NULL,
            service_id uuid NOT NULL,
            is_active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_staff_service_skills PRIMARY KEY (staff_id, service_id),
            {_org_fk("staff_service_skills")},
            {_comp_fk("staff_service_skills", "staff_id", "staff_members")},
            {_comp_fk("staff_service_skills", "service_id", "services")}
        )
    """)

    _x(f"""
        CREATE TABLE salonos.products (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            name varchar(200) NOT NULL,
            brand varchar(120),
            product_line varchar(120),
            kind varchar(12) NOT NULL DEFAULT 'consumable',
            base_unit varchar(8) NOT NULL,
            pack_size numeric(12,3),
            sku varchar(80),
            barcode varchar(80),
            shade_code varchar(40),
            status varchar(20) NOT NULL DEFAULT 'draft',
            source varchar(20) NOT NULL DEFAULT 'manual',
            source_reference text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_products PRIMARY KEY (id),
            CONSTRAINT uq_products_org_id UNIQUE (organization_id, id),
            {_org_fk("products")},
            CONSTRAINT ck_products_kind CHECK (kind IN ('consumable','retail')),
            CONSTRAINT ck_products_unit CHECK (base_unit IN ('g','ml','piece','kit')),
            CONSTRAINT ck_products_status CHECK (status IN ('draft','active','inactive','archived')),
            CONSTRAINT ck_products_source CHECK (source IN ('manual','import')),
            CONSTRAINT ck_products_pack CHECK (pack_size IS NULL OR pack_size > 0)
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_products_identity ON salonos.products
          (organization_id, kind, lower(coalesce(brand, '')), lower(name), lower(coalesce(shade_code, '')))
          WHERE status <> 'archived'""")
    _x("""CREATE UNIQUE INDEX ux_products_barcode ON salonos.products (organization_id, barcode)
          WHERE barcode IS NOT NULL AND status <> 'archived'""")

    _x(f"""
        CREATE TABLE salonos.product_groups (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            name varchar(200) NOT NULL,
            description text,
            base_unit varchar(8) NOT NULL,
            status varchar(20) NOT NULL DEFAULT 'draft',
            source varchar(20) NOT NULL DEFAULT 'manual',
            source_reference text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_product_groups PRIMARY KEY (id),
            CONSTRAINT uq_product_groups_org_id UNIQUE (organization_id, id),
            {_org_fk("product_groups")},
            CONSTRAINT ck_product_groups_unit CHECK (base_unit IN ('g','ml','piece','kit')),
            CONSTRAINT ck_product_groups_status CHECK (status IN ('draft','active','inactive','archived')),
            CONSTRAINT ck_product_groups_source CHECK (source IN ('manual','import'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_product_groups_name ON salonos.product_groups
          (organization_id, lower(name)) WHERE status <> 'archived'""")

    _x(f"""
        CREATE TABLE salonos.product_group_members (
            organization_id uuid NOT NULL,
            group_id uuid NOT NULL,
            product_id uuid NOT NULL,
            is_active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_product_group_members PRIMARY KEY (group_id, product_id),
            {_org_fk("product_group_members")},
            {_comp_fk("product_group_members", "group_id", "product_groups")},
            {_comp_fk("product_group_members", "product_id", "products")}
        )
    """)

    _x(f"""
        CREATE TABLE salonos.service_product_mappings (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid,
            service_id uuid NOT NULL,
            variant_id uuid,
            product_id uuid,
            product_group_id uuid,
            quantity_mode varchar(10) NOT NULL,
            quantity numeric(12,3),
            quantity_min numeric(12,3),
            quantity_max numeric(12,3),
            unit varchar(8),
            effective_from date NOT NULL DEFAULT current_date,
            effective_to date,
            status varchar(20) NOT NULL DEFAULT 'draft',
            source varchar(20) NOT NULL DEFAULT 'manual',
            source_reference text,
            source_text text,
            notes text,
            approved_by uuid,
            approved_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_service_product_mappings PRIMARY KEY (id),
            {_org_fk("service_product_mappings")},
            {_comp_fk("service_product_mappings", "branch_id", "branches")},
            {_comp_fk("service_product_mappings", "service_id", "services")},
            {_comp_fk("service_product_mappings", "product_id", "products")},
            {_comp_fk("service_product_mappings", "product_group_id", "product_groups", "group_id")},
            CONSTRAINT fk_service_product_mappings_service_variant FOREIGN KEY (service_id, variant_id)
                REFERENCES salonos.service_variants (service_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_service_product_mappings_approved_by_user_profiles FOREIGN KEY (approved_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT,
            CONSTRAINT ck_service_product_mappings_target CHECK (
                (product_id IS NOT NULL)::int + (product_group_id IS NOT NULL)::int = 1),
            CONSTRAINT ck_service_product_mappings_mode CHECK (quantity_mode IN ('fixed','range','actual','excluded')),
            CONSTRAINT ck_service_product_mappings_unit CHECK (unit IS NULL OR unit IN ('g','ml','piece','kit')),
            CONSTRAINT ck_service_product_mappings_quantities CHECK (
                (quantity_mode = 'fixed' AND quantity IS NOT NULL AND quantity > 0
                    AND quantity_min IS NULL AND quantity_max IS NULL AND unit IS NOT NULL)
             OR (quantity_mode = 'range' AND quantity IS NULL AND quantity_min IS NOT NULL AND quantity_max IS NOT NULL
                    AND quantity_min >= 0 AND quantity_max >= quantity_min AND unit IS NOT NULL)
             OR (quantity_mode = 'actual' AND quantity IS NULL AND quantity_min IS NULL AND quantity_max IS NULL
                    AND unit IS NOT NULL)
             OR (quantity_mode = 'excluded' AND quantity IS NULL AND quantity_min IS NULL AND quantity_max IS NULL)),
            CONSTRAINT ck_service_product_mappings_dates CHECK (effective_to IS NULL OR effective_to >= effective_from),
            CONSTRAINT ck_service_product_mappings_status CHECK (status IN ('draft','active','archived')),
            CONSTRAINT ck_service_product_mappings_source CHECK (source IN ('manual','import')),
            CONSTRAINT ck_service_product_mappings_approval CHECK (status <> 'active' OR approved_at IS NOT NULL)
        )
    """)
    _x(f"""CREATE UNIQUE INDEX ux_service_product_mappings_line ON salonos.service_product_mappings
          (organization_id, coalesce(branch_id, {NIL}), service_id, coalesce(variant_id, {NIL}),
           coalesce(product_id, {NIL}), coalesce(product_group_id, {NIL}), effective_from)
          WHERE status <> 'archived'""")
    _x("CREATE INDEX ix_service_product_mappings_service ON salonos.service_product_mappings (organization_id, service_id)")

    # ------------------------------------------------------------------ updated_at triggers
    for table in TIMESTAMPED:
        _x(f"""CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON salonos.{table}
               FOR EACH ROW EXECUTE FUNCTION salonos_private.set_updated_at()""")

    # ------------------------------------------------------------------ staff access helper (needs the tables)
    _x("""
        CREATE FUNCTION salonos_private.can_access_staff(p_org uuid, p_staff uuid, p_permission text) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT salonos_private.has_permission(p_org, NULL, p_permission)
                OR EXISTS (
                    SELECT 1 FROM salonos.staff_branch_assignments a
                    WHERE a.staff_id = p_staff AND a.organization_id = p_org AND a.status = 'active'
                      AND salonos_private.has_permission(p_org, a.branch_id, p_permission)
                )
        $$
    """)

    # ------------------------------------------------------------------ privileges
    _x(f"""GRANT EXECUTE ON FUNCTION salonos_private.has_permission_anywhere(uuid, text),
                                     salonos_private.can_access_staff(uuid, uuid, text),
                                     salonos_private.branch_belongs_to_org(uuid, uuid) TO {APP_ROLE}""")
    _x("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA salonos_private FROM PUBLIC")
    _x(f"""GRANT EXECUTE ON FUNCTION salonos_private.has_permission_anywhere(uuid, text),
                                     salonos_private.can_access_staff(uuid, uuid, text) TO {APP_ROLE}""")
    _x("REVOKE ALL ON ALL TABLES IN SCHEMA salonos FROM PUBLIC")
    for table in TABLES:
        _x(f"GRANT SELECT, INSERT ON salonos.{table} TO {APP_ROLE}")
        _x(f"GRANT UPDATE ({UPDATE_COLUMNS[table]}) ON salonos.{table} TO {APP_ROLE}")
    # Re-assert the Supabase hardening for the tables created above (idempotent).
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA salonos FROM %I', r);
                    EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA salonos_private FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)

    # ------------------------------------------------------------------ row-level security
    for table in TABLES:
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")

    # Organization-level reference data: readable through ANY grant carrying <read>; only organization-wide
    # <manage> holders write. Non-managers only ever see active rows (drafts/inactive stay with managers).
    for table, (read, manage, has_status) in ORG_LEVEL.items():
        visible = f"salonos_private.has_permission_anywhere(organization_id, '{read}')"
        if has_status:
            visible += f" AND (status = 'active' OR salonos_private.has_permission(organization_id, NULL, '{manage}'))"
        _x(f"CREATE POLICY {table}_select ON salonos.{table} FOR SELECT TO {APP_ROLE} USING ({visible})")
        writable = f"salonos_private.has_permission(organization_id, NULL, '{manage}')"
        _x(f"CREATE POLICY {table}_insert ON salonos.{table} FOR INSERT TO {APP_ROLE} WITH CHECK ({writable})")
        _x(
            f"CREATE POLICY {table}_update ON salonos.{table} FOR UPDATE TO {APP_ROLE} "
            f"USING ({writable}) WITH CHECK ({writable})"
        )

    # Branch-level price/availability overrides: visible to org-wide grants and to that branch; writable the
    # same way. Granting `catalogue.manage` to a branch-scoped role therefore enables branch overrides with
    # no code change (whether managers should have it is an open owner decision, P3-03).
    _x(f"""CREATE POLICY branch_variant_overrides_select ON salonos.branch_variant_overrides FOR SELECT TO {APP_ROLE}
           USING (salonos_private.has_permission(organization_id, branch_id, 'catalogue.read')
                  AND (status = 'active' OR salonos_private.has_permission(organization_id, branch_id, 'catalogue.manage')))""")
    for op_name, clause in (("insert", "WITH CHECK"),):
        _x(f"""CREATE POLICY branch_variant_overrides_{op_name} ON salonos.branch_variant_overrides FOR INSERT TO {APP_ROLE}
               {clause} (salonos_private.has_permission(organization_id, branch_id, 'catalogue.manage'))""")
    _x(f"""CREATE POLICY branch_variant_overrides_update ON salonos.branch_variant_overrides FOR UPDATE TO {APP_ROLE}
           USING (salonos_private.has_permission(organization_id, branch_id, 'catalogue.manage'))
           WITH CHECK (salonos_private.has_permission(organization_id, branch_id, 'catalogue.manage'))""")

    # Staff: visible through org-wide staff.read, or when assigned to a branch the caller may read staff of.
    _x(f"""CREATE POLICY staff_members_select ON salonos.staff_members FOR SELECT TO {APP_ROLE}
           USING (salonos_private.can_access_staff(organization_id, id, 'staff.read')
                  AND (status = 'active' OR salonos_private.has_permission(organization_id, NULL, 'staff.manage')))""")
    _x(f"""CREATE POLICY staff_branch_assignments_select ON salonos.staff_branch_assignments FOR SELECT TO {APP_ROLE}
           USING (salonos_private.has_permission(organization_id, branch_id, 'staff.read'))""")
    _x(f"""CREATE POLICY staff_service_skills_select ON salonos.staff_service_skills FOR SELECT TO {APP_ROLE}
           USING (salonos_private.can_access_staff(organization_id, staff_id, 'staff.read'))""")
    for table in ("staff_members", "staff_branch_assignments", "staff_service_skills"):
        writable = "salonos_private.has_permission(organization_id, NULL, 'staff.manage')"
        _x(f"CREATE POLICY {table}_insert ON salonos.{table} FOR INSERT TO {APP_ROLE} WITH CHECK ({writable})")
        _x(f"CREATE POLICY {table}_update ON salonos.{table} FOR UPDATE TO {APP_ROLE} USING ({writable}) WITH CHECK ({writable})")

    # Mappings: organization defaults (branch_id NULL) readable through any mapping.read grant; branch overrides
    # only by org-wide grants or that branch. has_permission(org, NULL, ...) means "organization-wide only".
    _x(f"""CREATE POLICY service_product_mappings_select ON salonos.service_product_mappings FOR SELECT TO {APP_ROLE}
           USING (
             ((branch_id IS NULL AND salonos_private.has_permission_anywhere(organization_id, 'mapping.read'))
              OR (branch_id IS NOT NULL AND salonos_private.has_permission(organization_id, branch_id, 'mapping.read')))
             AND (status = 'active' OR salonos_private.has_permission(organization_id, branch_id, 'mapping.manage')))""")
    _x(f"""CREATE POLICY service_product_mappings_insert ON salonos.service_product_mappings FOR INSERT TO {APP_ROLE}
           WITH CHECK (salonos_private.has_permission(organization_id, branch_id, 'mapping.manage'))""")
    _x(f"""CREATE POLICY service_product_mappings_update ON salonos.service_product_mappings FOR UPDATE TO {APP_ROLE}
           USING (salonos_private.has_permission(organization_id, branch_id, 'mapping.manage'))
           WITH CHECK (salonos_private.has_permission(organization_id, branch_id, 'mapping.manage'))""")

    # ------------------------------------------------------------------ permissions and role bundles (reference data)
    for key, description in NEW_PERMISSIONS:
        _x(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    for role, perms in ROLE_GRANTS.items():
        for perm in perms:
            _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
                   SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p WHERE r.key = '{role}' AND p.key = '{perm}'""")


def downgrade() -> None:
    keys = ", ".join(f"'{p[0]}'" for p in NEW_PERMISSIONS)
    _x(f"DELETE FROM salonos.role_permissions WHERE permission_id IN (SELECT id FROM salonos.permissions WHERE key IN ({keys}))")
    _x(f"DELETE FROM salonos.permissions WHERE key IN ({keys})")
    for table in reversed(TABLES):
        _x(f"DROP TABLE IF EXISTS salonos.{table}")
    _x("DROP FUNCTION IF EXISTS salonos_private.can_access_staff(uuid, uuid, text)")
    _x("DROP FUNCTION IF EXISTS salonos_private.branch_belongs_to_org(uuid, uuid)")
    _x("DROP FUNCTION IF EXISTS salonos_private.has_permission_anywhere(uuid, text)")
