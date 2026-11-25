"""Migration 0016 (agent runtime): additive, reversible, refuses to discard agent history, least privilege."""

from alembic import command
from sqlalchemy import create_engine, text

from tests.test_access_hardening_migration import _query
from tests.test_delegation_lifecycle_migration import POLICIES, TRIGGERS
from tests.test_phase4_migration import _config, _scalar, scratch_url  # noqa: F401
from tests.test_reports_migration import BUNDLES, TABLES

NEW_TABLES = {"agent_runs", "agent_tool_calls", "agent_proposals"}
NEW_GRANTS = {
    (role, perm)
    for role in ("owner", "branch_manager")
    for perm in ("agent.read", "agent.run", "agent.approve")
}


def test_0016_is_additive_reversible_and_refuses_to_discard_runs(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0015_hr_accountant_addons")
    tables_before = {r[0] for r in _query(scratch_url, TABLES)}
    policies_before = set(_query(scratch_url, POLICIES))
    triggers_before = set(_query(scratch_url, TRIGGERS))
    bundles_before = set(_query(scratch_url, BUNDLES))

    command.upgrade(config, "0016_agent_runtime")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0016_agent_runtime"
    )
    tables_now = {r[0] for r in _query(scratch_url, TABLES)}
    assert tables_now == tables_before | NEW_TABLES and len(tables_now) == 91
    # nothing earlier is weakened or removed
    assert policies_before <= set(_query(scratch_url, POLICIES))
    assert triggers_before <= set(_query(scratch_url, TRIGGERS))
    bundles_now = set(_query(scratch_url, BUNDLES))
    assert bundles_before <= bundles_now
    assert bundles_now - bundles_before == NEW_GRANTS  # nobody else is granted anything

    for table in NEW_TABLES:
        assert (
            _scalar(
                scratch_url,
                f"SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = 'salonos.{table}'::regclass",
            )
            is True
        )
    # least privilege for the application role: no DELETE/TRUNCATE anywhere, the trail is insert-only
    privileges = {
        (t, p)
        for t, p in _query(
            scratch_url,
            "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
            "WHERE grantee = 'salonos_app' AND table_schema = 'salonos' AND table_name LIKE 'agent_%'",
        )
    }
    assert privileges == {
        ("agent_runs", "SELECT"),
        ("agent_runs", "INSERT"),
        ("agent_tool_calls", "SELECT"),
        ("agent_tool_calls", "INSERT"),
        ("agent_proposals", "SELECT"),
        ("agent_proposals", "INSERT"),
    }
    updatable = {
        (t, c)
        for t, c in _query(
            scratch_url,
            "SELECT table_name, column_name FROM information_schema.column_privileges "
            "WHERE grantee = 'salonos_app' AND table_schema = 'salonos' AND privilege_type = 'UPDATE' "
            "AND table_name LIKE 'agent_%'",
        )
    }
    assert {t for t, _ in updatable} == {"agent_runs", "agent_proposals"}
    assert not {c for t, c in updatable if t == "agent_runs"} & {
        "organization_id",
        "branch_id",
        "agent_key",
    }

    # downgrade is clean while empty
    command.downgrade(config, "0015_hr_accountant_addons")
    assert {r[0] for r in _query(scratch_url, TABLES)} == tables_before
    assert set(_query(scratch_url, BUNDLES)) == bundles_before

    # and refuses once a run exists
    command.upgrade(config, "0016_agent_runtime")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Mig Org', 'mig-org') RETURNING id"
            )
        ).scalar_one()
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code, city) "
                "VALUES (:o, 'B', 'B1', 'X') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        user = c.execute(
            text(
                "INSERT INTO salonos.user_profiles (auth_user_id, full_name, email) "
                "VALUES (gen_random_uuid(), 'M', 'm@example.test') RETURNING id"
            )
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO salonos.agent_runs (organization_id, branch_id, agent_key, agent_version, requested_by, "
                "idempotency_key) VALUES (:o, :b, 'runtime_probe', '1.0.0', :u, 'migration-test-key')"
            ),
            {"o": org, "b": branch, "u": user},
        )
    engine.dispose()
    try:
        command.downgrade(config, "0015_hr_accountant_addons")
    except Exception as exc:
        assert "agent runs exist" in str(exc)
    else:
        raise AssertionError("downgrade must refuse while agent runs exist")


