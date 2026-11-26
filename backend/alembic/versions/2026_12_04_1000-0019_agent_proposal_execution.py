"""Approved-proposal executor: an append-only record of every attempt to carry out an approved agent proposal.

Revision ID: 0019_agent_proposal_execution
Revises: 0018_llm_usage
Create Date: 2026-12-04

One row per execution ATTEMPT (succeeded or failed). A proposal can have many failed attempts and at most ONE
succeeded attempt: a partial unique index makes a duplicate success impossible even under a race. The row stores the
sha256 of the exact (action, branch, payload) that was executed, the executing person, the outcome and a reference to
what was created. Like the other agent trails it is append-only for the application role.

Visibility and insertion follow the proposal: the executor must hold `agent.approve` at the proposal's branch, the
proposal must be approved, and the row must be written by the caller for a branch of the caller's organization.
The business effect itself is made by the existing deterministic services under their own permission and RLS checks.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019_agent_proposal_execution"
down_revision: str | None = "0018_llm_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x("""
        CREATE TABLE salonos.agent_proposal_executions (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            proposal_id uuid NOT NULL,
            action_key varchar(80) NOT NULL,
            attempt integer NOT NULL,
            status varchar(10) NOT NULL,
            payload_hash char(64) NOT NULL,
            executed_by uuid NOT NULL,
            result_type varchar(40),
            result_id uuid,
            error_code varchar(60),
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_agent_proposal_executions PRIMARY KEY (id),
            CONSTRAINT uq_agent_proposal_executions_attempt UNIQUE (proposal_id, attempt),
            CONSTRAINT ck_agent_proposal_executions_status CHECK (status IN ('succeeded', 'failed')),
            CONSTRAINT ck_agent_proposal_executions_attempt CHECK (attempt >= 1),
            CONSTRAINT ck_agent_proposal_executions_outcome CHECK (
                (status = 'succeeded' AND result_type IS NOT NULL AND result_id IS NOT NULL AND error_code IS NULL)
                OR (status = 'failed' AND error_code IS NOT NULL AND result_id IS NULL)),
            CONSTRAINT fk_agent_proposal_executions_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_agent_proposal_executions_org_proposal FOREIGN KEY (organization_id, proposal_id)
                REFERENCES salonos.agent_proposals (organization_id, id) ON DELETE RESTRICT,
            CONSTRAINT fk_agent_proposal_executions_executed_by_user_profiles FOREIGN KEY (executed_by)
                REFERENCES salonos.user_profiles (id) ON DELETE RESTRICT
        )
    """)
    # at most one successful execution per proposal, whatever the concurrency
    _x(
        "CREATE UNIQUE INDEX uq_agent_proposal_executions_one_success "
        "ON salonos.agent_proposal_executions (proposal_id) WHERE status = 'succeeded'"
    )
    _x(
        "CREATE INDEX ix_agent_proposal_executions_organization_id_branch_id "
        "ON salonos.agent_proposal_executions (organization_id, branch_id)"
    )

    _x(f"""
        CREATE FUNCTION {PRIV}.reject_agent_execution_mutation() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            RAISE EXCEPTION 'agent_proposal_executions is append-only (% not allowed)', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_agent_proposal_executions_immutable
           BEFORE UPDATE OR DELETE ON salonos.agent_proposal_executions
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.reject_agent_execution_mutation()""")
    _x(f"""CREATE TRIGGER trg_agent_proposal_executions_no_truncate
           BEFORE TRUNCATE ON salonos.agent_proposal_executions
           FOR EACH STATEMENT EXECUTE FUNCTION {PRIV}.reject_agent_execution_mutation()""")

    _x("ALTER TABLE salonos.agent_proposal_executions ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.agent_proposal_executions FORCE ROW LEVEL SECURITY")
    me = f"{PRIV}.current_profile_id()"
    _x(f"""CREATE POLICY agent_proposal_executions_select ON salonos.agent_proposal_executions
           FOR SELECT TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, branch_id, 'agent.read')
                  OR {PRIV}.has_permission(organization_id, branch_id, 'agent.approve'))""")
    # only a holder of agent.approve at that branch, for an approved proposal of the same branch, as themselves
    _x(f"""CREATE POLICY agent_proposal_executions_insert ON salonos.agent_proposal_executions
           FOR INSERT TO {APP_ROLE}
           WITH CHECK (executed_by = {me}
             AND {PRIV}.has_permission(organization_id, branch_id, 'agent.approve')
             AND EXISTS (SELECT 1 FROM salonos.agent_proposals p
                          WHERE p.organization_id = agent_proposal_executions.organization_id
                            AND p.branch_id = agent_proposal_executions.branch_id
                            AND p.id = agent_proposal_executions.proposal_id
                            AND p.action_key = agent_proposal_executions.action_key
                            AND p.status = 'approved'))""")
    _x(f"GRANT SELECT, INSERT ON salonos.agent_proposal_executions TO {APP_ROLE}")
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON salonos.agent_proposal_executions FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.reject_agent_execution_mutation() FROM PUBLIC")


def downgrade() -> None:
    _x("DROP TABLE IF EXISTS salonos.agent_proposal_executions")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.reject_agent_execution_mutation()")
