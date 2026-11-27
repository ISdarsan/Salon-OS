"""Expense verification, Admin approval above the limit and receipts (Stage 8, master prompt 3.7, F13).

Revision ID: 0029_expense_verification
Revises: 0028_workforce_payroll
Create Date: 2026-12-14

* Flow (master 3.7, matrix 2.1): DRAFT -> SUBMITTED (Manager enters) -> VERIFIED (Accountant) -> PAID (Accountant).
  Reject returns it with a reason. Above the Admin-set limit the Admin must also approve before payment
  (`admin_approved_by`). The old state APPROVED becomes VERIFIED (existing rows converted).
* New permission `expense.verify` (Accountant, Admin). `expense.approve` (the old Manager step) is removed; the Manager
  loses `expense.pay` and keeps entering and cancelling. The Accountant gains verify and pay. `expense.approve_any`
  stays the Admin's approval above the limit.
* Separation (D-021, D-035): nobody verifies, approves or pays their own expense. Only the Admin may, with a reason
  (`override_reason`, database-enforced). `finance_settings.allow_self_approval` is dropped.
* Receipts (`expense_receipts`): private, in the database behind RLS (no public URL), PDF/PNG/JPEG only, at most 5 MB,
  hashed, append-only. Type and size are CHECKed; the service also checks the file's own signature.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0029_expense_verification"
down_revision: str | None = "0028_workforce_payroll"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"
OLD_STATES = "'DRAFT', 'SUBMITTED', 'APPROVED', 'REJECTED', 'CANCELLED', 'PAID'"
NEW_STATES = "'DRAFT', 'SUBMITTED', 'VERIFIED', 'REJECTED', 'CANCELLED', 'PAID'"
NEW_COLS = "admin_approved_by, admin_approved_at, override_reason"


def _x(sql: str) -> None:
    op.execute(sql)


def _grant_role(role: str, perm: str) -> None:
    _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
           SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
            WHERE r.key = '{role}' AND p.key = '{perm}' ON CONFLICT DO NOTHING""")


def _revoke_role(role: str, perm: str) -> None:
    _x(f"""DELETE FROM salonos.role_permissions WHERE role_id = (SELECT id FROM salonos.roles WHERE key = '{role}')
           AND permission_id = (SELECT id FROM salonos.permissions WHERE key = '{perm}')""")


