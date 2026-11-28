"""Phase 8 reconciliation: individual employee payroll payments (partially paid / paid payroll runs).

Revision ID: 0011_payroll_payments
Revises: 0010_payroll_expenses
Create Date: 2026-11-26

Additive only (0001-0010 are untouched):
  * `payroll_payments` - one append-only row per payment to ONE employee of ONE payroll run (employee, run and line,
    amount, date, method, reference, who recorded it). Row-level security is enabled and forced; the application
    role can SELECT and INSERT only, and a trigger refuses UPDATE and DELETE even for the table owner;
  * payroll runs gain the state PARTIALLY_PAID (FINALIZED -> PARTIALLY_PAID -> PAID; a positive adjustment after
    PAID reopens the run as PARTIALLY_PAID);
  * the database refuses a payment above what is still payable for the line (net payable + adjustments - paid),
    a payment before finalization, a payment on a line of another run/branch/employee, a negative adjustment that
    would drop below what was already paid, and a run marked PAID while any employee balance is outstanding;
  * finalized payroll stays immutable: totals can only change through adjustments.

Runs already PAID when this migration runs were paid at run level under 0010 (one date, method and reference
for the whole run) and have no payment rows. They are flagged `paid_before_payment_records` and treated as paid in
full for the net payable of each line as it was then: no payment rows, dates, methods, references or audit entries are
invented. Only adjustments added afterwards are owed (a legacy run that already has such an adjustment is reopened as
PARTIALLY_PAID by this migration so that the amount can be paid). The flag is written only by this migration (the application
role has no UPDATE grant on it and a check ties it to PAID / PARTIALLY_PAID runs).

The run-level payment columns of 0010 (payment_date, payment_method, payment_reference) are kept for history and
are no longer written by the application (paid_by/paid_at/payment_date are set when the run becomes PAID).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_payroll_payments"
down_revision: str | None = "0010_payroll_expenses"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"
METHODS = "('cash', 'upi', 'card', 'bank_transfer', 'cheque', 'other')"


def _x(sql: str) -> None:
    op.execute(sql)


def _policy(table: str, op_name: str, using: str | None = None, check: str | None = None) -> None:
    clause = f"FOR {op_name.upper()} TO {APP_ROLE}"
    if using:
        clause += f" USING ({using})"
    if check:
        clause += f" WITH CHECK ({check})"
    _x(f"CREATE POLICY {table}_{op_name} ON salonos.{table} {clause}")


def _create_table() -> None:
    op.create_table(
        "payroll_payments",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("branch_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("line_id", sa.UUID(), nullable=False),
        sa.Column("staff_id", sa.UUID(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("payment_method", sa.String(length=20), nullable=False),
        sa.Column("payment_reference", sa.String(length=120), nullable=True),
        sa.Column("recorded_by", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_payroll_payments_amount")),
        sa.CheckConstraint(
            f"payment_method IN {METHODS}", name=op.f("ck_payroll_payments_method")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            ["salonos.branches.organization_id", "salonos.branches.id"],
            name="fk_payroll_payments_org_branch_id_branches",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "line_id"],
            ["salonos.payroll_lines.organization_id", "salonos.payroll_lines.id"],
            name="fk_payroll_payments_org_line_id_payroll_lines",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "run_id"],
            ["salonos.payroll_runs.organization_id", "salonos.payroll_runs.id"],
            name="fk_payroll_payments_org_run_id_payroll_runs",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "staff_id"],
            ["salonos.staff_members.organization_id", "salonos.staff_members.id"],
            name="fk_payroll_payments_org_staff_id_staff_members",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_payroll_payments_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_payroll_payments_recorded_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_payments")),
        schema="salonos",
    )
    op.create_index(
        "ix_payroll_payments_line",
        "payroll_payments",
        ["organization_id", "line_id"],
        unique=False,
        schema="salonos",
    )
    op.create_index(
        "ix_payroll_payments_run",
        "payroll_payments",
        ["organization_id", "run_id"],
        unique=False,
        schema="salonos",
    )
    op.create_index(
        "ix_payroll_payments_staff",
        "payroll_payments",
        ["organization_id", "staff_id"],
        unique=False,
        schema="salonos",
    )


def _unique_reference() -> None:
    # The same payment reference can be recorded only once per employee line (no duplicate payment records).
    _x("""CREATE UNIQUE INDEX ux_payroll_payments_reference ON salonos.payroll_payments
          (organization_id, line_id, lower(btrim(payment_reference))) WHERE payment_reference IS NOT NULL""")


def _legacy_paid_runs() -> None:
    _x(
        "ALTER TABLE salonos.payroll_runs ADD COLUMN paid_before_payment_records boolean NOT NULL DEFAULT false"
    )
    # Flag the runs that are PAID right now (all of them were paid under 0010). Neither the guard nor the
    # updated_at trigger may fire: the historical rows keep every value, including their timestamps.
    _x("ALTER TABLE salonos.payroll_runs DISABLE TRIGGER USER")
    _x("UPDATE salonos.payroll_runs SET paid_before_payment_records = true WHERE status = 'PAID'")
    # An adjustment recorded under 0010 AFTER such a run was paid was never paid (the run-level payment covered the
    # net payable only). Reopen exactly those runs so the owed amount can be paid; the historical run-level payment
    # record (paid_by, paid_at, payment_date, method, reference) is kept untouched.
    _x("""
        UPDATE salonos.payroll_runs r SET status = 'PARTIALLY_PAID'
         WHERE r.paid_before_payment_records AND r.status = 'PAID' AND EXISTS (
            SELECT 1 FROM salonos.payroll_lines l
             WHERE l.run_id = r.id AND l.status = 'included'
               AND coalesce((SELECT sum(a.amount) FROM salonos.payroll_adjustments a WHERE a.line_id = l.id), 0) > 0)
    """)
    _x("ALTER TABLE salonos.payroll_runs ENABLE TRIGGER USER")
    _x(
        "ALTER TABLE salonos.payroll_runs ADD CONSTRAINT ck_payroll_runs_legacy_paid CHECK "
        "(NOT paid_before_payment_records OR status IN ('PARTIALLY_PAID', 'PAID'))"
    )


def _states() -> None:
    # 'PARTIALLY_PAID' is longer than the 12 characters of the original column.
    _x("ALTER TABLE salonos.payroll_runs ALTER COLUMN status TYPE varchar(20)")
    _x("ALTER TABLE salonos.payroll_runs DROP CONSTRAINT ck_payroll_runs_status")
    _x(
        "ALTER TABLE salonos.payroll_runs ADD CONSTRAINT ck_payroll_runs_status CHECK "
        "(status IN ('DRAFT', 'REVIEWED', 'APPROVED', 'FINALIZED', 'PARTIALLY_PAID', 'PAID'))"
    )
    _x("ALTER TABLE salonos.payroll_runs DROP CONSTRAINT ck_payroll_runs_finalized")
    _x(
        "ALTER TABLE salonos.payroll_runs ADD CONSTRAINT ck_payroll_runs_finalized CHECK "
        "(status NOT IN ('FINALIZED','PARTIALLY_PAID','PAID') OR finalized_at IS NOT NULL)"
    )


def _functions() -> None:
    hp = f"{PRIV}.has_permission"
    identity = f"{PRIV}.auth_user_id() IS NOT NULL"

    # What is still owed to one employee: net payable + adjustments - payments (never negative, see the guards).
    # A run paid under 0010 counts the net payable of its lines as already paid (see the module docstring).
    _x(f"""
        CREATE FUNCTION {PRIV}.payroll_line_balance(p_line uuid) RETURNS numeric
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT l.net_payable
                   + coalesce((SELECT sum(a.amount) FROM salonos.payroll_adjustments a WHERE a.line_id = l.id), 0)
                   - coalesce((SELECT sum(p.amount) FROM salonos.payroll_payments p WHERE p.line_id = l.id), 0)
                   - CASE WHEN r.paid_before_payment_records THEN l.net_payable ELSE 0 END
              FROM salonos.payroll_lines l
              JOIN salonos.payroll_runs r ON r.id = l.run_id AND r.organization_id = l.organization_id
             WHERE l.id = p_line
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.payroll_run_outstanding(p_run uuid) RETURNS numeric
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT coalesce(sum(greatest({PRIV}.payroll_line_balance(l.id), 0)), 0)
              FROM salonos.payroll_lines l WHERE l.run_id = p_run AND l.status = 'included'
        $$
    """)
    # Lets an employee's payslip know that its run was paid before payment records existed (they cannot read the run).
    _x(f"""
        CREATE FUNCTION {PRIV}.payroll_line_legacy_paid(p_org uuid, p_line uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT coalesce(bool_or(r.paid_before_payment_records), false)
              FROM salonos.payroll_lines l
              JOIN salonos.payroll_runs r ON r.id = l.run_id AND r.organization_id = l.organization_id
             WHERE l.id = p_line AND l.organization_id = p_org
               AND ({PRIV}.fin_own_staff(l.organization_id, l.staff_id)
                    OR {hp}(l.organization_id, l.branch_id, 'payroll.read'))
        $$
    """)
    # Employees see their own published lines (now also while the run is partially paid).
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.payroll_run_published(p_run uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (SELECT 1 FROM salonos.payroll_runs r
                            WHERE r.id = p_run AND r.status IN ('FINALIZED','PARTIALLY_PAID','PAID'))
        $$
    """)

    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_payroll_run() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_perm text;
        BEGIN
            IF OLD.status = 'PAID' AND NEW.status <> 'PARTIALLY_PAID' THEN
                RAISE EXCEPTION 'a paid payroll cannot be changed' USING ERRCODE = 'check_violation';
            END IF;
            IF OLD.status IN ('FINALIZED','PARTIALLY_PAID','PAID') AND (
                NEW.gross_total <> OLD.gross_total OR NEW.net_total <> OLD.net_total
                OR NEW.unpaid_deduction_total <> OLD.unpaid_deduction_total
                OR NEW.advance_recovery_total <> OLD.advance_recovery_total
                OR NEW.employee_count <> OLD.employee_count) THEN
                RAISE EXCEPTION 'a finalized payroll cannot be changed; record an adjustment instead'
                    USING ERRCODE = 'check_violation';
            END IF;
            v_perm := CASE
                WHEN OLD.status = 'DRAFT' AND NEW.status = 'DRAFT' THEN 'payroll.generate'
                WHEN OLD.status = 'DRAFT' AND NEW.status = 'REVIEWED' THEN 'payroll.review'
                WHEN OLD.status = 'REVIEWED' AND NEW.status = 'APPROVED' THEN 'payroll.approve'
                WHEN OLD.status IN ('REVIEWED','APPROVED') AND NEW.status = 'DRAFT' THEN 'payroll.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'FINALIZED' THEN 'payroll.finalize'
                WHEN OLD.status = 'FINALIZED' AND NEW.status IN ('PARTIALLY_PAID','PAID') THEN 'payroll.pay'
                WHEN OLD.status = 'PARTIALLY_PAID' AND NEW.status = 'PAID' THEN 'payroll.pay'
                WHEN OLD.status = 'PAID' AND NEW.status = 'PARTIALLY_PAID' THEN 'payroll.finalize'
                ELSE NULL END;
            IF v_perm IS NULL THEN
                RAISE EXCEPTION 'payroll cannot move from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation';
            END IF;
            IF {identity} AND NOT {hp}(OLD.organization_id, OLD.branch_id, v_perm) THEN
                RAISE EXCEPTION 'you need % at this branch for this payroll step', v_perm
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            -- a run is PAID only when no employee balance is outstanding, PARTIALLY_PAID only when some is
            IF NEW.status = 'PAID' AND {PRIV}.payroll_run_outstanding(OLD.id) > 0 THEN
                RAISE EXCEPTION 'a payroll cannot be marked paid while employee balances are outstanding'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.status = 'PARTIALLY_PAID' THEN
                IF {PRIV}.payroll_run_outstanding(OLD.id) <= 0 THEN
                    RAISE EXCEPTION 'every employee is paid in full; the payroll is paid, not partially paid'
                        USING ERRCODE = 'check_violation';
                END IF;
                IF OLD.status = 'FINALIZED' AND NOT EXISTS (
                    SELECT 1 FROM salonos.payroll_payments p WHERE p.run_id = OLD.id) THEN
                    RAISE EXCEPTION 'no payment has been recorded for this payroll'
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_payroll_payment() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_line salonos.payroll_lines%ROWTYPE;
            v_status text;
            v_balance numeric;
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtextextended('salonos.payline:' || NEW.line_id::text, 0));
            SELECT * INTO v_line FROM salonos.payroll_lines l
             WHERE l.id = NEW.line_id AND l.organization_id = NEW.organization_id;
            IF NOT FOUND OR v_line.run_id <> NEW.run_id OR v_line.staff_id <> NEW.staff_id
               OR v_line.branch_id <> NEW.branch_id OR v_line.status <> 'included' THEN
                RAISE EXCEPTION 'this payment does not match an included line of the payroll'
                    USING ERRCODE = 'check_violation';
            END IF;
            SELECT r.status INTO v_status FROM salonos.payroll_runs r
             WHERE r.id = NEW.run_id AND r.organization_id = NEW.organization_id;
            IF v_status NOT IN ('FINALIZED','PARTIALLY_PAID') THEN
                RAISE EXCEPTION 'payments can only be recorded for a finalized payroll that is not yet fully paid'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF {PRIV}.auth_user_id() IS NOT NULL AND NOT {hp}(NEW.organization_id, NEW.branch_id, 'payroll.pay') THEN
                RAISE EXCEPTION 'you need payroll.pay at this branch to record a payment'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            v_balance := {PRIV}.payroll_line_balance(NEW.line_id);
            IF NEW.amount > v_balance THEN
                RAISE EXCEPTION 'the payment is more than the amount still payable (% remaining)', v_balance
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_payroll_payment_immutable() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            RAISE EXCEPTION 'payroll payments cannot be changed or deleted' USING ERRCODE = 'check_violation';
        END $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_payroll_adjustment() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_line salonos.payroll_lines%ROWTYPE;
            v_status text;
            v_legacy boolean;
            v_paid numeric;
            v_payable numeric;
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtextextended('salonos.payline:' || NEW.line_id::text, 0));
            SELECT * INTO v_line FROM salonos.payroll_lines l
             WHERE l.id = NEW.line_id AND l.organization_id = NEW.organization_id;
            IF NOT FOUND OR v_line.run_id <> NEW.run_id OR v_line.status <> 'included' THEN
                RAISE EXCEPTION 'this adjustment does not match an included line of the payroll'
                    USING ERRCODE = 'check_violation';
            END IF;
            SELECT r.status, r.paid_before_payment_records INTO v_status, v_legacy FROM salonos.payroll_runs r
             WHERE r.id = NEW.run_id AND r.organization_id = NEW.organization_id;
            IF v_status NOT IN ('FINALIZED','PARTIALLY_PAID','PAID') THEN
                RAISE EXCEPTION 'adjustments are only possible after finalization' USING ERRCODE = 'check_violation';
            END IF;
            SELECT coalesce(sum(p.amount), 0) + CASE WHEN v_legacy THEN v_line.net_payable ELSE 0 END
              INTO v_paid FROM salonos.payroll_payments p WHERE p.line_id = NEW.line_id;
            v_payable := v_line.net_payable + NEW.amount
                + coalesce((SELECT sum(a.amount) FROM salonos.payroll_adjustments a WHERE a.line_id = NEW.line_id), 0);
            IF v_payable < v_paid THEN
                RAISE EXCEPTION 'this adjustment would put the payable amount below what was already paid'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    for fn in (
        "payroll_line_balance(uuid)",
        "payroll_run_outstanding(uuid)",
        "guard_payroll_payment()",
        "guard_payroll_payment_immutable()",
        "guard_payroll_adjustment()",
        "payroll_line_legacy_paid(uuid, uuid)",
    ):
        _x(f"REVOKE ALL ON FUNCTION {PRIV}.{fn} FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.payroll_run_published(uuid) TO {APP_ROLE}")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.payroll_line_legacy_paid(uuid, uuid) TO {APP_ROLE}")


