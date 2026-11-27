"""C4 fixes, item 4: completes D-055 and fixes D-067 (a) and (b).

* The Manager loses payroll and advance rights (master 2.1: None): payroll.generate, payroll.review, payroll.read,
  advance.approve, advance.pay, advance.read. The Manager keeps advance.request and payroll.read_own (their own).
* Resolving a day the records left open becomes its own right, `payroll.resolve_day` (HR and Admin). The Manager's
  `attendance.correct` no longer lets one person correct attendance, resolve days, generate AND submit a payroll (D-067 a).
* Two-step leave: new state MANAGER_APPROVED. The Manager (`leave.approve`) gives the first approval; HR and the Admin
  (`leave.final`) give the final one, and only from MANAGER_APPROVED. A request can be rejected at either step.
* HR also gets `schedule.read`: payroll preparation is now HR's alone and needs the schedules.
* Salary drafts: HR (`salary.draft`) drafts a salary structure (state `draft`); the Admin (`salary.manage`) approves
  (becomes `active`, the previous one is closed then) or rejects it. A draft is never used by payroll or advances.
* D-067 (b): an advance HR has not reviewed can be approved only by someone holding `salary.manage` at that branch (the
  Admin) and with a reason; before, the right was checked in the service only.

Revision ID: 0035_c4_hr_separation
Revises: 0034_scenario_self_decision
Create Date: 2026-12-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0035_c4_hr_separation"
down_revision: str | None = "0034_scenario_self_decision"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"
HR_ROLES = ("hr", "addon_hr")
MANAGER_REMOVE = (
    "payroll.generate",
    "payroll.review",
    "payroll.read",
    "advance.approve",
    "advance.pay",
    "advance.read",
)
NEW_PERMISSIONS = (
    ("leave.final", "Give the final approval of a leave request the Manager already approved"),
    ("salary.draft", "Draft a salary structure for the Admin to approve"),
    ("payroll.resolve_day", "Resolve a scheduled day the records left open (HR)"),
)


def _x(sql: str) -> None:
    op.execute(sql)


def _grant(roles: Sequence[str], perm: str) -> None:
    keys = ", ".join(f"'{r}'" for r in roles)
    _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
           SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
            WHERE r.key IN ({keys}) AND p.key = '{perm}' ON CONFLICT DO NOTHING""")


def _revoke(role: str, perm: str) -> None:
    _x(f"""DELETE FROM salonos.role_permissions
            WHERE role_id IN (SELECT id FROM salonos.roles WHERE key = '{role}')
              AND permission_id IN (SELECT id FROM salonos.permissions WHERE key = '{perm}')""")


def _advance_guard(admin_skip: bool) -> str:
    """The 0028 advance state machine; with `admin_skip` the HR-skip also needs salary.manage at the branch."""
    me = f"{PRIV}.current_profile_id()"
    hp = f"{PRIV}.has_permission"
    identity = f"{PRIV}.auth_user_id() IS NOT NULL"
    skip_perm = (
        f"""
                IF OLD.status = 'REQUESTED' AND NEW.status = 'APPROVED'
                   AND NOT {hp}(OLD.organization_id, OLD.branch_id, 'salary.manage') THEN
                    RAISE EXCEPTION 'only the Admin may approve an advance HR has not reviewed'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;"""
        if admin_skip
        else ""
    )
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
            v_perm := CASE
                WHEN OLD.status = 'REQUESTED' AND NEW.status = 'REVIEWED' THEN 'advance.review'
                WHEN OLD.status = 'REVIEWED' AND NEW.status IN ('APPROVED','REJECTED') THEN 'advance.approve'
                WHEN OLD.status = 'REQUESTED' AND NEW.status IN ('APPROVED','REJECTED') THEN 'advance.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'REJECTED' THEN 'advance.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'PAID' THEN 'advance.pay'
                WHEN OLD.status IN ('REQUESTED','REVIEWED','APPROVED') AND NEW.status = 'CANCELLED' THEN 'cancel'
                WHEN OLD.status IN ('PAID','PARTIALLY_RECOVERED') AND NEW.status IN ('PARTIALLY_RECOVERED','RECOVERED')
                    THEN 'payroll.finalize'
                ELSE NULL END;
            IF v_perm IS NULL THEN
                RAISE EXCEPTION 'an advance cannot move from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation';
            END IF;
            IF OLD.status = 'REQUESTED' AND NEW.status = 'APPROVED'
               AND (NEW.override_reason IS NULL OR length(btrim(NEW.override_reason)) = 0) THEN
                RAISE EXCEPTION 'an advance HR has not reviewed can only be approved with an Admin override reason'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF {identity} THEN{skip_perm}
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


