"""Phase 12: proposal risk tiers, decide-only-when-run-completed, organization enablement, parent runs.

Revision ID: 0017_agent_policy
Revises: 0016_agent_runtime
Create Date: 2026-12-02

Additive except for ONE deliberate relaxation, documented here:

  * agent_proposals.risk ('advisory' | 'consequential', default 'consequential' = fail closed). The tier is copied from the
    agent's action definition in code by the service; no column grant lets anybody update it afterwards.
  * The old rule "decided_by <> requested_by" becomes "risk = 'advisory' OR decided_by <> requested_by": ONLY an advisory
    proposal (a recommendation that changes nothing) may be decided by the person who started the run. A consequential
    proposal still needs a different human, at the constraint, row-level-security and service level.
  * A proposal can be decided only while its originating run is `completed` (row-level security + service).
  * agent_runs.parent_run_id (same organization AND branch, frozen after insert): lets the Orchestrator's sub-runs be
    traced to the run that started them. Sub-runs are ordinary runs of the same person.
  * agent_organization_settings: per-organization opt-in. NO ROW = DISABLED. Written only by `agent.configure`
    (Owner, organization-wide). Audit events are written by the service.
  * agent.configure permission, Owner only.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017_agent_policy"
down_revision: str | None = "0016_agent_runtime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    # ------------------------------------------------------------------ proposals: risk tier
    _x("ALTER TABLE salonos.agent_proposals ADD COLUMN risk varchar(14) NOT NULL DEFAULT 'consequential'")
    _x(
        "ALTER TABLE salonos.agent_proposals ADD CONSTRAINT ck_agent_proposals_risk "
        "CHECK (risk IN ('advisory', 'consequential'))"
    )
    _x("ALTER TABLE salonos.agent_proposals DROP CONSTRAINT ck_agent_proposals_no_self_decision")
    _x(
        "ALTER TABLE salonos.agent_proposals ADD CONSTRAINT ck_agent_proposals_self_decision "
        "CHECK (risk = 'advisory' OR decided_by IS NULL OR decided_by <> requested_by)"
    )

    # ------------------------------------------------------------------ runs: parent run
    _x("ALTER TABLE salonos.agent_runs ADD COLUMN parent_run_id uuid")
    _x(
        "ALTER TABLE salonos.agent_runs ADD CONSTRAINT fk_agent_runs_org_branch_parent_run_id_agent_runs "
        "FOREIGN KEY (organization_id, branch_id, parent_run_id) "
        "REFERENCES salonos.agent_runs (organization_id, branch_id, id) ON DELETE RESTRICT"
    )
    _x("CREATE INDEX ix_agent_runs_parent_run_id ON salonos.agent_runs (parent_run_id)")

    # ------------------------------------------------------------------ guards (replace bodies: new frozen columns)
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.agent_run_guard() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            IF NEW.id IS DISTINCT FROM OLD.id
               OR NEW.organization_id IS DISTINCT FROM OLD.organization_id
               OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
               OR NEW.parent_run_id IS DISTINCT FROM OLD.parent_run_id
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
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.agent_proposal_guard() RETURNS trigger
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
               OR NEW.risk IS DISTINCT FROM OLD.risk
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

    # ------------------------------------------------------------------ proposals: who may decide, and when
    me = f"{PRIV}.current_profile_id()"
    _x("DROP POLICY agent_proposals_update ON salonos.agent_proposals")
    _x(f"""CREATE POLICY agent_proposals_update ON salonos.agent_proposals FOR UPDATE TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, branch_id, 'agent.approve')
                  AND (risk = 'advisory' OR requested_by <> {me})
                  AND (required_permission IS NULL
                       OR {PRIV}.has_permission(organization_id, branch_id, required_permission))
                  AND EXISTS (SELECT 1 FROM salonos.agent_runs r
                               WHERE r.organization_id = agent_proposals.organization_id
                                 AND r.branch_id = agent_proposals.branch_id
                                 AND r.id = agent_proposals.run_id AND r.status = 'completed'))
           WITH CHECK (decided_by = {me} AND (risk = 'advisory' OR requested_by <> {me}))""")

    # ------------------------------------------------------------------ organization opt-in
    _x("""
        CREATE TABLE salonos.agent_organization_settings (
            organization_id uuid NOT NULL,
            agent_key varchar(60) NOT NULL,
            enabled boolean NOT NULL DEFAULT false,
            updated_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_agent_organization_settings PRIMARY KEY (organization_id, agent_key),
            CONSTRAINT fk_agent_organization_settings_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_agent_organization_settings_updated_by_user_profiles FOREIGN KEY (updated_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    _x(f"""CREATE TRIGGER trg_agent_organization_settings_updated_at BEFORE UPDATE
           ON salonos.agent_organization_settings
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.set_updated_at()""")
    _x("ALTER TABLE salonos.agent_organization_settings ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.agent_organization_settings FORCE ROW LEVEL SECURITY")
    _x(f"""CREATE POLICY agent_organization_settings_select ON salonos.agent_organization_settings
           FOR SELECT TO {APP_ROLE}
           USING ({PRIV}.has_permission_anywhere(organization_id, 'agent.read')
                  OR {PRIV}.has_permission_anywhere(organization_id, 'agent.run'))""")
    cfg = f"{PRIV}.has_permission(organization_id, NULL, 'agent.configure')"
    _x(f"""CREATE POLICY agent_organization_settings_insert ON salonos.agent_organization_settings
           FOR INSERT TO {APP_ROLE} WITH CHECK ({cfg} AND updated_by = {me})""")
    _x(f"""CREATE POLICY agent_organization_settings_update ON salonos.agent_organization_settings
           FOR UPDATE TO {APP_ROLE} USING ({cfg}) WITH CHECK ({cfg} AND updated_by = {me})""")
    _x(f"GRANT SELECT, INSERT ON salonos.agent_organization_settings TO {APP_ROLE}")
    _x(f"GRANT UPDATE (enabled, updated_by) ON salonos.agent_organization_settings TO {APP_ROLE}")
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON salonos.agent_organization_settings FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)

    _x(
        "INSERT INTO salonos.permissions (key, description) VALUES "
        "('agent.configure', 'Enable or disable agents for the organization')"
    )
    _x("""INSERT INTO salonos.role_permissions (role_id, permission_id)
          SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
           WHERE r.key = 'owner' AND p.key = 'agent.configure'""")


def downgrade() -> None:
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.agent_organization_settings)
               OR EXISTS (SELECT 1 FROM salonos.agent_runs WHERE parent_run_id IS NOT NULL)
               OR EXISTS (SELECT 1 FROM salonos.agent_proposals
                           WHERE risk = 'advisory' AND decided_by IS NOT NULL AND decided_by = requested_by) THEN
                RAISE EXCEPTION 'downgrade refused: agent settings, sub-runs or advisory self-decisions exist';
            END IF;
        END $$
    """)
    _x("DROP TABLE IF EXISTS salonos.agent_organization_settings")
    me = f"{PRIV}.current_profile_id()"
    _x("DROP POLICY agent_proposals_update ON salonos.agent_proposals")
    _x(f"""CREATE POLICY agent_proposals_update ON salonos.agent_proposals FOR UPDATE TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, branch_id, 'agent.approve') AND requested_by <> {me}
                  AND (required_permission IS NULL
                       OR {PRIV}.has_permission(organization_id, branch_id, required_permission)))
           WITH CHECK (decided_by = {me} AND requested_by <> {me})""")
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.agent_proposal_guard() RETURNS trigger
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
    _x(f"""
        CREATE OR REPLACE FUNCTION {PRIV}.agent_run_guard() RETURNS trigger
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
    _x("ALTER TABLE salonos.agent_runs DROP COLUMN parent_run_id")
    _x("ALTER TABLE salonos.agent_proposals DROP CONSTRAINT ck_agent_proposals_self_decision")
    _x(
        "ALTER TABLE salonos.agent_proposals ADD CONSTRAINT ck_agent_proposals_no_self_decision "
        "CHECK (decided_by IS NULL OR decided_by <> requested_by)"
    )
    _x("ALTER TABLE salonos.agent_proposals DROP CONSTRAINT ck_agent_proposals_risk")
    _x("ALTER TABLE salonos.agent_proposals DROP COLUMN risk")
    _x(
        "DELETE FROM salonos.role_permissions WHERE permission_id IN "
        "(SELECT id FROM salonos.permissions WHERE key = 'agent.configure')"
    )
    _x("DELETE FROM salonos.permissions WHERE key = 'agent.configure'")
