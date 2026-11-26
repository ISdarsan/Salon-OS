"""Public booking (Stage 4, master prompt 3.2): a narrow anonymous database role, OTP and outbox tables, public functions.

Revision ID: 0025_public_booking
Revises: 0024_booking_integrity
Create Date: 2026-12-10

The anonymous request path runs as `salonos_public` (NOLOGIN, NOBYPASSRLS, no table privileges at all, no USAGE on the
`salonos` schema). It can only call the allow-listed `public_*` SECURITY DEFINER functions below. Each one returns the
minimum a booking page needs: no customer history, no staff personal data (a stylist is an id and a display name), and
nothing that says whether a phone number is already known.

* `otp_challenges`: one row per sent code. The code is stored only as an HMAC (computed by the application); the
  database counts attempts and expiry. Nothing here ever holds a plain code.
* `public_rate_events`: database-backed counters (per phone, per address), so limits hold across API instances.
* `notification_outbox`: messages waiting for a delivery provider. Foundation only: nothing is delivered by the database.
* `customers.phone_e164` / `identity_conflict`: a customer is identified by an E.164 phone number, shared by every
  branch of the organization. Several records with one number are FLAGGED, never merged.
* `expire_pending_bookings(now)`: releases the slot of every PENDING request whose hold ended; run by a job, not callable by
  the anonymous role.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0025_public_booking"
down_revision: str | None = "0024_booking_integrity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
PUBLIC_ROLE = "salonos_public"
APP_ROLE = "salonos_app"

# Functions the anonymous role may execute (the allow-list a test pins).
PUBLIC_FUNCTIONS = [
    "public_org(text)",
    "public_branches(uuid)",
    "public_services(uuid, uuid)",
    "public_stylists(uuid, uuid)",
    "public_schedule_rows(uuid, uuid, uuid)",
    "public_schedule_breaks(uuid, uuid, uuid)",
    "public_schedule_overrides(uuid, uuid, uuid, date, date)",
    "public_leave_spans(uuid, uuid, date, date)",
    "public_busy_intervals(uuid, uuid, timestamptz, timestamptz)",
    "public_branch_hours(uuid, uuid)",
    "public_branch_closures(uuid, uuid, date, date)",
    "public_otp_issue(text, text, text, integer, integer, integer)",
    "public_otp_check(uuid, text, text, text, integer)",
    "public_book(uuid, uuid, uuid, uuid, text, text, uuid[], uuid, timestamptz, timestamptz, jsonb, text, timestamptz, text)",
    "public_booking_view(uuid)",
    "public_booking_cancel(uuid, text)",
    "public_booking_change_request(uuid, text, timestamptz)",
]
NEW_TABLES = ["otp_challenges", "public_rate_events", "notification_outbox"]


def _x(sql: str) -> None:
    op.execute(sql)


def _definer(signature_and_body: str) -> None:
    """Create a public function: definer, empty search_path, executable by the anonymous role only."""
    _x(signature_and_body)


def _lock_down(name_with_args: str, *, public: bool) -> None:
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.{name_with_args} FROM PUBLIC")
    if public:
        _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.{name_with_args} TO {PUBLIC_ROLE}")


def upgrade() -> None:
    # ------------------------------------------------------------------ role
    _x(f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{PUBLIC_ROLE}') THEN
                CREATE ROLE {PUBLIC_ROLE} NOLOGIN NOBYPASSRLS NOINHERIT;
            END IF;
            IF NOT pg_has_role(current_user, '{PUBLIC_ROLE}', 'MEMBER') THEN
                EXECUTE format('GRANT {PUBLIC_ROLE} TO %I', current_user);
            END IF;
            IF current_setting('server_version_num')::int >= 160000 THEN
                IF NOT pg_has_role(current_user, '{PUBLIC_ROLE}', 'SET') THEN
                    EXECUTE format('GRANT %I TO %I WITH SET TRUE', '{PUBLIC_ROLE}', current_user);
                END IF;
            END IF;
        END $$
    """)
    _x(f"GRANT USAGE ON SCHEMA {PRIV} TO {PUBLIC_ROLE}")

    # ------------------------------------------------------------------ customers: identity by phone
    _x("ALTER TABLE salonos.customers ADD COLUMN phone_e164 varchar(20)")
    _x("ALTER TABLE salonos.customers ADD COLUMN identity_conflict boolean NOT NULL DEFAULT false")
    _x(
        "ALTER TABLE salonos.customers ADD CONSTRAINT ck_customers_phone_e164 "
        "CHECK (phone_e164 IS NULL OR phone_e164 ~ '^\\+[1-9][0-9]{7,14}$')"
    )
    _x(
        "CREATE INDEX ix_customers_org_phone_e164 ON salonos.customers (organization_id, phone_e164) "
        "WHERE phone_e164 IS NOT NULL"
    )
    _x(f"""
        CREATE FUNCTION {PRIV}.customers_set_phone_e164() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        DECLARE v_clean text;
        BEGIN
            v_clean := regexp_replace(coalesce(NEW.phone, ''), '[ ().-]', '', 'g');
            IF v_clean ~ '^\\+[1-9][0-9]{{7,14}}$' THEN
                NEW.phone_e164 := v_clean;
            ELSE
                NEW.phone_e164 := NULL;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.customers_set_phone_e164() FROM PUBLIC")
    _x(f"""
        CREATE FUNCTION {PRIV}.customers_flag_identity_conflict() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            IF NEW.phone_e164 IS NOT NULL AND (SELECT count(*) FROM salonos.customers c
                WHERE c.organization_id = NEW.organization_id AND c.phone_e164 = NEW.phone_e164) > 1 THEN
                UPDATE salonos.customers SET identity_conflict = true
                 WHERE organization_id = NEW.organization_id AND phone_e164 = NEW.phone_e164
                   AND NOT identity_conflict;
            END IF;
            RETURN NULL;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.customers_flag_identity_conflict() FROM PUBLIC")
    _x(
        f"CREATE TRIGGER trg_customers_flag_identity_conflict AFTER INSERT OR UPDATE OF phone ON salonos.customers "
        f"FOR EACH ROW EXECUTE FUNCTION {PRIV}.customers_flag_identity_conflict()"
    )
    _x(
        f"CREATE TRIGGER trg_customers_phone_e164 BEFORE INSERT OR UPDATE OF phone ON salonos.customers "
        f"FOR EACH ROW EXECUTE FUNCTION {PRIV}.customers_set_phone_e164()"
    )
    _x(
        "UPDATE salonos.customers SET phone_e164 = regexp_replace(phone, '[ ().-]', '', 'g') "
        "WHERE phone IS NOT NULL AND regexp_replace(phone, '[ ().-]', '', 'g') ~ '^\\+[1-9][0-9]{7,14}$'"
    )
    _x(
        "UPDATE salonos.customers c SET identity_conflict = true WHERE c.phone_e164 IS NOT NULL AND EXISTS ("
        "SELECT 1 FROM salonos.customers o WHERE o.organization_id = c.organization_id "
        "AND o.phone_e164 = c.phone_e164 AND o.id <> c.id)"
    )

    # ------------------------------------------------------------------ tables (no grants: definer functions only)
    _x("""
        CREATE TABLE salonos.otp_challenges (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            phone_e164 varchar(20) NOT NULL,
            code_hash text NOT NULL,
            ip_key text,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            attempts smallint NOT NULL DEFAULT 0,
            verified_at timestamptz,
            consumed_at timestamptz,
            CONSTRAINT pk_otp_challenges PRIMARY KEY (id)
        )
    """)
    _x("CREATE INDEX ix_otp_challenges_phone ON salonos.otp_challenges (phone_e164, created_at)")
    _x("""
        CREATE TABLE salonos.public_rate_events (
            id bigint GENERATED ALWAYS AS IDENTITY,
            bucket varchar(30) NOT NULL,
            key text NOT NULL,
            at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_public_rate_events PRIMARY KEY (id)
        )
    """)
    _x("CREATE INDEX ix_public_rate_events_key ON salonos.public_rate_events (bucket, key, at)")
    _x("""
        CREATE TABLE salonos.notification_outbox (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            appointment_id uuid,
            kind varchar(40) NOT NULL,
            recipient_phone varchar(20),
            payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            status varchar(10) NOT NULL DEFAULT 'pending',
            attempts smallint NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now(),
            available_at timestamptz NOT NULL DEFAULT now(),
            sent_at timestamptz,
            CONSTRAINT pk_notification_outbox PRIMARY KEY (id),
            CONSTRAINT fk_notification_outbox_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT ck_notification_outbox_status CHECK (status IN ('pending','sent','failed'))
        )
    """)
    _x(
        "CREATE INDEX ix_notification_outbox_pending ON salonos.notification_outbox (available_at) "
        "WHERE status = 'pending'"
    )
    for table in NEW_TABLES:
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")
        # Deny-all for the application role: these tables are reached only through definer functions and jobs.
        _x(
            f"CREATE POLICY {table}_deny ON salonos.{table} FOR ALL TO {APP_ROLE} USING (false) WITH CHECK (false)"
        )

    # ------------------------------------------------------------------ internal helpers (not granted to anyone)
    _x(f"""
        CREATE FUNCTION {PRIV}.public_branch_ready(p_org uuid, p_branch uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (SELECT 1 FROM salonos.organizations o
                             JOIN salonos.branches b ON b.organization_id = o.id
                            WHERE o.id = p_org AND o.status = 'active' AND b.id = p_branch AND b.status = 'active'
                              AND b.timezone IS NOT NULL)
               AND (SELECT count(*) FROM salonos.branch_business_hours h
                     WHERE h.organization_id = p_org AND h.branch_id = p_branch) = 7
               AND EXISTS (SELECT 1 FROM salonos.branch_business_hours h
                            WHERE h.organization_id = p_org AND h.branch_id = p_branch AND h.is_open)
               AND EXISTS (SELECT 1 FROM salonos.memberships m
                             JOIN salonos.roles r ON r.id = m.role_id
                             JOIN salonos.user_profiles up ON up.id = m.user_id
                            WHERE m.organization_id = p_org AND m.branch_id = p_branch AND m.status = 'active'
                              AND r.key = 'branch_manager' AND up.status = 'active')
               AND EXISTS (SELECT 1 FROM salonos.staff_members s
                             JOIN salonos.staff_branch_assignments a
                               ON a.staff_id = s.id AND a.organization_id = s.organization_id
                            WHERE s.organization_id = p_org AND s.status = 'active'
                              AND a.branch_id = p_branch AND a.status = 'active'
                              AND EXISTS (SELECT 1 FROM salonos.staff_schedules sc
                                           WHERE sc.organization_id = p_org AND sc.staff_id = s.id
                                             AND sc.branch_id = p_branch AND sc.status = 'active'))
        $$
    """)
    _lock_down("public_branch_ready(uuid, uuid)", public=False)
    _x(f"""
        CREATE FUNCTION {PRIV}.public_notify_confirmers(p_org uuid, p_branch uuid, p_appointment uuid, p_kind text,
                                                       p_title text, p_body text) RETURNS void
        LANGUAGE sql SECURITY DEFINER SET search_path = '' AS $$
            INSERT INTO salonos.notifications
                (organization_id, branch_id, recipient_profile_id, kind, title, body, resource_type, resource_id)
            SELECT DISTINCT p_org, p_branch, m.user_id, p_kind, p_title, p_body, 'appointment', p_appointment
              FROM salonos.memberships m
              JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active'
              JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
              JOIN salonos.permissions p ON p.id = rp.permission_id
             WHERE m.organization_id = p_org AND m.status = 'active' AND p.key = 'appointment.confirm'
               AND (m.branch_id IS NULL OR m.branch_id = p_branch)
        $$
    """)
    _lock_down("public_notify_confirmers(uuid, uuid, uuid, text, text, text)", public=False)

    # ------------------------------------------------------------------ catalogue
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_org(p_slug text) RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT o.id FROM salonos.organizations o WHERE o.slug = p_slug AND o.status = 'active'
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_branches(p_org uuid)
        RETURNS TABLE (id uuid, name text, city text, address text, timezone text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT b.id, b.name::text, b.city::text, b.address::text, b.timezone::text
              FROM salonos.branches b
             WHERE b.organization_id = p_org AND {PRIV}.public_branch_ready(p_org, b.id)
             ORDER BY b.name
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_services(p_org uuid, p_branch uuid)
        RETURNS TABLE (service_id uuid, name text, description text, buffer_minutes integer, service_minutes integer,
                       variant_id uuid, variant_label text, variant_minutes integer, price numeric,
                       is_starting_price boolean)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT s.id, s.name::text, s.description::text, s.buffer_minutes, s.duration_minutes,
                   v.id, v.label::text, v.duration_minutes, v.regular_price, v.is_starting_price
              FROM salonos.services s
              LEFT JOIN salonos.service_variants v
                     ON v.service_id = s.id AND v.organization_id = s.organization_id AND v.status = 'active'
             WHERE {PRIV}.public_branch_ready(p_org, p_branch) AND s.organization_id = p_org AND s.status = 'active'
               AND coalesce(v.duration_minutes, s.duration_minutes) IS NOT NULL
             ORDER BY s.name, v.sort_order
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_stylists(p_org uuid, p_branch uuid) RETURNS TABLE (id uuid, name text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT s.id, coalesce(nullif(s.display_name, ''), split_part(s.full_name, ' ', 1))::text
              FROM salonos.staff_members s
              JOIN salonos.staff_branch_assignments a ON a.staff_id = s.id AND a.organization_id = s.organization_id
             WHERE {PRIV}.public_branch_ready(p_org, p_branch) AND s.organization_id = p_org AND s.status = 'active'
               AND a.branch_id = p_branch AND a.status = 'active'
               AND EXISTS (SELECT 1 FROM salonos.staff_schedules sc
                            WHERE sc.organization_id = p_org AND sc.staff_id = s.id
                              AND sc.branch_id = p_branch AND sc.status = 'active')
             ORDER BY 2
        $$
    """)

    # ------------------------------------------------------------------ availability facts (no names, no customers)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_schedule_rows(p_org uuid, p_staff uuid, p_branch uuid)
        RETURNS TABLE (schedule_id uuid, weekday smallint, start_time time, end_time time, effective_from date,
                       effective_to date)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT s.id, s.weekday, s.start_time, s.end_time, s.effective_from, s.effective_to
              FROM salonos.staff_schedules s
             WHERE {PRIV}.public_branch_ready(p_org, p_branch) AND s.organization_id = p_org
               AND s.staff_id = p_staff AND s.branch_id = p_branch AND s.status = 'active'
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_schedule_breaks(p_org uuid, p_staff uuid, p_branch uuid)
        RETURNS TABLE (schedule_id uuid, start_time time, end_time time)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT b.schedule_id, b.start_time, b.end_time
              FROM salonos.staff_schedule_breaks b
              JOIN salonos.staff_schedules s ON s.id = b.schedule_id
             WHERE {PRIV}.public_branch_ready(p_org, p_branch) AND s.organization_id = p_org
               AND s.staff_id = p_staff AND s.branch_id = p_branch AND s.status = 'active' AND b.is_active
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_schedule_overrides(p_org uuid, p_staff uuid, p_branch uuid, p_from date,
                                                        p_to date)
        RETURNS TABLE (on_date date, kind varchar, start_time time, end_time time)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT o.on_date, o.kind, o.start_time, o.end_time
              FROM salonos.staff_schedule_overrides o
             WHERE {PRIV}.public_branch_ready(p_org, p_branch) AND o.organization_id = p_org
               AND o.staff_id = p_staff AND o.branch_id = p_branch AND o.status = 'active'
               AND o.on_date BETWEEN p_from AND p_to
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_leave_spans(p_org uuid, p_staff uuid, p_from date, p_to date)
        RETURNS TABLE (start_date date, end_date date)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT l.start_date, l.end_date FROM salonos.leave_requests l
             WHERE l.organization_id = p_org AND l.staff_id = p_staff AND l.status = 'APPROVED'
               AND l.start_date <= p_to AND l.end_date >= p_from
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_busy_intervals(p_org uuid, p_staff uuid, p_from timestamptz, p_to timestamptz)
        RETURNS TABLE (starts_at timestamptz, ends_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT a.starts_at, a.ends_at FROM salonos.appointments a
             WHERE a.organization_id = p_org AND a.staff_id = p_staff
               AND a.status NOT IN ('CANCELLED', 'NO_SHOW', 'REJECTED', 'EXPIRED')
               AND NOT (a.status = 'PENDING' AND a.expires_at IS NOT NULL AND a.expires_at <= now())
               AND a.starts_at < p_to AND a.starts_at >= p_from
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_branch_hours(p_org uuid, p_branch uuid)
        RETURNS TABLE (weekday smallint, is_open boolean, opens_at time, closes_at time)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT h.weekday, h.is_open, h.opens_at, h.closes_at FROM salonos.branch_business_hours h
             WHERE h.organization_id = p_org AND h.branch_id = p_branch
               AND {PRIV}.public_branch_ready(p_org, p_branch)
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_branch_closures(p_org uuid, p_branch uuid, p_from date, p_to date)
        RETURNS TABLE (starts_on date, ends_on date, kind text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT c.starts_on, c.ends_on, c.kind FROM salonos.branch_closures c
             WHERE c.organization_id = p_org AND c.branch_id = p_branch AND c.status = 'active'
               AND c.starts_on <= p_to AND c.ends_on >= p_from AND {PRIV}.public_branch_ready(p_org, p_branch)
        $$
    """)

    # ------------------------------------------------------------------ OTP (issue / check)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_otp_issue(p_phone text, p_code_hash text, p_ip_key text,
                                               p_cooldown_seconds integer, p_phone_limit integer, p_ip_limit integer)
        RETURNS TABLE (status text, challenge_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        #variable_conflict use_column
        DECLARE v_id uuid;
        BEGIN
            IF p_phone !~ '^\\+[1-9][0-9]{{7,14}}$' THEN
                RETURN QUERY SELECT 'invalid'::text, NULL::uuid; RETURN;
            END IF;
            PERFORM pg_advisory_xact_lock(hashtextextended('otp-issue:' || p_phone, 0));
            DELETE FROM salonos.public_rate_events WHERE at < now() - interval '1 day';
            IF EXISTS (SELECT 1 FROM salonos.public_rate_events
                        WHERE bucket = 'otp_phone' AND key = p_phone
                          AND at > now() - make_interval(secs => p_cooldown_seconds)) THEN
                RETURN QUERY SELECT 'cooldown'::text, NULL::uuid; RETURN;
            END IF;
            IF (SELECT count(*) FROM salonos.public_rate_events
                 WHERE bucket = 'otp_phone' AND key = p_phone AND at > now() - interval '1 hour') >= p_phone_limit
               OR (p_ip_key IS NOT NULL AND (SELECT count(*) FROM salonos.public_rate_events
                 WHERE bucket = 'otp_ip' AND key = p_ip_key AND at > now() - interval '1 hour') >= p_ip_limit) THEN
                RETURN QUERY SELECT 'limited'::text, NULL::uuid; RETURN;
            END IF;
            INSERT INTO salonos.public_rate_events (bucket, key) VALUES ('otp_phone', p_phone);
            IF p_ip_key IS NOT NULL THEN
                INSERT INTO salonos.public_rate_events (bucket, key) VALUES ('otp_ip', p_ip_key);
            END IF;
            -- a resend replaces the earlier code
            UPDATE salonos.otp_challenges SET expires_at = now()
             WHERE phone_e164 = p_phone AND verified_at IS NULL AND expires_at > now();
            INSERT INTO salonos.otp_challenges (phone_e164, code_hash, ip_key, expires_at)
            VALUES (p_phone, p_code_hash, p_ip_key, now() + interval '5 minutes') RETURNING id INTO v_id;
            RETURN QUERY SELECT 'ok'::text, v_id;
        END $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_otp_check(p_challenge uuid, p_phone text, p_code_hash text, p_ip_key text,
                                               p_ip_limit integer)
        RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_ch salonos.otp_challenges%ROWTYPE;
        BEGIN
            IF p_ip_key IS NOT NULL THEN
                IF (SELECT count(*) FROM salonos.public_rate_events
                     WHERE bucket = 'otp_check_ip' AND key = p_ip_key AND at > now() - interval '1 hour') >= p_ip_limit THEN
                    RETURN 'limited';
                END IF;
                INSERT INTO salonos.public_rate_events (bucket, key) VALUES ('otp_check_ip', p_ip_key);
            END IF;
            SELECT * INTO v_ch FROM salonos.otp_challenges WHERE id = p_challenge FOR UPDATE;
            IF NOT FOUND OR v_ch.phone_e164 <> p_phone OR v_ch.verified_at IS NOT NULL OR v_ch.consumed_at IS NOT NULL THEN
                RETURN 'invalid';
            END IF;
            IF v_ch.expires_at <= now() THEN RETURN 'expired'; END IF;
            IF v_ch.attempts >= 5 THEN RETURN 'locked'; END IF;
            UPDATE salonos.otp_challenges SET attempts = attempts + 1 WHERE id = p_challenge;
            IF v_ch.code_hash = p_code_hash THEN
                UPDATE salonos.otp_challenges SET verified_at = now() WHERE id = p_challenge;
                RETURN 'ok';
            END IF;
            IF v_ch.attempts + 1 >= 5 THEN RETURN 'locked'; END IF;
            RETURN 'invalid';
        END $$
    """)

    # ------------------------------------------------------------------ the booking request
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_book(p_org uuid, p_branch uuid, p_appointment uuid, p_challenge uuid,
                                          p_phone text, p_name text, p_staff uuid[], p_requested uuid,
                                          p_starts timestamptz, p_ends timestamptz, p_lines jsonb, p_note text,
                                          p_expires timestamptz, p_manage_token text)
        RETURNS TABLE (status text, appointment_id uuid, staff_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        #variable_conflict use_column
        DECLARE
            v_ch salonos.otp_challenges%ROWTYPE;
            v_customer uuid; v_count integer; v_staff uuid; v_done boolean := false; v_line jsonb; v_index integer := 0;
        BEGIN
            SELECT * INTO v_ch FROM salonos.otp_challenges WHERE id = p_challenge FOR UPDATE;
            IF NOT FOUND OR v_ch.phone_e164 <> p_phone OR v_ch.verified_at IS NULL OR v_ch.consumed_at IS NOT NULL
               OR v_ch.verified_at < now() - interval '15 minutes' THEN
                RETURN QUERY SELECT 'not_verified'::text, NULL::uuid, NULL::uuid; RETURN;
            END IF;
            IF NOT {PRIV}.public_branch_ready(p_org, p_branch) THEN
                RETURN QUERY SELECT 'branch_unavailable'::text, NULL::uuid, NULL::uuid; RETURN;
            END IF;
            IF p_starts < now() + interval '1 hour' OR p_starts > now() + interval '30 days'
               OR p_ends <= p_starts OR p_expires IS NULL THEN
                RETURN QUERY SELECT 'slot_unavailable'::text, NULL::uuid, NULL::uuid; RETURN;
            END IF;
            -- one customer per phone number; several existing records with the number are flagged, never merged
            PERFORM pg_advisory_xact_lock(hashtextextended('customer-phone:' || p_org::text || p_phone, 0));
            SELECT count(*), (array_agg(c.id ORDER BY c.created_at, c.id) FILTER (WHERE c.status = 'active'))[1]
              INTO v_count, v_customer
              FROM salonos.customers c
             WHERE c.organization_id = p_org AND c.phone_e164 = p_phone;
            IF v_customer IS NULL THEN
                -- nobody active holds the number (an archived record may): create one; the trigger flags the duplicates
                INSERT INTO salonos.customers (organization_id, full_name, phone, status)
                VALUES (p_org, left(p_name, 200), p_phone, 'active') RETURNING id INTO v_customer;
            ELSIF v_count > 1 THEN
                UPDATE salonos.customers SET identity_conflict = true
                 WHERE organization_id = p_org AND phone_e164 = p_phone;
            END IF;
            INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id)
            VALUES (v_customer, p_branch, p_org) ON CONFLICT DO NOTHING;
            FOREACH v_staff IN ARRAY p_staff LOOP
                BEGIN
                    INSERT INTO salonos.appointments
                        (id, organization_id, branch_id, customer_id, staff_id, requested_staff_id, source, status,
                         starts_at, ends_at, customer_note, expires_at)
                    VALUES (p_appointment, p_org, p_branch, v_customer, v_staff, p_requested, 'customer', 'PENDING',
                            p_starts, p_ends, p_note, p_expires);
                    v_done := true;
                    EXIT;
                EXCEPTION WHEN exclusion_violation THEN
                    CONTINUE;  -- that stylist was taken meanwhile: try the next one
                END;
            END LOOP;
            IF NOT v_done THEN
                -- rolls back the customer row created above; the verification stays usable for another slot
                RAISE EXCEPTION 'slot_taken' USING ERRCODE = '23P01';
            END IF;
            FOR v_line IN SELECT * FROM jsonb_array_elements(p_lines) LOOP
                IF NOT EXISTS (SELECT 1 FROM salonos.services s
                                WHERE s.id = (v_line->>'service_id')::uuid AND s.organization_id = p_org
                                  AND s.status = 'active') THEN
                    RAISE EXCEPTION 'invalid_service' USING ERRCODE = '22023';
                END IF;
                INSERT INTO salonos.appointment_services
                    (organization_id, appointment_id, service_id, variant_id, duration_minutes, buffer_minutes, sort_order)
                VALUES (p_org, p_appointment, (v_line->>'service_id')::uuid, nullif(v_line->>'variant_id', '')::uuid,
                        (v_line->>'duration_minutes')::integer, coalesce((v_line->>'buffer_minutes')::integer, 0), v_index);
                v_index := v_index + 1;
            END LOOP;
            INSERT INTO salonos.appointment_status_history
                (organization_id, branch_id, appointment_id, event_type, to_status, reason)
            VALUES (p_org, p_branch, p_appointment, 'created', 'PENDING', 'online request');
            INSERT INTO salonos.notification_outbox (organization_id, appointment_id, kind, recipient_phone, payload)
            VALUES (p_org, p_appointment, 'booking_requested', p_phone,
                    jsonb_build_object('starts_at', p_starts, 'manage_token', p_manage_token));
            PERFORM {PRIV}.public_notify_confirmers(p_org, p_branch, p_appointment, 'booking_requested',
                                                    'New booking request', 'Requested for ' || p_starts::text);
            UPDATE salonos.otp_challenges SET consumed_at = now() WHERE id = p_challenge;
            RETURN QUERY SELECT 'ok'::text, p_appointment, v_staff;
        END $$
    """)

    # ------------------------------------------------------------------ the manage link: view / cancel / ask for a change
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_booking_view(p_appointment uuid)
        RETURNS TABLE (id uuid, status text, starts_at timestamptz, ends_at timestamptz, expires_at timestamptz,
                       branch_name text, timezone text, stylist_name text, services text[], can_cancel boolean)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT a.id, a.status::text, a.starts_at, a.ends_at, a.expires_at, b.name::text, b.timezone::text,
                   coalesce(nullif(s.display_name, ''), split_part(s.full_name, ' ', 1))::text,
                   ARRAY(SELECT sv.name::text FROM salonos.appointment_services x
                           JOIN salonos.services sv ON sv.id = x.service_id
                          WHERE x.appointment_id = a.id ORDER BY x.sort_order),
                   a.status IN ('PENDING', 'CONFIRMED') AND a.starts_at > now()
              FROM salonos.appointments a
              JOIN salonos.branches b ON b.id = a.branch_id
              LEFT JOIN salonos.staff_members s ON s.id = a.staff_id
             WHERE a.id = p_appointment AND a.source = 'customer'
        $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_booking_cancel(p_appointment uuid, p_reason text) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_a salonos.appointments%ROWTYPE; v_phone text;
        BEGIN
            SELECT * INTO v_a FROM salonos.appointments WHERE id = p_appointment AND source = 'customer' FOR UPDATE;
            IF NOT FOUND THEN RETURN 'not_found'; END IF;
            IF v_a.status NOT IN ('PENDING', 'CONFIRMED') OR v_a.starts_at <= now() THEN RETURN 'not_allowed'; END IF;
            UPDATE salonos.appointments SET status = 'CANCELLED', cancelled_reason = coalesce(p_reason, 'Cancelled by the customer')
             WHERE id = p_appointment;
            INSERT INTO salonos.appointment_status_history
                (organization_id, branch_id, appointment_id, event_type, from_status, to_status, reason)
            VALUES (v_a.organization_id, v_a.branch_id, v_a.id, 'status_changed', v_a.status, 'CANCELLED',
                    'Cancelled by the customer');
            SELECT c.phone_e164 INTO v_phone FROM salonos.customers c WHERE c.id = v_a.customer_id;
            IF v_phone IS NOT NULL THEN
                INSERT INTO salonos.notification_outbox (organization_id, appointment_id, kind, recipient_phone, payload)
                VALUES (v_a.organization_id, v_a.id, 'booking_cancelled', v_phone,
                        jsonb_build_object('starts_at', v_a.starts_at));
            END IF;
            PERFORM {PRIV}.public_notify_confirmers(v_a.organization_id, v_a.branch_id, v_a.id,
                                                    'appointment_cancelled', 'Customer cancelled a booking', NULL);
            RETURN 'ok';
        END $$
    """)
    _definer(f"""
        CREATE FUNCTION {PRIV}.public_booking_change_request(p_appointment uuid, p_message text,
                                                            p_preferred timestamptz) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_a salonos.appointments%ROWTYPE; v_detail text;
        BEGIN
            SELECT * INTO v_a FROM salonos.appointments WHERE id = p_appointment AND source = 'customer' FOR UPDATE;
            IF NOT FOUND THEN RETURN 'not_found'; END IF;
            IF v_a.status NOT IN ('PENDING', 'CONFIRMED') OR v_a.starts_at <= now() THEN RETURN 'not_allowed'; END IF;
            v_detail := left(p_message, 1000);
            IF p_preferred IS NOT NULL THEN v_detail := v_detail || ' (preferred: ' || p_preferred::text || ')'; END IF;
            INSERT INTO salonos.appointment_status_history
                (organization_id, branch_id, appointment_id, event_type, reason)
            VALUES (v_a.organization_id, v_a.branch_id, v_a.id, 'change_requested', 'reschedule: ' || v_detail);
            PERFORM {PRIV}.public_notify_confirmers(v_a.organization_id, v_a.branch_id, v_a.id, 'change_requested',
                                                    'Customer asks to reschedule', v_detail);
            RETURN 'ok';
        END $$
    """)
    for signature in PUBLIC_FUNCTIONS:
        _lock_down(signature, public=True)

    # ------------------------------------------------------------------ expiry (a job, never the anonymous role)
    _x(f"""
        CREATE FUNCTION {PRIV}.expire_pending_bookings(p_now timestamptz) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_a salonos.appointments%ROWTYPE; v_phone text; v_total integer := 0;
        BEGIN
            FOR v_a IN SELECT * FROM salonos.appointments
                        WHERE status = 'PENDING' AND expires_at IS NOT NULL AND expires_at <= p_now
                        ORDER BY expires_at FOR UPDATE SKIP LOCKED LOOP
                UPDATE salonos.appointments SET status = 'EXPIRED', cancelled_reason = 'The request was not answered in time'
                 WHERE id = v_a.id;
                INSERT INTO salonos.appointment_status_history
                    (organization_id, branch_id, appointment_id, event_type, from_status, to_status, reason)
                VALUES (v_a.organization_id, v_a.branch_id, v_a.id, 'status_changed', 'PENDING', 'EXPIRED',
                        'The request was not answered in time');
                SELECT c.phone_e164 INTO v_phone FROM salonos.customers c WHERE c.id = v_a.customer_id;
                IF v_phone IS NOT NULL THEN
                    INSERT INTO salonos.notification_outbox (organization_id, appointment_id, kind, recipient_phone, payload)
                    VALUES (v_a.organization_id, v_a.id, 'booking_expired', v_phone,
                            jsonb_build_object('starts_at', v_a.starts_at));
                END IF;
                PERFORM {PRIV}.public_notify_confirmers(v_a.organization_id, v_a.branch_id, v_a.id, 'booking_expired',
                                                        'A booking request expired', NULL);
                v_total := v_total + 1;
            END LOOP;
            RETURN v_total;
        END $$
    """)
    _lock_down("expire_pending_bookings(timestamptz)", public=False)


def downgrade() -> None:
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.expire_pending_bookings(timestamptz)")
    for signature in reversed(PUBLIC_FUNCTIONS):
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{signature}")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.public_notify_confirmers(uuid, uuid, uuid, text, text, text)")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.public_branch_ready(uuid, uuid)")
    for table in NEW_TABLES:
        _x(f"DROP TABLE IF EXISTS salonos.{table}")
    _x("DROP TRIGGER IF EXISTS trg_customers_flag_identity_conflict ON salonos.customers")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.customers_flag_identity_conflict()")
    _x("DROP TRIGGER IF EXISTS trg_customers_phone_e164 ON salonos.customers")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.customers_set_phone_e164()")
    _x("DROP INDEX IF EXISTS salonos.ix_customers_org_phone_e164")
    _x("ALTER TABLE salonos.customers DROP CONSTRAINT IF EXISTS ck_customers_phone_e164")
    _x("ALTER TABLE salonos.customers DROP COLUMN IF EXISTS identity_conflict")
    _x("ALTER TABLE salonos.customers DROP COLUMN IF EXISTS phone_e164")
    _x(f"REVOKE USAGE ON SCHEMA {PRIV} FROM {PUBLIC_ROLE}")
    # the role itself is left in place (it owns nothing; dropping a role is an owner decision on a shared server)
