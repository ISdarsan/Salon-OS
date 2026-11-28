"""Phase 12: agent runtime foundation (runs, tool-call trail, approval proposals).

Revision ID: 0016_agent_runtime
Revises: 0015_hr_accountant_addons
Create Date: 2026-12-01

Additive only: three tables, three permissions, three trigger functions. No existing table, policy or function is
touched and no membership is changed.

  * agent_runs        one row per run of a REGISTERED agent (the registry lives in code), always scoped to one
                      organization AND one branch (composite foreign key). A trigger enforces the lifecycle
                      (pending -> running|cancelled, running -> completed|failed|cancelled, failed -> pending for a
                      retry; completed and cancelled are final) and freezes the identity columns.
  * agent_tool_calls  append-only trail of every tool call (allowed, denied or failed). The application role gets
                      SELECT and INSERT only and triggers refuse UPDATE, DELETE and TRUNCATE, so no agent tool can
                      rewrite its own history.
  * agent_proposals   actions an agent PROPOSES. Approving or rejecting one only records a human decision; nothing
                      executes it. The approver must differ from the requester and must hold agent.approve (and the
                      proposal's own required permission, if it names one) at that branch.

Permissions: agent.read, agent.run, agent.approve. Owner and Branch manager receive all three. Nobody else is granted
anything (accountant, receptionist, staff, customer, delegation and add-on roles are unchanged).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016_agent_runtime"
down_revision: str | None = "0015_hr_accountant_addons"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"

NEW_PERMISSIONS = [
    ("agent.read", "View agent runs, their tool-call trail and proposals of a branch"),
    ("agent.run", "Start, cancel and retry agent runs in a branch"),
    ("agent.approve", "Approve or reject actions proposed by agents in a branch"),
]
ROLE_GRANTS = {
    "owner": ["agent.read", "agent.run", "agent.approve"],
    "branch_manager": ["agent.read", "agent.run", "agent.approve"],
}
RUN_STATES = "'pending', 'running', 'completed', 'failed', 'cancelled'"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x(f"""
        CREATE TABLE salonos.agent_runs (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            agent_key varchar(60) NOT NULL,
            agent_version varchar(20) NOT NULL,
            status varchar(12) NOT NULL DEFAULT 'pending',
            requested_by uuid NOT NULL,
            idempotency_key varchar(64) NOT NULL,
            input jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            result jsonb,
            error_code varchar(60),
            error_message varchar(500),
            attempt smallint NOT NULL DEFAULT 0,
            started_at timestamptz,
            completed_at timestamptz,
            duration_ms integer,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_agent_runs PRIMARY KEY (id),
            CONSTRAINT uq_agent_runs_org_id UNIQUE (organization_id, id),
            CONSTRAINT uq_agent_runs_org_branch_id UNIQUE (organization_id, branch_id, id),
            CONSTRAINT uq_agent_runs_requester_key UNIQUE (organization_id, requested_by, idempotency_key),
            CONSTRAINT ck_agent_runs_status CHECK (status IN ({RUN_STATES})),
            CONSTRAINT ck_agent_runs_attempt CHECK (attempt BETWEEN 0 AND 5),
            CONSTRAINT ck_agent_runs_running_started CHECK (status <> 'running' OR started_at IS NOT NULL),
            CONSTRAINT ck_agent_runs_completed_at CHECK (
                (status IN ('completed', 'failed', 'cancelled')) = (completed_at IS NOT NULL)),
            CONSTRAINT ck_agent_runs_duration CHECK (duration_ms IS NULL OR duration_ms >= 0),
            CONSTRAINT ck_agent_runs_failed_error CHECK (status <> 'failed' OR error_code IS NOT NULL),
            CONSTRAINT ck_agent_runs_idempotency_key CHECK (length(idempotency_key) BETWEEN 8 AND 64),
            CONSTRAINT fk_agent_runs_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_agent_runs_org_branch_id_branches FOREIGN KEY (organization_id, branch_id)
                REFERENCES salonos.branches (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_agent_runs_requested_by_user_profiles FOREIGN KEY (requested_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x(
        "CREATE INDEX ix_agent_runs_organization_id_branch_id_created_at "
        "ON salonos.agent_runs (organization_id, branch_id, created_at)"
    )
    _x("CREATE INDEX ix_agent_runs_requested_by ON salonos.agent_runs (requested_by)")

    _x(f"""
        CREATE TABLE salonos.agent_tool_calls (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            run_id uuid NOT NULL,
            attempt smallint NOT NULL,
            seq integer NOT NULL,
            tool_key varchar(80) NOT NULL,
            outcome varchar(10) NOT NULL,
            arguments jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            result_summary jsonb,
            error_code varchar(60),
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_agent_tool_calls PRIMARY KEY (id),
            CONSTRAINT uq_agent_tool_calls_attempt_seq UNIQUE (run_id, attempt, seq),
            CONSTRAINT ck_agent_tool_calls_outcome CHECK (outcome IN ('succeeded', 'denied', 'failed')),
            CONSTRAINT ck_agent_tool_calls_seq CHECK (seq >= 1 AND attempt >= 1),
            CONSTRAINT fk_agent_tool_calls_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_agent_tool_calls_org_branch_run_agent_runs FOREIGN KEY (organization_id, branch_id, run_id)
                REFERENCES salonos.agent_runs (organization_id, branch_id, id) ON DELETE RESTRICT
        )
    """)
    _x(
        "CREATE INDEX ix_agent_tool_calls_organization_id_run_id "
        "ON salonos.agent_tool_calls (organization_id, run_id)"
    )

    _x(f"""
        CREATE TABLE salonos.agent_proposals (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            run_id uuid NOT NULL,
            agent_key varchar(60) NOT NULL,
            action_key varchar(80) NOT NULL,
            summary varchar(300) NOT NULL,
            payload jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            required_permission varchar(80),
            dedupe_key varchar(200) NOT NULL,
            status varchar(10) NOT NULL DEFAULT 'pending',
            requested_by uuid NOT NULL,
            decided_by uuid,
            decided_at timestamptz,
            decision_note varchar(500),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_agent_proposals PRIMARY KEY (id),
            CONSTRAINT uq_agent_proposals_org_id UNIQUE (organization_id, id),
            CONSTRAINT uq_agent_proposals_dedupe UNIQUE (organization_id, dedupe_key),
            CONSTRAINT ck_agent_proposals_status CHECK (status IN ('pending', 'approved', 'rejected')),
            CONSTRAINT ck_agent_proposals_decision CHECK (
                (status = 'pending') = (decided_by IS NULL AND decided_at IS NULL)),
            CONSTRAINT ck_agent_proposals_no_self_decision CHECK (decided_by IS NULL OR decided_by <> requested_by),
            CONSTRAINT ck_agent_proposals_summary CHECK (length(btrim(summary)) > 0),
            CONSTRAINT fk_agent_proposals_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_agent_proposals_org_branch_run_agent_runs FOREIGN KEY (organization_id, branch_id, run_id)
                REFERENCES salonos.agent_runs (organization_id, branch_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_agent_proposals_requested_by_user_profiles FOREIGN KEY (requested_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT,
            CONSTRAINT fk_agent_proposals_decided_by_user_profiles FOREIGN KEY (decided_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x(
        "CREATE INDEX ix_agent_proposals_organization_id_branch_id_status "
        "ON salonos.agent_proposals (organization_id, branch_id, status)"
    )
    _x("CREATE INDEX ix_agent_proposals_run_id ON salonos.agent_proposals (run_id)")

    # ------------------------------------------------------------------ triggers
    for table in ("agent_runs", "agent_proposals"):
        _x(f"""CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON salonos.{table}
               FOR EACH ROW EXECUTE FUNCTION {PRIV}.set_updated_at()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.agent_run_guard() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.id IS DISTINCT FROM OLD.id
               OR NEW.organization_id IS DISTINCT FROM OLD.organization_id
               OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
               OR NEW.agent_key IS DISTINCT FROM OLD.agent_key
               OR NEW.agent_version IS DISTINCT FROM OLD.agent_version
               OR NEW.requested_by IS DISTINCT FROM OLD.requested_by
               OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
               OR NEW.input IS DISTINCT FROM OLD.input
               OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION 'agent run identity is immutable' USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF NEW.attempt < OLD.attempt THEN
                RAISE EXCEPTION 'agent run attempt can only increase' USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.status = OLD.status THEN
                IF OLD.status IN ('completed', 'failed', 'cancelled') THEN
                    RAISE EXCEPTION 'agent run is final (%)', OLD.status USING ERRCODE = 'check_violation';
                END IF;
            ELSIF NOT (
                (OLD.status = 'pending' AND NEW.status IN ('running', 'cancelled'))
                OR (OLD.status = 'running' AND NEW.status IN ('completed', 'failed', 'cancelled'))
                OR (OLD.status = 'failed' AND NEW.status = 'pending')
            ) THEN
                RAISE EXCEPTION 'invalid agent run transition % -> %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_agent_runs_guard BEFORE UPDATE ON salonos.agent_runs
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.agent_run_guard()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.agent_proposal_guard() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.id IS DISTINCT FROM OLD.id
               OR NEW.organization_id IS DISTINCT FROM OLD.organization_id
               OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
               OR NEW.run_id IS DISTINCT FROM OLD.run_id
               OR NEW.agent_key IS DISTINCT FROM OLD.agent_key
               OR NEW.action_key IS DISTINCT FROM OLD.action_key
               OR NEW.summary IS DISTINCT FROM OLD.summary
               OR NEW.payload IS DISTINCT FROM OLD.payload
               OR NEW.required_permission IS DISTINCT FROM OLD.required_permission
               OR NEW.dedupe_key IS DISTINCT FROM OLD.dedupe_key
               OR NEW.requested_by IS DISTINCT FROM OLD.requested_by
               OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION 'agent proposal content is immutable' USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF OLD.status <> 'pending' THEN
                RAISE EXCEPTION 'agent proposal already decided (%)', OLD.status USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_agent_proposals_guard BEFORE UPDATE ON salonos.agent_proposals
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.agent_proposal_guard()""")

    _x(f"""
        CREATE FUNCTION {PRIV}.reject_agent_record_mutation() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            RAISE EXCEPTION 'agent_tool_calls is append-only (% not allowed)', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_agent_tool_calls_immutable BEFORE UPDATE OR DELETE ON salonos.agent_tool_calls
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.reject_agent_record_mutation()""")
    _x(f"""CREATE TRIGGER trg_agent_tool_calls_no_truncate BEFORE TRUNCATE ON salonos.agent_tool_calls
           FOR EACH STATEMENT EXECUTE FUNCTION {PRIV}.reject_agent_record_mutation()""")

    # ------------------------------------------------------------------ row level security
    for table in ("agent_runs", "agent_tool_calls", "agent_proposals"):
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")

    me = f"{PRIV}.current_profile_id()"
    can_run = f"{PRIV}.has_permission(organization_id, branch_id, 'agent.run')"
    can_read = f"{PRIV}.has_permission(organization_id, branch_id, 'agent.read')"
    can_approve = f"{PRIV}.has_permission(organization_id, branch_id, 'agent.approve')"

    _x(f"""CREATE POLICY agent_runs_select ON salonos.agent_runs FOR SELECT TO {APP_ROLE}
           USING ({can_read} OR (requested_by = {me} AND {can_run}))""")
    _x(f"""CREATE POLICY agent_runs_insert ON salonos.agent_runs FOR INSERT TO {APP_ROLE}
           WITH CHECK ({can_run} AND requested_by = {me} AND status = 'pending' AND attempt = 0)""")
    # The requester drives the lifecycle; a holder of agent.approve may additionally CANCEL someone else's run.
    _x(f"""CREATE POLICY agent_runs_update ON salonos.agent_runs FOR UPDATE TO {APP_ROLE}
           USING ((requested_by = {me} AND {can_run}) OR {can_approve})
           WITH CHECK ((requested_by = {me} AND {can_run}) OR ({can_approve} AND status = 'cancelled'))""")

    run_of_caller = (
        "EXISTS (SELECT 1 FROM salonos.agent_runs r WHERE r.organization_id = agent_tool_calls.organization_id "
        "AND r.branch_id = agent_tool_calls.branch_id AND r.id = agent_tool_calls.run_id"
    )
    _x(f"""CREATE POLICY agent_tool_calls_select ON salonos.agent_tool_calls FOR SELECT TO {APP_ROLE}
           USING ({run_of_caller}))""")
    _x(f"""CREATE POLICY agent_tool_calls_insert ON salonos.agent_tool_calls FOR INSERT TO {APP_ROLE}
           WITH CHECK ({run_of_caller} AND r.requested_by = {me}))""")

    _x(f"""CREATE POLICY agent_proposals_select ON salonos.agent_proposals FOR SELECT TO {APP_ROLE}
           USING ({can_read} OR requested_by = {me})""")
    _x(f"""CREATE POLICY agent_proposals_insert ON salonos.agent_proposals FOR INSERT TO {APP_ROLE}
           WITH CHECK (requested_by = {me} AND status = 'pending' AND decided_by IS NULL AND EXISTS (
               SELECT 1 FROM salonos.agent_runs r
                WHERE r.organization_id = agent_proposals.organization_id
                  AND r.branch_id = agent_proposals.branch_id AND r.id = agent_proposals.run_id
                  AND r.requested_by = {me} AND r.status = 'running'))""")
    # Only a different human holding agent.approve (and the proposal's own permission) at THAT branch may decide.
    _x(f"""CREATE POLICY agent_proposals_update ON salonos.agent_proposals FOR UPDATE TO {APP_ROLE}
           USING ({can_approve} AND requested_by <> {me}
                  AND (required_permission IS NULL
                       OR {PRIV}.has_permission(organization_id, branch_id, required_permission)))
           WITH CHECK (decided_by = {me} AND requested_by <> {me})""")

    # ------------------------------------------------------------------ privileges
    _x(f"GRANT SELECT, INSERT ON salonos.agent_runs, salonos.agent_tool_calls, salonos.agent_proposals TO {APP_ROLE}")
    _x(
        f"GRANT UPDATE (status, attempt, started_at, completed_at, duration_ms, result, error_code, error_message) "
        f"ON salonos.agent_runs TO {APP_ROLE}"
    )
    _x(
        f"GRANT UPDATE (status, decided_by, decided_at, decision_note) ON salonos.agent_proposals TO {APP_ROLE}"
    )
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON salonos.agent_runs FROM %I', r);
                    EXECUTE format('REVOKE ALL ON salonos.agent_tool_calls FROM %I', r);
                    EXECUTE format('REVOKE ALL ON salonos.agent_proposals FROM %I', r);
                    EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA salonos_private FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)
    for fn in ("agent_run_guard()", "agent_proposal_guard()", "reject_agent_record_mutation()"):
        _x(f"REVOKE ALL ON FUNCTION {PRIV}.{fn} FROM PUBLIC")

    for key, description in NEW_PERMISSIONS:
        _x(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    for role, perms in ROLE_GRANTS.items():
        for perm in perms:
            _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
                   SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
                    WHERE r.key = '{role}' AND p.key = '{perm}'""")


def downgrade() -> None:
    # Refuses when runs exist: dropping them would silently discard the audit trail of agent activity.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.agent_runs) THEN
                RAISE EXCEPTION 'downgrade refused: agent runs exist';
            END IF;
        END $$
    """)
    _x("DROP TABLE IF EXISTS salonos.agent_proposals")
    _x("DROP TABLE IF EXISTS salonos.agent_tool_calls")
    _x("DROP TABLE IF EXISTS salonos.agent_runs")
    for fn in ("agent_run_guard()", "agent_proposal_guard()", "reject_agent_record_mutation()"):
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{fn}")
    keys = ", ".join(f"'{p[0]}'" for p in NEW_PERMISSIONS)
    _x(
        "DELETE FROM salonos.role_permissions WHERE permission_id IN "
        f"(SELECT id FROM salonos.permissions WHERE key IN ({keys}))"
    )
    _x(f"DELETE FROM salonos.permissions WHERE key IN ({keys})")
