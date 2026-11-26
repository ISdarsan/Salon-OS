"""Booking integrity (Stage 4, master prompt 3.2): REJECTED and EXPIRED states, a hold expiry, and a database overlap guard.

Revision ID: 0024_booking_integrity
Revises: 0023_role_model
Create Date: 2026-12-09

* `ck_appointments_status` also allows `REJECTED` and `EXPIRED`; the status guard treats them as final, like CANCELLED.
* `appointments.expires_at`: a PENDING request holds its slot until this moment (12 hours after creation or one hour
  before the start, whichever is earlier; set by the application). Nothing is changed for existing rows.
* `trg_appointments_no_overlap` (BEFORE INSERT/UPDATE, SECURITY DEFINER): refuses two active bookings that overlap for one
  stylist. It takes the SAME per-stylist advisory lock as the application (`staff-booking:<id>`), so the two layers
  serialize together. Rows without a stylist or an end time are not checked (an unknown end holds no range).
  It only checks rows being written: overlaps that already exist are never touched; the migration reports how many.
* `staff_busy_intervals` ignores REJECTED and EXPIRED bookings too, and a PENDING request whose hold has lapsed
  (`expires_at` in the past) even before the expiry job has run, so a late job never keeps a slot blocked.

Why a trigger and not an exclusion constraint: `btree_gist` is not installed in the embedded PostgreSQL used for local tests
(probed, D-037), and migration 0003 had avoided creating the extension on a hosted project. The trigger is the tested
fallback the owner approved (D-019). Supabase does offer `btree_gist`; switching to a constraint later is possible once the
local test database has it.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0024_booking_integrity"
down_revision: str | None = "0023_role_model"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
INACTIVE = "'CANCELLED', 'NO_SHOW', 'REJECTED', 'EXPIRED'"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x("ALTER TABLE salonos.appointments DROP CONSTRAINT ck_appointments_status")
    _x("""
        ALTER TABLE salonos.appointments ADD CONSTRAINT ck_appointments_status CHECK (status IN
            ('PENDING','CONFIRMED','IN_PROGRESS','COMPLETED','CANCELLED','NO_SHOW','REJECTED','EXPIRED'))
    """)
    _x("ALTER TABLE salonos.appointments ADD COLUMN expires_at timestamptz")
    _x(
        "CREATE INDEX ix_appointments_pending_expiry ON salonos.appointments (expires_at) "
        "WHERE status = 'PENDING' AND expires_at IS NOT NULL"
    )
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.guard_appointment_status() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status IN ('COMPLETED','CANCELLED','NO_SHOW','REJECTED','EXPIRED') THEN
                    RAISE EXCEPTION 'appointment status % is final', OLD.status USING ERRCODE = '23514';
                END IF;
                IF NEW.status = 'PENDING' THEN
                    RAISE EXCEPTION 'an appointment cannot return to PENDING' USING ERRCODE = '23514';
                END IF;
                IF NEW.status IN ('REJECTED','EXPIRED') AND OLD.status <> 'PENDING' THEN
                    RAISE EXCEPTION 'only a pending request can be rejected or expire' USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.staff_busy_intervals(p_org uuid, p_staff uuid, p_from timestamptz,
                                                              p_to timestamptz, p_exclude uuid)
        RETURNS TABLE (starts_at timestamptz, ends_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT a.starts_at, a.ends_at FROM salonos.appointments a
            WHERE salonos_private.can_check_availability(p_org)
              AND a.organization_id = p_org AND a.staff_id = p_staff
              AND a.status NOT IN ({INACTIVE})
              AND NOT (a.status = 'PENDING' AND a.expires_at IS NOT NULL AND a.expires_at <= now())
              AND a.starts_at < p_to AND a.starts_at >= p_from
              AND (p_exclude IS NULL OR a.id <> p_exclude)
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_appointment_overlap() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF NEW.staff_id IS NULL OR NEW.ends_at IS NULL OR NEW.status IN ({INACTIVE}) THEN
                RETURN NEW;
            END IF;
            IF TG_OP = 'UPDATE' AND NEW.staff_id IS NOT DISTINCT FROM OLD.staff_id
               AND NEW.starts_at IS NOT DISTINCT FROM OLD.starts_at AND NEW.ends_at IS NOT DISTINCT FROM OLD.ends_at
               AND OLD.status NOT IN ({INACTIVE}) THEN
                RETURN NEW;  -- nothing that matters for overlap changed
            END IF;
            PERFORM pg_advisory_xact_lock(hashtextextended('staff-booking:' || NEW.staff_id, 0));
            IF EXISTS (
                SELECT 1 FROM salonos.appointments a
                 WHERE a.staff_id = NEW.staff_id AND a.id <> NEW.id AND a.ends_at IS NOT NULL
                   AND a.status NOT IN ({INACTIVE})
                   AND NOT (a.status = 'PENDING' AND a.expires_at IS NOT NULL AND a.expires_at <= now())
                   AND a.starts_at < NEW.ends_at AND a.ends_at > NEW.starts_at) THEN
                RAISE EXCEPTION 'this stylist already has a booking at that time' USING ERRCODE = 'exclusion_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.guard_appointment_overlap() FROM PUBLIC")
    _x(f"""
        CREATE TRIGGER trg_appointments_no_overlap BEFORE INSERT OR UPDATE ON salonos.appointments
        FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_appointment_overlap()
    """)
    _x("""
        DO $$
        DECLARE v_existing integer;
        BEGIN
            SELECT count(*) INTO v_existing FROM salonos.appointments a
              JOIN salonos.appointments b ON b.staff_id = a.staff_id AND b.id > a.id
             WHERE a.ends_at IS NOT NULL AND b.ends_at IS NOT NULL
               AND a.status NOT IN ('CANCELLED','NO_SHOW','REJECTED','EXPIRED')
               AND b.status NOT IN ('CANCELLED','NO_SHOW','REJECTED','EXPIRED')
               AND a.starts_at < b.ends_at AND a.ends_at > b.starts_at;
            IF v_existing > 0 THEN
                RAISE NOTICE '% pair(s) of overlapping active bookings already exist; they are left untouched', v_existing;
            END IF;
        END $$
    """)


def downgrade() -> None:
    _x("DROP TRIGGER IF EXISTS trg_appointments_no_overlap ON salonos.appointments")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.guard_appointment_overlap()")
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.staff_busy_intervals(p_org uuid, p_staff uuid, p_from timestamptz,
                                                              p_to timestamptz, p_exclude uuid)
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
        CREATE OR REPLACE FUNCTION {PRIV}.guard_appointment_status() RETURNS trigger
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
    _x("DROP INDEX IF EXISTS salonos.ix_appointments_pending_expiry")
    # Refuses while rows in the new states exist: they cannot be expressed in the old constraint.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.appointments WHERE status IN ('REJECTED','EXPIRED')) THEN
                RAISE EXCEPTION 'downgrade refused: REJECTED or EXPIRED appointments exist';
            END IF;
        END $$
    """)
    _x("ALTER TABLE salonos.appointments DROP COLUMN expires_at")
    _x("ALTER TABLE salonos.appointments DROP CONSTRAINT ck_appointments_status")
    _x("""
        ALTER TABLE salonos.appointments ADD CONSTRAINT ck_appointments_status CHECK (status IN
            ('PENDING','CONFIRMED','IN_PROGRESS','COMPLETED','CANCELLED','NO_SHOW'))
    """)