# ------------------------------------------------------------------------------------------------ migration 0017
def test_0017_is_additive_least_privilege_reversible_and_refuses_to_discard_settings(
    scratch_url: str,  # noqa: F811
) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0016_agent_runtime")
    tables_before = {r[0] for r in _query(scratch_url, TABLES)}
    policy_names_before = {(t, n) for t, n, *_ in _query(scratch_url, POLICIES)}
    triggers_before = set(_query(scratch_url, TRIGGERS))
    bundles_before = set(_query(scratch_url, BUNDLES))

    command.upgrade(config, "0017_agent_policy")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0017_agent_policy"
    )
    tables_now = {r[0] for r in _query(scratch_url, TABLES)}
    assert tables_now == tables_before | {"agent_organization_settings"} and len(tables_now) == 92
    # no policy disappears; the ONE deliberate rewrite is agent_proposals_update (risk tier + completed run), see 0017
    assert policy_names_before <= {(t, n) for t, n, *_ in _query(scratch_url, POLICIES)}
    assert triggers_before <= set(_query(scratch_url, TRIGGERS))
    assert bundles_before <= set(_query(scratch_url, BUNDLES))
    # ...and only the Owner gained anything: agent.configure
    assert set(_query(scratch_url, BUNDLES)) - bundles_before == {("owner", "agent.configure")}

    # fail-closed defaults: a proposal without a tier is consequential; the tier is constrained
    assert "consequential" in str(
        _scalar(
            scratch_url,
            "SELECT column_default FROM information_schema.columns "
            "WHERE table_name = 'agent_proposals' AND column_name = 'risk'",
        )
    )
    constraints = {
        r[0]
        for r in _query(
            scratch_url,
            "SELECT conname FROM pg_constraint WHERE conrelid = 'salonos.agent_proposals'::regclass",
        )
    }
    assert {"ck_agent_proposals_risk", "ck_agent_proposals_self_decision"} <= constraints
    assert "ck_agent_proposals_no_self_decision" not in constraints

    # the new table: forced RLS, no DELETE, only `enabled`/`updated_by` updatable, no way to touch organization or agent
    assert (
        _scalar(
            scratch_url,
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE oid = 'salonos.agent_organization_settings'::regclass",
        )
        is True
    )
    assert {
        p
        for (p,) in _query(
            scratch_url,
            "SELECT privilege_type FROM information_schema.role_table_grants WHERE grantee = 'salonos_app' "
            "AND table_schema = 'salonos' AND table_name = 'agent_organization_settings'",
        )
    } == {"SELECT", "INSERT"}
    assert {
        c
        for (c,) in _query(
            scratch_url,
            "SELECT column_name FROM information_schema.column_privileges WHERE grantee = 'salonos_app' "
            "AND table_schema = 'salonos' AND table_name = 'agent_organization_settings' "
            "AND privilege_type = 'UPDATE'",
        )
    } == {"enabled", "updated_by"}
    # the risk column is not updatable by the application role: an agent or approver cannot change a tier
    assert "risk" not in {
        c
        for (c,) in _query(
            scratch_url,
            "SELECT column_name FROM information_schema.column_privileges WHERE grantee = 'salonos_app' "
            "AND table_schema = 'salonos' AND table_name = 'agent_proposals' AND privilege_type = 'UPDATE'",
        )
    }

    # clean downgrade while the settings are empty ...
    command.downgrade(config, "0016_agent_runtime")
    assert {r[0] for r in _query(scratch_url, TABLES)} == tables_before
    assert set(_query(scratch_url, BUNDLES)) == bundles_before

    # ... and a refusal once an organization has opted an agent in
    command.upgrade(config, "0017_agent_policy")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Mig Org 17', 'mig-org-17') RETURNING id"
            )
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO salonos.agent_organization_settings (organization_id, agent_key, enabled) VALUES (:o, 'inventory', true)"
            ),
            {"o": org},
        )
    engine.dispose()
    try:
        command.downgrade(config, "0016_agent_runtime")
    except Exception as exc:
        assert "downgrade refused" in str(exc)
    else:
        raise AssertionError("downgrade must refuse while agent settings exist")


