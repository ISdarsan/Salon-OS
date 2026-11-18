"""Phase 7: consumable and retail inventory (append-only stock ledger, purchasing, transfers, consumption).

Revision ID: 0006_inventory
Revises: 0005_billing_payments
Create Date: 2026-11-21

Design notes (see docs/architecture/PHASE7_DESIGN.md):
  * Additive only. Migrations 0001-0005 are untouched and no existing object is altered. The Phase 3 product master
    (`products`) is reused; `product_inventory_profiles` adds the inventory facts that do not belong there.
  * `stock_movements` is an append-only ledger (no UPDATE/DELETE privilege, a guard trigger refuses them even to the
    table owner). A correction is a new `reversal`/`adjustment` row. `stock_levels` is the per-branch, per-product
    aggregate and is maintained ONLY by a trigger (the application role cannot write it); the trigger's upsert takes
    the row lock, so concurrent movements serialise and the aggregate always equals the ledger sum.
  * Negative stock is allowed and flagged (never blocked). Units are explicit: quantities are stored in the product's
    base unit (g, ml, piece, kit) together with the unit that was entered; `unit_conversions` holds the physical
    definitions (kg=1000 g, l=1000 ml). Nothing converts between g and ml or between a piece and a kit.
  * Nothing business-specific is seeded: no stock quantity, threshold, supplier, cost, price, tolerance, trigger or
    posting rule. Every policy setting is NULL until the owner decides (inventory_settings).
  * Stock increases only through a confirmed goods receipt, a confirmed transfer receipt, an opening entry or an
    explicit adjustment, never because an order was drafted.
  * Retail sale postings and service consumptions are separate, idempotent, reversible records that point at the
    ledger rows they created.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_inventory"
down_revision: str | None = "0005_billing_payments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"

NEW_PERMISSIONS = [
    ("inventory.read", "View stock, movements, batches and the inventory dashboard of a branch"),
    ("inventory.product.manage", "Edit inventory facts of products (organization) and branch availability/thresholds"),
    ("inventory.supplier.manage", "Create and edit suppliers"),
    ("inventory.purchase.create", "Create, place and cancel purchase orders"),
    ("inventory.receive", "Confirm goods receipts (stock inward)"),
    ("inventory.adjust", "Record opening stock, outward, wastage, damage, expiry write-offs and adjustments"),
    ("inventory.consume", "Confirm or reverse actual service consumption"),
    ("inventory.transfer", "Request, dispatch and receive branch-to-branch stock transfers"),
    ("inventory.import.preview", "Upload a stock sheet and preview the validation report (no stock effect)"),
    ("inventory.import.approve", "Approve a previewed import as opening stock"),
    ("inventory.report", "View inventory reports and branch comparisons"),
    ("inventory.configure", "Configure consumption trigger, retail posting rule, tolerances and alert periods"),
]
_ALL = [p[0] for p in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "owner": _ALL,
    # Team decision (revisable, roles are data): managers run their branch's stock but do not set policy,
    # manage suppliers or approve imports.
    "branch_manager": [
        p for p in _ALL if p not in ("inventory.configure", "inventory.supplier.manage", "inventory.import.approve")
    ],
    "accountant": ["inventory.read", "inventory.report"],
}

TABLES = [
    "unit_conversions",
    "inventory_settings",
    "suppliers",
    "product_inventory_profiles",
    "branch_stock_settings",
    "stock_batches",
    "stock_movements",
    "stock_levels",
    "purchase_orders",
    "purchase_order_lines",
    "goods_receipts",
    "goods_receipt_lines",
    "stock_transfers",
    "stock_transfer_lines",
    "service_consumptions",
    "service_consumption_lines",
    "invoice_stock_postings",
    "inventory_import_batches",
]
UPDATE_COLUMNS = {
    "inventory_settings": "consumption_trigger, retail_stock_posting, overuse_tolerance_percent, expiry_alert_days, kits_may_be_partial, updated_by",
    "suppliers": "name, contact_name, phone, email, address, notes, status",
    "product_inventory_profiles": "category, tracks_expiry, default_supplier_id, retail_price, notes, updated_by",
    "branch_stock_settings": "is_available, min_stock, updated_by",
    "purchase_orders": "status, ordered_on, ordered_by, expected_on, notes, cancelled_by, cancelled_at, cancel_reason",
    "stock_transfers": "status, dispatched_by, dispatched_at, received_by, received_at, cancelled_by, cancelled_at, cancel_reason, notes",
    "stock_transfer_lines": "dispatched_quantity, received_quantity, out_movement_id, in_movement_id",
    "service_consumptions": "status, reversed_by, reversed_at, reverse_reason",
    "invoice_stock_postings": "status, reversed_by, reversed_at, reversal_movement_id",
    "inventory_import_batches": "status, approved_by, approved_at, as_of_date, result, rejected_by, rejected_at",
}
TIMESTAMPED = [
    "inventory_settings",
    "suppliers",
    "product_inventory_profiles",
    "branch_stock_settings",
    "purchase_orders",
    "stock_transfers",
]
NO_INSERT = {"stock_levels"}  # written only by the ledger trigger
LEDGER_UNITS = "('g','ml','piece','kit')"
ENTRY_UNITS = "('g','kg','ml','l','piece','kit')"


def _x(sql: str) -> None:
    op.execute(sql)


def _org_fk(table: str) -> str:
    return (
        f"CONSTRAINT fk_{table}_organization_id_organizations FOREIGN KEY (organization_id) "
        "REFERENCES salonos.organizations (id) ON DELETE RESTRICT"
    )


def _fk(table: str, column: str, parent: str, short: str | None = None) -> str:
    return (
        f"CONSTRAINT fk_{table}_org_{short or column}_{parent} FOREIGN KEY (organization_id, {column}) "
        f"REFERENCES salonos.{parent} (organization_id, id) ON DELETE RESTRICT"
    )


def _profile_fk(table: str, column: str) -> str:
    return (
        f"CONSTRAINT fk_{table}_{column}_user_profiles FOREIGN KEY ({column}) "
        "REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT"
    )


def _policy(table: str, op_name: str, using: str | None = None, check: str | None = None) -> None:
    clause = f"FOR {op_name.upper()} TO {APP_ROLE}"
    if using:
        clause += f" USING ({using})"
    if check:
        clause += f" WITH CHECK ({check})"
    _x(f"CREATE POLICY {table}_{op_name} ON salonos.{table} {clause}")


def upgrade() -> None:
    # ------------------------------------------------------------------ reference data (physical definitions only)
    _x(f"""
        CREATE TABLE salonos.unit_conversions (
            unit varchar(8) NOT NULL,
            base_unit varchar(8) NOT NULL,
            factor numeric(14,6) NOT NULL,
            CONSTRAINT pk_unit_conversions PRIMARY KEY (unit),
            CONSTRAINT ck_unit_conversions_unit CHECK (unit IN {ENTRY_UNITS}),
            CONSTRAINT ck_unit_conversions_base CHECK (base_unit IN {LEDGER_UNITS}),
            CONSTRAINT ck_unit_conversions_factor CHECK (factor > 0)
        )
    """)
    _x("""INSERT INTO salonos.unit_conversions (unit, base_unit, factor) VALUES
          ('g','g',1), ('kg','g',1000), ('ml','ml',1), ('l','ml',1000), ('piece','piece',1), ('kit','kit',1)""")

    _x(f"""
        CREATE TABLE salonos.inventory_settings (
            organization_id uuid NOT NULL,
            consumption_trigger varchar(30),
            retail_stock_posting varchar(20),
            overuse_tolerance_percent numeric(5,2),
            expiry_alert_days integer,
            kits_may_be_partial boolean,
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_inventory_settings PRIMARY KEY (organization_id),
            {_org_fk("inventory_settings")},
            {_profile_fk("inventory_settings", "updated_by")},
            CONSTRAINT ck_inventory_settings_trigger CHECK (consumption_trigger IS NULL
                OR consumption_trigger IN ('appointment_completed','invoice_issued','manual_only')),
            CONSTRAINT ck_inventory_settings_posting CHECK (retail_stock_posting IS NULL
                OR retail_stock_posting IN ('manual','on_invoice','on_full_payment')),
            CONSTRAINT ck_inventory_settings_tolerance CHECK (overuse_tolerance_percent IS NULL OR overuse_tolerance_percent >= 0),
            CONSTRAINT ck_inventory_settings_expiry CHECK (expiry_alert_days IS NULL OR expiry_alert_days >= 0)
        )
    """)

    _x(f"""
        CREATE TABLE salonos.suppliers (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            name varchar(200) NOT NULL,
            contact_name varchar(200),
            phone varchar(40),
            email varchar(254),
            address text,
            notes text,
            status varchar(12) NOT NULL DEFAULT 'active',
            created_by uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_suppliers PRIMARY KEY (id),
            CONSTRAINT uq_suppliers_org_id UNIQUE (organization_id, id),
            {_org_fk("suppliers")},
            {_profile_fk("suppliers", "created_by")},
            CONSTRAINT ck_suppliers_status CHECK (status IN ('active','inactive')),
            CONSTRAINT ck_suppliers_name CHECK (length(btrim(name)) > 0)
        )
    """)
    _x("CREATE UNIQUE INDEX ux_suppliers_name ON salonos.suppliers (organization_id, lower(btrim(name)))")

    _x(f"""
        CREATE TABLE salonos.product_inventory_profiles (
            organization_id uuid NOT NULL,
            product_id uuid NOT NULL,
            category varchar(120),
            tracks_expiry boolean NOT NULL DEFAULT false,
            default_supplier_id uuid,
            retail_price numeric(12,2),
            notes text,
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_product_inventory_profiles PRIMARY KEY (product_id),
            {_org_fk("product_inventory_profiles")},
            {_fk("product_inventory_profiles", "product_id", "products")},
            {_fk("product_inventory_profiles", "default_supplier_id", "suppliers", "supplier_id")},
            {_profile_fk("product_inventory_profiles", "updated_by")},
            CONSTRAINT ck_product_inventory_profiles_price CHECK (retail_price IS NULL OR retail_price >= 0)
        )
    """)

    _x(f"""
        CREATE TABLE salonos.branch_stock_settings (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            product_id uuid NOT NULL,
            is_available boolean NOT NULL DEFAULT true,
            min_stock numeric(14,3),
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_branch_stock_settings PRIMARY KEY (branch_id, product_id),
            {_org_fk("branch_stock_settings")},
            {_fk("branch_stock_settings", "branch_id", "branches")},
            {_fk("branch_stock_settings", "product_id", "products")},
            {_profile_fk("branch_stock_settings", "updated_by")},
            CONSTRAINT ck_branch_stock_settings_min CHECK (min_stock IS NULL OR min_stock >= 0)
        )
    """)

    # ------------------------------------------------------------------ batches, ledger and aggregate
    _x(f"""
        CREATE TABLE salonos.stock_batches (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            product_id uuid NOT NULL,
            batch_code varchar(80),
            expiry_date date,
            created_by uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_stock_batches PRIMARY KEY (id),
            CONSTRAINT uq_stock_batches_org_id UNIQUE (organization_id, id),
            CONSTRAINT uq_stock_batches_id_branch_product UNIQUE (id, branch_id, product_id),
            {_org_fk("stock_batches")},
            {_fk("stock_batches", "branch_id", "branches")},
            {_fk("stock_batches", "product_id", "products")},
            {_profile_fk("stock_batches", "created_by")},
            CONSTRAINT ck_stock_batches_identity CHECK (batch_code IS NOT NULL OR expiry_date IS NOT NULL)
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_stock_batches_identity ON salonos.stock_batches
          (branch_id, product_id, coalesce(batch_code, ''), coalesce(expiry_date, DATE '0001-01-01'))""")

    _x(f"""
        CREATE TABLE salonos.stock_movements (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            product_id uuid NOT NULL,
            batch_id uuid,
            movement_type varchar(20) NOT NULL,
            quantity numeric(14,3) NOT NULL,
            unit varchar(8) NOT NULL,
            entered_quantity numeric(14,3) NOT NULL,
            entered_unit varchar(8) NOT NULL,
            reason text,
            reference_type varchar(30),
            reference_id uuid,
            reverses_movement_id uuid,
            actor_id uuid NOT NULL,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            recorded_at timestamptz NOT NULL DEFAULT now(),
            idempotency_key varchar(64) NOT NULL,
            line_no integer NOT NULL DEFAULT 1,
            request_hash char(64) NOT NULL,
            CONSTRAINT pk_stock_movements PRIMARY KEY (id),
            CONSTRAINT uq_stock_movements_org_id UNIQUE (organization_id, id),
            {_org_fk("stock_movements")},
            {_fk("stock_movements", "branch_id", "branches")},
            {_fk("stock_movements", "product_id", "products")},
            CONSTRAINT fk_stock_movements_batch FOREIGN KEY (batch_id, branch_id, product_id)
                REFERENCES salonos.stock_batches (id, branch_id, product_id) ON DELETE RESTRICT,
            CONSTRAINT fk_stock_movements_reverses FOREIGN KEY (reverses_movement_id)
                REFERENCES salonos.stock_movements (id) ON DELETE RESTRICT,
            {_profile_fk("stock_movements", "actor_id")},
            CONSTRAINT ck_stock_movements_type CHECK (movement_type IN ('opening','inward','outward','consumption',
                'wastage','damage','expiry_writeoff','adjustment','transfer_out','transfer_in','sale','reversal')),
            CONSTRAINT ck_stock_movements_nonzero CHECK (quantity <> 0),
            CONSTRAINT ck_stock_movements_sign CHECK (
                (movement_type IN ('opening','inward','transfer_in') AND quantity > 0)
                OR (movement_type IN ('outward','consumption','wastage','damage','expiry_writeoff','transfer_out','sale') AND quantity < 0)
                OR movement_type IN ('adjustment','reversal')),
            CONSTRAINT ck_stock_movements_reason CHECK (
                movement_type NOT IN ('outward','wastage','damage','expiry_writeoff','adjustment','reversal')
                OR (reason IS NOT NULL AND length(btrim(reason)) >= 3)),
            CONSTRAINT ck_stock_movements_reversal CHECK ((movement_type = 'reversal') = (reverses_movement_id IS NOT NULL)),
            CONSTRAINT ck_stock_movements_unit CHECK (unit IN {LEDGER_UNITS}),
            CONSTRAINT ck_stock_movements_entered_unit CHECK (entered_unit IN {ENTRY_UNITS}),
            CONSTRAINT ck_stock_movements_entered_qty CHECK (entered_quantity > 0),
            CONSTRAINT ck_stock_movements_line CHECK (line_no >= 1)
        )
    """)
    _x("CREATE UNIQUE INDEX ux_stock_movements_idempotency ON salonos.stock_movements (organization_id, idempotency_key, line_no)")
    _x("CREATE UNIQUE INDEX ux_stock_movements_reversed_once ON salonos.stock_movements (reverses_movement_id) WHERE reverses_movement_id IS NOT NULL")
    _x("CREATE INDEX ix_stock_movements_branch_product ON salonos.stock_movements (organization_id, branch_id, product_id, occurred_at)")
    _x("CREATE INDEX ix_stock_movements_reference ON salonos.stock_movements (organization_id, reference_type, reference_id)")

    _x(f"""
        CREATE TABLE salonos.stock_levels (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            product_id uuid NOT NULL,
            quantity numeric(14,3) NOT NULL DEFAULT 0,
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_stock_levels PRIMARY KEY (branch_id, product_id),
            {_org_fk("stock_levels")},
            {_fk("stock_levels", "branch_id", "branches")},
            {_fk("stock_levels", "product_id", "products")}
        )
    """)

    # ------------------------------------------------------------------ purchasing
    _x(f"""
        CREATE TABLE salonos.purchase_orders (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            supplier_id uuid NOT NULL,
            reference varchar(80),
            status varchar(12) NOT NULL DEFAULT 'draft',
            ordered_on date,
            expected_on date,
            notes text,
            created_by uuid NOT NULL,
            ordered_by uuid,
            cancelled_by uuid,
            cancelled_at timestamptz,
            cancel_reason text,
            idempotency_key varchar(64) NOT NULL,
            request_hash char(64) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_purchase_orders PRIMARY KEY (id),
            CONSTRAINT uq_purchase_orders_org_id UNIQUE (organization_id, id),
            CONSTRAINT uq_purchase_orders_id_branch UNIQUE (id, branch_id),
            {_org_fk("purchase_orders")},
            {_fk("purchase_orders", "branch_id", "branches")},
            {_fk("purchase_orders", "supplier_id", "suppliers")},
            {_profile_fk("purchase_orders", "created_by")},
            {_profile_fk("purchase_orders", "ordered_by")},
            {_profile_fk("purchase_orders", "cancelled_by")},
            CONSTRAINT ck_purchase_orders_status CHECK (status IN ('draft','ordered','cancelled')),
            CONSTRAINT ck_purchase_orders_cancel CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)
                AND (status = 'cancelled') = (cancel_reason IS NOT NULL))
        )
    """)
    _x("CREATE UNIQUE INDEX ux_purchase_orders_idempotency ON salonos.purchase_orders (organization_id, idempotency_key)")

    _x(f"""
        CREATE TABLE salonos.purchase_order_lines (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            purchase_order_id uuid NOT NULL,
            product_id uuid NOT NULL,
            ordered_quantity numeric(14,3) NOT NULL,
            unit varchar(8) NOT NULL,
            base_quantity numeric(14,3) NOT NULL,
            unit_cost numeric(14,4),
            note text,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_purchase_order_lines PRIMARY KEY (id),
            {_org_fk("purchase_order_lines")},
            CONSTRAINT fk_purchase_order_lines_order FOREIGN KEY (purchase_order_id, branch_id)
                REFERENCES salonos.purchase_orders (id, branch_id) ON DELETE RESTRICT,
            {_fk("purchase_order_lines", "product_id", "products")},
            CONSTRAINT ck_purchase_order_lines_qty CHECK (ordered_quantity > 0 AND base_quantity > 0),
            CONSTRAINT ck_purchase_order_lines_unit CHECK (unit IN {ENTRY_UNITS}),
            CONSTRAINT ck_purchase_order_lines_cost CHECK (unit_cost IS NULL OR unit_cost >= 0)
        )
    """)
    _x("CREATE INDEX ix_purchase_order_lines_order ON salonos.purchase_order_lines (organization_id, purchase_order_id)")

    _x(f"""
        CREATE TABLE salonos.goods_receipts (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            purchase_order_id uuid,
            supplier_id uuid,
            reference varchar(80),
            received_on date NOT NULL,
            received_by uuid NOT NULL,
            notes text,
            idempotency_key varchar(64) NOT NULL,
            request_hash char(64) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_goods_receipts PRIMARY KEY (id),
            CONSTRAINT uq_goods_receipts_id_branch UNIQUE (id, branch_id),
            {_org_fk("goods_receipts")},
            {_fk("goods_receipts", "branch_id", "branches")},
            CONSTRAINT fk_goods_receipts_order FOREIGN KEY (purchase_order_id, branch_id)
                REFERENCES salonos.purchase_orders (id, branch_id) ON DELETE RESTRICT,
            {_fk("goods_receipts", "supplier_id", "suppliers")},
            {_profile_fk("goods_receipts", "received_by")}
        )
    """)
    _x("CREATE UNIQUE INDEX ux_goods_receipts_idempotency ON salonos.goods_receipts (organization_id, idempotency_key)")

    _x(f"""
        CREATE TABLE salonos.goods_receipt_lines (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            receipt_id uuid NOT NULL,
            purchase_order_line_id uuid,
            product_id uuid NOT NULL,
            quantity numeric(14,3) NOT NULL,
            unit varchar(8) NOT NULL,
            base_quantity numeric(14,3) NOT NULL,
            unit_cost numeric(14,4),
            batch_id uuid,
            movement_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_goods_receipt_lines PRIMARY KEY (id),
            {_org_fk("goods_receipt_lines")},
            CONSTRAINT fk_goods_receipt_lines_receipt FOREIGN KEY (receipt_id, branch_id)
                REFERENCES salonos.goods_receipts (id, branch_id) ON DELETE RESTRICT,
            CONSTRAINT fk_goods_receipt_lines_po_line FOREIGN KEY (purchase_order_line_id)
                REFERENCES salonos.purchase_order_lines (id) ON DELETE RESTRICT,
            {_fk("goods_receipt_lines", "product_id", "products")},
            CONSTRAINT fk_goods_receipt_lines_batch FOREIGN KEY (batch_id, branch_id, product_id)
                REFERENCES salonos.stock_batches (id, branch_id, product_id) ON DELETE RESTRICT,
            CONSTRAINT fk_goods_receipt_lines_movement FOREIGN KEY (movement_id)
                REFERENCES salonos.stock_movements (id) ON DELETE RESTRICT,
            CONSTRAINT uq_goods_receipt_lines_movement UNIQUE (movement_id),
            CONSTRAINT ck_goods_receipt_lines_qty CHECK (quantity > 0 AND base_quantity > 0),
            CONSTRAINT ck_goods_receipt_lines_unit CHECK (unit IN {ENTRY_UNITS}),
            CONSTRAINT ck_goods_receipt_lines_cost CHECK (unit_cost IS NULL OR unit_cost >= 0)
        )
    """)
    _x("CREATE INDEX ix_goods_receipt_lines_receipt ON salonos.goods_receipt_lines (organization_id, receipt_id)")

    # ------------------------------------------------------------------ transfers
    _x(f"""
        CREATE TABLE salonos.stock_transfers (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            from_branch_id uuid NOT NULL,
            to_branch_id uuid NOT NULL,
            status varchar(12) NOT NULL DEFAULT 'requested',
            notes text,
            requested_by uuid NOT NULL,
            requested_at timestamptz NOT NULL DEFAULT now(),
            dispatched_by uuid,
            dispatched_at timestamptz,
            received_by uuid,
            received_at timestamptz,
            cancelled_by uuid,
            cancelled_at timestamptz,
            cancel_reason text,
            idempotency_key varchar(64) NOT NULL,
            request_hash char(64) NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_stock_transfers PRIMARY KEY (id),
            CONSTRAINT uq_stock_transfers_org_id UNIQUE (organization_id, id),
            {_org_fk("stock_transfers")},
            {_fk("stock_transfers", "from_branch_id", "branches", "from_branch")},
            {_fk("stock_transfers", "to_branch_id", "branches", "to_branch")},
            {_profile_fk("stock_transfers", "requested_by")},
            {_profile_fk("stock_transfers", "dispatched_by")},
            {_profile_fk("stock_transfers", "received_by")},
            {_profile_fk("stock_transfers", "cancelled_by")},
            CONSTRAINT ck_stock_transfers_branches CHECK (from_branch_id <> to_branch_id),
            CONSTRAINT ck_stock_transfers_status CHECK (status IN ('requested','dispatched','received','cancelled')),
            CONSTRAINT ck_stock_transfers_steps CHECK (
                (status IN ('dispatched','received')) = (dispatched_at IS NOT NULL AND dispatched_by IS NOT NULL)
                    OR (status = 'cancelled')),
            CONSTRAINT ck_stock_transfers_received CHECK ((status = 'received') = (received_at IS NOT NULL AND received_by IS NOT NULL)),
            CONSTRAINT ck_stock_transfers_cancel CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)
                AND (status = 'cancelled') = (cancel_reason IS NOT NULL))
        )
    """)
    _x("CREATE UNIQUE INDEX ux_stock_transfers_idempotency ON salonos.stock_transfers (organization_id, idempotency_key)")

    _x(f"""
        CREATE TABLE salonos.stock_transfer_lines (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            transfer_id uuid NOT NULL,
            product_id uuid NOT NULL,
            batch_id uuid,
            batch_code varchar(80),
            batch_expiry date,
            quantity numeric(14,3) NOT NULL,
            dispatched_quantity numeric(14,3),
            received_quantity numeric(14,3),
            out_movement_id uuid,
            in_movement_id uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_stock_transfer_lines PRIMARY KEY (id),
            {_org_fk("stock_transfer_lines")},
            {_fk("stock_transfer_lines", "transfer_id", "stock_transfers")},
            {_fk("stock_transfer_lines", "product_id", "products")},
            CONSTRAINT fk_stock_transfer_lines_batch FOREIGN KEY (batch_id) REFERENCES salonos.stock_batches (id) ON DELETE RESTRICT,
            CONSTRAINT fk_stock_transfer_lines_out FOREIGN KEY (out_movement_id) REFERENCES salonos.stock_movements (id) ON DELETE RESTRICT,
            CONSTRAINT fk_stock_transfer_lines_in FOREIGN KEY (in_movement_id) REFERENCES salonos.stock_movements (id) ON DELETE RESTRICT,
            CONSTRAINT ck_stock_transfer_lines_qty CHECK (quantity > 0
                AND (dispatched_quantity IS NULL OR dispatched_quantity > 0)
                AND (received_quantity IS NULL OR received_quantity >= 0)
                AND (received_quantity IS NULL OR dispatched_quantity IS NOT NULL)
                AND (received_quantity IS NULL OR received_quantity <= dispatched_quantity))
        )
    """)
    _x("CREATE INDEX ix_stock_transfer_lines_transfer ON salonos.stock_transfer_lines (organization_id, transfer_id)")

    # ------------------------------------------------------------------ service consumption and retail postings
    _x(f"""
        CREATE TABLE salonos.service_consumptions (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            appointment_id uuid,
            appointment_service_id uuid,
            invoice_id uuid,
            invoice_line_id uuid,
            service_id uuid NOT NULL,
            variant_id uuid,
            staff_id uuid,
            status varchar(12) NOT NULL DEFAULT 'confirmed',
            trigger_policy varchar(30),
            note text,
            confirmed_by uuid NOT NULL,
            confirmed_at timestamptz NOT NULL DEFAULT now(),
            reversed_by uuid,
            reversed_at timestamptz,
            reverse_reason text,
            idempotency_key varchar(64) NOT NULL,
            request_hash char(64) NOT NULL,
            CONSTRAINT pk_service_consumptions PRIMARY KEY (id),
            CONSTRAINT uq_service_consumptions_id_branch UNIQUE (id, branch_id),
            {_org_fk("service_consumptions")},
            {_fk("service_consumptions", "branch_id", "branches")},
            {_fk("service_consumptions", "appointment_id", "appointments")},
            CONSTRAINT fk_service_consumptions_appointment_service FOREIGN KEY (appointment_service_id)
                REFERENCES salonos.appointment_services (id) ON DELETE RESTRICT,
            {_fk("service_consumptions", "invoice_id", "invoices")},
            CONSTRAINT fk_service_consumptions_invoice_line FOREIGN KEY (invoice_line_id)
                REFERENCES salonos.invoice_lines (id) ON DELETE RESTRICT,
            {_fk("service_consumptions", "service_id", "services")},
            CONSTRAINT fk_service_consumptions_variant FOREIGN KEY (service_id, variant_id)
                REFERENCES salonos.service_variants (service_id, id) ON DELETE RESTRICT,
            {_fk("service_consumptions", "staff_id", "staff_members")},
            {_profile_fk("service_consumptions", "confirmed_by")},
            {_profile_fk("service_consumptions", "reversed_by")},
            CONSTRAINT ck_service_consumptions_status CHECK (status IN ('confirmed','reversed')),
            CONSTRAINT ck_service_consumptions_target CHECK (
                (appointment_service_id IS NOT NULL)::int + (invoice_line_id IS NOT NULL)::int = 1),
            CONSTRAINT ck_service_consumptions_reversed CHECK ((status = 'reversed') = (reversed_at IS NOT NULL)
                AND (status = 'reversed') = (reverse_reason IS NOT NULL)),
            CONSTRAINT ck_service_consumptions_trigger CHECK (trigger_policy IS NULL
                OR trigger_policy IN ('appointment_completed','invoice_issued','manual_only'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_service_consumptions_appointment_service ON salonos.service_consumptions
          (appointment_service_id) WHERE status = 'confirmed' AND appointment_service_id IS NOT NULL""")
    _x("""CREATE UNIQUE INDEX ux_service_consumptions_invoice_line ON salonos.service_consumptions
          (invoice_line_id) WHERE status = 'confirmed' AND invoice_line_id IS NOT NULL""")
    _x("CREATE UNIQUE INDEX ux_service_consumptions_idempotency ON salonos.service_consumptions (organization_id, idempotency_key)")

    _x(f"""
        CREATE TABLE salonos.service_consumption_lines (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            consumption_id uuid NOT NULL,
            mapping_id uuid,
            product_id uuid NOT NULL,
            quantity numeric(14,3) NOT NULL,
            unit varchar(8) NOT NULL,
            quantity_source varchar(24) NOT NULL,
            movement_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_service_consumption_lines PRIMARY KEY (id),
            {_org_fk("service_consumption_lines")},
            CONSTRAINT fk_service_consumption_lines_consumption FOREIGN KEY (consumption_id, branch_id)
                REFERENCES salonos.service_consumptions (id, branch_id) ON DELETE RESTRICT,
            CONSTRAINT fk_service_consumption_lines_mapping FOREIGN KEY (mapping_id)
                REFERENCES salonos.service_product_mappings (id) ON DELETE RESTRICT,
            {_fk("service_consumption_lines", "product_id", "products")},
            CONSTRAINT fk_service_consumption_lines_movement FOREIGN KEY (movement_id)
                REFERENCES salonos.stock_movements (id) ON DELETE RESTRICT,
            CONSTRAINT uq_service_consumption_lines_movement UNIQUE (movement_id),
            CONSTRAINT ck_service_consumption_lines_qty CHECK (quantity > 0),
            CONSTRAINT ck_service_consumption_lines_unit CHECK (unit IN {LEDGER_UNITS}),
            CONSTRAINT ck_service_consumption_lines_source CHECK (quantity_source IN
                ('mapping_fixed','entered_in_range','entered_actual'))
        )
    """)
    _x("CREATE INDEX ix_service_consumption_lines_consumption ON salonos.service_consumption_lines (organization_id, consumption_id)")

    _x(f"""
        CREATE TABLE salonos.invoice_stock_postings (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            invoice_id uuid NOT NULL,
            invoice_line_id uuid NOT NULL,
            product_id uuid NOT NULL,
            quantity numeric(14,3) NOT NULL,
            status varchar(12) NOT NULL DEFAULT 'posted',
            rule varchar(20) NOT NULL,
            posted_by uuid NOT NULL,
            posted_at timestamptz NOT NULL DEFAULT now(),
            movement_id uuid NOT NULL,
            reversed_by uuid,
            reversed_at timestamptz,
            reversal_movement_id uuid,
            CONSTRAINT pk_invoice_stock_postings PRIMARY KEY (id),
            CONSTRAINT uq_invoice_stock_postings_line UNIQUE (invoice_line_id),
            CONSTRAINT uq_invoice_stock_postings_movement UNIQUE (movement_id),
            {_org_fk("invoice_stock_postings")},
            CONSTRAINT fk_invoice_stock_postings_invoice FOREIGN KEY (invoice_id, branch_id)
                REFERENCES salonos.invoices (id, branch_id) ON DELETE RESTRICT,
            CONSTRAINT fk_invoice_stock_postings_line FOREIGN KEY (invoice_line_id)
                REFERENCES salonos.invoice_lines (id) ON DELETE RESTRICT,
            {_fk("invoice_stock_postings", "product_id", "products")},
            {_profile_fk("invoice_stock_postings", "posted_by")},
            {_profile_fk("invoice_stock_postings", "reversed_by")},
            CONSTRAINT fk_invoice_stock_postings_movement FOREIGN KEY (movement_id)
                REFERENCES salonos.stock_movements (id) ON DELETE RESTRICT,
            CONSTRAINT fk_invoice_stock_postings_reversal FOREIGN KEY (reversal_movement_id)
                REFERENCES salonos.stock_movements (id) ON DELETE RESTRICT,
            CONSTRAINT ck_invoice_stock_postings_status CHECK (status IN ('posted','reversed')),
            CONSTRAINT ck_invoice_stock_postings_rule CHECK (rule IN ('manual','on_invoice','on_full_payment')),
            CONSTRAINT ck_invoice_stock_postings_qty CHECK (quantity > 0),
            CONSTRAINT ck_invoice_stock_postings_reversed CHECK ((status = 'reversed') = (reversed_at IS NOT NULL)
                AND (status = 'reversed') = (reversal_movement_id IS NOT NULL))
        )
    """)
    _x("CREATE INDEX ix_invoice_stock_postings_invoice ON salonos.invoice_stock_postings (organization_id, invoice_id)")

    # ------------------------------------------------------------------ import batches (preview before commit)
    _x(f"""
        CREATE TABLE salonos.inventory_import_batches (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            source_filename varchar(255) NOT NULL,
            source_sha256 char(64) NOT NULL,
            sheet_name varchar(120),
            status varchar(12) NOT NULL DEFAULT 'previewed',
            mapping jsonb NOT NULL,
            summary jsonb NOT NULL,
            clean_rows jsonb NOT NULL,
            as_of_date date,
            result jsonb,
            created_by uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            approved_by uuid,
            approved_at timestamptz,
            rejected_by uuid,
            rejected_at timestamptz,
            CONSTRAINT pk_inventory_import_batches PRIMARY KEY (id),
            CONSTRAINT uq_inventory_import_batches_org_id UNIQUE (organization_id, id),
            {_org_fk("inventory_import_batches")},
            {_fk("inventory_import_batches", "branch_id", "branches")},
            {_profile_fk("inventory_import_batches", "created_by")},
            {_profile_fk("inventory_import_batches", "approved_by")},
            {_profile_fk("inventory_import_batches", "rejected_by")},
            CONSTRAINT ck_inventory_import_batches_status CHECK (status IN ('previewed','approved','rejected')),
            CONSTRAINT ck_inventory_import_batches_approved CHECK ((status = 'approved') = (approved_at IS NOT NULL AND as_of_date IS NOT NULL))
        )
    """)

    # ------------------------------------------------------------------ updated_at
    for table in TIMESTAMPED:
        _x(f"""CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON salonos.{table}
               FOR EACH ROW EXECUTE FUNCTION {PRIV}.set_updated_at()""")

    # ------------------------------------------------------------------ ledger guards and the aggregate
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_stock_movement_insert() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE base text; orig record;
        BEGIN
            SELECT base_unit INTO base FROM salonos.products WHERE organization_id = NEW.organization_id AND id = NEW.product_id;
            IF base IS DISTINCT FROM NEW.unit THEN
                RAISE EXCEPTION 'the movement unit must be the product base unit' USING ERRCODE = '23514';
            END IF;
            IF NEW.reverses_movement_id IS NOT NULL THEN
                SELECT organization_id, branch_id, product_id, quantity, batch_id INTO orig
                  FROM salonos.stock_movements WHERE id = NEW.reverses_movement_id;
                IF orig.organization_id IS DISTINCT FROM NEW.organization_id OR orig.branch_id IS DISTINCT FROM NEW.branch_id
                   OR orig.product_id IS DISTINCT FROM NEW.product_id OR orig.quantity <> -NEW.quantity
                   OR orig.batch_id IS DISTINCT FROM NEW.batch_id THEN
                    RAISE EXCEPTION 'a reversal must exactly cancel the original movement' USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_stock_movements_guard BEFORE INSERT ON salonos.stock_movements
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_stock_movement_insert()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.apply_stock_movement() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            INSERT INTO salonos.stock_levels (organization_id, branch_id, product_id, quantity, updated_at)
            VALUES (NEW.organization_id, NEW.branch_id, NEW.product_id, NEW.quantity, now())
            ON CONFLICT (branch_id, product_id)
            DO UPDATE SET quantity = salonos.stock_levels.quantity + EXCLUDED.quantity, updated_at = now();
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_stock_movements_apply AFTER INSERT ON salonos.stock_movements
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.apply_stock_movement()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.forbid_ledger_change() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            RAISE EXCEPTION 'the stock ledger is append-only; record a reversal or an adjustment' USING ERRCODE = '23514';
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_stock_movements_immutable BEFORE UPDATE OR DELETE ON salonos.stock_movements
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.forbid_ledger_change()""")
    _x(f"""CREATE TRIGGER trg_goods_receipt_lines_immutable BEFORE UPDATE OR DELETE ON salonos.goods_receipt_lines
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.forbid_ledger_change()""")
    _x(f"""CREATE TRIGGER trg_service_consumption_lines_immutable BEFORE UPDATE OR DELETE ON salonos.service_consumption_lines
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.forbid_ledger_change()""")

    # A consumption's appointment service / invoice line must belong to the same organization and branch.
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_service_consumption_insert() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE ok boolean;
        BEGIN
            IF NEW.appointment_service_id IS NOT NULL THEN
                SELECT EXISTS (SELECT 1 FROM salonos.appointment_services s
                               JOIN salonos.appointments a ON a.id = s.appointment_id AND a.organization_id = s.organization_id
                               WHERE s.id = NEW.appointment_service_id AND s.organization_id = NEW.organization_id
                                 AND a.branch_id = NEW.branch_id AND a.id = NEW.appointment_id
                                 AND s.service_id = NEW.service_id) INTO ok;
            ELSE
                SELECT EXISTS (SELECT 1 FROM salonos.invoice_lines l
                               WHERE l.id = NEW.invoice_line_id AND l.organization_id = NEW.organization_id
                                 AND l.branch_id = NEW.branch_id AND l.invoice_id = NEW.invoice_id
                                 AND l.line_type = 'service' AND l.service_id = NEW.service_id) INTO ok;
            END IF;
            IF NOT ok THEN
                RAISE EXCEPTION 'the consumption does not match its appointment service or invoice line' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_service_consumptions_guard BEFORE INSERT ON salonos.service_consumptions
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_service_consumption_insert()""")

    # A retail-sale posting must point at a product line of the same invoice.
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_invoice_stock_posting() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM salonos.invoice_lines l
                           WHERE l.id = NEW.invoice_line_id AND l.invoice_id = NEW.invoice_id
                             AND l.organization_id = NEW.organization_id AND l.branch_id = NEW.branch_id
                             AND l.line_type = 'product' AND l.product_id = NEW.product_id) THEN
                RAISE EXCEPTION 'the posting does not match a product line of the invoice' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_invoice_stock_postings_guard BEFORE INSERT ON salonos.invoice_stock_postings
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_invoice_stock_posting()""")

    # The POS may offer active retail products to someone who cannot read the product catalogue.
    _x(f"""
        CREATE FUNCTION {PRIV}.retail_products_for_sale(p_org uuid, p_branch uuid)
        RETURNS TABLE (id uuid, name varchar, brand varchar, base_unit varchar, retail_price numeric)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p.id, p.name, p.brand, p.base_unit, pr.retail_price
              FROM salonos.products p
              LEFT JOIN salonos.product_inventory_profiles pr ON pr.product_id = p.id
              LEFT JOIN salonos.branch_stock_settings bs ON bs.product_id = p.id AND bs.branch_id = p_branch
             WHERE p.organization_id = p_org AND p.kind = 'retail' AND p.status = 'active'
               AND coalesce(bs.is_available, true)
               AND {PRIV}.has_permission(p_org, p_branch, 'invoice.create')
             ORDER BY p.name
        $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.inventory_profile_names(p_org uuid, p_ids uuid[]) RETURNS TABLE (id uuid, full_name varchar)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT up.id, up.full_name FROM salonos.user_profiles up
            WHERE up.id = ANY(p_ids)
              AND ({PRIV}.has_permission_anywhere(p_org, 'inventory.read') OR {PRIV}.has_permission_anywhere(p_org, 'inventory.report')
                   OR {PRIV}.has_permission_anywhere(p_org, 'inventory.consume') OR {PRIV}.has_permission_anywhere(p_org, 'inventory.transfer'))
              AND EXISTS (SELECT 1 FROM salonos.memberships m WHERE m.user_id = up.id AND m.organization_id = p_org)
        $$
    """)
    # A transfer's source manager must be able to name the destination branch although a branch grant alone does not
    # let them read other branches: this returns only id, name and code of the organization's active branches.
    _x(f"""
        CREATE FUNCTION {PRIV}.transfer_branches(p_org uuid) RETURNS TABLE (id uuid, name varchar, branch_code varchar)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT b.id, b.name, b.branch_code FROM salonos.branches b
             WHERE b.organization_id = p_org AND b.status = 'active'
               AND ({PRIV}.has_permission_anywhere(p_org, 'inventory.transfer') OR {PRIV}.has_permission_anywhere(p_org, 'inventory.read')
                    OR {PRIV}.has_permission_anywhere(p_org, 'inventory.report'))
             ORDER BY b.name
        $$
    """)
    # Unit facts for retail posting by a biller who cannot read the product catalogue (yes/no style, minimal columns).
    _x(f"""
        CREATE FUNCTION {PRIV}.product_stock_info(p_org uuid, p_product uuid)
        RETURNS TABLE (base_unit varchar, pack_size numeric, kind varchar, status varchar)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p.base_unit, p.pack_size, p.kind, p.status FROM salonos.products p
             WHERE p.organization_id = p_org AND p.id = p_product
               AND ({PRIV}.has_permission_anywhere(p_org, 'invoice.create') OR {PRIV}.has_permission_anywhere(p_org, 'invoice.cancel')
                    OR {PRIV}.has_permission_anywhere(p_org, 'inventory.adjust'))
        $$
    """)

    # ------------------------------------------------------------------ privileges
    for fn in ("retail_products_for_sale(uuid, uuid)", "inventory_profile_names(uuid, uuid[])", "product_stock_info(uuid, uuid)", "transfer_branches(uuid)"):
        _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.{fn} TO {APP_ROLE}")
        _x(f"REVOKE ALL ON FUNCTION {PRIV}.{fn} FROM PUBLIC")
    for table in TABLES:
        grants = "SELECT" if (table in NO_INSERT or table == "unit_conversions") else "SELECT, INSERT"
        _x(f"GRANT {grants} ON salonos.{table} TO {APP_ROLE}")
        if table in UPDATE_COLUMNS:
            _x(f"GRANT UPDATE ({UPDATE_COLUMNS[table]}) ON salonos.{table} TO {APP_ROLE}")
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
    for fn in (
        "guard_stock_movement_insert()",
        "apply_stock_movement()",
        "forbid_ledger_change()",
        "guard_service_consumption_insert()",
        "guard_invoice_stock_posting()",
    ):
        _x(f"REVOKE ALL ON FUNCTION {PRIV}.{fn} FROM PUBLIC")

    # ------------------------------------------------------------------ row-level security
    for table in TABLES:
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")

    hp = f"{PRIV}.has_permission"
    anywhere = f"{PRIV}.has_permission_anywhere"
    me = f"{PRIV}.current_profile_id()"

    def p(perm: str) -> str:
        return f"{hp}(organization_id, branch_id, '{perm}')"

    def view_branch() -> str:
        return f"{p('inventory.read')} OR {p('inventory.report')}"

    _policy("unit_conversions", "select", using="true")

    any_inv = " OR ".join(
        f"{anywhere}(organization_id, '{k}')"
        for k in ("inventory.read", "inventory.report", "inventory.configure", "inventory.consume", "inventory.receive", "inventory.adjust", "invoice.create")
    )
    _policy("inventory_settings", "select", using=any_inv)
    _policy("inventory_settings", "insert", check=f"{hp}(organization_id, NULL, 'inventory.configure')")
    _policy("inventory_settings", "update", using=f"{hp}(organization_id, NULL, 'inventory.configure')",
            check=f"{hp}(organization_id, NULL, 'inventory.configure')")

    sup_view = " OR ".join(f"{anywhere}(organization_id, '{k}')" for k in
                           ("inventory.read", "inventory.supplier.manage", "inventory.purchase.create", "inventory.receive"))
    _policy("suppliers", "select", using=sup_view)
    _policy("suppliers", "insert", check=f"created_by = {me} AND {hp}(organization_id, NULL, 'inventory.supplier.manage')")
    _policy("suppliers", "update", using=f"{hp}(organization_id, NULL, 'inventory.supplier.manage')",
            check=f"{hp}(organization_id, NULL, 'inventory.supplier.manage')")

    prof_view = " OR ".join(f"{anywhere}(organization_id, '{k}')" for k in
                            ("inventory.read", "inventory.product.manage", "inventory.report"))
    _policy("product_inventory_profiles", "select", using=prof_view)
    _policy("product_inventory_profiles", "insert", check=f"{hp}(organization_id, NULL, 'inventory.product.manage')")
    _policy("product_inventory_profiles", "update", using=f"{hp}(organization_id, NULL, 'inventory.product.manage')",
            check=f"{hp}(organization_id, NULL, 'inventory.product.manage')")

    _policy("branch_stock_settings", "select", using=f"{view_branch()} OR {p('inventory.product.manage')}")
    _policy("branch_stock_settings", "insert", check=p("inventory.product.manage"))
    _policy("branch_stock_settings", "update", using=p("inventory.product.manage"), check=p("inventory.product.manage"))

    _policy("stock_batches", "select", using=view_branch())
    _policy("stock_batches", "insert",
            check=f"created_by = {me} AND ({p('inventory.receive')} OR {p('inventory.adjust')} OR {p('inventory.transfer')} "
                  f"OR {p('inventory.import.approve')})")

    _policy("stock_levels", "select", using=view_branch())

    # Who may write which kind of ledger row. A reversal needs the right that created the original (or the
    # invoice rights for a retail sale), checked again by the application.
    _policy("stock_movements", "select", using=f"{view_branch()} OR {p('inventory.consume')} OR {p('inventory.transfer')}")
    _policy("stock_movements", "insert",
            check=f"actor_id = {me} AND ("
                  f"(movement_type = 'inward' AND {p('inventory.receive')}) "
                  f"OR (movement_type IN ('opening','outward','wastage','damage','expiry_writeoff','adjustment') "
                  f"AND ({p('inventory.adjust')} OR (movement_type = 'opening' AND {p('inventory.import.approve')}))) "
                  f"OR (movement_type = 'consumption' AND {p('inventory.consume')}) "
                  f"OR (movement_type IN ('transfer_out','transfer_in') AND {p('inventory.transfer')}) "
                  f"OR (movement_type = 'sale' AND {p('invoice.create')}) "
                  f"OR (movement_type = 'reversal' AND ({p('inventory.adjust')} OR {p('inventory.consume')} "
                  f"OR {p('invoice.cancel')} OR {p('invoice.create')})))")

    po_see = f"{p('inventory.read')} OR {p('inventory.purchase.create')} OR {p('inventory.receive')} OR {p('inventory.report')}"
    _policy("purchase_orders", "select", using=po_see)
    _policy("purchase_orders", "insert", check=f"created_by = {me} AND {p('inventory.purchase.create')}")
    _policy("purchase_orders", "update", using=p("inventory.purchase.create"), check=p("inventory.purchase.create"))
    _policy("purchase_order_lines", "select", using=po_see)
    _policy("purchase_order_lines", "insert", check=p("inventory.purchase.create"))
    _policy("goods_receipts", "select", using=po_see)
    _policy("goods_receipts", "insert", check=f"received_by = {me} AND {p('inventory.receive')}")
    _policy("goods_receipt_lines", "select", using=po_see)
    _policy("goods_receipt_lines", "insert", check=p("inventory.receive"))

    def t(perm: str, col: str) -> str:
        return f"{hp}(organization_id, {col}, '{perm}')"

    tr_see = " OR ".join(
        t(k, c) for c in ("from_branch_id", "to_branch_id") for k in ("inventory.read", "inventory.transfer", "inventory.report")
    )
    _policy("stock_transfers", "select", using=tr_see)
    _policy("stock_transfers", "insert", check=f"requested_by = {me} AND {t('inventory.transfer', 'from_branch_id')}")
    _policy("stock_transfers", "update",
            using=f"{t('inventory.transfer', 'from_branch_id')} OR {t('inventory.transfer', 'to_branch_id')}",
            check=f"{t('inventory.transfer', 'from_branch_id')} OR {t('inventory.transfer', 'to_branch_id')}")
    line_see = (f"EXISTS (SELECT 1 FROM salonos.stock_transfers s WHERE s.id = stock_transfer_lines.transfer_id "
                f"AND s.organization_id = stock_transfer_lines.organization_id)")
    _policy("stock_transfer_lines", "select", using=line_see)
    _policy("stock_transfer_lines", "insert",
            check=f"EXISTS (SELECT 1 FROM salonos.stock_transfers s WHERE s.id = stock_transfer_lines.transfer_id "
                  f"AND s.organization_id = stock_transfer_lines.organization_id AND s.requested_by = {me} "
                  f"AND {hp}(s.organization_id, s.from_branch_id, 'inventory.transfer'))")
    _policy("stock_transfer_lines", "update",
            using=f"EXISTS (SELECT 1 FROM salonos.stock_transfers s WHERE s.id = stock_transfer_lines.transfer_id "
                  f"AND s.organization_id = stock_transfer_lines.organization_id AND "
                  f"({hp}(s.organization_id, s.from_branch_id, 'inventory.transfer') "
                  f"OR {hp}(s.organization_id, s.to_branch_id, 'inventory.transfer')))",
            check=f"EXISTS (SELECT 1 FROM salonos.stock_transfers s WHERE s.id = stock_transfer_lines.transfer_id "
                  f"AND s.organization_id = stock_transfer_lines.organization_id AND "
                  f"({hp}(s.organization_id, s.from_branch_id, 'inventory.transfer') "
                  f"OR {hp}(s.organization_id, s.to_branch_id, 'inventory.transfer')))")

    cons_see = f"{p('inventory.read')} OR {p('inventory.consume')} OR {p('inventory.report')}"
    _policy("service_consumptions", "select", using=cons_see)
    _policy("service_consumptions", "insert", check=f"confirmed_by = {me} AND {p('inventory.consume')}")
    _policy("service_consumptions", "update", using=p("inventory.consume"), check=p("inventory.consume"))
    _policy("service_consumption_lines", "select", using=cons_see)
    _policy("service_consumption_lines", "insert", check=p("inventory.consume"))

    post_see = f"{p('inventory.read')} OR {p('invoice.read')} OR {p('invoice.create')} OR {p('inventory.report')}"
    _policy("invoice_stock_postings", "select", using=post_see)
    _policy("invoice_stock_postings", "insert",
            check=f"posted_by = {me} AND ({p('invoice.create')} OR {p('inventory.adjust')})")
    _policy("invoice_stock_postings", "update",
            using=f"{p('invoice.cancel')} OR {p('inventory.adjust')} OR {p('invoice.create')}",
            check=f"{p('invoice.cancel')} OR {p('inventory.adjust')} OR {p('invoice.create')}")

    imp_see = f"{p('inventory.import.preview')} OR {p('inventory.import.approve')}"
    _policy("inventory_import_batches", "select", using=imp_see)
    _policy("inventory_import_batches", "insert", check=f"created_by = {me} AND {p('inventory.import.preview')}")
    _policy("inventory_import_batches", "update", using=p("inventory.import.approve"), check=p("inventory.import.approve"))

    # ------------------------------------------------------------------ permissions and role bundles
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
    for fn in (
        "retail_products_for_sale(uuid, uuid)",
        "inventory_profile_names(uuid, uuid[])",
        "product_stock_info(uuid, uuid)",
        "transfer_branches(uuid)",
        "guard_stock_movement_insert()",
        "apply_stock_movement()",
        "forbid_ledger_change()",
        "guard_service_consumption_insert()",
        "guard_invoice_stock_posting()",
    ):
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{fn}")
