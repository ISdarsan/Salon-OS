# ruff: noqa: S608
"""Payroll period cutoff and own leave/attendance integrity."""

from alembic import op

revision = "0039_payroll_period_integrity"
down_revision = "0038_shared_limit_worker_runs"
branch_labels = None
depends_on = None

PRIV = "salonos_private"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_payroll_run() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_perm text;
            v_timezone text;
            v_today date;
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
            IF NEW.status <> OLD.status AND NEW.status IN ('REVIEWED','APPROVED','FINALIZED') THEN
                SELECT timezone INTO v_timezone FROM salonos.branches
                 WHERE organization_id = NEW.organization_id AND id = NEW.branch_id;
                BEGIN
                    v_today := (now() AT TIME ZONE coalesce(v_timezone, 'UTC'))::date;
                EXCEPTION WHEN invalid_parameter_value THEN
                    v_today := (now() AT TIME ZONE 'UTC')::date;
                END;
                IF v_today <= NEW.period_end THEN
                    RAISE EXCEPTION 'payroll period has not ended at this branch'
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            IF {PRIV}.auth_user_id() IS NOT NULL
               AND NOT {PRIV}.has_permission(OLD.organization_id, OLD.branch_id, v_perm) THEN
                RAISE EXCEPTION 'you need % at this branch for this payroll step', v_perm
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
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
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_payroll_run() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            RETURN NEW;
        END $$;
        """
    )
