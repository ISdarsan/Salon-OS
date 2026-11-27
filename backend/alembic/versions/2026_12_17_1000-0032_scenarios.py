"""Stage 10 (master section 5): business events, scenario cases (S1 to S5) and their per-agent steps.

* `business_events`: the outbox of facts that may need attention (shelf count below the ledger, a stylist away with bookings,
  a rating of 3 or below, stock short for the coming bookings, a customer at risk of churn). One row per fact (unique key),
  written only by the system. A handler turns an event into a case once; handlers are idempotent.
* `scenario_cases`: one case per event. `findings` are computed by CODE when the case is created, so they exist before any
  model has said a word. People with `agent.read` at the branch read them; a person with `agent.run` starts the case.
* `scenario_steps`: one row per agent the case routes to (only the relevant ones) with its status and timestamps, so
  progress is visible per agent while the worker runs them in the background as the person who started the case.
* `shelf_observations`: what a shelf count says (from the vision pipeline or typed in), the evidence for scenario S1.
* Definer functions queue the messages that approved proposals end in (transactional follow-ups); each checks the
  caller's permission at the record's branch.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0032_scenarios"
down_revision: str | None = "0031_notifications_churn"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x("""
        CREATE TABLE salonos.business_events (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            kind varchar(40) NOT NULL,
            subject_type varchar(30) NOT NULL,
            subject_id uuid NOT NULL,
            payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            dedupe_key varchar(160) NOT NULL,
            status varchar(10) NOT NULL DEFAULT 'pending',
            attempts smallint NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now(),
            handled_at timestamptz,
            CONSTRAINT pk_business_events PRIMARY KEY (id),
            CONSTRAINT uq_business_events_org_id UNIQUE (organization_id, id),
            CONSTRAINT uq_business_events_key UNIQUE (organization_id, dedupe_key),
            CONSTRAINT ck_business_events_status CHECK (status IN ('pending','handled','skipped','failed')),
            CONSTRAINT fk_business_events_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_business_events_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT
        )
    """)
    _x("CREATE INDEX ix_business_events_pending ON salonos.business_events (created_at) WHERE status = 'pending'")
    _x("""
        CREATE TABLE salonos.scenario_cases (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            event_id uuid NOT NULL,
            scenario varchar(2) NOT NULL,
            title varchar(200) NOT NULL,
            status varchar(10) NOT NULL DEFAULT 'open',
            findings jsonb NOT NULL,
            detected_at timestamptz NOT NULL DEFAULT now(),
            started_by uuid,
            started_at timestamptz,
            finished_at timestamptz,
            CONSTRAINT pk_scenario_cases PRIMARY KEY (id),
            CONSTRAINT uq_scenario_cases_org_id UNIQUE (organization_id, id),
            CONSTRAINT uq_scenario_cases_event UNIQUE (event_id),
            CONSTRAINT ck_scenario_cases_scenario CHECK (scenario IN ('S1','S2','S3','S4','S5')),
            CONSTRAINT ck_scenario_cases_status CHECK (status IN ('open','queued','running','ready','failed')),
            CONSTRAINT ck_scenario_cases_started CHECK ((status = 'open') = (started_by IS NULL)),
            CONSTRAINT fk_scenario_cases_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_scenario_cases_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_scenario_cases_org_event_id_business_events FOREIGN KEY (organization_id, event_id)
                REFERENCES salonos.business_events (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_scenario_cases_started_by_user_profiles FOREIGN KEY (started_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x("CREATE INDEX ix_scenario_cases_branch ON salonos.scenario_cases (organization_id, branch_id, status, detected_at)")
    _x("""
        CREATE TABLE salonos.scenario_steps (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            case_id uuid NOT NULL,
            position smallint NOT NULL,
            agent_key varchar(60) NOT NULL,
            reason varchar(300) NOT NULL,
            status varchar(10) NOT NULL DEFAULT 'queued',
            run_id uuid,
            started_at timestamptz,
            finished_at timestamptz,
            error_code varchar(60),
            CONSTRAINT pk_scenario_steps PRIMARY KEY (id),
            CONSTRAINT uq_scenario_steps_position UNIQUE (case_id, position),
            CONSTRAINT ck_scenario_steps_status CHECK (status IN ('queued','running','completed','failed','skipped')),
            CONSTRAINT fk_scenario_steps_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_scenario_steps_org_case_id_scenario_cases FOREIGN KEY (organization_id, case_id)
                REFERENCES salonos.scenario_cases (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_scenario_steps_run_id_agent_runs FOREIGN KEY (run_id)
                REFERENCES salonos.agent_runs (id) ON DELETE RESTRICT
        )
    """)
    _x("""
        CREATE TABLE salonos.shelf_observations (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            product_id uuid NOT NULL,
            counted_units integer NOT NULL,
            source varchar(10) NOT NULL,
            image_ref varchar(300),
            model_version varchar(80),
            observed_at timestamptz NOT NULL DEFAULT now(),
            created_by uuid,
            CONSTRAINT pk_shelf_observations PRIMARY KEY (id),
            CONSTRAINT uq_shelf_observations_org_id UNIQUE (organization_id, id),
            CONSTRAINT ck_shelf_observations_counted CHECK (counted_units >= 0),
            CONSTRAINT ck_shelf_observations_source CHECK (source IN ('vision','manual')),
            CONSTRAINT fk_shelf_observations_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_shelf_observations_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_shelf_observations_org_product_id_products FOREIGN KEY (organization_id, product_id)
                REFERENCES salonos.products (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_shelf_observations_created_by_user_profiles FOREIGN KEY (created_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x("CREATE INDEX ix_shelf_observations_product ON salonos.shelf_observations (organization_id, branch_id, product_id, observed_at)")
    # business events: the system only (deny-all for the application role)
    for table in ("business_events", "scenario_cases", "scenario_steps", "shelf_observations"):
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")
    _x(f"CREATE POLICY business_events_deny ON salonos.business_events FOR ALL TO {APP_ROLE} USING (false) WITH CHECK (false)")
    hp = f"{PRIV}.has_permission"
    for table in ("scenario_cases", "scenario_steps"):
        _x(f"GRANT SELECT ON salonos.{table} TO {APP_ROLE}")
        _x(f"""CREATE POLICY {table}_select ON salonos.{table} FOR SELECT TO {APP_ROLE}
               USING ({hp}(organization_id, branch_id, 'agent.read'))""")
    _x(f"GRANT SELECT ON salonos.shelf_observations TO {APP_ROLE}")
    _x(f"""CREATE POLICY shelf_observations_select ON salonos.shelf_observations FOR SELECT TO {APP_ROLE}
           USING ({hp}(organization_id, branch_id, 'inventory.read'))""")

    # a person with agent.run starts a case: it moves from open to queued, once, as that person
    _x(f"""
        CREATE FUNCTION {PRIV}.start_scenario_case(p_case uuid) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE c salonos.scenario_cases%ROWTYPE; me uuid := {PRIV}.current_profile_id();
        BEGIN
            IF me IS NULL THEN RAISE EXCEPTION 'sign in first' USING ERRCODE = 'insufficient_privilege'; END IF;
            SELECT * INTO c FROM salonos.scenario_cases WHERE id = p_case FOR UPDATE;
            IF NOT FOUND OR NOT {PRIV}.has_permission(c.organization_id, c.branch_id, 'agent.run') THEN
                RETURN 'not_found';
            END IF;
            IF c.status <> 'open' THEN RETURN 'already_started'; END IF;
            UPDATE salonos.scenario_cases SET status = 'queued', started_by = me, started_at = now() WHERE id = p_case;
            RETURN 'queued';
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.start_scenario_case(uuid) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.start_scenario_case(uuid) TO {APP_ROLE}")

    # transactional follow-up for an opened complaint (end of an approved S3 proposal)
    _x(f"""
        CREATE FUNCTION {PRIV}.queue_complaint_followup(p_complaint uuid, p_key text) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE c record; v_phone text; v_out text;
        BEGIN
            SELECT k.organization_id, k.branch_id, k.customer_id, k.status INTO c
              FROM salonos.complaints k WHERE k.id = p_complaint;
            IF NOT FOUND OR NOT {PRIV}.has_permission(c.organization_id, c.branch_id, 'complaint.manage') THEN
                RETURN 'not_found';
            END IF;
            IF c.status NOT IN ('SUBMITTED','UNDER_REVIEW','ASSIGNED','IN_PROGRESS','REOPENED') THEN RETURN 'closed'; END IF;
            SELECT cu.phone_e164 INTO v_phone FROM salonos.customers cu
             WHERE cu.organization_id = c.organization_id AND cu.id = c.customer_id AND cu.status = 'active';
            IF v_phone IS NULL THEN RETURN 'no_phone'; END IF;
            INSERT INTO salonos.notification_outbox
                (organization_id, kind, category, template, customer_id, recipient_phone, payload, idempotency_key)
            VALUES (c.organization_id, 'complaint_followup', 'transactional', 'complaint_followup', c.customer_id, v_phone,
                    jsonb_build_object('complaint_id', p_complaint), p_key)
            ON CONFLICT (organization_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING;
            RETURN 'queued';
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.queue_complaint_followup(uuid, text) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.queue_complaint_followup(uuid, text) TO {APP_ROLE}")

    # transactional message about a booking whose stylist changed (end of an approved S2 proposal)
    _x(f"""
        CREATE FUNCTION {PRIV}.queue_booking_staff_change(p_appointment uuid, p_key text) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE a record; v_phone text;
        BEGIN
            SELECT x.organization_id, x.branch_id, x.customer_id INTO a FROM salonos.appointments x WHERE x.id = p_appointment;
            IF NOT FOUND OR NOT {PRIV}.has_permission(a.organization_id, a.branch_id, 'appointment.assign') THEN
                RETURN 'not_found';
            END IF;
            SELECT cu.phone_e164 INTO v_phone FROM salonos.customers cu
             WHERE cu.organization_id = a.organization_id AND cu.id = a.customer_id AND cu.status = 'active';
            IF v_phone IS NULL THEN RETURN 'no_phone'; END IF;
            INSERT INTO salonos.notification_outbox
                (organization_id, appointment_id, kind, category, template, customer_id, recipient_phone, payload,
                 idempotency_key)
            VALUES (a.organization_id, p_appointment, 'booking_staff_changed', 'transactional', 'booking_staff_changed',
                    a.customer_id, v_phone, jsonb_build_object('appointment_id', p_appointment), p_key)
            ON CONFLICT (organization_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING;
            RETURN 'queued';
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.queue_booking_staff_change(uuid, text) FROM PUBLIC")
    _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.queue_booking_staff_change(uuid, text) TO {APP_ROLE}")


def downgrade() -> None:
    _x(f"DROP FUNCTION {PRIV}.queue_booking_staff_change(uuid, text)")
    _x(f"DROP FUNCTION {PRIV}.queue_complaint_followup(uuid, text)")
    _x(f"DROP FUNCTION {PRIV}.start_scenario_case(uuid)")
    _x("DROP TABLE salonos.shelf_observations")
    _x("DROP TABLE salonos.scenario_steps")
    _x("DROP TABLE salonos.scenario_cases")
    _x("DROP TABLE salonos.business_events")
