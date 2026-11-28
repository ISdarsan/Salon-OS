"""Migration 0009 (delegation lifecycle + composite customer-link key): additive, backfills orphans, reversible.

Disposable synthetic databases only. The S-1 guard body, every policy and every S-1 trigger must be exactly what 0008
left, before, after the upgrade, after the downgrade and after the re-upgrade."""

import re
from typing import Any

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from tests.helpers import _grant, _person
from tests.test_access_hardening_migration import _query
from tests.test_phase4_migration import _config, _scalar, scratch_url  # noqa: F401

GUARD = "SELECT pg_get_functiondef('salonos_private.guard_membership_change()'::regprocedure)"
AUDIT_FN = "SELECT pg_get_functiondef('salonos_private.audit_membership_change()'::regprocedure)"
POLICIES = (
    "SELECT tablename, policyname, cmd, coalesce(qual, ''), coalesce(with_check, '') "
    "FROM pg_policies WHERE schemaname = 'salonos' ORDER BY 1, 2"
)
TRIGGERS = (
    "SELECT tgname, tgrelid::regclass::text, tgenabled FROM pg_trigger WHERE NOT tgisinternal "
    "AND tgname LIKE 'trg_%' ORDER BY 1"
)
NEW_TRIGGERS = {"trg_memberships_lifecycle_guard", "trg_memberships_lifecycle_cascade"}
MEMBERS = (
    "SELECT id, organization_id, branch_id, user_id, role_id FROM salonos.memberships ORDER BY id"
)
PARENTS = (
    "SELECT m.id, m.status FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id "
    "WHERE r.key <> 'delegate_staff_admin' ORDER BY 1"
)
STATES = (
    "SELECT up.email, r.key, m.status, m.suspended_by_parent FROM salonos.memberships m "
    "JOIN salonos.roles r ON r.id = m.role_id JOIN salonos.user_profiles up ON up.id = m.user_id "
    "WHERE r.key = 'delegate_staff_admin' ORDER BY 1"
)
STATES_0008 = STATES.replace(", m.suspended_by_parent", "")


def _squash(sql: str) -> str:
    return " ".join(re.sub(r"--[^\n]*", "", sql).split())


def _seed_delegations(url: str) -> dict[str, Any]:
    engine = create_engine(url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('D Org', 'd-org') RETURNING id"
            )
        ).scalar_one()
        other_org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('E Org', 'e-org') RETURNING id"
            )
        ).scalar_one()
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'B1', 'B1') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        # Managers with a delegation, in the states an unfixed 0008 database can hold
        for label, parent_status, delegation_status in (
            ("ok", "active", "active"),
            ("parent_suspended", "suspended", "active"),
            ("parent_revoked", "revoked", "active"),
            ("independent", "active", "suspended"),
        ):
            person = _person(c, f"d_{label}")
            _grant(c, person, org, "branch_manager", branch)
            _grant(c, person, org, "delegate_staff_admin", branch)
            for role, status in (
                ("branch_manager", parent_status),
                ("delegate_staff_admin", delegation_status),
            ):
                c.execute(
                    text(
                        "UPDATE salonos.memberships m SET status = :s FROM salonos.roles r "
                        "WHERE r.id = m.role_id AND r.key = :r AND m.user_id = :u"
                    ),
                    {"s": status, "r": role, "u": person.profile_id},
                )
        orphan = _person(c, "d_no_parent")  # a delegation that never had a Manager membership
        _grant(c, orphan, org, "delegate_staff_admin", branch)
        customer = c.execute(
            text(
                "INSERT INTO salonos.customers (organization_id, full_name) VALUES (:o, 'Other Tenant') RETURNING id"
            ),
            {"o": other_org},
        ).scalar_one()
    engine.dispose()
    return {"org": org, "other_org": other_org, "branch": branch, "customer": customer}


def _by_person(rows: list[tuple[Any, ...]], index: int) -> dict[str, Any]:
    return {str(r[0]).split(".")[0]: r[index] for r in rows}


def test_0009_fixes_orphans_keeps_s1_intact_and_is_reversible(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0008_role_access_management")
    seeded = _seed_delegations(scratch_url)
    guard_0008 = _squash(str(_scalar(scratch_url, GUARD)))
    audit_fn_0008 = _squash(str(_scalar(scratch_url, AUDIT_FN)))
    policies_0008 = _query(scratch_url, POLICIES)
    triggers_0008 = _query(scratch_url, TRIGGERS)
    members_before = _query(scratch_url, MEMBERS)
    parents_before = _query(scratch_url, PARENTS)
    audit_before = int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.audit_logs")))

    # ---- upgrade
    command.upgrade(config, "0009_delegation_lifecycle")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0009_delegation_lifecycle"
    )
    rows = _query(scratch_url, STATES)
    assert {k: (v[2], v[3]) for k, v in ((str(r[0]).split(".")[0], r) for r in rows)} == {
        "d_ok": ("active", False),
        "d_parent_suspended": ("suspended", True),  # suspended by its parent, comes back with it
        "d_parent_revoked": ("revoked", False),
        "d_independent": ("suspended", False),  # suspended on its own: stays so
        "d_no_parent": ("revoked", False),
    }
    # nothing deleted, no parent changed; the S-1 guard, audit function, policies and triggers are exactly as before
    assert _query(scratch_url, MEMBERS) == members_before
    assert _query(scratch_url, PARENTS) == parents_before
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_0008
    assert _squash(str(_scalar(scratch_url, AUDIT_FN))) == audit_fn_0008
    assert _query(scratch_url, POLICIES) == policies_0008
    triggers_now = _query(scratch_url, TRIGGERS)
    assert set(triggers_0008) <= set(triggers_now)
    assert {t[0] for t in triggers_now} - {t[0] for t in triggers_0008} == NEW_TRIGGERS
    assert all(t[2] == "O" for t in triggers_now)  # all enabled
    # the backfill was audited and nothing was removed from the audit log
    assert int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.audit_logs"))) > audit_before
    # the composite key refuses a link that mixes organizations (a customer of another tenant)
    engine = create_engine(scratch_url)
    try:
        with engine.connect() as c, pytest.raises(IntegrityError):
            c.execute(
                text(
                    "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) "
                    "VALUES (:c, :b, :o)"
                ),
                {"c": seeded["customer"], "b": seeded["branch"], "o": seeded["org"]},
            )
    finally:
        engine.dispose()

    # ---- downgrade: only 0009's own objects go; S-1 objects and every membership stay
    command.downgrade(config, "0008_role_access_management")
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_0008
    assert _query(scratch_url, POLICIES) == policies_0008
    assert _query(scratch_url, TRIGGERS) == triggers_0008
    assert _query(scratch_url, MEMBERS) == members_before
    assert (
        _scalar(
            scratch_url,
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'salonos' "
            "AND table_name = 'memberships' AND column_name = 'suspended_by_parent'",
        )
        == 0
    )
    assert _by_person(_query(scratch_url, STATES_0008), 2) == {
        "d_ok": "active",
        "d_parent_suspended": "suspended",  # stays suspended: the safe direction
        "d_parent_revoked": "revoked",
        "d_independent": "suspended",
        "d_no_parent": "revoked",
    }

    # ---- and it applies again
    command.upgrade(config, "0009_delegation_lifecycle")
    assert {t[0] for t in _query(scratch_url, TRIGGERS)} >= NEW_TRIGGERS
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_0008
    assert _query(scratch_url, POLICIES) == policies_0008
