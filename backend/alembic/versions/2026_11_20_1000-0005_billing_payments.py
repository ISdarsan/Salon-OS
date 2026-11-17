"""Phase 6: billing, invoices, payments, refunds, membership cards and daily cash reconciliation.

Revision ID: 0005_billing_payments
Revises: 0004_customer_portal
Create Date: 2026-11-20

Design notes (see docs/architecture/PHASE6_DESIGN.md):
  * Additive. The only change to an existing object is the INSERT policy of appointment_status_history, which
    is replaced by a stricter one (finding recorded in Phase 5 review). The downgrade restores the old policy.
    Migrations 0001-0004 are untouched.
  * Nothing business-specific is seeded: no GST rate, no registration number, no discount or refund limit, no
    credit policy. The only confirmed value that has a default is the membership card fee (100.00 INR), which is
    a column default that an owner can change.
  * Money is numeric(12,2). Invoices, their lines and the payment/refund ledger are append-only: an issued
    invoice can only be cancelled (and only when its net received amount is zero), payments are never edited,
    corrections are new refund rows. Totals on an invoice must equal the sum of its lines (deferred constraint
    trigger), payments can never exceed the amount due and refunds can never exceed what was received (row-locking
    trigger, so concurrent requests cannot overshoot).
  * Invoice numbers come from a per-branch counter updated under a row lock, so issued numbers are gap-free and
    unique. The format (branch code + zero-padded counter) is a placeholder the owner has not confirmed.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_billing_payments"
down_revision: str | None = "0004_customer_portal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"

NEW_PERMISSIONS = [
    ("invoice.read", "View invoices, payments and refunds of a branch"),
    ("invoice.create", "Create invoices (bills) for a branch"),
    ("invoice.cancel", "Cancel an invoice that has no net payment"),
    ("invoice.price_override", "Change the price of a service line that already has a published price"),
    ("payment.record", "Record cash, UPI and card payments"),
    ("discount.apply", "Apply a discount to an invoice line (with a reason)"),
    ("discount.override", "Apply a discount above the configured limit"),
    ("refund.approve", "Approve and record refunds (with a reason)"),
    ("refund.override", "Approve a refund above the configured limit"),
    ("membership.read", "See customer membership cards"),
    ("membership.issue", "Issue a membership card and collect its fee"),
    ("membership.manage", "Revoke a membership card"),
    ("cash.reconcile", "Record the counted cash of a branch day"),
    ("report.financial", "View collection summaries of a branch"),
    ("billing.configure", "Configure branch tax details, membership fee, limits and credit policy"),
]
_ALL = [p[0] for p in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "owner": _ALL,
    "branch_manager": [p for p in _ALL if p != "billing.configure"],
    # Confirmed: the receptionist handles billing, collects payments, gives discounts and approves refunds.
    "receptionist": [
        "invoice.read",
        "invoice.create",
        "payment.record",
        "discount.apply",
        "refund.approve",
        "membership.read",
        "membership.issue",
    ],
    # Confirmed: the accountant reads financial records of the branches they are assigned to.
    "accountant": ["invoice.read", "cash.reconcile", "report.financial"],
}

TABLES = [
    "billing_settings",
    "branch_tax_settings",
    "invoice_counters",
    "invoices",
    "invoice_lines",
    "payments",
    "membership_cards",
    "cash_reconciliations",
]
UPDATE_COLUMNS = {
    "billing_settings": (
        "membership_fee, membership_branch_scope, membership_fee_tax, allow_outstanding_balance, "
        "discount_limit_percent, refund_limit_amount, updated_by"
    ),
    "branch_tax_settings": "legal_name, address, gst_registration_number, tax_rate_percent, updated_by",
    "invoices": "status, cancelled_at, cancelled_by, cancel_reason",
    "membership_cards": "status, revoked_at, revoked_by, revoke_reason",
}
TIMESTAMPED = ["billing_settings", "branch_tax_settings", "invoices", "membership_cards"]
NO_INSERT = {"invoice_counters"}
NO_SELECT = {"invoice_counters"}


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
    # ------------------------------------------------------------------ tables
    _x(f"""
        CREATE TABLE salonos.billing_settings (
            organization_id uuid NOT NULL,
            membership_fee numeric(12,2) NOT NULL DEFAULT 100.00,
            membership_branch_scope varchar(20),
            membership_fee_tax varchar(20),
            allow_outstanding_balance boolean NOT NULL DEFAULT false,
            discount_limit_percent numeric(5,2),
            refund_limit_amount numeric(12,2),
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_billing_settings PRIMARY KEY (organization_id),
            {_org_fk("billing_settings")},
            {_profile_fk("billing_settings", "updated_by")},
            CONSTRAINT ck_billing_settings_fee CHECK (membership_fee >= 0),
            CONSTRAINT ck_billing_settings_scope CHECK (
                membership_branch_scope IS NULL OR membership_branch_scope IN ('all_branches', 'issuing_branch')),
            CONSTRAINT ck_billing_settings_fee_tax CHECK (
                membership_fee_tax IS NULL OR membership_fee_tax IN ('taxable', 'not_applied')),
            CONSTRAINT ck_billing_settings_discount CHECK (discount_limit_percent IS NULL OR discount_limit_percent BETWEEN 0 AND 100),
            CONSTRAINT ck_billing_settings_refund CHECK (refund_limit_amount IS NULL OR refund_limit_amount >= 0)
        )
    """)

    _x(f"""
        CREATE TABLE salonos.branch_tax_settings (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            legal_name varchar(200),
            address text,
            gst_registration_number varchar(15),
            tax_rate_percent numeric(5,2),
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_branch_tax_settings PRIMARY KEY (branch_id),
            {_org_fk("branch_tax_settings")},
            {_fk("branch_tax_settings", "branch_id", "branches")},
            {_profile_fk("branch_tax_settings", "updated_by")},
            CONSTRAINT ck_branch_tax_settings_rate CHECK (tax_rate_percent IS NULL OR tax_rate_percent BETWEEN 0 AND 100),
            CONSTRAINT ck_branch_tax_settings_gstin CHECK (gst_registration_number IS NULL OR gst_registration_number ~ '^[0-9A-Z]{{15}}$')
        )
    """)

    _x(f"""
        CREATE TABLE salonos.invoice_counters (
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            last_number integer NOT NULL DEFAULT 0,
            CONSTRAINT pk_invoice_counters PRIMARY KEY (branch_id),
            {_org_fk("invoice_counters")},
            {_fk("invoice_counters", "branch_id", "branches")},
            CONSTRAINT ck_invoice_counters_number CHECK (last_number >= 0)
        )
    """)

    _x(f"""
        CREATE TABLE salonos.invoices (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            kind varchar(12) NOT NULL DEFAULT 'service',
            status varchar(12) NOT NULL DEFAULT 'issued',
            invoice_number varchar(40) NOT NULL,
            customer_id uuid NOT NULL,
            appointment_id uuid,
            currency char(3) NOT NULL DEFAULT 'INR',
            subtotal numeric(12,2) NOT NULL,
            discount_total numeric(12,2) NOT NULL DEFAULT 0,
            total numeric(12,2) NOT NULL,
            taxable_total numeric(12,2) NOT NULL,
            tax_total numeric(12,2) NOT NULL,
            tax_rate_percent numeric(5,2) NOT NULL,
            member_pricing_applied boolean NOT NULL DEFAULT false,
            tax_treatment varchar(12) NOT NULL DEFAULT 'inclusive',
            seller_snapshot jsonb NOT NULL,
            customer_snapshot jsonb NOT NULL,
            note text,
            client_feedback text,
            client_source varchar(120),
            idempotency_key varchar(64) NOT NULL,
            request_hash char(64) NOT NULL,
            created_txid bigint NOT NULL DEFAULT txid_current(),
            issued_at timestamptz NOT NULL DEFAULT now(),
            issued_by uuid NOT NULL,
            cancelled_at timestamptz,
            cancelled_by uuid,
            cancel_reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_invoices PRIMARY KEY (id),
            CONSTRAINT uq_invoices_org_id UNIQUE (organization_id, id),
            CONSTRAINT uq_invoices_id_branch UNIQUE (id, branch_id),
            CONSTRAINT uq_invoices_org_number UNIQUE (organization_id, invoice_number),
            {_org_fk("invoices")},
            {_fk("invoices", "branch_id", "branches")},
            {_fk("invoices", "customer_id", "customers")},
            {_fk("invoices", "appointment_id", "appointments")},
            {_profile_fk("invoices", "issued_by")},
            {_profile_fk("invoices", "cancelled_by")},
            CONSTRAINT ck_invoices_kind CHECK (kind IN ('service','membership')),
            CONSTRAINT ck_invoices_status CHECK (status IN ('issued','cancelled')),
            CONSTRAINT ck_invoices_currency CHECK (currency = 'INR'),
            CONSTRAINT ck_invoices_money CHECK (
                subtotal >= 0 AND discount_total >= 0 AND total >= 0 AND taxable_total >= 0 AND tax_total >= 0
                AND subtotal - discount_total = total AND taxable_total + tax_total = total),
            CONSTRAINT ck_invoices_rate CHECK (tax_rate_percent BETWEEN 0 AND 100),
            CONSTRAINT ck_invoices_tax_treatment CHECK (
                tax_treatment = 'inclusive'
                OR (tax_treatment = 'not_applied' AND kind = 'membership' AND tax_total = 0 AND tax_rate_percent = 0)),
            CONSTRAINT ck_invoices_cancel CHECK (
                (status = 'cancelled') = (cancelled_at IS NOT NULL)
                AND (status = 'cancelled') = (cancelled_by IS NOT NULL)
                AND (status = 'cancelled') = (cancel_reason IS NOT NULL)),
            CONSTRAINT ck_invoices_feedback CHECK (client_feedback IS NULL OR length(client_feedback) <= 1000),
            CONSTRAINT ck_invoices_cancel_reason CHECK (cancel_reason IS NULL OR length(btrim(cancel_reason)) >= 3)
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_invoices_appointment ON salonos.invoices (organization_id, appointment_id)
          WHERE appointment_id IS NOT NULL AND status = 'issued'""")
    _x("CREATE UNIQUE INDEX ux_invoices_idempotency ON salonos.invoices (organization_id, idempotency_key)")
    _x("CREATE INDEX ix_invoices_branch_issued ON salonos.invoices (organization_id, branch_id, issued_at)")
    _x("CREATE INDEX ix_invoices_customer ON salonos.invoices (organization_id, customer_id, issued_at)")

    _x(f"""
        CREATE TABLE salonos.invoice_lines (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            invoice_id uuid NOT NULL,
            sort_order integer NOT NULL DEFAULT 0,
            line_type varchar(12) NOT NULL DEFAULT 'service',
            service_id uuid,
            variant_id uuid,
            product_id uuid,
            description varchar(300) NOT NULL,
            quantity integer NOT NULL DEFAULT 1,
            price_basis varchar(10) NOT NULL,
            unit_price numeric(12,2) NOT NULL,
            gross_amount numeric(12,2) NOT NULL,
            discount_amount numeric(12,2) NOT NULL DEFAULT 0,
            net_amount numeric(12,2) NOT NULL,
            tax_rate_percent numeric(5,2) NOT NULL,
            taxable_amount numeric(12,2) NOT NULL,
            tax_amount numeric(12,2) NOT NULL,
            discount_reason text,
            discount_by uuid,
            discount_at timestamptz,
            pricing_note text,
            staff_id uuid,
            service_started_at timestamptz,
            service_ended_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_invoice_lines PRIMARY KEY (id),
            {_org_fk("invoice_lines")},
            CONSTRAINT fk_invoice_lines_invoice_branch FOREIGN KEY (invoice_id, branch_id)
                REFERENCES salonos.invoices (id, branch_id) ON DELETE RESTRICT,
            {_fk("invoice_lines", "service_id", "services")},
            CONSTRAINT fk_invoice_lines_service_variant FOREIGN KEY (service_id, variant_id)
                REFERENCES salonos.service_variants (service_id, id) ON DELETE RESTRICT,
            {_fk("invoice_lines", "product_id", "products")},
            {_fk("invoice_lines", "staff_id", "staff_members")},
            {_profile_fk("invoice_lines", "discount_by")},
            CONSTRAINT ck_invoice_lines_type CHECK (line_type IN ('service','membership','product')),
            CONSTRAINT ck_invoice_lines_quantity CHECK (quantity BETWEEN 1 AND 99),
            CONSTRAINT ck_invoice_lines_basis CHECK (price_basis IN ('regular','member','manual','fee','sale')),
            CONSTRAINT ck_invoice_lines_money CHECK (
                unit_price >= 0 AND gross_amount = unit_price * quantity AND discount_amount >= 0
                AND discount_amount <= gross_amount AND net_amount = gross_amount - discount_amount
                AND tax_amount >= 0 AND taxable_amount >= 0 AND taxable_amount + tax_amount = net_amount
                AND tax_rate_percent BETWEEN 0 AND 100),
            CONSTRAINT ck_invoice_lines_discount CHECK (
                discount_amount = 0
                OR (discount_reason IS NOT NULL AND length(btrim(discount_reason)) >= 3
                    AND discount_by IS NOT NULL AND discount_at IS NOT NULL)),
            CONSTRAINT ck_invoice_lines_service CHECK ((line_type = 'service') = (service_id IS NOT NULL)),
            CONSTRAINT ck_invoice_lines_product CHECK ((line_type = 'product') = (price_basis = 'sale') AND (product_id IS NULL OR line_type = 'product')),
            CONSTRAINT ck_invoice_lines_manual CHECK (price_basis <> 'manual' OR (pricing_note IS NOT NULL AND length(btrim(pricing_note)) >= 3)),
            CONSTRAINT ck_invoice_lines_times CHECK (service_ended_at IS NULL OR service_started_at IS NULL OR service_ended_at >= service_started_at)
        )
    """)
    _x("CREATE INDEX ix_invoice_lines_invoice ON salonos.invoice_lines (organization_id, invoice_id, sort_order)")
    _x("CREATE INDEX ix_invoice_lines_service ON salonos.invoice_lines (organization_id, service_id)")

    _x(f"""
        CREATE TABLE salonos.payments (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            invoice_id uuid NOT NULL,
            kind varchar(8) NOT NULL,
            method varchar(8) NOT NULL,
            amount numeric(12,2) NOT NULL,
            reference varchar(64),
            reason text,
            line_no smallint NOT NULL DEFAULT 1,
            idempotency_key varchar(64) NOT NULL,
            request_hash char(64) NOT NULL,
            recorded_by uuid NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_payments PRIMARY KEY (id),
            {_org_fk("payments")},
            CONSTRAINT fk_payments_invoice_branch FOREIGN KEY (invoice_id, branch_id)
                REFERENCES salonos.invoices (id, branch_id) ON DELETE RESTRICT,
            {_profile_fk("payments", "recorded_by")},
            CONSTRAINT ck_payments_kind CHECK (kind IN ('payment','refund')),
            CONSTRAINT ck_payments_method CHECK (method IN ('cash','upi','card')),
            CONSTRAINT ck_payments_amount CHECK (amount > 0),
            CONSTRAINT ck_payments_refund_reason CHECK (kind = 'payment' OR (reason IS NOT NULL AND length(btrim(reason)) >= 3)),
            CONSTRAINT ck_payments_line_no CHECK (line_no BETWEEN 1 AND 20)
        )
    """)
    _x("CREATE UNIQUE INDEX ux_payments_idempotency ON salonos.payments (organization_id, idempotency_key, line_no)")
    _x("CREATE INDEX ix_payments_invoice ON salonos.payments (organization_id, invoice_id, recorded_at)")
    _x("CREATE INDEX ix_payments_branch_recorded ON salonos.payments (organization_id, branch_id, recorded_at)")

    _x(f"""
        CREATE TABLE salonos.membership_cards (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            customer_id uuid NOT NULL,
            invoice_id uuid NOT NULL,
            issued_branch_id uuid NOT NULL,
            status varchar(8) NOT NULL DEFAULT 'active',
            issued_at timestamptz NOT NULL DEFAULT now(),
            issued_by uuid NOT NULL,
            revoked_at timestamptz,
            revoked_by uuid,
            revoke_reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_membership_cards PRIMARY KEY (id),
            CONSTRAINT uq_membership_cards_invoice UNIQUE (invoice_id),
            {_org_fk("membership_cards")},
            {_fk("membership_cards", "customer_id", "customers")},
            {_fk("membership_cards", "invoice_id", "invoices")},
            {_fk("membership_cards", "issued_branch_id", "branches", "issued_branch")},
            {_profile_fk("membership_cards", "issued_by")},
            {_profile_fk("membership_cards", "revoked_by")},
            CONSTRAINT ck_membership_cards_status CHECK (status IN ('active','revoked')),
            CONSTRAINT ck_membership_cards_revoked CHECK (
                (status = 'revoked') = (revoked_at IS NOT NULL)
                AND (status = 'revoked') = (revoked_by IS NOT NULL)
                AND (status = 'revoked') = (revoke_reason IS NOT NULL))
        )
    """)
    # One live card per customer: this is what stops a second card (and a second fee) being issued.
    _x("""CREATE UNIQUE INDEX ux_membership_cards_active ON salonos.membership_cards (organization_id, customer_id)
          WHERE status = 'active'""")

    _x(f"""
        CREATE TABLE salonos.cash_reconciliations (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            business_date date NOT NULL,
            expected_cash numeric(12,2) NOT NULL,
            counted_cash numeric(12,2) NOT NULL,
            variance numeric(12,2) NOT NULL,
            note text,
            recorded_by uuid NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_cash_reconciliations PRIMARY KEY (id),
            {_org_fk("cash_reconciliations")},
            {_fk("cash_reconciliations", "branch_id", "branches")},
            {_profile_fk("cash_reconciliations", "recorded_by")},
            CONSTRAINT ck_cash_reconciliations_counted CHECK (counted_cash >= 0),
            CONSTRAINT ck_cash_reconciliations_variance CHECK (variance = counted_cash - expected_cash)
        )
    """)
    _x("CREATE INDEX ix_cash_reconciliations_branch_date ON salonos.cash_reconciliations (organization_id, branch_id, business_date, recorded_at)")

    for table in TIMESTAMPED:
        _x(f"""CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON salonos.{table}
               FOR EACH ROW EXECUTE FUNCTION {PRIV}.set_updated_at()""")

    # ------------------------------------------------------------------ invoice numbers
    _x(f"""
        CREATE FUNCTION {PRIV}.next_invoice_number(p_org uuid, p_branch uuid) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE n integer; code text;
        BEGIN
            IF NOT ({PRIV}.has_permission(p_org, p_branch, 'invoice.create')
                    OR {PRIV}.has_permission(p_org, p_branch, 'membership.issue')) THEN
                RAISE EXCEPTION 'not allowed to issue invoices for this branch' USING ERRCODE = '42501';
            END IF;
            SELECT branch_code INTO code FROM salonos.branches WHERE id = p_branch AND organization_id = p_org;
            IF code IS NULL THEN
                RAISE EXCEPTION 'branch not found' USING ERRCODE = '23503';
            END IF;
            INSERT INTO salonos.invoice_counters (organization_id, branch_id, last_number)
            VALUES (p_org, p_branch, 1)
            ON CONFLICT (branch_id) DO UPDATE SET last_number = salonos.invoice_counters.last_number + 1
            RETURNING last_number INTO n;
            RETURN code || '-' || lpad(n::text, 6, '0');
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.profile_display_names(p_org uuid, p_ids uuid[]) RETURNS TABLE (id uuid, full_name varchar)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT up.id, up.full_name FROM salonos.user_profiles up
            WHERE up.id = ANY(p_ids)
              AND ({PRIV}.has_permission_anywhere(p_org, 'invoice.read') OR {PRIV}.has_permission_anywhere(p_org, 'report.financial'))
              AND EXISTS (SELECT 1 FROM salonos.memberships m WHERE m.user_id = up.id AND m.organization_id = p_org)
        $$
    """)

    # A receptionist may sell a retail product without being allowed to read the product catalogue, so the check
    # that a linked product exists, is retail and is active runs here and returns only a yes/no.
    _x(f"""
        CREATE FUNCTION {PRIV}.sellable_product(p_org uuid, p_product uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT {PRIV}.has_permission_anywhere(p_org, 'invoice.create')
               AND EXISTS (SELECT 1 FROM salonos.products p
                           WHERE p.organization_id = p_org AND p.id = p_product
                             AND p.kind = 'retail' AND p.status = 'active')
        $$
    """)

    # ------------------------------------------------------------------ integrity guards
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_invoice_update() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE net numeric;
        BEGIN
            IF OLD.status = 'cancelled' THEN
                RAISE EXCEPTION 'a cancelled invoice is final' USING ERRCODE = '23514';
            END IF;
            IF NEW.status <> 'cancelled' THEN
                RAISE EXCEPTION 'an issued invoice cannot be changed; cancel it or record a refund' USING ERRCODE = '23514';
            END IF;
            IF (to_jsonb(NEW) - 'status' - 'cancelled_at' - 'cancelled_by' - 'cancel_reason' - 'updated_at')
               IS DISTINCT FROM (to_jsonb(OLD) - 'status' - 'cancelled_at' - 'cancelled_by' - 'cancel_reason' - 'updated_at') THEN
                RAISE EXCEPTION 'only the cancellation details of an invoice can change' USING ERRCODE = '23514';
            END IF;
            SELECT coalesce(sum(CASE kind WHEN 'payment' THEN amount ELSE -amount END), 0) INTO net
              FROM salonos.payments WHERE invoice_id = OLD.id;
            IF net <> 0 THEN
                RAISE EXCEPTION 'refund the received payments before cancelling the invoice' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_invoices_guard BEFORE UPDATE ON salonos.invoices
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_invoice_update()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_payment_insert() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE inv_total numeric; inv_status text; paid numeric; refunded numeric;
        BEGIN
            -- the row lock serialises concurrent payments and refunds on one invoice
            SELECT total, status INTO inv_total, inv_status FROM salonos.invoices WHERE id = NEW.invoice_id FOR UPDATE;
            IF inv_status IS DISTINCT FROM 'issued' THEN
                RAISE EXCEPTION 'this invoice is not open for payments' USING ERRCODE = '23514';
            END IF;
            SELECT coalesce(sum(amount) FILTER (WHERE kind = 'payment'), 0),
                   coalesce(sum(amount) FILTER (WHERE kind = 'refund'), 0)
              INTO paid, refunded FROM salonos.payments WHERE invoice_id = NEW.invoice_id;
            IF NEW.kind = 'payment' AND (paid + NEW.amount) > inv_total THEN
                RAISE EXCEPTION 'payment exceeds the amount due' USING ERRCODE = '23514';
            END IF;
            IF NEW.kind = 'refund' AND (refunded + NEW.amount) > paid THEN
                RAISE EXCEPTION 'refund exceeds the amount received' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_payments_guard BEFORE INSERT ON salonos.payments
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_payment_insert()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_invoice_line_insert() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE inv_txid bigint; inv_kind text; inv_rate numeric;
        BEGIN
            SELECT created_txid, kind, tax_rate_percent INTO inv_txid, inv_kind, inv_rate
              FROM salonos.invoices WHERE id = NEW.invoice_id;
            IF inv_txid IS DISTINCT FROM txid_current() THEN
                RAISE EXCEPTION 'lines can only be added while the invoice is being issued' USING ERRCODE = '23514';
            END IF;
            IF (inv_kind = 'membership') <> (NEW.line_type = 'membership') THEN
                RAISE EXCEPTION 'line type does not match the invoice kind' USING ERRCODE = '23514';
            END IF;
            IF NEW.tax_rate_percent <> inv_rate THEN
                RAISE EXCEPTION 'line tax rate must equal the invoice tax rate' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_invoice_lines_guard BEFORE INSERT ON salonos.invoice_lines
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_invoice_line_insert()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.check_invoice_totals() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE s record;
        BEGIN
            SELECT count(*) AS n, coalesce(sum(gross_amount), 0) AS gross, coalesce(sum(discount_amount), 0) AS disc,
                   coalesce(sum(net_amount), 0) AS net, coalesce(sum(tax_amount), 0) AS tax
              INTO s FROM salonos.invoice_lines WHERE invoice_id = NEW.id;
            IF s.n = 0 THEN
                RAISE EXCEPTION 'an invoice needs at least one line' USING ERRCODE = '23514';
            END IF;
            IF s.gross <> NEW.subtotal OR s.disc <> NEW.discount_total OR s.net <> NEW.total OR s.tax <> NEW.tax_total THEN
                RAISE EXCEPTION 'invoice totals do not match its lines' USING ERRCODE = '23514';
            END IF;
            IF NEW.kind = 'membership' AND s.n <> 1 THEN
                RAISE EXCEPTION 'a membership invoice has exactly one line' USING ERRCODE = '23514';
            END IF;
            RETURN NULL;
        END $$
    """)
    _x(f"""CREATE CONSTRAINT TRIGGER trg_invoices_totals AFTER INSERT ON salonos.invoices
           DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {PRIV}.check_invoice_totals()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_membership_card_update() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF OLD.status <> 'active' OR NEW.status <> 'revoked' THEN
                RAISE EXCEPTION 'a membership card can only be revoked once' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_membership_cards_guard BEFORE UPDATE ON salonos.membership_cards
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_membership_card_update()""")

    # ------------------------------------------------------------------ privileges
    _x(f"""GRANT EXECUTE ON FUNCTION {PRIV}.next_invoice_number(uuid, uuid), {PRIV}.profile_display_names(uuid, uuid[]), {PRIV}.sellable_product(uuid, uuid) TO {APP_ROLE}""")
    for table in TABLES:
        if table in NO_SELECT:
            continue
        grants = "SELECT" if table in NO_INSERT else "SELECT, INSERT"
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
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.next_invoice_number(uuid, uuid), {PRIV}.profile_display_names(uuid, uuid[]), {PRIV}.sellable_product(uuid, uuid) FROM PUBLIC")
    for fn in ("guard_invoice_update()", "guard_payment_insert()", "guard_invoice_line_insert()",
               "check_invoice_totals()", "guard_membership_card_update()"):
        _x(f"REVOKE ALL ON FUNCTION {PRIV}.{fn} FROM PUBLIC")

    # ------------------------------------------------------------------ row-level security
    for table in TABLES:
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")

    hp = f"{PRIV}.has_permission"
    anywhere = f"{PRIV}.has_permission_anywhere"
    me = f"{PRIV}.current_profile_id()"

    # Counters are touched only by next_invoice_number(); nobody reads or writes them directly.
    _policy("invoice_counters", "select", using="false")

    _policy("billing_settings", "select",
            using=f"{anywhere}(organization_id, 'invoice.create') OR {anywhere}(organization_id, 'invoice.read') "
                  f"OR {anywhere}(organization_id, 'membership.issue') OR {anywhere}(organization_id, 'billing.configure')")
    _policy("billing_settings", "insert", check=f"{hp}(organization_id, NULL, 'billing.configure')")
    _policy("billing_settings", "update", using=f"{hp}(organization_id, NULL, 'billing.configure')",
            check=f"{hp}(organization_id, NULL, 'billing.configure')")

    _policy("branch_tax_settings", "select",
            using=f"{hp}(organization_id, branch_id, 'invoice.read') OR {hp}(organization_id, branch_id, 'invoice.create') "
                  f"OR {hp}(organization_id, branch_id, 'membership.issue') OR {hp}(organization_id, branch_id, 'billing.configure')")
    _policy("branch_tax_settings", "insert", check=f"{hp}(organization_id, branch_id, 'billing.configure')")
    _policy("branch_tax_settings", "update", using=f"{hp}(organization_id, branch_id, 'billing.configure')",
            check=f"{hp}(organization_id, branch_id, 'billing.configure')")

    seen = (f"{hp}(organization_id, branch_id, 'invoice.read') OR {hp}(organization_id, branch_id, 'invoice.create') "
            f"OR {hp}(organization_id, branch_id, 'payment.record') OR {hp}(organization_id, branch_id, 'refund.approve') "
            f"OR {hp}(organization_id, branch_id, 'membership.issue')")
    _policy("invoices", "select", using=seen)
    _policy("invoices", "insert",
            check=f"issued_by = {me} AND ({hp}(organization_id, branch_id, 'invoice.create') "
                  f"OR (kind = 'membership' AND {hp}(organization_id, branch_id, 'membership.issue')))")
    _policy("invoices", "update", using=f"{hp}(organization_id, branch_id, 'invoice.cancel')",
            check=f"{hp}(organization_id, branch_id, 'invoice.cancel')")

    _policy("invoice_lines", "select", using=seen)
    _policy("invoice_lines", "insert",
            check=f"({hp}(organization_id, branch_id, 'invoice.create') "
                  f"OR (line_type = 'membership' AND {hp}(organization_id, branch_id, 'membership.issue'))) "
                  f"AND (discount_amount = 0 OR ({hp}(organization_id, branch_id, 'discount.apply') AND discount_by = {me}))")

    _policy("payments", "select", using=seen)
    _policy("payments", "insert",
            check=f"recorded_by = {me} AND ("
                  f"(kind = 'payment' AND ({hp}(organization_id, branch_id, 'payment.record') "
                  f"OR {hp}(organization_id, branch_id, 'membership.issue'))) "
                  f"OR (kind = 'refund' AND {hp}(organization_id, branch_id, 'refund.approve')))")

    _policy("membership_cards", "select",
            using=f"{anywhere}(organization_id, 'membership.read') OR {anywhere}(organization_id, 'invoice.create') "
                  f"OR {anywhere}(organization_id, 'membership.issue')")
    _policy("membership_cards", "insert",
            check=f"issued_by = {me} AND {hp}(organization_id, issued_branch_id, 'membership.issue')")
    _policy("membership_cards", "update",
            using=f"{hp}(organization_id, issued_branch_id, 'membership.manage') OR {hp}(organization_id, issued_branch_id, 'invoice.cancel')",
            check=f"{hp}(organization_id, issued_branch_id, 'membership.manage') OR {hp}(organization_id, issued_branch_id, 'invoice.cancel')")

    _policy("cash_reconciliations", "select",
            using=f"{hp}(organization_id, branch_id, 'cash.reconcile') OR {hp}(organization_id, branch_id, 'report.financial')")
    _policy("cash_reconciliations", "insert",
            check=f"recorded_by = {me} AND {hp}(organization_id, branch_id, 'cash.reconcile')")

    # ------------------------------------------------------------------ security fix: appointment history inserts
    # The Phase 4 policy let anyone who could see an appointment write a history row for it. A history entry must
    # now be written by someone entitled to the kind of change it describes.
    _x("DROP POLICY appointment_status_history_insert ON salonos.appointment_status_history")
    staff_side = " OR ".join(
        f"{hp}(a.organization_id, a.branch_id, '{p}')"
        for p in ("appointment.create", "appointment.update", "appointment.confirm", "appointment.cancel", "appointment.assign")
    )
    _policy("appointment_status_history", "insert",
            check=f"changed_by = {me} AND EXISTS (SELECT 1 FROM salonos.appointments a "
                  f"WHERE a.id = appointment_status_history.appointment_id "
                  f"AND a.organization_id = appointment_status_history.organization_id "
                  f"AND a.branch_id = appointment_status_history.branch_id AND ("
                  f"{staff_side} "
                  f"OR ({hp}(a.organization_id, a.branch_id, 'appointment.progress') "
                  f"AND {PRIV}.is_own_staff(a.organization_id, a.staff_id)) "
                  f"OR ({hp}(a.organization_id, a.branch_id, 'appointment.request') "
                  f"AND {PRIV}.is_own_customer(a.organization_id, a.customer_id) "
                  f"AND appointment_status_history.event_type IN ('created','change_requested','status_changed') "
                  f"AND (appointment_status_history.event_type <> 'status_changed' "
                  f"OR appointment_status_history.to_status = 'CANCELLED'))))")

    # ------------------------------------------------------------------ permissions and role bundles
    for key, description in NEW_PERMISSIONS:
        _x(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    for role, perms in ROLE_GRANTS.items():
        for perm in perms:
            _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
                   SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p WHERE r.key = '{role}' AND p.key = '{perm}'""")


def downgrade() -> None:
    _x("DROP POLICY appointment_status_history_insert ON salonos.appointment_status_history")
    _x(f"""CREATE POLICY appointment_status_history_insert ON salonos.appointment_status_history FOR INSERT TO {APP_ROLE}
           WITH CHECK (changed_by = {PRIV}.current_profile_id()
                       AND EXISTS (SELECT 1 FROM salonos.appointments a WHERE a.id = appointment_id))""")
    keys = ", ".join(f"'{p[0]}'" for p in NEW_PERMISSIONS)
    _x(f"DELETE FROM salonos.role_permissions WHERE permission_id IN (SELECT id FROM salonos.permissions WHERE key IN ({keys}))")
    _x(f"DELETE FROM salonos.permissions WHERE key IN ({keys})")
    for table in reversed(TABLES):
        _x(f"DROP TABLE IF EXISTS salonos.{table}")
    for fn in (
        "next_invoice_number(uuid, uuid)",
        "profile_display_names(uuid, uuid[])",
        "sellable_product(uuid, uuid)",
        "guard_invoice_update()",
        "guard_payment_insert()",
        "guard_invoice_line_insert()",
        "check_invoice_totals()",
        "guard_membership_card_update()",
    ):
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{fn}")
