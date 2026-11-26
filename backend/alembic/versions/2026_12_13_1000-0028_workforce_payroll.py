"""Workforce and payroll rules (Stage 7, master prompt 3.5, 3.6, F10, F11, F12).

Revision ID: 0028_workforce_payroll
Revises: 0027_cash_closing_verify
Create Date: 2026-12-13

* `payroll_day_resolutions` (F10): a scheduled day with no attendance and no approved leave is UNRESOLVED, not absent.
  HR resolves each one as present, paid leave, unpaid leave or absent, with a reason. Append-only; the latest row of a
  day wins. A payroll cannot leave DRAFT while an unresolved day exists (service rule, tested).
* Payroll workflow roles (F11): the Accountant checks (`payroll.approve`), finalizes (`payroll.finalize`) and pays
  (`payroll.pay`) and pays advances (`advance.pay`); HR reviews advances (new `advance.review`). The Manager keeps
  payroll preparation and branch advance rights for now (D-055: master 2.1 says None; owner to confirm). Admin keeps all.
* Separation: the person who prepared a payroll run cannot approve or finalize it unless the Admin overrides with a
  reason (`payroll_runs.override_reason`, audited). A database CHECK (NOT VALID: older rows untouched) enforces it.
* Advances: new state REVIEWED (HR review), review columns, and CHECKs that nobody reviews or pays their own advance.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0028_workforce_payroll"
down_revision: str | None = "0027_cash_closing_verify"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"
TABLE = "payroll_day_resolutions"

ACCOUNTANT_ADD = ["payroll.approve", "payroll.finalize", "payroll.pay", "advance.pay"]
# Master 2.1 says Manager payroll/advances = None. NOT applied in this stage (D-055): it needs the branch-limited payroll
# tests redesigned around HR/Accountant actors. Left empty on purpose so the downgrade stays symmetrical.
MANAGER_REMOVE: list[str] = []
OLD_STATES = "'REQUESTED', 'APPROVED', 'REJECTED', 'CANCELLED', 'PAID', 'PARTIALLY_RECOVERED', 'RECOVERED'"
NEW_STATES = "'REQUESTED', 'REVIEWED', 'APPROVED', 'REJECTED', 'CANCELLED', 'PAID', 'PARTIALLY_RECOVERED', 'RECOVERED'"


def _x(sql: str) -> None:
    op.execute(sql)


def _grant_role(role: str, perm: str) -> None:
    _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
           SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
            WHERE r.key = '{role}' AND p.key = '{perm}' ON CONFLICT DO NOTHING""")


def _revoke_role(role: str, perm: str) -> None:
    _x(f"""DELETE FROM salonos.role_permissions WHERE role_id = (SELECT id FROM salonos.roles WHERE key = '{role}')
           AND permission_id = (SELECT id FROM salonos.permissions WHERE key = '{perm}')""")