def _triggers() -> None:
    _x(f"""CREATE TRIGGER trg_payroll_payments_guard BEFORE INSERT ON salonos.payroll_payments
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_payroll_payment()""")
    _x(f"""CREATE TRIGGER trg_payroll_payments_immutable BEFORE UPDATE OR DELETE ON salonos.payroll_payments
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_payroll_payment_immutable()""")
    _x(f"""CREATE TRIGGER trg_payroll_adjustments_guard BEFORE INSERT ON salonos.payroll_adjustments
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_payroll_adjustment()""")


def _security() -> None:
    hp = f"{PRIV}.has_permission"
    hpa = f"{PRIV}.has_permission_anywhere"
    me = f"{PRIV}.current_profile_id()"

    def p(perm: str) -> str:
        return f"{hp}(organization_id, branch_id, '{perm}')"

    _x("ALTER TABLE salonos.payroll_payments ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.payroll_payments FORCE ROW LEVEL SECURITY")
    own = (
        f"({PRIV}.fin_own_staff(organization_id, staff_id) "
        f"AND {hpa}(organization_id, 'payroll.read_own'))"
    )
    _policy("payroll_payments", "select", using=f"{p('payroll.read')} OR {own}")
    _policy("payroll_payments", "insert", check=f"recorded_by = {me} AND {p('payroll.pay')}")
    _x(f"GRANT SELECT, INSERT ON salonos.payroll_payments TO {APP_ROLE}")
    # Employees also see the adjustments of their OWN published payslip (the lines policy already limits them).
    _x("DROP POLICY payroll_adjustments_select ON salonos.payroll_adjustments")
    _policy(
        "payroll_adjustments",
        "select",
        using=(
            f"{p('payroll.read')} OR EXISTS (SELECT 1 FROM salonos.payroll_lines l "
            "WHERE l.organization_id = payroll_adjustments.organization_id AND l.id = payroll_adjustments.line_id)"
        ),
    )
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON salonos.payroll_payments FROM %I', r);
                    EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA salonos_private FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)