def _leave_insert_policy() -> None:
    _x(f"""CREATE POLICY leave_requests_insert ON salonos.leave_requests FOR INSERT TO {APP_ROLE}
           WITH CHECK ({PRIV}.is_own_staff(organization_id, staff_id)
                       AND {PRIV}.has_permission_anywhere(organization_id, 'leave.request')
                       AND requested_by = {PRIV}.current_profile_id() AND status = 'PENDING' AND decided_by IS NULL)""")


def _leave_policy(two_step: bool) -> None:
    can = f"{PRIV}.can_access_staff"
    not_own = f"NOT {PRIV}.is_own_staff(organization_id, staff_id)"
    own = f"{PRIV}.is_own_staff(organization_id, staff_id)"
    if two_step:
        first = f"({can}(organization_id, staff_id, 'leave.approve') AND {not_own})"
        final = f"({can}(organization_id, staff_id, 'leave.final') AND {not_own})"
        _x(f"""CREATE POLICY leave_requests_update ON salonos.leave_requests FOR UPDATE TO {APP_ROLE}
               USING ({first} OR {final} OR {own})
               WITH CHECK (({first} AND status IN ('MANAGER_APPROVED','REJECTED','CANCELLED'))
                           OR ({final} AND status IN ('APPROVED','REJECTED','CANCELLED'))
                           OR ({own} AND status = 'CANCELLED'))""")
    else:
        approver = f"{can}(organization_id, staff_id, 'leave.approve') AND {not_own}"
        _x(f"""CREATE POLICY leave_requests_update ON salonos.leave_requests FOR UPDATE TO {APP_ROLE}
               USING (({approver}) OR {own})
               WITH CHECK ((({approver}) AND status IN ('APPROVED','REJECTED','CANCELLED'))
                           OR ({own} AND status = 'CANCELLED'))""")