def _advance_guard(reviewed: bool) -> str:
    """The advance state machine: with HR review (new) or as it was before Stage 7 (downgrade)."""
    me = f"{PRIV}.current_profile_id()"
    hp = f"{PRIV}.has_permission"
    identity = f"{PRIV}.auth_user_id() IS NOT NULL"
    if reviewed:
        moves = """
                WHEN OLD.status = 'REQUESTED' AND NEW.status = 'REVIEWED' THEN 'advance.review'
                WHEN OLD.status = 'REVIEWED' AND NEW.status IN ('APPROVED','REJECTED') THEN 'advance.approve'
                WHEN OLD.status = 'REQUESTED' AND NEW.status IN ('APPROVED','REJECTED') THEN 'advance.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'REJECTED' THEN 'advance.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'PAID' THEN 'advance.pay'
                WHEN OLD.status IN ('REQUESTED','REVIEWED','APPROVED') AND NEW.status = 'CANCELLED' THEN 'cancel'"""
        skip_review = """
            IF OLD.status = 'REQUESTED' AND NEW.status = 'APPROVED'
               AND (NEW.override_reason IS NULL OR length(btrim(NEW.override_reason)) = 0) THEN
                RAISE EXCEPTION 'an advance HR has not reviewed can only be approved with an Admin override reason'
                    USING ERRCODE = 'check_violation';
            END IF;"""
    else:
        moves = """
                WHEN OLD.status = 'REQUESTED' AND NEW.status IN ('APPROVED','REJECTED') THEN 'advance.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'REJECTED' THEN 'advance.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'PAID' THEN 'advance.pay'
                WHEN OLD.status IN ('REQUESTED','APPROVED') AND NEW.status = 'CANCELLED' THEN 'cancel'"""
        skip_review = ""
    return f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_salary_advance() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_perm text;
        BEGIN
            IF NEW.recovered_amount < OLD.recovered_amount THEN
                RAISE EXCEPTION 'a recovered amount cannot decrease' USING ERRCODE = 'check_violation';
            END IF;
            IF OLD.status IN ('PAID','PARTIALLY_RECOVERED','RECOVERED')
               AND NEW.paid_amount IS DISTINCT FROM OLD.paid_amount THEN
                RAISE EXCEPTION 'a paid advance cannot be re-paid or changed' USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.status = OLD.status AND NEW.recovered_amount = OLD.recovered_amount
               AND NEW.paid_amount IS NOT DISTINCT FROM OLD.paid_amount
               AND NEW.amount_approved IS NOT DISTINCT FROM OLD.amount_approved THEN
                RETURN NEW;  -- notes only
            END IF;
            v_perm := CASE{moves}
                WHEN OLD.status IN ('PAID','PARTIALLY_RECOVERED') AND NEW.status IN ('PARTIALLY_RECOVERED','RECOVERED')
                    THEN 'payroll.finalize'
                ELSE NULL END;
            IF v_perm IS NULL THEN
                RAISE EXCEPTION 'an advance cannot move from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation';
            END IF;{skip_review}
            IF {identity} THEN
                IF v_perm = 'cancel' THEN
                    IF NOT (OLD.requested_by = {me} OR {hp}(OLD.organization_id, OLD.branch_id, 'advance.approve')) THEN
                        RAISE EXCEPTION 'only the requester or an approver can cancel this advance'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                ELSIF NOT {hp}(OLD.organization_id, OLD.branch_id, v_perm) THEN
                    RAISE EXCEPTION 'you need % at this branch for this advance step', v_perm
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF v_perm IN ('advance.approve', 'advance.pay', 'advance.review') AND OLD.requested_by = {me} THEN
                    RAISE EXCEPTION 'you cannot decide, review or pay your own advance' USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """


def upgrade() -> None:
    _x("INSERT INTO salonos.permissions (key, description) VALUES ('advance.review', 'Review a salary advance request (HR)')")
    for perm in ACCOUNTANT_ADD:
        _grant_role("accountant", perm)
    for role in ("hr", "owner"):
        _grant_role(role, "advance.review")
    for perm in MANAGER_REMOVE:
        _revoke_role("branch_manager", perm)

    # ---- advances: HR review step
    _x("ALTER TABLE salonos.salary_advances DROP CONSTRAINT ck_salary_advances_status")
    _x(f"ALTER TABLE salonos.salary_advances ADD CONSTRAINT ck_salary_advances_status CHECK (status IN ({NEW_STATES}))")
    _x("""
        ALTER TABLE salonos.salary_advances
            ADD COLUMN reviewed_by uuid REFERENCES salonos.user_profiles(id) ON DELETE RESTRICT,
            ADD COLUMN reviewed_at timestamptz,
            ADD COLUMN review_note text,
            ADD COLUMN override_reason text,
            ADD CONSTRAINT ck_salary_advances_no_self_review CHECK (reviewed_by IS NULL OR reviewed_by <> requested_by) NOT VALID,
            ADD CONSTRAINT ck_salary_advances_no_self_pay CHECK (paid_by IS NULL OR paid_by <> requested_by) NOT VALID
    """)
    _x(f"GRANT UPDATE (reviewed_by, reviewed_at, review_note, override_reason) ON salonos.salary_advances TO {APP_ROLE}")
    hp = f"{PRIV}.has_permission"
    p = lambda perm: f"{hp}(organization_id, branch_id, '{perm}')"  # noqa: E731
    me = f"{PRIV}.current_profile_id()"
    own = f"{PRIV}.is_own_staff(organization_id, staff_id)"
    writers = f"{p('advance.approve')} OR {p('advance.pay')} OR {p('payroll.finalize')} OR {p('advance.review')}"
    _x("DROP POLICY salary_advances_update ON salonos.salary_advances")
    _x(f"""CREATE POLICY salary_advances_update ON salonos.salary_advances FOR UPDATE TO {APP_ROLE}
           USING ({writers} OR (requested_by = {me} AND {own}))
           WITH CHECK ({writers} OR (requested_by = {me} AND {own}))""")
    _x(_advance_guard(True))

    # ---- payroll separation (older rows untouched)
    _x("ALTER TABLE salonos.payroll_runs ADD COLUMN override_reason text")
    _x(f"GRANT UPDATE (override_reason) ON salonos.payroll_runs TO {APP_ROLE}")
    _x("""
        ALTER TABLE salonos.payroll_runs ADD CONSTRAINT ck_payroll_runs_separation CHECK (
            override_reason IS NOT NULL
            OR ((approved_by IS NULL OR approved_by <> generated_by)
                AND (finalized_by IS NULL OR finalized_by <> generated_by))) NOT VALID
    """)

    # ---- unresolved-day resolutions
    _x(f"""
        CREATE TABLE salonos.{TABLE} (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            staff_id uuid NOT NULL,
            work_date date NOT NULL,
            resolution varchar(12) NOT NULL,
            reason text NOT NULL,
            resolved_by uuid NOT NULL,
            resolved_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_{TABLE} PRIMARY KEY (id),
            CONSTRAINT ck_{TABLE}_resolution CHECK (resolution IN ('present','paid_leave','unpaid_leave','absent')),
            CONSTRAINT ck_{TABLE}_reason CHECK (length(btrim(reason)) > 0),
            CONSTRAINT fk_{TABLE}_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_{TABLE}_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_{TABLE}_org_staff_id_staff_members FOREIGN KEY (organization_id, staff_id)
                REFERENCES salonos.staff_members (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_{TABLE}_resolved_by_user_profiles FOREIGN KEY (resolved_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x(f"CREATE INDEX ix_{TABLE}_staff_date ON salonos.{TABLE} (organization_id, staff_id, work_date, resolved_at)")
    _x(f"GRANT SELECT, INSERT ON salonos.{TABLE} TO {APP_ROLE}")
    _x(f"ALTER TABLE salonos.{TABLE} ENABLE ROW LEVEL SECURITY")
    _x(f"ALTER TABLE salonos.{TABLE} FORCE ROW LEVEL SECURITY")
    _x(f"""CREATE POLICY {TABLE}_select ON salonos.{TABLE} FOR SELECT TO {APP_ROLE}
           USING ({p('attendance.read')} OR {p('payroll.read')})""")
    _x(f"""CREATE POLICY {TABLE}_insert ON salonos.{TABLE} FOR INSERT TO {APP_ROLE}
           WITH CHECK (resolved_by = {me} AND {p('attendance.correct')})""")


def downgrade() -> None:
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.salary_advances WHERE status = 'REVIEWED') THEN
                RAISE EXCEPTION 'downgrade refused: advances in REVIEWED state exist';
            END IF;
        END $$
    """)
    _x(_advance_guard(False))
    _x(f"DROP TABLE salonos.{TABLE}")
    _x("ALTER TABLE salonos.payroll_runs DROP CONSTRAINT ck_payroll_runs_separation")
    _x("ALTER TABLE salonos.payroll_runs DROP COLUMN override_reason")
    _x("""
        ALTER TABLE salonos.salary_advances
            DROP CONSTRAINT ck_salary_advances_no_self_pay,
            DROP CONSTRAINT ck_salary_advances_no_self_review,
            DROP COLUMN override_reason, DROP COLUMN review_note, DROP COLUMN reviewed_at, DROP COLUMN reviewed_by
    """)
    _x("ALTER TABLE salonos.salary_advances DROP CONSTRAINT ck_salary_advances_status")
    _x(f"ALTER TABLE salonos.salary_advances ADD CONSTRAINT ck_salary_advances_status CHECK (status IN ({OLD_STATES}))")
    hp = f"{PRIV}.has_permission"
    p = lambda perm: f"{hp}(organization_id, branch_id, '{perm}')"  # noqa: E731
    me = f"{PRIV}.current_profile_id()"
    own = f"{PRIV}.is_own_staff(organization_id, staff_id)"
    writers = f"{p('advance.approve')} OR {p('advance.pay')} OR {p('payroll.finalize')}"
    _x("DROP POLICY salary_advances_update ON salonos.salary_advances")
    _x(f"""CREATE POLICY salary_advances_update ON salonos.salary_advances FOR UPDATE TO {APP_ROLE}
           USING ({writers} OR (requested_by = {me} AND {own}))
           WITH CHECK ({writers} OR (requested_by = {me} AND {own}))""")
    for perm in MANAGER_REMOVE:
        _grant_role("branch_manager", perm)
    for perm in ACCOUNTANT_ADD:
        _revoke_role("accountant", perm)
    _x("DELETE FROM salonos.role_permissions WHERE permission_id = (SELECT id FROM salonos.permissions WHERE key = 'advance.review')")
    _x("DELETE FROM salonos.permissions WHERE key = 'advance.review'")