def upgrade() -> None:
    _create_table()
    _unique_reference()
    _states()  # widens the status column first: the next step may set PARTIALLY_PAID
    _legacy_paid_runs()
    _functions()
    _triggers()
    _security()


def downgrade() -> None:
    # Refuses when payments exist or a run is partially paid: dropping them would destroy payment history.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.payroll_payments)
               OR EXISTS (SELECT 1 FROM salonos.payroll_runs WHERE status = 'PARTIALLY_PAID') THEN
                RAISE EXCEPTION 'downgrade refused: payroll payment records exist';
            END IF;
        END $$
    """)
    _x("DROP TRIGGER IF EXISTS trg_payroll_adjustments_guard ON salonos.payroll_adjustments")
    _x("DROP POLICY IF EXISTS payroll_adjustments_select ON salonos.payroll_adjustments")
    _x(
        f"CREATE POLICY payroll_adjustments_select ON salonos.payroll_adjustments FOR SELECT TO {APP_ROLE} "
        f"USING ({PRIV}.has_permission(organization_id, branch_id, 'payroll.read'))"
    )
    _x("DROP TABLE IF EXISTS salonos.payroll_payments")
    for fn in (
        "payroll_line_legacy_paid(uuid, uuid)",
        "guard_payroll_adjustment()",
        "guard_payroll_payment_immutable()",
        "guard_payroll_payment()",
        "payroll_run_outstanding(uuid)",
        "payroll_line_balance(uuid)",
    ):
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{fn}")
    # restore the 0010 definitions
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.payroll_run_published(p_run uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (SELECT 1 FROM salonos.payroll_runs r WHERE r.id = p_run AND r.status IN ('FINALIZED','PAID'))
        $$
    """)
    hp = f"{PRIV}.has_permission"
    identity = f"{PRIV}.auth_user_id() IS NOT NULL"
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_payroll_run() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_perm text;
        BEGIN
            IF OLD.status = 'PAID' THEN
                RAISE EXCEPTION 'a paid payroll cannot be changed' USING ERRCODE = 'check_violation';
            END IF;
            IF OLD.status = 'FINALIZED' AND (NEW.status <> 'PAID'
                OR NEW.gross_total <> OLD.gross_total OR NEW.net_total <> OLD.net_total
                OR NEW.unpaid_deduction_total <> OLD.unpaid_deduction_total
                OR NEW.advance_recovery_total <> OLD.advance_recovery_total
                OR NEW.employee_count <> OLD.employee_count) THEN
                RAISE EXCEPTION 'a finalized payroll cannot be changed; record an adjustment instead'
                    USING ERRCODE = 'check_violation';
            END IF;
            v_perm := CASE
                WHEN OLD.status = 'DRAFT' AND NEW.status = 'DRAFT' THEN 'payroll.generate'
                WHEN OLD.status = 'DRAFT' AND NEW.status = 'REVIEWED' THEN 'payroll.review'
                WHEN OLD.status = 'REVIEWED' AND NEW.status = 'APPROVED' THEN 'payroll.approve'
                WHEN OLD.status IN ('REVIEWED','APPROVED') AND NEW.status = 'DRAFT' THEN 'payroll.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'FINALIZED' THEN 'payroll.finalize'
                WHEN OLD.status = 'FINALIZED' AND NEW.status = 'PAID' THEN 'payroll.pay'
                ELSE NULL END;
            IF v_perm IS NULL THEN
                RAISE EXCEPTION 'payroll cannot move from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation';
            END IF;
            IF {identity} AND NOT {hp}(OLD.organization_id, OLD.branch_id, v_perm) THEN
                RAISE EXCEPTION 'you need % at this branch for this payroll step', v_perm
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN NEW;
        END $$
    """)
    # the flag is metadata of 0011 only: the run itself (PAID, with its run-level payment record) is unchanged
    _x("ALTER TABLE salonos.payroll_runs DROP CONSTRAINT ck_payroll_runs_legacy_paid")
    _x("ALTER TABLE salonos.payroll_runs DROP COLUMN paid_before_payment_records")
    # drop both constraints, narrow the column, then re-add them exactly as 0010 created them
    _x("ALTER TABLE salonos.payroll_runs DROP CONSTRAINT ck_payroll_runs_status")
    _x("ALTER TABLE salonos.payroll_runs DROP CONSTRAINT ck_payroll_runs_finalized")
    _x("ALTER TABLE salonos.payroll_runs ALTER COLUMN status TYPE varchar(12)")
    _x(
        "ALTER TABLE salonos.payroll_runs ADD CONSTRAINT ck_payroll_runs_status CHECK "
        "(status IN ('DRAFT', 'REVIEWED', 'APPROVED', 'FINALIZED', 'PAID'))"
    )
    _x(
        "ALTER TABLE salonos.payroll_runs ADD CONSTRAINT ck_payroll_runs_finalized CHECK "
        "(status NOT IN ('FINALIZED','PAID') OR finalized_at IS NOT NULL)"
    )
