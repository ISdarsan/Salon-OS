"""Phase 12 (LLM milestone): append-only metering of every language-model call an agent run makes.

Revision ID: 0018_llm_usage
Revises: 0017_agent_policy
Create Date: 2026-12-03

One row per provider ATTEMPT (successful or not), scoped to one organization and branch through the same composite
foreign key the tool-call trail uses. It records which provider and model answered, token counts, time to first
token, total time, cold-start (model load) time, the outcome and an optional cost estimate. It deliberately stores
NO prompt and NO answer text, so the table holds no customer data and no secret.

Like `agent_tool_calls` it is append-only for the application role (SELECT + INSERT only, triggers refuse
UPDATE/DELETE/TRUNCATE) and visible to the run's requester or to a holder of `agent.read` at the branch.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0018_llm_usage"
down_revision: str | None = "0017_agent_policy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    _x("""
        CREATE TABLE salonos.llm_usage (
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            organization_id uuid NOT NULL,
            branch_id uuid NOT NULL,
            run_id uuid NOT NULL,
            attempt smallint NOT NULL,
            seq integer NOT NULL,
            agent_key varchar(60) NOT NULL,
            purpose varchar(12) NOT NULL,
            provider varchar(20) NOT NULL,
            model varchar(120) NOT NULL,
            tier varchar(10) NOT NULL,
            external boolean NOT NULL,
            outcome varchar(14) NOT NULL,
            error_code varchar(60),
            prompt_tokens integer NOT NULL DEFAULT 0,
            completion_tokens integer NOT NULL DEFAULT 0,
            ttft_ms integer,
            total_ms integer NOT NULL DEFAULT 0,
            load_ms integer,
            fallback_from varchar(20),
            cost_micro_usd bigint,
            note varchar(200),
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT pk_llm_usage PRIMARY KEY (id),
            CONSTRAINT uq_llm_usage_attempt_seq UNIQUE (run_id, attempt, seq),
            CONSTRAINT ck_llm_usage_outcome CHECK (outcome IN
                ('succeeded', 'invalid_output', 'timeout', 'unreachable', 'rate_limited', 'error', 'skipped')),
            CONSTRAINT ck_llm_usage_purpose CHECK (purpose IN ('plan', 'reason', 'synthesis', 'warmup')),
            CONSTRAINT ck_llm_usage_tier CHECK (tier IN ('default', 'quality')),
            CONSTRAINT ck_llm_usage_seq CHECK (seq >= 1 AND attempt >= 1),
            CONSTRAINT ck_llm_usage_counts CHECK (
                prompt_tokens >= 0 AND completion_tokens >= 0 AND total_ms >= 0
                AND (ttft_ms IS NULL OR ttft_ms >= 0) AND (load_ms IS NULL OR load_ms >= 0)
                AND (cost_micro_usd IS NULL OR cost_micro_usd >= 0)),
            CONSTRAINT fk_llm_usage_organization_id_organizations FOREIGN KEY (organization_id)
                REFERENCES salonos.organizations (id) ON DELETE RESTRICT,
            CONSTRAINT fk_llm_usage_org_branch_run_agent_runs FOREIGN KEY (organization_id, branch_id, run_id)
                REFERENCES salonos.agent_runs (organization_id, branch_id, id) ON DELETE RESTRICT
        )
    """)
    _x(
        "CREATE INDEX ix_llm_usage_organization_id_created_at "
        "ON salonos.llm_usage (organization_id, created_at)"
    )
    _x("CREATE INDEX ix_llm_usage_run_id ON salonos.llm_usage (run_id)")

    _x(f"""
        CREATE FUNCTION {PRIV}.reject_llm_usage_mutation() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
            RAISE EXCEPTION 'llm_usage is append-only (% not allowed)', TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END $$
    """)
    _x(f"""CREATE TRIGGER trg_llm_usage_immutable BEFORE UPDATE OR DELETE ON salonos.llm_usage
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.reject_llm_usage_mutation()""")
    _x(f"""CREATE TRIGGER trg_llm_usage_no_truncate BEFORE TRUNCATE ON salonos.llm_usage
           FOR EACH STATEMENT EXECUTE FUNCTION {PRIV}.reject_llm_usage_mutation()""")

    _x("ALTER TABLE salonos.llm_usage ENABLE ROW LEVEL SECURITY")
    _x("ALTER TABLE salonos.llm_usage FORCE ROW LEVEL SECURITY")
    me = f"{PRIV}.current_profile_id()"
    run_of_caller = (
        "EXISTS (SELECT 1 FROM salonos.agent_runs r WHERE r.organization_id = llm_usage.organization_id "
        "AND r.branch_id = llm_usage.branch_id AND r.id = llm_usage.run_id"
    )
    _x(f"""CREATE POLICY llm_usage_select ON salonos.llm_usage FOR SELECT TO {APP_ROLE}
           USING ({run_of_caller}))""")
    _x(f"""CREATE POLICY llm_usage_insert ON salonos.llm_usage FOR INSERT TO {APP_ROLE}
           WITH CHECK ({run_of_caller} AND r.requested_by = {me} AND r.status = 'running'))""")

    _x(f"GRANT SELECT, INSERT ON salonos.llm_usage TO {APP_ROLE}")
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON salonos.llm_usage FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.reject_llm_usage_mutation() FROM PUBLIC")


def downgrade() -> None:
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.llm_usage) THEN
                RAISE EXCEPTION 'downgrade refused: llm_usage holds metering records';
            END IF;
        END $$
    """)
    _x("DROP TABLE IF EXISTS salonos.llm_usage")
    _x(f"DROP FUNCTION IF EXISTS {PRIV}.reject_llm_usage_mutation()")