# ------------------------------------------------------------------------------------------------ migration 0018
def test_0018_adds_an_append_only_usage_table_without_touching_anything_else(
    scratch_url: str,  # noqa: F811
) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0017_agent_policy")
    tables_before = {r[0] for r in _query(scratch_url, TABLES)}
    policies_before = {(t, n) for t, n, *_ in _query(scratch_url, POLICIES)}
    bundles_before = set(_query(scratch_url, BUNDLES))

    command.upgrade(config, "0018_llm_usage")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0018_llm_usage"
    )
    tables_now = {r[0] for r in _query(scratch_url, TABLES)}
    assert tables_now == tables_before | {"llm_usage"} and len(tables_now) == 93
    assert policies_before <= {
        (t, n) for t, n, *_ in _query(scratch_url, POLICIES)
    }  # nothing rewritten
    assert set(_query(scratch_url, BUNDLES)) == bundles_before  # no permission changed
    assert (
        _scalar(
            scratch_url,
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = 'salonos.llm_usage'::regclass",
        )
        is True
    )
    # append-only for the application role: SELECT + INSERT, nothing else
    assert {
        p
        for (p,) in _query(
            scratch_url,
            "SELECT privilege_type FROM information_schema.role_table_grants WHERE grantee = 'salonos_app' "
            "AND table_schema = 'salonos' AND table_name = 'llm_usage'",
        )
    } == {"SELECT", "INSERT"}
    # it holds metering only: no column could carry a prompt or an answer
    columns = {
        c
        for (c,) in _query(
            scratch_url,
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'salonos' AND table_name = 'llm_usage'",
        )
    }
    assert (
        not {c for c in columns if "prompt" in c and "token" not in c}
        and not {"response", "answer", "content", "text"} & columns
    )

    command.downgrade(config, "0017_agent_policy")
    assert {r[0] for r in _query(scratch_url, TABLES)} == tables_before

    # a downgrade must refuse to discard metering records
    command.upgrade(config, "0018_llm_usage")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Mig Org 18', 'mig-org-18') RETURNING id"
            )
        ).scalar_one()
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code, city) "
                "VALUES (:o, 'B', 'B18', 'X') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        user = c.execute(
            text(
                "INSERT INTO salonos.user_profiles (auth_user_id, full_name, email) "
                "VALUES (gen_random_uuid(), 'M', 'm18@example.test') RETURNING id"
            )
        ).scalar_one()
        run = c.execute(
            text(
                "INSERT INTO salonos.agent_runs (organization_id, branch_id, agent_key, agent_version, requested_by, "
                "idempotency_key) VALUES (:o, :b, 'runtime_probe', '1.0.0', :u, 'migration-test-key18') RETURNING id"
            ),
            {"o": org, "b": branch, "u": user},
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO salonos.llm_usage (organization_id, branch_id, run_id, attempt, seq, agent_key, purpose, provider, model, tier, external, outcome) "
                "VALUES (:o, :b, :r, 1, 1, 'x', 'reason', 'ollama', 'm', 'default', false, 'succeeded')"
            ),
            {"o": org, "b": branch, "r": run},
        )
    try:
        command.downgrade(config, "0017_agent_policy")
    except Exception as exc:
        assert "downgrade refused" in str(exc)
    else:
        raise AssertionError("downgrade must refuse while usage records exist")
    engine.dispose()
