"""Phase 4: appointments, scheduling, attendance, leave and notifications.

Revision ID: 0003_scheduling_workforce
Revises: 0002_catalogue_staff_mapping
Create Date: 2026-11-18

Design notes (see docs/architecture/PHASE4_DESIGN.md and SCHEDULING_ARCHITECTURE.md):
  * Additive only: new tables, functions, policies, permissions, one new role (receptionist) and four nullable
    columns on branches. Nothing from Phases 2-3 is altered or dropped.
  * Nothing business-specific is seeded: no shifts, opening hours, durations, deadlines, grace periods, leave
    types or entitlements. Unknown values stay NULL / unset.
  * Every table carries organization_id (+ branch_id where branch-owned), composite foreign keys keep children
    inside their tenant, RLS is enabled AND forced, the application role gets column-level UPDATE grants and
    no DELETE. History, notes and corrections are append-only (no UPDATE grant at all).
  * Hard rules that must hold even if an application check is missed are enforced in the database: no
    self-approval of leave, no second open punch-in, terminal appointment states are final, a stylist can only
    be placed in a branch they are assigned to.
  * No exclusion constraint (it would need the btree_gist extension, which we avoid creating on a hosted
    project); stylist double-booking is prevented in the service under a per-stylist advisory lock.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_scheduling_workforce"
down_revision: str | None = "0002_catalogue_staff_mapping"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"

NEW_PERMISSIONS = [
    ("appointment.read", "View all appointments (and internal notes) of a branch"),
    ("appointment.create", "Create appointments and walk-ins for customers"),
    ("appointment.update", "Edit, reschedule and mark appointments as no-show"),
    ("appointment.confirm", "Confirm or reject pending booking requests"),
    ("appointment.cancel", "Cancel appointments"),
    ("appointment.assign", "Assign or change the stylist of an appointment"),
    ("appointment.progress", "Start and complete appointments (staff: only their own)"),
    ("appointment.request", "Request own appointments (customers)"),
    ("schedule.read", "View staff working schedules of a branch"),
    ("schedule.manage", "Create and change staff schedules and overrides of a branch"),
    ("attendance.read", "View attendance records of a branch"),
    ("attendance.punch", "Punch in and out (own attendance)"),
    ("attendance.correct", "Correct attendance records with a recorded reason"),
    ("leave.read", "View leave requests of staff in scope"),
    ("leave.request", "Request own leave"),
    ("leave.approve", "Approve or reject leave requests of staff in scope"),
    ("leave.manage", "Define leave types"),
    ("notification.read", "Read own notifications"),
]

APPT_ALL = [
    "appointment.read",
    "appointment.create",
    "appointment.update",
    "appointment.confirm",
    "appointment.cancel",
    "appointment.assign",
    "appointment.progress",
]
ROLE_GRANTS = {
    "owner": [p[0] for p in NEW_PERMISSIONS if p[0] not in ("attendance.punch", "leave.request", "appointment.request")],
    "branch_manager": [
        *APPT_ALL,
        "schedule.read",
        "schedule.manage",
        "attendance.read",
        "attendance.correct",
        "leave.read",
        "leave.approve",
        "notification.read",
    ],
    "receptionist": [*APPT_ALL, "schedule.read", "notification.read"],
    "staff": ["appointment.progress", "attendance.punch", "leave.request", "notification.read"],
    "customer": ["appointment.request", "notification.read"],
    "accountant": ["notification.read"],
}
# The receptionist role is created here as DATA (an owner can edit its bundle). Reading permissions it needs
# to pick services/stylists/branches come from the earlier phases.
RECEPTIONIST_EXISTING = ["organization.read", "branch.read", "catalogue.read", "staff.read"]

TABLES = [
    "customers",
    "appointments",
    "appointment_services",
    "appointment_status_history",
    "appointment_internal_notes",
    "staff_schedules",
    "staff_schedule_breaks",
    "staff_schedule_overrides",
    "attendance_records",
    "attendance_corrections",
    "leave_types",
    "leave_requests",
    "notifications",
]
NO_UPDATED_AT = {
    "appointment_services",
    "appointment_status_history",
    "appointment_internal_notes",
    "staff_schedule_breaks",
    "attendance_corrections",
    "notifications",
}

UPDATE_COLUMNS = {
    "customers": "full_name, phone, email, notes, status, user_profile_id",
    "appointments": (
        "staff_id, requested_staff_id, starts_at, ends_at, needs_manual_scheduling, status, arrival_at, "
        "started_at, completed_at, confirmed_by, confirmed_at, cancelled_reason, customer_note"
    ),
    "appointment_services": "is_active",
    "staff_schedules": "start_time, end_time, effective_to, status",
    "staff_schedule_breaks": "is_active",
    "staff_schedule_overrides": "kind, start_time, end_time, reason, status",
    "attendance_records": "attendance_date, punched_in_at, punched_out_at, status, source, notes",
    "leave_types": "name, requires_attachment, status",
    "leave_requests": "status, decided_by, decided_at, manager_comment",
    "notifications": "read_at",
}
APPEND_ONLY = ["appointment_status_history", "appointment_internal_notes", "attendance_corrections"]

PRIV = "salonos_private"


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
    # ------------------------------------------------------------------ branch operating settings (all optional)
    _x("""
        ALTER TABLE salonos.branches
            ADD COLUMN timezone varchar(64),
            ADD COLUMN latitude numeric(9,6),
            ADD COLUMN longitude numeric(9,6),
            ADD COLUMN geofence_radius_m integer,
            ADD CONSTRAINT ck_branches_latitude CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90),
            ADD CONSTRAINT ck_branches_longitude CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180),
            ADD CONSTRAINT ck_branches_geofence CHECK (geofence_radius_m IS NULL OR geofence_radius_m > 0)
    """)
    _x(f"GRANT UPDATE (timezone, latitude, longitude, geofence_radius_m) ON salonos.branches TO {APP_ROLE}")

    # ------------------------------------------------------------------ tables
    _x(f"""
        CREATE TABLE salonos.customers (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            full_name varchar(200) NOT NULL,
            phone varchar(32),
            email varchar(320),
            notes text,
            user_profile_id uuid,
            status varchar(20) NOT NULL DEFAULT 'active',
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_customers PRIMARY KEY (id),
            CONSTRAINT uq_customers_org_id UNIQUE (organization_id, id),
            {_org_fk("customers")},
            {_profile_fk("customers", "user_profile_id")},
            {_profile_fk("customers", "created_by")},
            CONSTRAINT ck_customers_status CHECK (status IN ('active','inactive','archived'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_customers_profile ON salonos.customers (organization_id, user_profile_id)
          WHERE user_profile_id IS NOT NULL""")
    _x("CREATE INDEX ix_customers_org_name ON salonos.customers (organization_id, full_name)")

    _x(f"""
        CREATE TABLE salonos.appointments (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            customer_id uuid NOT NULL,
            staff_id uuid,
            requested_staff_id uuid,
            source varchar(12) NOT NULL DEFAULT 'internal',
            status varchar(12) NOT NULL DEFAULT 'PENDING',
            starts_at timestamptz NOT NULL,
            ends_at timestamptz,
            needs_manual_scheduling boolean NOT NULL DEFAULT false,
            arrival_at timestamptz,
            started_at timestamptz,
            completed_at timestamptz,
            confirmed_by uuid,
            confirmed_at timestamptz,
            cancelled_reason text,
            customer_note text,
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_appointments PRIMARY KEY (id),
            CONSTRAINT uq_appointments_org_id UNIQUE (organization_id, id),
            {_org_fk("appointments")},
            {_fk("appointments", "branch_id", "branches")},
            {_fk("appointments", "customer_id", "customers")},
            {_fk("appointments", "staff_id", "staff_members")},
            {_fk("appointments", "requested_staff_id", "staff_members", "requested")},
            {_profile_fk("appointments", "confirmed_by")},
            {_profile_fk("appointments", "created_by")},
            CONSTRAINT ck_appointments_status CHECK (status IN
                ('PENDING','CONFIRMED','IN_PROGRESS','COMPLETED','CANCELLED','NO_SHOW')),
            CONSTRAINT ck_appointments_source CHECK (source IN ('internal','customer','walk_in')),
            CONSTRAINT ck_appointments_times CHECK (ends_at IS NULL OR ends_at > starts_at),
            CONSTRAINT ck_appointments_confirmed CHECK (
                status NOT IN ('CONFIRMED','IN_PROGRESS','COMPLETED') OR confirmed_at IS NOT NULL OR source = 'walk_in')
        )
    """)
    _x("CREATE INDEX ix_appointments_branch_start ON salonos.appointments (organization_id, branch_id, starts_at)")
    _x("CREATE INDEX ix_appointments_staff_start ON salonos.appointments (staff_id, starts_at)")
    _x("CREATE INDEX ix_appointments_customer ON salonos.appointments (organization_id, customer_id)")

    _x(f"""
        CREATE TABLE salonos.appointment_services (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            appointment_id uuid NOT NULL,
            service_id uuid NOT NULL,
            variant_id uuid,
            duration_minutes integer,
            buffer_minutes integer NOT NULL DEFAULT 0,
            sort_order integer NOT NULL DEFAULT 0,
            is_active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_appointment_services PRIMARY KEY (id),
            {_org_fk("appointment_services")},
            {_fk("appointment_services", "appointment_id", "appointments")},
            {_fk("appointment_services", "service_id", "services")},
            CONSTRAINT fk_appointment_services_service_variant FOREIGN KEY (service_id, variant_id)
                REFERENCES salonos.service_variants (service_id, id) ON DELETE RESTRICT,
            CONSTRAINT ck_appointment_services_duration CHECK (duration_minutes IS NULL OR duration_minutes > 0),
            CONSTRAINT ck_appointment_services_buffer CHECK (buffer_minutes >= 0)
        )
    """)
    _x("CREATE INDEX ix_appointment_services_appointment ON salonos.appointment_services (organization_id, appointment_id)")

    _x(f"""
        CREATE TABLE salonos.appointment_status_history (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            appointment_id uuid NOT NULL,
            event_type varchar(20) NOT NULL,
            from_status varchar(12),
            to_status varchar(12),
            from_starts_at timestamptz,
            to_starts_at timestamptz,
            reason text,
            changed_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_appointment_status_history PRIMARY KEY (id),
            {_org_fk("appointment_status_history")},
            {_fk("appointment_status_history", "appointment_id", "appointments")},
            {_fk("appointment_status_history", "branch_id", "branches")},
            {_profile_fk("appointment_status_history", "changed_by")},
            CONSTRAINT ck_appointment_status_history_event CHECK (event_type IN
                ('created','confirmed','rejected','status_changed','rescheduled','edited','assigned','change_requested'))
        )
    """)
    _x("CREATE INDEX ix_appointment_status_history_appointment ON salonos.appointment_status_history (organization_id, appointment_id, created_at)")

    _x(f"""
        CREATE TABLE salonos.appointment_internal_notes (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            appointment_id uuid NOT NULL,
            body text NOT NULL,
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_appointment_internal_notes PRIMARY KEY (id),
            {_org_fk("appointment_internal_notes")},
            {_fk("appointment_internal_notes", "appointment_id", "appointments")},
            {_fk("appointment_internal_notes", "branch_id", "branches")},
            {_profile_fk("appointment_internal_notes", "created_by")},
            CONSTRAINT ck_appointment_internal_notes_body CHECK (length(btrim(body)) > 0)
        )
    """)
    _x("CREATE INDEX ix_appointment_internal_notes_appointment ON salonos.appointment_internal_notes (organization_id, appointment_id, created_at)")

    _x(f"""
        CREATE TABLE salonos.staff_schedules (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            staff_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            weekday smallint NOT NULL,
            start_time time NOT NULL,
            end_time time NOT NULL,
            effective_from date NOT NULL,
            effective_to date,
            status varchar(12) NOT NULL DEFAULT 'active',
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_staff_schedules PRIMARY KEY (id),
            CONSTRAINT uq_staff_schedules_id_branch UNIQUE (id, branch_id),
            {_org_fk("staff_schedules")},
            {_fk("staff_schedules", "staff_id", "staff_members")},
            {_fk("staff_schedules", "branch_id", "branches")},
            {_profile_fk("staff_schedules", "created_by")},
            CONSTRAINT ck_staff_schedules_weekday CHECK (weekday BETWEEN 1 AND 7),
            CONSTRAINT ck_staff_schedules_times CHECK (end_time > start_time),
            CONSTRAINT ck_staff_schedules_dates CHECK (effective_to IS NULL OR effective_to >= effective_from),
            CONSTRAINT ck_staff_schedules_status CHECK (status IN ('active','archived'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_staff_schedules_slot ON salonos.staff_schedules
          (staff_id, branch_id, weekday, effective_from) WHERE status = 'active'""")
    _x("CREATE INDEX ix_staff_schedules_staff ON salonos.staff_schedules (organization_id, staff_id)")

    _x(f"""
        CREATE TABLE salonos.staff_schedule_breaks (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            schedule_id uuid NOT NULL,
            start_time time NOT NULL,
            end_time time NOT NULL,
            is_active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_staff_schedule_breaks PRIMARY KEY (id),
            {_org_fk("staff_schedule_breaks")},
            CONSTRAINT fk_staff_schedule_breaks_schedule_branch FOREIGN KEY (schedule_id, branch_id)
                REFERENCES salonos.staff_schedules (id, branch_id) ON DELETE RESTRICT,
            CONSTRAINT ck_staff_schedule_breaks_times CHECK (end_time > start_time)
        )
    """)
    _x("CREATE INDEX ix_staff_schedule_breaks_schedule ON salonos.staff_schedule_breaks (schedule_id)")

    _x(f"""
        CREATE TABLE salonos.staff_schedule_overrides (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            staff_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            on_date date NOT NULL,
            kind varchar(12) NOT NULL,
            start_time time,
            end_time time,
            reason text,
            status varchar(12) NOT NULL DEFAULT 'active',
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_staff_schedule_overrides PRIMARY KEY (id),
            {_org_fk("staff_schedule_overrides")},
            {_fk("staff_schedule_overrides", "staff_id", "staff_members")},
            {_fk("staff_schedule_overrides", "branch_id", "branches")},
            {_profile_fk("staff_schedule_overrides", "created_by")},
            CONSTRAINT ck_staff_schedule_overrides_kind CHECK (kind IN ('day_off','custom_hours')),
            CONSTRAINT ck_staff_schedule_overrides_times CHECK (
                (kind = 'day_off' AND start_time IS NULL AND end_time IS NULL)
             OR (kind = 'custom_hours' AND start_time IS NOT NULL AND end_time IS NOT NULL AND end_time > start_time)),
            CONSTRAINT ck_staff_schedule_overrides_status CHECK (status IN ('active','cancelled'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_staff_schedule_overrides_day ON salonos.staff_schedule_overrides
          (staff_id, branch_id, on_date) WHERE status = 'active'""")

    _x(f"""
        CREATE TABLE salonos.attendance_records (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            staff_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            attendance_date date NOT NULL,
            punched_in_at timestamptz,
            punched_out_at timestamptz,
            status varchar(14) NOT NULL DEFAULT 'PRESENT',
            source varchar(10) NOT NULL DEFAULT 'self',
            location_status varchar(20) NOT NULL DEFAULT 'not_collected',
            location_latitude numeric(9,6),
            location_longitude numeric(9,6),
            location_accuracy_m numeric(8,2),
            notes text,
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_attendance_records PRIMARY KEY (id),
            CONSTRAINT uq_attendance_records_org_id UNIQUE (organization_id, id),
            {_org_fk("attendance_records")},
            {_fk("attendance_records", "staff_id", "staff_members")},
            {_fk("attendance_records", "branch_id", "branches")},
            {_profile_fk("attendance_records", "created_by")},
            CONSTRAINT ck_attendance_records_status CHECK (status IN
                ('PRESENT','ABSENT','LATE','HALF_DAY','ON_LEAVE','PENDING_REVIEW')),
            CONSTRAINT ck_attendance_records_source CHECK (source IN ('self','manual')),
            CONSTRAINT ck_attendance_records_location CHECK (location_status IN
                ('not_collected','unverified','verified','outside_geofence','exception')),
            CONSTRAINT ck_attendance_records_punches CHECK (
                punched_out_at IS NULL OR (punched_in_at IS NOT NULL AND punched_out_at > punched_in_at)),
            CONSTRAINT ck_attendance_records_presence CHECK (
                status NOT IN ('PRESENT','LATE','HALF_DAY') OR punched_in_at IS NOT NULL)
        )
    """)
    # At most one OPEN session per person: a second punch-in without punching out is impossible.
    _x("""CREATE UNIQUE INDEX ux_attendance_open_session ON salonos.attendance_records (staff_id)
          WHERE punched_in_at IS NOT NULL AND punched_out_at IS NULL""")
    _x("CREATE INDEX ix_attendance_records_branch_date ON salonos.attendance_records (organization_id, branch_id, attendance_date)")
    _x("CREATE INDEX ix_attendance_records_staff_date ON salonos.attendance_records (staff_id, attendance_date)")

    _x(f"""
        CREATE TABLE salonos.attendance_corrections (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            attendance_id uuid NOT NULL,
            corrected_by uuid NOT NULL,
            reason text NOT NULL,
            before_state jsonb NOT NULL,
            after_state jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_attendance_corrections PRIMARY KEY (id),
            {_org_fk("attendance_corrections")},
            {_fk("attendance_corrections", "attendance_id", "attendance_records")},
            {_fk("attendance_corrections", "branch_id", "branches")},
            {_profile_fk("attendance_corrections", "corrected_by")},
            CONSTRAINT ck_attendance_corrections_reason CHECK (length(btrim(reason)) >= 3)
        )
    """)
    _x("CREATE INDEX ix_attendance_corrections_attendance ON salonos.attendance_corrections (organization_id, attendance_id)")

    _x(f"""
        CREATE TABLE salonos.leave_types (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            name varchar(120) NOT NULL,
            requires_attachment boolean NOT NULL DEFAULT false,
            status varchar(12) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_leave_types PRIMARY KEY (id),
            CONSTRAINT uq_leave_types_org_id UNIQUE (organization_id, id),
            {_org_fk("leave_types")},
            CONSTRAINT ck_leave_types_status CHECK (status IN ('active','inactive'))
        )
    """)
    _x("CREATE UNIQUE INDEX ux_leave_types_name ON salonos.leave_types (organization_id, lower(name))")

    _x(f"""
        CREATE TABLE salonos.leave_requests (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            staff_id uuid NOT NULL,
            leave_type_id uuid NOT NULL,
            start_date date NOT NULL,
            end_date date NOT NULL,
            reason text,
            attachment_reference text,
            status varchar(12) NOT NULL DEFAULT 'PENDING',
            requested_by uuid NOT NULL,
            decided_by uuid,
            decided_at timestamptz,
            manager_comment text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_leave_requests PRIMARY KEY (id),
            {_org_fk("leave_requests")},
            {_fk("leave_requests", "staff_id", "staff_members")},
            {_fk("leave_requests", "leave_type_id", "leave_types")},
            {_profile_fk("leave_requests", "requested_by")},
            {_profile_fk("leave_requests", "decided_by")},
            CONSTRAINT ck_leave_requests_dates CHECK (end_date >= start_date),
            CONSTRAINT ck_leave_requests_status CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED')),
            CONSTRAINT ck_leave_requests_decision CHECK (
                status NOT IN ('APPROVED','REJECTED') OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)),
            CONSTRAINT ck_leave_requests_no_self_approval CHECK (decided_by IS NULL OR decided_by <> requested_by)
        )
    """)
    _x("CREATE INDEX ix_leave_requests_staff ON salonos.leave_requests (organization_id, staff_id, start_date)")

    _x(f"""
        CREATE TABLE salonos.notifications (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid,
            recipient_profile_id uuid NOT NULL,
            kind varchar(40) NOT NULL,
            title varchar(200) NOT NULL,
            body text,
            resource_type varchar(40),
            resource_id uuid,
            channel varchar(10) NOT NULL DEFAULT 'in_app',
            read_at timestamptz,
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_notifications PRIMARY KEY (id),
            {_org_fk("notifications")},
            {_fk("notifications", "branch_id", "branches")},
            {_profile_fk("notifications", "recipient_profile_id")},
            {_profile_fk("notifications", "created_by")},
            CONSTRAINT ck_notifications_channel CHECK (channel IN ('in_app'))
        )
    """)
    _x("CREATE INDEX ix_notifications_recipient ON salonos.notifications (recipient_profile_id, created_at)")
    # The reminder job can run repeatedly without creating duplicates.
    _x("""CREATE UNIQUE INDEX ux_notifications_reminder ON salonos.notifications
          (recipient_profile_id, resource_id, kind) WHERE kind = 'appointment_upcoming'""")

    # ------------------------------------------------------------------ updated_at triggers
    for table in TABLES:
        if table not in NO_UPDATED_AT:
            _x(f"""CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON salonos.{table}
                   FOR EACH ROW EXECUTE FUNCTION {PRIV}.set_updated_at()""")

    # ------------------------------------------------------------------ helper functions (definers, empty search_path)
    _x(f"""
        CREATE FUNCTION {PRIV}.is_own_staff(p_org uuid, p_staff uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p_staff IS NOT NULL AND EXISTS (
                SELECT 1 FROM salonos.staff_members s
                WHERE s.id = p_staff AND s.organization_id = p_org AND s.status = 'active'
                  AND s.user_profile_id = salonos_private.current_profile_id())
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.is_own_customer(p_org uuid, p_customer uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p_customer IS NOT NULL AND EXISTS (
                SELECT 1 FROM salonos.customers c
                WHERE c.id = p_customer AND c.organization_id = p_org AND c.status = 'active'
                  AND c.user_profile_id = salonos_private.current_profile_id())
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.staff_serves_customer(p_org uuid, p_customer uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1 FROM salonos.appointments a
                WHERE a.organization_id = p_org AND a.customer_id = p_customer
                  AND salonos_private.is_own_staff(p_org, a.staff_id))
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.appointment_perm(p_org uuid, p_appointment uuid, p_permission text) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1 FROM salonos.appointments a
                WHERE a.id = p_appointment AND a.organization_id = p_org
                  AND salonos_private.has_permission(p_org, a.branch_id, p_permission))
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.staff_assigned_to_branch(p_org uuid, p_staff uuid, p_branch uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1 FROM salonos.staff_branch_assignments a
                JOIN salonos.staff_members s ON s.id = a.staff_id AND s.organization_id = a.organization_id
                WHERE a.organization_id = p_org AND a.staff_id = p_staff AND a.branch_id = p_branch
                  AND a.status = 'active' AND s.status = 'active')
        $$
    """)
    # Minimal, intentionally narrow directory of bookable people (id and display name only) for any organization
    # member; customers need it to choose a stylist without holding staff.read.
    _x(f"""
        CREATE FUNCTION {PRIV}.bookable_staff(p_org uuid, p_branch uuid)
        RETURNS TABLE (id uuid, name text, designation text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT s.id, coalesce(s.display_name, s.full_name)::text, d.name::text
            FROM salonos.staff_members s
            JOIN salonos.staff_branch_assignments a ON a.staff_id = s.id AND a.organization_id = s.organization_id
            LEFT JOIN salonos.staff_designations d ON d.id = s.designation_id AND d.organization_id = s.organization_id
            WHERE salonos_private.is_org_member(p_org) AND s.organization_id = p_org AND s.status = 'active'
              AND a.branch_id = p_branch AND a.status = 'active'
            ORDER BY 2
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.staff_public_names(p_org uuid, p_ids uuid[]) RETURNS TABLE (id uuid, name text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT s.id, coalesce(s.display_name, s.full_name)::text
            FROM salonos.staff_members s
            WHERE salonos_private.is_org_member(p_org) AND s.organization_id = p_org AND s.id = ANY (p_ids)
        $$
    """)
    # Availability needs facts a booking clerk may not be allowed to read in full: every branch's appointments of a
    # person (a stylist can work at two branches) and the DATES of approved leave. These two functions expose
    # only time ranges / dates (never customers, leave types or reasons) to people who book or assign.
    _x(f"""
        CREATE FUNCTION {PRIV}.can_check_availability(p_org uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT salonos_private.has_permission_anywhere(p_org, 'appointment.create')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.update')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.confirm')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.assign')
                OR salonos_private.has_permission_anywhere(p_org, 'schedule.read')
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.staff_busy_intervals(p_org uuid, p_staff uuid, p_from timestamptz, p_to timestamptz,
                                                    p_exclude uuid)
        RETURNS TABLE (starts_at timestamptz, ends_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT a.starts_at, a.ends_at FROM salonos.appointments a
            WHERE salonos_private.can_check_availability(p_org)
              AND a.organization_id = p_org AND a.staff_id = p_staff
              AND a.status NOT IN ('CANCELLED', 'NO_SHOW')
              AND a.starts_at < p_to AND a.starts_at >= p_from
              AND (p_exclude IS NULL OR a.id <> p_exclude)
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.approved_leave_spans(p_org uuid, p_staff uuid, p_from date, p_to date)
        RETURNS TABLE (start_date date, end_date date)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT l.start_date, l.end_date FROM salonos.leave_requests l
            WHERE salonos_private.can_check_availability(p_org)
              AND l.organization_id = p_org AND l.staff_id = p_staff AND l.status = 'APPROVED'
              AND l.start_date <= p_to AND l.end_date >= p_from
        $$
    """)

    # Who should be told about something at a branch? Used by the notification service only.
    _x(f"""
        CREATE FUNCTION {PRIV}.profiles_with_permission(p_org uuid, p_branch uuid, p_permission text) RETURNS SETOF uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT DISTINCT m.user_id
            FROM salonos.memberships m
            JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
            JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
            JOIN salonos.permissions p ON p.id = rp.permission_id
            WHERE salonos_private.is_org_member(p_org) AND m.organization_id = p_org AND m.status = 'active'
              AND p.key = p_permission AND (m.branch_id IS NULL OR m.branch_id = p_branch)
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.profiles_for_staff_permission(p_org uuid, p_staff uuid, p_permission text) RETURNS SETOF uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT DISTINCT m.user_id
            FROM salonos.memberships m
            JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
            JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
            JOIN salonos.permissions p ON p.id = rp.permission_id
            WHERE salonos_private.is_org_member(p_org) AND m.organization_id = p_org AND m.status = 'active'
              AND p.key = p_permission
              AND (m.branch_id IS NULL OR EXISTS (
                    SELECT 1 FROM salonos.staff_branch_assignments a
                    WHERE a.organization_id = p_org AND a.staff_id = p_staff AND a.status = 'active'
                      AND a.branch_id = m.branch_id))
        $$
    """)

    # ------------------------------------------------------------------ trigger guards
    _x(f"""
        CREATE FUNCTION {PRIV}.require_staff_assignment() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.staff_id IS NOT NULL AND (TG_OP = 'INSERT' OR NEW.staff_id IS DISTINCT FROM OLD.staff_id)
               AND NOT salonos_private.staff_assigned_to_branch(NEW.organization_id, NEW.staff_id, NEW.branch_id) THEN
                RAISE EXCEPTION 'staff member is not assigned to this branch' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    for table in ("appointments", "staff_schedules", "staff_schedule_overrides", "attendance_records"):
        _x(f"""CREATE TRIGGER trg_{table}_staff_assignment BEFORE INSERT OR UPDATE ON salonos.{table}
               FOR EACH ROW EXECUTE FUNCTION {PRIV}.require_staff_assignment()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_appointment_status() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status IN ('COMPLETED','CANCELLED','NO_SHOW') THEN
                    RAISE EXCEPTION 'appointment status % is final', OLD.status USING ERRCODE = '23514';
                END IF;
                IF NEW.status = 'PENDING' THEN
                    RAISE EXCEPTION 'an appointment cannot return to PENDING' USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_appointments_status_guard BEFORE UPDATE ON salonos.appointments
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_appointment_status()""")

    # A person punching their own attendance may only add the punch-out time; every other change is a correction.
    # (Identified callers only: the operator/CLI connection has no caller identity.)
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_attendance_update() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF salonos_private.auth_user_id() IS NOT NULL
               AND NOT salonos_private.has_permission(NEW.organization_id, NEW.branch_id, 'attendance.correct') THEN
                IF OLD.punched_out_at IS NOT NULL
                   OR NEW.punched_in_at IS DISTINCT FROM OLD.punched_in_at
                   OR NEW.status IS DISTINCT FROM OLD.status
                   OR NEW.source IS DISTINCT FROM OLD.source
                   OR NEW.attendance_date IS DISTINCT FROM OLD.attendance_date
                   OR NEW.notes IS DISTINCT FROM OLD.notes THEN
                    RAISE EXCEPTION 'only the punch-out time may be recorded without correction rights'
                        USING ERRCODE = '42501';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_attendance_records_guard BEFORE UPDATE ON salonos.attendance_records
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_attendance_update()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_leave_status() RETURNS trigger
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
    _x(f"""CREATE TRIGGER trg_leave_requests_status_guard BEFORE UPDATE ON salonos.leave_requests
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_leave_status()""")

    # ------------------------------------------------------------------ privileges
    _x(f"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA {PRIV} FROM PUBLIC")
    _x(f"""GRANT EXECUTE ON FUNCTION
            {PRIV}.is_own_staff(uuid, uuid), {PRIV}.is_own_customer(uuid, uuid),
            {PRIV}.staff_serves_customer(uuid, uuid), {PRIV}.appointment_perm(uuid, uuid, text),
            {PRIV}.staff_assigned_to_branch(uuid, uuid, uuid), {PRIV}.bookable_staff(uuid, uuid),
            {PRIV}.staff_public_names(uuid, uuid[]), {PRIV}.profiles_with_permission(uuid, uuid, text),
            {PRIV}.profiles_for_staff_permission(uuid, uuid, text), {PRIV}.can_check_availability(uuid),
            {PRIV}.staff_busy_intervals(uuid, uuid, timestamptz, timestamptz, uuid),
            {PRIV}.approved_leave_spans(uuid, uuid, date, date)
        TO {APP_ROLE}""")
    # Earlier phases' helpers must stay executable after the blanket REVOKE above.
    _x(f"""GRANT EXECUTE ON FUNCTION
            {PRIV}.auth_user_id(), {PRIV}.current_profile_id(), {PRIV}.is_org_member(uuid),
            {PRIV}.has_permission(uuid, uuid, text), {PRIV}.can_read_profile(uuid),
            {PRIV}.has_permission_anywhere(uuid, text), {PRIV}.can_access_staff(uuid, uuid, text),
            {PRIV}.branch_belongs_to_org(uuid, uuid)
        TO {APP_ROLE}""")
    _x("REVOKE ALL ON ALL TABLES IN SCHEMA salonos FROM PUBLIC")
    for table in TABLES:
        _x(f"GRANT SELECT, INSERT ON salonos.{table} TO {APP_ROLE}")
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

    # ------------------------------------------------------------------ row-level security
    for table in TABLES:
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")

    hp = f"{PRIV}.has_permission"
    anywhere = f"{PRIV}.has_permission_anywhere"
    # Staff can read their own staff record (without staff.read) so the staff workspace knows who they are.
    _x(f"""CREATE POLICY staff_members_select_own ON salonos.staff_members FOR SELECT TO {APP_ROLE}
           USING ({PRIV}.is_own_staff(organization_id, id))""")
    _x(f"""CREATE POLICY staff_branch_assignments_select_own ON salonos.staff_branch_assignments FOR SELECT TO {APP_ROLE}
           USING ({PRIV}.is_own_staff(organization_id, staff_id))""")

    # customers: bookings staff see customers of their branches' organization; customers see themselves;
    # staff see the customers they serve.
    _policy("customers", "select",
            using=f"{anywhere}(organization_id, 'appointment.read') OR user_profile_id = {PRIV}.current_profile_id() "
                  f"OR {PRIV}.staff_serves_customer(organization_id, id)")
    _policy("customers", "insert",
            check=f"{anywhere}(organization_id, 'appointment.create') OR (user_profile_id = {PRIV}.current_profile_id() "
                  f"AND {anywhere}(organization_id, 'appointment.request'))")
    _policy("customers", "update", using=f"{anywhere}(organization_id, 'appointment.update')",
            check=f"{anywhere}(organization_id, 'appointment.update')")

    # appointments
    _policy("appointments", "select",
            using=f"{hp}(organization_id, branch_id, 'appointment.read') "
                  f"OR {PRIV}.is_own_staff(organization_id, staff_id) "
                  f"OR {PRIV}.is_own_customer(organization_id, customer_id)")
    _policy("appointments", "insert",
            check=f"{hp}(organization_id, branch_id, 'appointment.create') "
                  f"OR (source = 'customer' AND status = 'PENDING' AND staff_id IS NULL "
                  f"AND {hp}(organization_id, branch_id, 'appointment.request') "
                  f"AND {PRIV}.is_own_customer(organization_id, customer_id))")
    staff_side = (
        f"{hp}(organization_id, branch_id, 'appointment.update') "
        f"OR {hp}(organization_id, branch_id, 'appointment.confirm') "
        f"OR {hp}(organization_id, branch_id, 'appointment.cancel') "
        f"OR {hp}(organization_id, branch_id, 'appointment.assign') "
        f"OR ({hp}(organization_id, branch_id, 'appointment.progress') "
        f"AND {PRIV}.is_own_staff(organization_id, staff_id))"
    )
    customer_side = (
        f"({hp}(organization_id, branch_id, 'appointment.request') "
        f"AND {PRIV}.is_own_customer(organization_id, customer_id)"
    )
    _policy("appointments", "update",
            using=f"{staff_side} OR {customer_side} AND status = 'PENDING')",
            check=f"{staff_side} OR {customer_side} AND status IN ('PENDING','CANCELLED'))")

    # appointment_services / history / notes: follow the permissions on the parent appointment
    _policy("appointment_services", "select",
            using="EXISTS (SELECT 1 FROM salonos.appointments a WHERE a.id = appointment_id)")
    _policy("appointment_services", "insert",
            check=f"{PRIV}.appointment_perm(organization_id, appointment_id, 'appointment.create') "
                  f"OR {PRIV}.appointment_perm(organization_id, appointment_id, 'appointment.update') "
                  f"OR EXISTS (SELECT 1 FROM salonos.appointments a WHERE a.id = appointment_id "
                  f"AND a.source = 'customer' AND a.status = 'PENDING' "
                  f"AND {PRIV}.is_own_customer(a.organization_id, a.customer_id))")
    _policy("appointment_services", "update",
            using=f"{PRIV}.appointment_perm(organization_id, appointment_id, 'appointment.update')",
            check=f"{PRIV}.appointment_perm(organization_id, appointment_id, 'appointment.update')")
    _policy("appointment_status_history", "select",
            using=f"{hp}(organization_id, branch_id, 'appointment.read')")
    _policy("appointment_status_history", "insert",
            check=f"changed_by = {PRIV}.current_profile_id() "
                  f"AND EXISTS (SELECT 1 FROM salonos.appointments a WHERE a.id = appointment_id)")
    _policy("appointment_internal_notes", "select",
            using=f"{hp}(organization_id, branch_id, 'appointment.read')")
    _policy("appointment_internal_notes", "insert",
            check=f"created_by = {PRIV}.current_profile_id() AND "
                  f"({hp}(organization_id, branch_id, 'appointment.create') "
                  f"OR {hp}(organization_id, branch_id, 'appointment.update'))")

    # schedules, breaks, overrides
    for table in ("staff_schedules", "staff_schedule_overrides"):
        _policy(table, "select",
                using=f"{hp}(organization_id, branch_id, 'schedule.read') OR {PRIV}.is_own_staff(organization_id, staff_id)")
        _policy(table, "insert", check=f"{hp}(organization_id, branch_id, 'schedule.manage')")
        _policy(table, "update", using=f"{hp}(organization_id, branch_id, 'schedule.manage')",
                check=f"{hp}(organization_id, branch_id, 'schedule.manage')")
    _policy("staff_schedule_breaks", "select",
            using=f"{hp}(organization_id, branch_id, 'schedule.read') OR EXISTS "
                  f"(SELECT 1 FROM salonos.staff_schedules s WHERE s.id = schedule_id)")
    _policy("staff_schedule_breaks", "insert", check=f"{hp}(organization_id, branch_id, 'schedule.manage')")
    _policy("staff_schedule_breaks", "update", using=f"{hp}(organization_id, branch_id, 'schedule.manage')",
            check=f"{hp}(organization_id, branch_id, 'schedule.manage')")

    # attendance
    _policy("attendance_records", "select",
            using=f"{hp}(organization_id, branch_id, 'attendance.read') OR {PRIV}.is_own_staff(organization_id, staff_id)")
    _policy("attendance_records", "insert",
            check=f"{hp}(organization_id, branch_id, 'attendance.correct') "
                  f"OR ({PRIV}.is_own_staff(organization_id, staff_id) AND {hp}(organization_id, branch_id, 'attendance.punch') "
                  f"AND source = 'self' AND status IN ('PRESENT','PENDING_REVIEW') AND punched_in_at IS NOT NULL "
                  f"AND punched_out_at IS NULL AND location_status = 'not_collected' "
                  f"AND location_latitude IS NULL AND location_longitude IS NULL AND location_accuracy_m IS NULL)")
    _policy("attendance_records", "update",
            using=f"{hp}(organization_id, branch_id, 'attendance.correct') "
                  f"OR ({PRIV}.is_own_staff(organization_id, staff_id) AND {hp}(organization_id, branch_id, 'attendance.punch'))",
            check=f"{hp}(organization_id, branch_id, 'attendance.correct') "
                  f"OR ({PRIV}.is_own_staff(organization_id, staff_id) AND {hp}(organization_id, branch_id, 'attendance.punch'))")
    _policy("attendance_corrections", "select", using=f"{hp}(organization_id, branch_id, 'attendance.read')")
    _policy("attendance_corrections", "insert",
            check=f"corrected_by = {PRIV}.current_profile_id() AND {hp}(organization_id, branch_id, 'attendance.correct')")

    # leave
    _policy("leave_types", "select",
            using=f"{PRIV}.is_org_member(organization_id) AND (status = 'active' OR {hp}(organization_id, NULL, 'leave.manage'))")
    _policy("leave_types", "insert", check=f"{hp}(organization_id, NULL, 'leave.manage')")
    _policy("leave_types", "update", using=f"{hp}(organization_id, NULL, 'leave.manage')",
            check=f"{hp}(organization_id, NULL, 'leave.manage')")
    _policy("leave_requests", "select",
            using=f"{PRIV}.can_access_staff(organization_id, staff_id, 'leave.read') "
                  f"OR {PRIV}.is_own_staff(organization_id, staff_id)")
    _policy("leave_requests", "insert",
            check=f"{PRIV}.is_own_staff(organization_id, staff_id) AND {anywhere}(organization_id, 'leave.request') "
                  f"AND requested_by = {PRIV}.current_profile_id() AND status = 'PENDING' AND decided_by IS NULL")
    approver = f"{PRIV}.can_access_staff(organization_id, staff_id, 'leave.approve') AND NOT {PRIV}.is_own_staff(organization_id, staff_id)"
    _policy("leave_requests", "update",
            using=f"({approver}) OR {PRIV}.is_own_staff(organization_id, staff_id)",
            check=f"(({approver}) AND status IN ('APPROVED','REJECTED','CANCELLED')) "
                  f"OR ({PRIV}.is_own_staff(organization_id, staff_id) AND status = 'CANCELLED')")

    # notifications: only the recipient reads them; any organization member may create one for a colleague
    _policy("notifications", "select", using=f"recipient_profile_id = {PRIV}.current_profile_id()")
    _policy("notifications", "insert",
            check=f"{PRIV}.is_org_member(organization_id) AND created_by = {PRIV}.current_profile_id()")
    _policy("notifications", "update", using=f"recipient_profile_id = {PRIV}.current_profile_id()",
            check=f"recipient_profile_id = {PRIV}.current_profile_id()")

    # ------------------------------------------------------------------ permissions, receptionist role, bundles
    for key, description in NEW_PERMISSIONS:
        _x(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    _x("""
        INSERT INTO salonos.roles (key, name, description, allows_org_wide, allows_branch_scoped)
        VALUES ('receptionist', 'Receptionist', 'Front desk: bookings, walk-ins and customer check-in for assigned branches', true, true)
    """)
    for perm in RECEPTIONIST_EXISTING:
        _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
               SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p WHERE r.key = 'receptionist' AND p.key = '{perm}'""")
    for role, perms in ROLE_GRANTS.items():
        for perm in perms:
            _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
                   SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p WHERE r.key = '{role}' AND p.key = '{perm}'""")


def downgrade() -> None:
    keys = ", ".join(f"'{p[0]}'" for p in NEW_PERMISSIONS)
    _x(f"DELETE FROM salonos.role_permissions WHERE permission_id IN (SELECT id FROM salonos.permissions WHERE key IN ({keys}))")
    _x(f"DELETE FROM salonos.permissions WHERE key IN ({keys})")
    _x("""DELETE FROM salonos.role_permissions WHERE role_id IN (SELECT id FROM salonos.roles WHERE key = 'receptionist')""")
    _x("""DELETE FROM salonos.roles r WHERE r.key = 'receptionist'
          AND NOT EXISTS (SELECT 1 FROM salonos.memberships m WHERE m.role_id = r.id)""")
    _x("DROP POLICY IF EXISTS staff_members_select_own ON salonos.staff_members")
    _x("DROP POLICY IF EXISTS staff_branch_assignments_select_own ON salonos.staff_branch_assignments")
    for table in reversed(TABLES):
        _x(f"DROP TABLE IF EXISTS salonos.{table}")
    for fn in (
        "require_staff_assignment()",
        "guard_appointment_status()",
        "guard_attendance_update()",
        "guard_leave_status()",
        "is_own_staff(uuid, uuid)",
        "is_own_customer(uuid, uuid)",
        "staff_serves_customer(uuid, uuid)",
        "appointment_perm(uuid, uuid, text)",
        "staff_assigned_to_branch(uuid, uuid, uuid)",
        "bookable_staff(uuid, uuid)",
        "staff_public_names(uuid, uuid[])",
        "profiles_with_permission(uuid, uuid, text)",
        "profiles_for_staff_permission(uuid, uuid, text)",
        "can_check_availability(uuid)",
        "staff_busy_intervals(uuid, uuid, timestamptz, timestamptz, uuid)",
        "approved_leave_spans(uuid, uuid, date, date)",
    ):
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{fn}")
    _x("""
        ALTER TABLE salonos.branches
            DROP CONSTRAINT IF EXISTS ck_branches_latitude,
            DROP CONSTRAINT IF EXISTS ck_branches_longitude,
            DROP CONSTRAINT IF EXISTS ck_branches_geofence,
            DROP COLUMN IF EXISTS timezone,
            DROP COLUMN IF EXISTS latitude,
            DROP COLUMN IF EXISTS longitude,
            DROP COLUMN IF EXISTS geofence_radius_m
    """)
