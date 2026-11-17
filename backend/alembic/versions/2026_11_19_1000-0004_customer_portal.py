"""Phase 5: customer portal (account linking, consent records, privacy requests, portal settings).

Revision ID: 0004_customer_portal
Revises: 0003_scheduling_workforce
Create Date: 2026-11-19

Design notes (see docs/architecture/PHASE5_DESIGN.md):
  * Additive. The only change to an existing object is CREATE OR REPLACE of salonos_private.can_check_availability
    (adds `appointment.request`, so the customer-facing availability code can read time ranges); downgrade restores
    the previous body. Migrations 0001-0003 are untouched.
  * Nothing business-specific is seeded: no consent texts, no retention periods, no portal settings rows, no
    self-registration (disabled until an owner enables it), no slot length.
  * Customers never write link requests, memberships or other customers' rows directly. Those steps go through
    narrow SECURITY DEFINER functions that re-check the caller.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_customer_portal"
down_revision: str | None = "0003_scheduling_workforce"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"

NEW_PERMISSIONS = [
    ("privacy.request", "Submit own privacy requests and record own consent (customers)"),
    ("privacy.read", "View privacy requests and consent records of customers"),
    ("privacy.manage", "Publish consent policies and review privacy requests"),
    ("customer.link", "Review requests to link a customer record to a login"),
]
ROLE_GRANTS = {
    "owner": ["privacy.read", "privacy.manage", "customer.link"],
    "branch_manager": ["customer.link"],
    "receptionist": ["customer.link"],
    "customer": ["privacy.request"],
}

TABLES = [
    "organization_portal_settings",
    "customer_link_requests",
    "customer_link_candidates",
    "consent_versions",
    "customer_consents",
    "privacy_requests",
    "privacy_request_events",
]
UPDATE_COLUMNS = {
    "organization_portal_settings": "self_registration_enabled, slot_minutes, updated_by",
    "consent_versions": "status, published_at, published_by",
    "privacy_requests": "status, decision_note, decided_by, decided_at",
}
TIMESTAMPED = ["organization_portal_settings", "customer_link_requests", "privacy_requests"]


def _x(sql: str) -> None:
    op.execute(sql)


def _org_fk(table: str) -> str:
    return (
        f"CONSTRAINT fk_{table}_organization_id_organizations FOREIGN KEY (organization_id) "
        "REFERENCES salonos.organizations (id) ON DELETE RESTRICT"
    )


def _fk(table: str, column: str, parent: str) -> str:
    return (
        f"CONSTRAINT fk_{table}_org_{column}_{parent} FOREIGN KEY (organization_id, {column}) "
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
        CREATE TABLE salonos.organization_portal_settings (
            organization_id uuid NOT NULL,
            self_registration_enabled boolean NOT NULL DEFAULT false,
            slot_minutes integer,
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_organization_portal_settings PRIMARY KEY (organization_id),
            {_org_fk("organization_portal_settings")},
            {_profile_fk("organization_portal_settings", "updated_by")},
            CONSTRAINT ck_organization_portal_settings_slot CHECK (slot_minutes IS NULL OR slot_minutes BETWEEN 5 AND 240)
        )
    """)

    _x(f"""
        CREATE TABLE salonos.customer_link_requests (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            profile_id uuid NOT NULL,
            status varchar(12) NOT NULL DEFAULT 'pending',
            requester_name varchar(200),
            requester_email varchar(320),
            candidate_count integer NOT NULL DEFAULT 0,
            customer_id uuid,
            decided_by uuid,
            decided_at timestamptz,
            decision_note text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_customer_link_requests PRIMARY KEY (id),
            CONSTRAINT uq_customer_link_requests_org_id UNIQUE (organization_id, id),
            {_org_fk("customer_link_requests")},
            {_profile_fk("customer_link_requests", "profile_id")},
            {_profile_fk("customer_link_requests", "decided_by")},
            {_fk("customer_link_requests", "customer_id", "customers")},
            CONSTRAINT ck_customer_link_requests_status CHECK (status IN ('pending','approved','rejected')),
            CONSTRAINT ck_customer_link_requests_decision CHECK (
                (status = 'pending' AND decided_by IS NULL AND decided_at IS NULL)
             OR (status <> 'pending' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)),
            CONSTRAINT ck_customer_link_requests_approved CHECK ((status = 'approved') = (customer_id IS NOT NULL)),
            CONSTRAINT ck_customer_link_requests_not_self CHECK (decided_by IS NULL OR decided_by <> profile_id)
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_customer_link_requests_pending ON salonos.customer_link_requests
          (organization_id, profile_id) WHERE status = 'pending'""")
    _x("CREATE INDEX ix_customer_link_requests_profile ON salonos.customer_link_requests (profile_id)")

    _x(f"""
        CREATE TABLE salonos.customer_link_candidates (
            organization_id uuid NOT NULL,
            request_id uuid NOT NULL,
            customer_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_customer_link_candidates PRIMARY KEY (request_id, customer_id),
            {_org_fk("customer_link_candidates")},
            {_fk("customer_link_candidates", "request_id", "customer_link_requests")},
            {_fk("customer_link_candidates", "customer_id", "customers")}
        )
    """)

    _x(f"""
        CREATE TABLE salonos.consent_versions (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            purpose varchar(60) NOT NULL,
            version integer NOT NULL,
            title varchar(200) NOT NULL,
            body text NOT NULL,
            status varchar(12) NOT NULL DEFAULT 'draft',
            published_at timestamptz,
            published_by uuid,
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_consent_versions PRIMARY KEY (id),
            CONSTRAINT uq_consent_versions_org_id UNIQUE (organization_id, id),
            CONSTRAINT uq_consent_versions_version UNIQUE (organization_id, purpose, version),
            {_org_fk("consent_versions")},
            {_profile_fk("consent_versions", "published_by")},
            {_profile_fk("consent_versions", "created_by")},
            CONSTRAINT ck_consent_versions_status CHECK (status IN ('draft','published','retired')),
            CONSTRAINT ck_consent_versions_version CHECK (version >= 1),
            CONSTRAINT ck_consent_versions_published CHECK (status = 'draft' OR published_at IS NOT NULL),
            CONSTRAINT ck_consent_versions_purpose CHECK (purpose ~ '^[a-z][a-z0-9_]{{1,58}}$')
        )
    """)

    _x(f"""
        CREATE TABLE salonos.customer_consents (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            customer_id uuid NOT NULL,
            version_id uuid NOT NULL,
            decision varchar(10) NOT NULL,
            source varchar(10) NOT NULL,
            recorded_by uuid NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_customer_consents PRIMARY KEY (id),
            {_org_fk("customer_consents")},
            {_fk("customer_consents", "customer_id", "customers")},
            {_fk("customer_consents", "version_id", "consent_versions")},
            {_profile_fk("customer_consents", "recorded_by")},
            CONSTRAINT ck_customer_consents_decision CHECK (decision IN ('granted','withdrawn')),
            CONSTRAINT ck_customer_consents_source CHECK (source IN ('portal','staff'))
        )
    """)
    _x("CREATE INDEX ix_customer_consents_customer ON salonos.customer_consents (organization_id, customer_id, recorded_at)")

    _x(f"""
        CREATE TABLE salonos.privacy_requests (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            customer_id uuid NOT NULL,
            kind varchar(10) NOT NULL,
            status varchar(12) NOT NULL DEFAULT 'submitted',
            customer_note text,
            decision_note text,
            decided_by uuid,
            decided_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_privacy_requests PRIMARY KEY (id),
            CONSTRAINT uq_privacy_requests_org_id UNIQUE (organization_id, id),
            {_org_fk("privacy_requests")},
            {_fk("privacy_requests", "customer_id", "customers")},
            {_profile_fk("privacy_requests", "decided_by")},
            CONSTRAINT ck_privacy_requests_kind CHECK (kind IN ('access','deletion')),
            CONSTRAINT ck_privacy_requests_status CHECK (status IN
                ('submitted','in_review','approved','rejected','fulfilled','cancelled'))
        )
    """)
    _x("""CREATE UNIQUE INDEX ux_privacy_requests_open ON salonos.privacy_requests (organization_id, customer_id, kind)
          WHERE status IN ('submitted','in_review','approved')""")
    _x("CREATE INDEX ix_privacy_requests_customer ON salonos.privacy_requests (organization_id, customer_id)")

    _x(f"""
        CREATE TABLE salonos.privacy_request_events (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            request_id uuid NOT NULL,
            from_status varchar(12),
            to_status varchar(12) NOT NULL,
            note text,
            actor uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_privacy_request_events PRIMARY KEY (id),
            {_org_fk("privacy_request_events")},
            {_fk("privacy_request_events", "request_id", "privacy_requests")},
            {_profile_fk("privacy_request_events", "actor")}
        )
    """)
    _x("CREATE INDEX ix_privacy_request_events_request ON salonos.privacy_request_events (organization_id, request_id, created_at)")
    # A request never revisits a status, so each status is recorded at most once.
    _x("CREATE UNIQUE INDEX ux_privacy_request_events_once ON salonos.privacy_request_events (request_id, to_status)")

    for table in TIMESTAMPED:
        _x(f"""CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON salonos.{table}
               FOR EACH ROW EXECUTE FUNCTION {PRIV}.set_updated_at()""")

    # ------------------------------------------------------------------ guards
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_privacy_request() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
                   (OLD.status = 'submitted' AND NEW.status IN ('in_review','rejected','cancelled'))
                OR (OLD.status = 'in_review' AND NEW.status IN ('approved','rejected'))
                OR (OLD.status = 'approved' AND NEW.status = 'fulfilled')) THEN
                RAISE EXCEPTION 'privacy request cannot change from % to %', OLD.status, NEW.status USING ERRCODE = '23514';
            END IF;
            IF salonos_private.auth_user_id() IS NOT NULL
               AND NOT salonos_private.has_permission(NEW.organization_id, NULL, 'privacy.manage') THEN
                -- the customer may only withdraw their own request
                IF NEW.status <> 'cancelled' OR NEW.decision_note IS DISTINCT FROM OLD.decision_note
                   OR NEW.decided_by IS DISTINCT FROM OLD.decided_by OR NEW.decided_at IS DISTINCT FROM OLD.decided_at THEN
                    RAISE EXCEPTION 'only a privacy reviewer may change this request' USING ERRCODE = '42501';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_privacy_requests_guard BEFORE UPDATE ON salonos.privacy_requests
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_privacy_request()""")
    _x(f"""
        CREATE FUNCTION {PRIV}.guard_consent_version() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
                   (OLD.status = 'draft' AND NEW.status = 'published')
                OR (OLD.status = 'published' AND NEW.status = 'retired')) THEN
                RAISE EXCEPTION 'consent version cannot change from % to %', OLD.status, NEW.status USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_consent_versions_guard BEFORE UPDATE ON salonos.consent_versions
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_consent_version()""")

    # ------------------------------------------------------------------ definer functions
    # Availability for customers: the server reads only time ranges / schedule rows, never customer data.
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.can_check_availability(p_org uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT salonos_private.has_permission_anywhere(p_org, 'appointment.create')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.update')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.confirm')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.assign')
                OR salonos_private.has_permission_anywhere(p_org, 'schedule.read')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.request')
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.portal_schedule_rows(p_org uuid, p_staff uuid, p_branch uuid)
        RETURNS TABLE (schedule_id uuid, weekday smallint, start_time time, end_time time, effective_from date, effective_to date)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT s.id, s.weekday, s.start_time, s.end_time, s.effective_from, s.effective_to
            FROM salonos.staff_schedules s
            WHERE salonos_private.can_check_availability(p_org) AND s.organization_id = p_org
              AND s.staff_id = p_staff AND s.branch_id = p_branch AND s.status = 'active'
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.portal_schedule_breaks(p_org uuid, p_staff uuid, p_branch uuid)
        RETURNS TABLE (schedule_id uuid, start_time time, end_time time)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT b.schedule_id, b.start_time, b.end_time
            FROM salonos.staff_schedule_breaks b
            JOIN salonos.staff_schedules s ON s.id = b.schedule_id
            WHERE salonos_private.can_check_availability(p_org) AND s.organization_id = p_org
              AND s.staff_id = p_staff AND s.branch_id = p_branch AND s.status = 'active' AND b.is_active
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.portal_schedule_overrides(p_org uuid, p_staff uuid, p_branch uuid, p_from date, p_to date)
        RETURNS TABLE (on_date date, kind varchar, start_time time, end_time time)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT o.on_date, o.kind, o.start_time, o.end_time
            FROM salonos.staff_schedule_overrides o
            WHERE salonos_private.can_check_availability(p_org) AND o.organization_id = p_org
              AND o.staff_id = p_staff AND o.branch_id = p_branch AND o.status = 'active'
              AND o.on_date BETWEEN p_from AND p_to
        $$
    """)

    # Self-registration: only when an owner switched it on for this organization.
    _x(f"""
        CREATE FUNCTION {PRIV}.portal_enroll(p_slug text) RETURNS uuid
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_profile uuid := salonos_private.current_profile_id(); v_org uuid;
        BEGIN
            IF v_profile IS NULL THEN RETURN NULL; END IF;
            SELECT o.id INTO v_org FROM salonos.organizations o
            JOIN salonos.organization_portal_settings s ON s.organization_id = o.id
            WHERE o.slug = p_slug AND o.status = 'active' AND s.self_registration_enabled;
            IF v_org IS NULL THEN RETURN NULL; END IF;
            IF NOT EXISTS (SELECT 1 FROM salonos.memberships m WHERE m.organization_id = v_org AND m.user_id = v_profile) THEN
                INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id)
                SELECT v_org, NULL, v_profile, r.id FROM salonos.roles r WHERE r.key = 'customer';
            END IF;
            RETURN v_org;
        END $$
    """)

    # Open (or return) the pending link request for the caller. Candidates are UNLINKED customer records whose
    # e-mail equals the caller's account e-mail; only staff can see them and only staff can approve.
    _x(f"""
        CREATE FUNCTION {PRIV}.portal_open_link_request(p_org uuid)
        RETURNS TABLE (request_id uuid, candidate_count integer)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_profile uuid := salonos_private.current_profile_id(); v_email text; v_req uuid; v_count integer;
        BEGIN
            IF v_profile IS NULL OR NOT salonos_private.has_permission_anywhere(p_org, 'appointment.request') THEN
                RETURN;
            END IF;
            SELECT lower(btrim(up.email)) INTO v_email FROM salonos.user_profiles up WHERE up.id = v_profile;
            IF v_email IS NULL OR v_email = '' THEN RETURN QUERY SELECT NULL::uuid, 0; RETURN; END IF;
            SELECT r.id, r.candidate_count INTO v_req, v_count FROM salonos.customer_link_requests r
            WHERE r.organization_id = p_org AND r.profile_id = v_profile AND r.status = 'pending';
            IF v_req IS NOT NULL THEN RETURN QUERY SELECT v_req, v_count; RETURN; END IF;
            SELECT count(*) INTO v_count FROM salonos.customers c
            WHERE c.organization_id = p_org AND c.status = 'active' AND c.user_profile_id IS NULL
              AND lower(btrim(c.email)) = v_email;
            IF v_count = 0 THEN RETURN QUERY SELECT NULL::uuid, 0; RETURN; END IF;
            INSERT INTO salonos.customer_link_requests (organization_id, profile_id, candidate_count, requester_name, requester_email)
            SELECT p_org, v_profile, v_count, up.full_name, up.email FROM salonos.user_profiles up WHERE up.id = v_profile
            RETURNING id INTO v_req;
            INSERT INTO salonos.customer_link_candidates (organization_id, request_id, customer_id)
            SELECT p_org, v_req, c.id FROM salonos.customers c
            WHERE c.organization_id = p_org AND c.status = 'active' AND c.user_profile_id IS NULL
              AND lower(btrim(c.email)) = v_email;
            RETURN QUERY SELECT v_req, v_count;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.portal_decide_link(p_request uuid, p_approve boolean, p_customer uuid, p_note text)
        RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v salonos.customer_link_requests%ROWTYPE; v_me uuid := salonos_private.current_profile_id();
        BEGIN
            SELECT * INTO v FROM salonos.customer_link_requests WHERE id = p_request FOR UPDATE;
            IF NOT FOUND OR v_me IS NULL
               OR NOT salonos_private.has_permission_anywhere(v.organization_id, 'customer.link') THEN
                RAISE EXCEPTION 'link request not found' USING ERRCODE = '42501';
            END IF;
            IF v.profile_id = v_me THEN RAISE EXCEPTION 'you cannot decide your own request' USING ERRCODE = '42501'; END IF;
            IF v.status <> 'pending' THEN RAISE EXCEPTION 'request already decided' USING ERRCODE = '23514'; END IF;
            IF p_approve THEN
                IF NOT EXISTS (SELECT 1 FROM salonos.customer_link_candidates k
                               WHERE k.request_id = p_request AND k.customer_id = p_customer) THEN
                    RAISE EXCEPTION 'customer is not a candidate of this request' USING ERRCODE = '23514';
                END IF;
                UPDATE salonos.customers SET user_profile_id = v.profile_id
                WHERE id = p_customer AND organization_id = v.organization_id AND user_profile_id IS NULL;
                IF NOT FOUND THEN RAISE EXCEPTION 'customer is already linked' USING ERRCODE = '23514'; END IF;
                UPDATE salonos.customer_link_requests SET status = 'approved', customer_id = p_customer,
                    decided_by = v_me, decided_at = now(), decision_note = p_note WHERE id = p_request;
            ELSE
                UPDATE salonos.customer_link_requests SET status = 'rejected',
                    decided_by = v_me, decided_at = now(), decision_note = p_note WHERE id = p_request;
            END IF;
        END $$
    """)

    # A customer edits only their own record's name and phone.
    _x(f"""
        CREATE FUNCTION {PRIV}.portal_update_profile(p_org uuid, p_full_name text, p_phone text) RETURNS uuid
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE v_id uuid;
        BEGIN
            UPDATE salonos.customers SET full_name = p_full_name, phone = p_phone
            WHERE organization_id = p_org AND status = 'active'
              AND user_profile_id = salonos_private.current_profile_id()
            RETURNING id INTO v_id;
            RETURN v_id;
        END $$
    """)

    # ------------------------------------------------------------------ privileges
    _x(f"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA {PRIV} FROM PUBLIC")
    _x(f"""GRANT EXECUTE ON FUNCTION
            {PRIV}.portal_schedule_rows(uuid, uuid, uuid), {PRIV}.portal_schedule_breaks(uuid, uuid, uuid),
            {PRIV}.portal_schedule_overrides(uuid, uuid, uuid, date, date), {PRIV}.portal_enroll(text),
            {PRIV}.portal_open_link_request(uuid), {PRIV}.portal_decide_link(uuid, boolean, uuid, text),
            {PRIV}.portal_update_profile(uuid, text, text), {PRIV}.can_check_availability(uuid)
        TO {APP_ROLE}""")
    # Earlier phases' helpers must stay executable after the blanket REVOKE above.
    _x(f"""GRANT EXECUTE ON FUNCTION
            {PRIV}.auth_user_id(), {PRIV}.current_profile_id(), {PRIV}.is_org_member(uuid),
            {PRIV}.has_permission(uuid, uuid, text), {PRIV}.can_read_profile(uuid),
            {PRIV}.has_permission_anywhere(uuid, text), {PRIV}.can_access_staff(uuid, uuid, text),
            {PRIV}.branch_belongs_to_org(uuid, uuid), {PRIV}.is_own_staff(uuid, uuid),
            {PRIV}.is_own_customer(uuid, uuid), {PRIV}.staff_serves_customer(uuid, uuid),
            {PRIV}.appointment_perm(uuid, uuid, text), {PRIV}.staff_assigned_to_branch(uuid, uuid, uuid),
            {PRIV}.bookable_staff(uuid, uuid), {PRIV}.staff_public_names(uuid, uuid[]),
            {PRIV}.profiles_with_permission(uuid, uuid, text), {PRIV}.profiles_for_staff_permission(uuid, uuid, text),
            {PRIV}.staff_busy_intervals(uuid, uuid, timestamptz, timestamptz, uuid),
            {PRIV}.approved_leave_spans(uuid, uuid, date, date)
        TO {APP_ROLE}""")
    _x("REVOKE ALL ON ALL TABLES IN SCHEMA salonos FROM PUBLIC")
    # From now on a login is attached to a customer record ONLY by the checked link function (a reviewed request),
    # never by an ordinary column update.
    _x(f"REVOKE UPDATE (user_profile_id) ON salonos.customers FROM {APP_ROLE}")
    read_only = {"customer_link_requests", "customer_link_candidates"}
    for table in TABLES:
        if table in read_only:
            _x(f"GRANT SELECT ON salonos.{table} TO {APP_ROLE}")
        else:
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

    _policy("organization_portal_settings", "select", using=f"{PRIV}.is_org_member(organization_id)")
    _policy("organization_portal_settings", "insert", check=f"{hp}(organization_id, NULL, 'organization.manage')")
    _policy("organization_portal_settings", "update", using=f"{hp}(organization_id, NULL, 'organization.manage')",
            check=f"{hp}(organization_id, NULL, 'organization.manage')")

    _policy("customer_link_requests", "select",
            using=f"profile_id = {PRIV}.current_profile_id() OR {anywhere}(organization_id, 'customer.link')")
    _policy("customer_link_candidates", "select", using=f"{anywhere}(organization_id, 'customer.link')")

    _policy("consent_versions", "select",
            using=f"({PRIV}.is_org_member(organization_id) AND status = 'published') "
                  f"OR {hp}(organization_id, NULL, 'privacy.manage')")
    _policy("consent_versions", "insert",
            check=f"{hp}(organization_id, NULL, 'privacy.manage') AND status = 'draft' "
                  f"AND created_by = {PRIV}.current_profile_id()")
    _policy("consent_versions", "update", using=f"{hp}(organization_id, NULL, 'privacy.manage')",
            check=f"{hp}(organization_id, NULL, 'privacy.manage')")

    _policy("customer_consents", "select",
            using=f"{PRIV}.is_own_customer(organization_id, customer_id) OR {hp}(organization_id, NULL, 'privacy.read')")
    _policy("customer_consents", "insert",
            check=f"recorded_by = {PRIV}.current_profile_id() AND ("
                  f"(source = 'portal' AND {PRIV}.is_own_customer(organization_id, customer_id) "
                  f"AND {anywhere}(organization_id, 'privacy.request')) "
                  f"OR (source = 'staff' AND {hp}(organization_id, NULL, 'privacy.manage'))) "
                  f"AND EXISTS (SELECT 1 FROM salonos.consent_versions v WHERE v.id = version_id AND v.status = 'published')")

    _policy("privacy_requests", "select",
            using=f"{PRIV}.is_own_customer(organization_id, customer_id) OR {hp}(organization_id, NULL, 'privacy.read')")
    _policy("privacy_requests", "insert",
            check=f"status = 'submitted' AND {PRIV}.is_own_customer(organization_id, customer_id) "
                  f"AND {anywhere}(organization_id, 'privacy.request') AND decided_by IS NULL")
    _policy("privacy_requests", "update",
            using=f"{hp}(organization_id, NULL, 'privacy.manage') "
                  f"OR ({PRIV}.is_own_customer(organization_id, customer_id) AND status = 'submitted')",
            check=f"{hp}(organization_id, NULL, 'privacy.manage') "
                  f"OR ({PRIV}.is_own_customer(organization_id, customer_id) AND status = 'cancelled')")
    _policy("privacy_request_events", "select",
            using=f"EXISTS (SELECT 1 FROM salonos.privacy_requests r WHERE r.id = request_id)")
    _policy("privacy_request_events", "insert",
            # An event must describe the request's CURRENT status and be written by someone entitled to cause it:
            # reviewers for any status, the customer only for their own submission / withdrawal. A customer therefore
            # cannot forge an "approved" entry in the trail.
            check=f"actor = {PRIV}.current_profile_id() "
                  f"AND EXISTS (SELECT 1 FROM salonos.privacy_requests r WHERE r.id = request_id AND r.status = to_status "
                  f"AND ({hp}(r.organization_id, NULL, 'privacy.manage') "
                  f"OR ({PRIV}.is_own_customer(r.organization_id, r.customer_id) AND r.status IN ('submitted','cancelled'))))")

    # ------------------------------------------------------------------ permissions and bundles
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
    _x(f"GRANT UPDATE (user_profile_id) ON salonos.customers TO {APP_ROLE}")
    for fn in (
        "guard_privacy_request()",
        "guard_consent_version()",
        "portal_schedule_rows(uuid, uuid, uuid)",
        "portal_schedule_breaks(uuid, uuid, uuid)",
        "portal_schedule_overrides(uuid, uuid, uuid, date, date)",
        "portal_enroll(text)",
        "portal_open_link_request(uuid)",
        "portal_decide_link(uuid, boolean, uuid, text)",
        "portal_update_profile(uuid, text, text)",
    ):
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{fn}")
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.can_check_availability(p_org uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT salonos_private.has_permission_anywhere(p_org, 'appointment.create')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.update')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.confirm')
                OR salonos_private.has_permission_anywhere(p_org, 'appointment.assign')
                OR salonos_private.has_permission_anywhere(p_org, 'schedule.read')
        $$
    """)
