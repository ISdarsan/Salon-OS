"""C4 fixes, item 3: the branch Manager may decide the S2 and S3 proposals of a case they started themselves.

The rule "a consequential proposal needs a different person than the one who started the run" stays for everything else.
Two scenario actions are exempt, named in the database (a constraint and the row-level-security policy), not in a
column an agent could set:

  * `scheduling.reassign_booking` (S2): moves ONE booking to a stylist the code listed as free; the normal assignment
    service re-checks the schedule when it runs.
  * `cx.complaint_followup` (S3): queues a follow-up message from an approved template (a draft until the owner approves
    the wording, D-077).

The decider still needs `agent.approve` AT THE PROPOSAL'S BRANCH and the action's own permission, the run must be
completed, and every decision and execution is audited (`self_decided: true`). Adding another action here needs a new
migration on purpose.

Revision ID: 0034_scenario_self_decision
Revises: 0033_vision
Create Date: 2026-12-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0034_scenario_self_decision"
down_revision: str | None = "0033_vision"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"
APP_ROLE = "salonos_app"
EXEMPT = "action_key IN ('scheduling.reassign_booking', 'cx.complaint_followup')"


def _x(sql: str) -> None:
    op.execute(sql)


def _policy(exempt: bool) -> None:
    me = f"{PRIV}.current_profile_id()"
    self_ok = f"(risk = 'advisory' OR {EXEMPT} OR requested_by <> {me})" if exempt else f"(risk = 'advisory' OR requested_by <> {me})"
    _x("DROP POLICY agent_proposals_update ON salonos.agent_proposals")
    _x(f"""CREATE POLICY agent_proposals_update ON salonos.agent_proposals FOR UPDATE TO {APP_ROLE}
           USING ({PRIV}.has_permission(organization_id, branch_id, 'agent.approve')
                  AND {self_ok}
                  AND (required_permission IS NULL
                       OR {PRIV}.has_permission(organization_id, branch_id, required_permission))
                  AND EXISTS (SELECT 1 FROM salonos.agent_runs r
                               WHERE r.organization_id = agent_proposals.organization_id
                                 AND r.branch_id = agent_proposals.branch_id
                                 AND r.id = agent_proposals.run_id AND r.status = 'completed'))
           WITH CHECK (decided_by = {me} AND {self_ok})""")


def upgrade() -> None:
    _x("ALTER TABLE salonos.agent_proposals DROP CONSTRAINT ck_agent_proposals_self_decision")
    _x(
        "ALTER TABLE salonos.agent_proposals ADD CONSTRAINT ck_agent_proposals_self_decision "
        f"CHECK (risk = 'advisory' OR {EXEMPT} OR decided_by IS NULL OR decided_by <> requested_by)"
    )
    _policy(True)


def downgrade() -> None:
    _x(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.agent_proposals
                        WHERE risk <> 'advisory' AND {EXEMPT} AND decided_by IS NOT NULL AND decided_by = requested_by) THEN
                RAISE EXCEPTION 'downgrade refused: scenario self-decisions exist';
            END IF;
        END $$
    """)
    _x("ALTER TABLE salonos.agent_proposals DROP CONSTRAINT ck_agent_proposals_self_decision")
    _x(
        "ALTER TABLE salonos.agent_proposals ADD CONSTRAINT ck_agent_proposals_self_decision "
        "CHECK (risk = 'advisory' OR decided_by IS NULL OR decided_by <> requested_by)"
    )
    _policy(False)
