"""Stage 12 (local parts): a rate limit shared by every API instance, and a record of every worker cycle.

* `salonos_private.rate_limit_counters` + `salonos_private.rate_limit_hit(...)`: a sliding-window COUNTER (current window plus
  the weighted share of the previous one) kept in PostgreSQL, so N API workers share ONE allowance and a restart does not
  reset it. It holds no personal data: the key is the same opaque `class:user-uuid` / `ip:address` string the in-memory
  limiter uses, and rows older than two windows are deleted as a side effect. The application role may only CALL the
  function (definer, empty search_path); it cannot read or write the table.
* `salonos_private.worker_runs`: one row per background-worker cycle (when, how long, counts, which steps failed), written by the
  worker (owner connection) and read by the alert check. No tenant data; never exposed through the API.
* Nothing is applied to any hosted database by this file; applying it is a go-live step (docs/master/RELEASE_CHECKLIST.md).

Revision ID: 0038_shared_limit_worker_runs
Revises: 0037_queue_needs_proposal
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0038_shared_limit_worker_runs"
down_revision: str | None = "0037_queue_needs_proposal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE {PRIV}.rate_limit_counters (
            bucket text NOT NULL,
            window_start bigint NOT NULL,
            hits integer NOT NULL CHECK (hits >= 0),
            CONSTRAINT pk_rate_limit_counters PRIMARY KEY (bucket, window_start)
        )
        """
    )
    op.execute(f"CREATE INDEX ix_rate_limit_counters_window ON {PRIV}.rate_limit_counters (window_start)")
    op.execute(f"REVOKE ALL ON {PRIV}.rate_limit_counters FROM PUBLIC")
    op.execute(
        f"""
        CREATE FUNCTION {PRIV}.rate_limit_hit(
            p_key text, p_limit integer, p_window integer, p_now double precision
        ) RETURNS TABLE (allowed boolean, retry_after integer)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_window bigint := floor(p_now / p_window)::bigint;
            v_fraction double precision := (p_now - v_window * p_window) / p_window;
            v_prev integer;
            v_cur integer;
        BEGIN
            IF p_limit < 1 OR p_window < 1 OR length(p_key) > 200 THEN
                RAISE EXCEPTION 'invalid rate limit arguments' USING ERRCODE = 'invalid_parameter_value';
            END IF;
            SELECT c.hits INTO v_prev FROM {PRIV}.rate_limit_counters c
             WHERE c.bucket = p_key AND c.window_start = v_window - 1;
            INSERT INTO {PRIV}.rate_limit_counters AS c (bucket, window_start, hits)
                 VALUES (p_key, v_window, 1)
            ON CONFLICT (bucket, window_start) DO UPDATE SET hits = c.hits + 1
              RETURNING c.hits INTO v_cur;
            IF v_cur + coalesce(v_prev, 0) * (1 - v_fraction) > p_limit THEN
                -- refused hits are not counted (same as the in-memory limiter)
                UPDATE {PRIV}.rate_limit_counters c SET hits = c.hits - 1
                 WHERE c.bucket = p_key AND c.window_start = v_window;
                allowed := false;
                retry_after := greatest(1, ceil((1 - v_fraction) * p_window)::integer);
            ELSE
                allowed := true;
                retry_after := 0;
            END IF;
            IF random() < 0.01 THEN  -- housekeeping: nothing older than two windows is ever read
                DELETE FROM {PRIV}.rate_limit_counters c WHERE c.window_start < v_window - 2;
            END IF;
            RETURN NEXT;
        END $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {PRIV}.rate_limit_hit(text, integer, integer, double precision) FROM PUBLIC")
    op.execute(
        f"GRANT EXECUTE ON FUNCTION {PRIV}.rate_limit_hit(text, integer, integer, double precision) TO {APP_ROLE}"
    )

    op.execute(
        f"""
        CREATE TABLE {PRIV}.worker_runs (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            started_at timestamptz NOT NULL,
            finished_at timestamptz NOT NULL,
            counts jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            errors text[] NOT NULL DEFAULT '{{}}'
        )
        """
    )
    op.execute(f"CREATE INDEX ix_worker_runs_finished ON {PRIV}.worker_runs (finished_at DESC)")
    op.execute(f"REVOKE ALL ON {PRIV}.worker_runs FROM PUBLIC")


def downgrade() -> None:
    op.execute(f"DROP TABLE {PRIV}.worker_runs")
    op.execute(f"DROP FUNCTION {PRIV}.rate_limit_hit(text, integer, integer, double precision)")
    op.execute(f"DROP TABLE {PRIV}.rate_limit_counters")