def upgrade() -> None:
    for key, description in NEW_PERMISSIONS:
        _x(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    _grant((*HR_ROLES, "owner"), "leave.final")
    _grant((*HR_ROLES, "owner"), "payroll.resolve_day")
    _grant(HR_ROLES, "salary.draft")
    # HR now prepares payroll alone, and payroll needs to see each person's schedule (days with no schedule are exceptions)
    _grant(HR_ROLES, "schedule.read")
    for perm in MANAGER_REMOVE:
        _revoke("branch_manager", perm)

    hp = f"{PRIV}.has_permission"
    # ---- day resolution has its own right
    _x("DROP POLICY payroll_day_resolutions_insert ON salonos.payroll_day_resolutions")
    _x(f"""CREATE POLICY payroll_day_resolutions_insert ON salonos.payroll_day_resolutions FOR INSERT TO {APP_ROLE}
           WITH CHECK (resolved_by = {PRIV}.current_profile_id()
                       AND {hp}(organization_id, branch_id, 'payroll.resolve_day'))""")
    _x("DROP POLICY payroll_day_resolutions_select ON salonos.payroll_day_resolutions")
    _x(f"""CREATE POLICY payroll_day_resolutions_select ON salonos.payroll_day_resolutions FOR SELECT TO {APP_ROLE}
           USING ({hp}(organization_id, branch_id, 'attendance.read')
                  OR {hp}(organization_id, branch_id, 'payroll.read')
                  OR {hp}(organization_id, branch_id, 'payroll.resolve_day'))""")

    # ---- two-step leave
    _x("DROP POLICY leave_requests_insert ON salonos.leave_requests")
    _x("DROP POLICY leave_requests_update ON salonos.leave_requests")
    _x("ALTER TABLE salonos.leave_requests DROP CONSTRAINT ck_leave_requests_status")
    _x("ALTER TABLE salonos.leave_requests ALTER COLUMN status TYPE varchar(20)")
    _x(
        "ALTER TABLE salonos.leave_requests ADD CONSTRAINT ck_leave_requests_status CHECK "
        "(status IN ('PENDING','MANAGER_APPROVED','APPROVED','REJECTED','CANCELLED'))"
    )
    _x("""
        ALTER TABLE salonos.leave_requests
            ADD COLUMN first_decided_by uuid REFERENCES salonos.user_profiles(id) ON DELETE RESTRICT,
            ADD COLUMN first_decided_at timestamptz,
            ADD COLUMN first_comment text
    """)
    _x(
        "ALTER TABLE salonos.leave_requests ADD CONSTRAINT ck_leave_requests_first_step CHECK ("
        "(status <> 'MANAGER_APPROVED' OR (first_decided_by IS NOT NULL AND first_decided_at IS NOT NULL)) "
        "AND (first_decided_by IS NULL OR first_decided_by <> requested_by))"
    )
    _x(
        "GRANT UPDATE (first_decided_by, first_decided_at, first_comment) "
        f"ON salonos.leave_requests TO {APP_ROLE}"
    )
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_leave_status() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
                (OLD.status = 'PENDING' AND NEW.status IN ('MANAGER_APPROVED','REJECTED','CANCELLED'))
                OR (OLD.status = 'MANAGER_APPROVED' AND NEW.status IN ('APPROVED','REJECTED','CANCELLED'))
                OR (OLD.status = 'APPROVED' AND NEW.status = 'CANCELLED')
            ) THEN
                RAISE EXCEPTION 'leave request status % cannot change to %', OLD.status, NEW.status
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    _leave_insert_policy()
    _leave_policy(True)

    # ---- salary drafts
    _x("ALTER TABLE salonos.salary_structures DROP CONSTRAINT ck_salary_structures_status")
    _x(
        "ALTER TABLE salonos.salary_structures ADD CONSTRAINT ck_salary_structures_status "
        "CHECK (status IN ('active','inactive','draft','rejected'))"
    )
    _x("""
        ALTER TABLE salonos.salary_structures
            ADD COLUMN approved_by uuid REFERENCES salonos.user_profiles(id) ON DELETE RESTRICT,
            ADD COLUMN approved_at timestamptz
    """)
    _x(
        "ALTER TABLE salonos.salary_structures ADD CONSTRAINT ck_salary_structures_not_self_approved "
        "CHECK (approved_by IS NULL OR approved_by <> created_by)"
    )
    _x(f"GRANT UPDATE (approved_by, approved_at) ON salonos.salary_structures TO {APP_ROLE}")
    _x("DROP POLICY salary_structures_insert ON salonos.salary_structures")
    _x(f"""CREATE POLICY salary_structures_insert ON salonos.salary_structures FOR INSERT TO {APP_ROLE}
           WITH CHECK (created_by = {PRIV}.current_profile_id()
                       AND ({hp}(organization_id, branch_id, 'salary.manage')
                            OR ({hp}(organization_id, branch_id, 'salary.draft') AND status = 'draft')))""")
    _x("DROP POLICY salary_structures_select ON salonos.salary_structures")
    _x(f"""CREATE POLICY salary_structures_select ON salonos.salary_structures FOR SELECT TO {APP_ROLE}
           USING ({hp}(organization_id, branch_id, 'payroll.read') OR {hp}(organization_id, branch_id, 'salary.manage')
                  OR {hp}(organization_id, branch_id, 'salary.draft'))""")

    _x(_advance_guard(True))

    # ---- the booking-clash alert: how many open bookings fall inside a leave (shown to Manager and HR)
    _x(f"""
        CREATE FUNCTION {PRIV}.leave_booking_clashes(p_org uuid, p_staff uuid, p_from date, p_to date)
        RETURNS integer LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT count(*)::int FROM salonos.appointments a
              JOIN salonos.branches b ON b.organization_id = a.organization_id AND b.id = a.branch_id
             WHERE a.organization_id = p_org AND a.staff_id = p_staff AND a.status IN ('PENDING','CONFIRMED')
               AND (a.starts_at AT TIME ZONE COALESCE(b.timezone, 'UTC'))::date BETWEEN p_from AND p_to
               AND ({PRIV}.can_access_staff(p_org, p_staff, 'leave.approve')
                    OR {PRIV}.can_access_staff(p_org, p_staff, 'leave.final'))
        $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.leave_booking_clashes(uuid, uuid, date, date) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.leave_booking_clashes(uuid, uuid, date, date) TO {APP_ROLE}")


def downgrade() -> None:
    hp = f"{PRIV}.has_permission"
    _x(f"DROP FUNCTION {PRIV}.leave_booking_clashes(uuid, uuid, date, date)")
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.leave_requests WHERE status = 'MANAGER_APPROVED')
               OR EXISTS (SELECT 1 FROM salonos.salary_structures WHERE status IN ('draft','rejected')) THEN
                RAISE EXCEPTION 'downgrade refused: two-step leave or salary drafts exist';
            END IF;
        END $$
    """)
    _x(_advance_guard(False))
    _x("DROP POLICY salary_structures_select ON salonos.salary_structures")
    _x(f"""CREATE POLICY salary_structures_select ON salonos.salary_structures FOR SELECT TO {APP_ROLE}
           USING ({hp}(organization_id, branch_id, 'payroll.read')
                  OR {hp}(organization_id, branch_id, 'salary.manage'))""")
    _x("DROP POLICY salary_structures_insert ON salonos.salary_structures")
    _x(f"""CREATE POLICY salary_structures_insert ON salonos.salary_structures FOR INSERT TO {APP_ROLE}
           WITH CHECK (created_by = {PRIV}.current_profile_id()
                       AND {hp}(organization_id, branch_id, 'salary.manage'))""")
    _x(f"REVOKE UPDATE (approved_by, approved_at) ON salonos.salary_structures FROM {APP_ROLE}")
    _x("ALTER TABLE salonos.salary_structures DROP CONSTRAINT ck_salary_structures_not_self_approved")
    _x("ALTER TABLE salonos.salary_structures DROP COLUMN approved_by, DROP COLUMN approved_at")
    _x("ALTER TABLE salonos.salary_structures DROP CONSTRAINT ck_salary_structures_status")
    _x(
        "ALTER TABLE salonos.salary_structures ADD CONSTRAINT ck_salary_structures_status "
        "CHECK (status IN ('active','inactive'))"
    )
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_leave_status() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status IN ('REJECTED','CANCELLED') OR NEW.status = 'PENDING' THEN
                    RAISE EXCEPTION 'leave request status % cannot change to %', OLD.status, NEW.status
                        USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(
        "REVOKE UPDATE (first_decided_by, first_decided_at, first_comment) "
        f"ON salonos.leave_requests FROM {APP_ROLE}"
    )
    _x("ALTER TABLE salonos.leave_requests DROP CONSTRAINT ck_leave_requests_first_step")
    _x(
        "ALTER TABLE salonos.leave_requests DROP COLUMN first_decided_by, "
        "DROP COLUMN first_decided_at, DROP COLUMN first_comment"
    )
    _x("DROP POLICY leave_requests_insert ON salonos.leave_requests")
    _x("DROP POLICY leave_requests_update ON salonos.leave_requests")
    _x("ALTER TABLE salonos.leave_requests DROP CONSTRAINT ck_leave_requests_status")
    _x("ALTER TABLE salonos.leave_requests ALTER COLUMN status TYPE varchar(12)")
    _x(
        "ALTER TABLE salonos.leave_requests ADD CONSTRAINT ck_leave_requests_status "
        "CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED'))"
    )
    _leave_insert_policy()
    _leave_policy(False)
    _x("DROP POLICY payroll_day_resolutions_insert ON salonos.payroll_day_resolutions")
    _x(f"""CREATE POLICY payroll_day_resolutions_insert ON salonos.payroll_day_resolutions FOR INSERT TO {APP_ROLE}
           WITH CHECK (resolved_by = {PRIV}.current_profile_id()
                       AND {hp}(organization_id, branch_id, 'attendance.correct'))""")
    _x("DROP POLICY payroll_day_resolutions_select ON salonos.payroll_day_resolutions")
    _x(f"""CREATE POLICY payroll_day_resolutions_select ON salonos.payroll_day_resolutions FOR SELECT TO {APP_ROLE}
           USING ({hp}(organization_id, branch_id, 'attendance.read')
                  OR {hp}(organization_id, branch_id, 'payroll.read'))""")
    for perm in MANAGER_REMOVE:
        _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
               SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
                WHERE r.key = 'branch_manager' AND p.key = '{perm}' ON CONFLICT DO NOTHING""")
    _revoke("hr", "schedule.read")
    _revoke("addon_hr", "schedule.read")
    for key, _description in NEW_PERMISSIONS:
        _x(
            "DELETE FROM salonos.role_permissions WHERE permission_id = "
            f"(SELECT id FROM salonos.permissions WHERE key = '{key}')"
        )
        _x(f"DELETE FROM salonos.permissions WHERE key = '{key}'")