def _guard(new: bool) -> str:
    me = f"{PRIV}.current_profile_id()"
    hp = f"{PRIV}.has_permission"
    identity = f"{PRIV}.auth_user_id() IS NOT NULL"
    verified = "VERIFIED" if new else "APPROVED"
    if new:
        decide = f"""
            IF OLD.status = 'SUBMITTED' AND NEW.status IN ('VERIFIED','REJECTED') THEN
                IF NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.verify') THEN
                    RAISE EXCEPTION 'you cannot verify expenses at this branch' USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF OLD.created_by = v_me AND (coalesce(btrim(NEW.override_reason), '') = ''
                       OR NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve_any')) THEN
                    RAISE EXCEPTION 'you cannot decide on your own expense (only the Admin may, with a reason)'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            IF OLD.admin_approved_by IS NOT NULL AND NEW.admin_approved_by IS DISTINCT FROM OLD.admin_approved_by THEN
                RAISE EXCEPTION 'the Admin approval cannot be changed' USING ERRCODE = 'check_violation';
            END IF;
            IF OLD.admin_approved_by IS NULL AND NEW.admin_approved_by IS NOT NULL THEN
                IF OLD.status <> 'VERIFIED' OR NEW.status <> 'VERIFIED' THEN
                    RAISE EXCEPTION 'the Admin approves an expense after it is verified' USING ERRCODE = 'check_violation';
                END IF;
                IF NEW.admin_approved_by <> v_me OR NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve_any') THEN
                    RAISE EXCEPTION 'only the Admin can approve an expense above the limit' USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF OLD.created_by = v_me AND coalesce(btrim(NEW.override_reason), '') = '' THEN
                    RAISE EXCEPTION 'you cannot approve your own expense without a reason' USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            IF OLD.status = 'VERIFIED' AND NEW.status = 'PAID' THEN
                IF NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.pay') THEN
                    RAISE EXCEPTION 'you cannot record expense payments at this branch' USING ERRCODE = 'insufficient_privilege';
                END IF;
                v_limit := {PRIV}.effective_expense_limit(OLD.organization_id, OLD.branch_id);
                IF v_limit IS NOT NULL AND OLD.amount > v_limit AND OLD.admin_approved_by IS NULL THEN
                    RAISE EXCEPTION 'this expense is above the limit of %: the Admin must approve it before payment', v_limit
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF OLD.created_by = v_me AND (coalesce(btrim(NEW.override_reason), '') = ''
                       OR NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve_any')) THEN
                    RAISE EXCEPTION 'you cannot pay your own expense (only the Admin may, with a reason)'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
        """
        cancel = (
            f"AND NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.verify')\n"
            f"               AND NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve_any')"
        )
        same = "OR (OLD.status = NEW.status AND OLD.status = 'VERIFIED' AND OLD.admin_approved_by IS NULL AND NEW.admin_approved_by IS NOT NULL)"
        cancel_text = "only the creator or a verifier can cancel this expense"
    else:
        decide = f"""
            IF OLD.status = 'SUBMITTED' AND NEW.status IN ('APPROVED','REJECTED') THEN
                SELECT coalesce(s.allow_self_approval, false) INTO v_self
                  FROM salonos.finance_settings s WHERE s.organization_id = OLD.organization_id;
                IF OLD.created_by = v_me AND NOT coalesce(v_self, false) THEN
                    RAISE EXCEPTION 'you cannot decide on your own expense' USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve_any') THEN
                    IF NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve') THEN
                        RAISE EXCEPTION 'you cannot decide on expenses at this branch'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                    v_limit := {PRIV}.effective_expense_limit(OLD.organization_id, OLD.branch_id);
                    IF NEW.status = 'APPROVED' AND v_limit IS NOT NULL AND OLD.amount > v_limit THEN
                        RAISE EXCEPTION 'this expense is above your approval limit of %', v_limit
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                END IF;
            END IF;
            IF OLD.status = 'APPROVED' AND NEW.status = 'PAID'
               AND NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.pay') THEN
                RAISE EXCEPTION 'you cannot record expense payments at this branch'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
        """
        cancel = (
            f"AND NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve')\n"
            f"               AND NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve_any')"
        )
        same = ""
        cancel_text = "only the creator or an approver can cancel this expense"
    return f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_expense() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_limit numeric;
            {"" if new else "v_self boolean;"}
            v_me uuid := {me};
        BEGIN
            IF TG_OP = 'INSERT' OR NEW.category_id IS DISTINCT FROM OLD.category_id THEN
                IF NOT EXISTS (SELECT 1 FROM salonos.expense_categories c
                               WHERE c.id = NEW.category_id AND c.organization_id = NEW.organization_id AND c.is_active) THEN
                    RAISE EXCEPTION 'that expense category is not active' USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            IF TG_OP = 'INSERT' THEN
                IF NEW.status NOT IN ('DRAFT','SUBMITTED') THEN
                    RAISE EXCEPTION 'a new expense is a draft or submitted' USING ERRCODE = 'check_violation';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status <> 'DRAFT' AND (NEW.amount, NEW.category_id, NEW.title, NEW.expense_date,
                    coalesce(NEW.description, ''), coalesce(NEW.payee, ''), coalesce(NEW.reference_number, ''),
                    coalesce(NEW.receipt_reference, ''))
                IS DISTINCT FROM (OLD.amount, OLD.category_id, OLD.title, OLD.expense_date,
                    coalesce(OLD.description, ''), coalesce(OLD.payee, ''), coalesce(OLD.reference_number, ''),
                    coalesce(OLD.receipt_reference, '')) THEN
                RAISE EXCEPTION 'only a draft expense can be edited' USING ERRCODE = 'check_violation';
            END IF;
            IF NOT (
                (OLD.status = 'DRAFT' AND NEW.status IN ('DRAFT','SUBMITTED','CANCELLED'))
                OR (OLD.status = 'SUBMITTED' AND NEW.status IN ('{verified}','REJECTED','CANCELLED'))
                OR (OLD.status = 'REJECTED' AND NEW.status = 'DRAFT')
                OR (OLD.status = '{verified}' AND NEW.status = 'PAID')
                OR (OLD.status = NEW.status AND OLD.status IN ('SUBMITTED','{verified}','PAID','REJECTED','CANCELLED')
                    AND NEW.notes IS DISTINCT FROM OLD.notes AND NEW.status = OLD.status)
                {same}
            ) THEN
                RAISE EXCEPTION 'an expense cannot move from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NOT ({identity}) THEN
                RETURN NEW;
            END IF;
            IF NEW.status IN ('DRAFT','SUBMITTED') AND OLD.status IN ('DRAFT','REJECTED') AND OLD.created_by <> v_me THEN
                RAISE EXCEPTION 'only the person who created this expense can edit or submit it'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF NEW.status = 'CANCELLED' AND OLD.created_by <> v_me
               {cancel} THEN
                RAISE EXCEPTION '{cancel_text}'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            {decide}
            RETURN NEW;
        END $$
    """


def upgrade() -> None:
    _x("INSERT INTO salonos.permissions (key, description) VALUES ('expense.verify', 'Verify a submitted expense (Accountant, Admin)')")
    for role in ("accountant", "owner"):
        _grant_role(role, "expense.verify")
    _grant_role("accountant", "expense.pay")
    _revoke_role("branch_manager", "expense.pay")
    _x("DELETE FROM salonos.role_permissions WHERE permission_id = (SELECT id FROM salonos.permissions WHERE key = 'expense.approve')")
    _x("DELETE FROM salonos.permissions WHERE key = 'expense.approve'")

    # ---- states: APPROVED becomes VERIFIED
    _x("DROP TRIGGER trg_expenses_guard ON salonos.expenses")
    _x("ALTER TABLE salonos.expenses DROP CONSTRAINT ck_expenses_status")
    _x("UPDATE salonos.expenses SET status = 'VERIFIED' WHERE status = 'APPROVED'")
    _x(f"ALTER TABLE salonos.expenses ADD CONSTRAINT ck_expenses_status CHECK (status IN ({NEW_STATES}))")
    _x("""
        ALTER TABLE salonos.expenses
            ADD COLUMN admin_approved_by uuid REFERENCES salonos.user_profiles(id) ON DELETE RESTRICT,
            ADD COLUMN admin_approved_at timestamptz,
            ADD COLUMN override_reason text,
            ADD CONSTRAINT ck_expenses_admin_approval CHECK ((admin_approved_by IS NULL) = (admin_approved_at IS NULL)),
            ADD CONSTRAINT ck_expenses_no_self_decision CHECK (
                override_reason IS NOT NULL
                OR ((decided_by IS NULL OR decided_by <> created_by)
                    AND (paid_by IS NULL OR paid_by <> created_by)
                    AND (admin_approved_by IS NULL OR admin_approved_by <> created_by))) NOT VALID
    """)
    _x(f"GRANT UPDATE ({NEW_COLS}) ON salonos.expenses TO {APP_ROLE}")
    _x(_guard(True))
    _x(f"""CREATE TRIGGER trg_expenses_guard BEFORE INSERT OR UPDATE ON salonos.expenses
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_expense()""")

    hp = f"{PRIV}.has_permission"
    me = f"{PRIV}.current_profile_id()"

    def p(perm: str) -> str:
        return f"{hp}(organization_id, branch_id, '{perm}')"

    writers = (
        f"({p('expense.create')} AND created_by = {me}) OR {p('expense.verify')} "
        f"OR {p('expense.approve_any')} OR {p('expense.pay')}"
    )
    _x("DROP POLICY expenses_update ON salonos.expenses")
    _x(f"CREATE POLICY expenses_update ON salonos.expenses FOR UPDATE TO {APP_ROLE} USING ({writers}) WITH CHECK ({writers})")

    # ---- the self-approval switch is gone for good (D-035)
    _x("ALTER TABLE salonos.finance_settings DROP COLUMN allow_self_approval")

    # ---- receipts
    _x("""
        CREATE TABLE salonos.expense_receipts (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            expense_id uuid NOT NULL,
            filename varchar(200) NOT NULL,
            content_type varchar(40) NOT NULL,
            size_bytes integer NOT NULL,
            sha256 varchar(64) NOT NULL,
            content bytea NOT NULL,
            uploaded_by uuid NOT NULL,
            uploaded_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_expense_receipts PRIMARY KEY (id),
            CONSTRAINT ck_expense_receipts_type CHECK (content_type IN ('application/pdf','image/png','image/jpeg')),
            CONSTRAINT ck_expense_receipts_size CHECK (size_bytes BETWEEN 1 AND 5242880 AND octet_length(content) = size_bytes),
            CONSTRAINT ck_expense_receipts_name CHECK (length(btrim(filename)) > 0),
            CONSTRAINT fk_expense_receipts_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_expense_receipts_org_expense_id_expenses FOREIGN KEY (organization_id, expense_id)
                REFERENCES salonos.expenses (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_expense_receipts_uploaded_by_user_profiles FOREIGN KEY (uploaded_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x("CREATE INDEX ix_expense_receipts_expense ON salonos.expense_receipts (organization_id, expense_id)")
    _x(f"GRANT SELECT, INSERT ON salonos.expense_receipts TO {APP_ROLE}")
    _x("ALTER TABLE salonos.expense_receipts ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.expense_receipts FORCE ROW LEVEL SECURITY")
    _x(f"""CREATE POLICY expense_receipts_select ON salonos.expense_receipts FOR SELECT TO {APP_ROLE}
           USING ({p('expense.read')} OR uploaded_by = {me})""")
    _x(f"""CREATE POLICY expense_receipts_insert ON salonos.expense_receipts FOR INSERT TO {APP_ROLE}
           WITH CHECK (uploaded_by = {me} AND {p('expense.create')})""")


def downgrade() -> None:
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.expenses WHERE override_reason IS NOT NULL OR admin_approved_by IS NOT NULL) THEN
                RAISE EXCEPTION 'downgrade refused: expenses with an Admin approval or override exist';
            END IF;
        END $$
    """)
    _x("DROP TABLE salonos.expense_receipts")
    _x("ALTER TABLE salonos.finance_settings ADD COLUMN allow_self_approval boolean NOT NULL DEFAULT false")
    _x(f"GRANT UPDATE (allow_self_approval) ON salonos.finance_settings TO {APP_ROLE}")
    _x("DROP TRIGGER trg_expenses_guard ON salonos.expenses")
    _x("ALTER TABLE salonos.expenses DROP CONSTRAINT ck_expenses_status")
    _x("UPDATE salonos.expenses SET status = 'APPROVED' WHERE status = 'VERIFIED'")
    _x(f"ALTER TABLE salonos.expenses ADD CONSTRAINT ck_expenses_status CHECK (status IN ({OLD_STATES}))")
    _x("""
        ALTER TABLE salonos.expenses
            DROP CONSTRAINT ck_expenses_no_self_decision, DROP CONSTRAINT ck_expenses_admin_approval,
            DROP COLUMN override_reason, DROP COLUMN admin_approved_at, DROP COLUMN admin_approved_by
    """)
    _x(_guard(False))
    _x(f"""CREATE TRIGGER trg_expenses_guard BEFORE INSERT OR UPDATE ON salonos.expenses
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_expense()""")
    _x("INSERT INTO salonos.permissions (key, description) VALUES ('expense.approve', 'Approve an expense within the limit')")
    for role in ("owner", "branch_manager"):
        _grant_role(role, "expense.approve")
    _grant_role("branch_manager", "expense.pay")
    hp = f"{PRIV}.has_permission"
    me = f"{PRIV}.current_profile_id()"

    def p(perm: str) -> str:
        return f"{hp}(organization_id, branch_id, '{perm}')"

    writers = (
        f"({p('expense.create')} AND created_by = {me}) OR {p('expense.approve')} "
        f"OR {p('expense.approve_any')} OR {p('expense.pay')}"
    )
    _x("DROP POLICY expenses_update ON salonos.expenses")
    _x(f"CREATE POLICY expenses_update ON salonos.expenses FOR UPDATE TO {APP_ROLE} USING ({writers}) WITH CHECK ({writers})")
    for role in ("accountant", "owner"):
        _revoke_role(role, "expense.verify")
    _revoke_role("accountant", "expense.pay")
    _x("DELETE FROM salonos.permissions WHERE key = 'expense.verify'")
