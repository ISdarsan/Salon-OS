"""Migration 0012 (complaints and reviews): additive, reversible, refuses to lose customer feedback."""

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.test_access_hardening_migration import _query
from tests.test_delegation_lifecycle_migration import GUARD, POLICIES, TRIGGERS, _squash
from tests.test_phase4_migration import _config, _scalar, scratch_url  # noqa: F401

TABLES = "SELECT tablename FROM pg_tables WHERE schemaname = 'salonos' ORDER BY 1"
BUNDLES = (
    "SELECT r.key, p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
    "JOIN salonos.permissions p ON p.id = rp.permission_id ORDER BY 1, 2"
)
NEW_TABLES = {
    "feedback_settings",
    "feedback_branch_settings",
    "complaint_categories",
    "reviews",
    "complaints",
    "complaint_messages",
    "complaint_status_history",
    "review_responses",
    "review_moderation_history",
}


def _org(url: str) -> str:
    """An organization written under the 0011 schema (before the complaint tables exist)."""
    engine = create_engine(url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Old Org', 'old-org') RETURNING id"
            )
        ).scalar_one()
    engine.dispose()
    return str(org)


def test_0012_is_additive_reversible_and_keeps_earlier_security(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0011_payroll_payments")
    org = _org(scratch_url)
    tables_0011 = {r[0] for r in _query(scratch_url, TABLES)}
    guard_0011 = _squash(str(_scalar(scratch_url, GUARD)))
    policies_0011 = set(_query(scratch_url, POLICIES))
    triggers_0011 = set(_query(scratch_url, TRIGGERS))
    bundles_0011 = set(_query(scratch_url, BUNDLES))

    command.upgrade(config, "0012_complaints_reviews")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0012_complaints_reviews"
    )
    tables_now = {r[0] for r in _query(scratch_url, TABLES)}
    assert tables_now == tables_0011 | NEW_TABLES and len(tables_now) == 87
    for table in NEW_TABLES:
        assert _query(
            scratch_url,
            f"SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = 'salonos.{table}'::regclass",
        ) == [(True, True)], table
    # earlier security objects are untouched or only extended
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_0011
    assert policies_0011 <= set(_query(scratch_url, POLICIES))
    assert triggers_0011 <= set(_query(scratch_url, TRIGGERS))
    # permissions are only ADDED: nothing was removed from any role, nothing granted outside the plan
    bundles_now = set(_query(scratch_url, BUNDLES))
    assert bundles_0011 <= bundles_now
    added = {pair for pair in bundles_now - bundles_0011}
    assert {r for r, _ in added} == {"owner", "branch_manager", "staff", "customer", "front_desk"}
    assert {p for r, p in added if r == "customer"} == {
        "complaint.submit",
        "complaint.read_own",
        "review.submit",
        "review.read_own",
    }
    assert {p for r, p in added if r == "staff"} == {
        "complaint.read_involved",
        "complaint.note",
        "review.read_about_me",
    }
    assert {p for r, p in added if r == "front_desk"} == {"complaint.log", "complaint.read"}
    assert len({p for r, p in added if r == "owner"}) == 16
    assert not {p for r, p in added if r == "branch_manager"} & {
        "complaint.category.manage",
        "feedback.configure",
    }
    # the existing organization got its settings row and the eight default categories
    assert (
        _scalar(
            scratch_url,
            f"SELECT complaint_reopen_days FROM salonos.feedback_settings WHERE organization_id = '{org}'",
        )
        == 14
    )
    assert (
        _scalar(
            scratch_url,
            f"SELECT count(*) FROM salonos.complaint_categories WHERE organization_id = '{org}'",
        )
        == 8
    )
    # the application role: append-only message tables, history tables written by triggers only
    grants = _query(
        scratch_url,
        "SELECT table_name, privilege_type FROM information_schema.role_table_grants WHERE table_schema = 'salonos' "
        "AND grantee = 'salonos_app' AND table_name IN ('complaint_messages', 'complaint_status_history', "
        "'review_responses', 'review_moderation_history') ORDER BY 1, 2",
    )
    assert grants == [
        ("complaint_messages", "INSERT"),
        ("complaint_messages", "SELECT"),
        ("complaint_status_history", "SELECT"),
        ("review_moderation_history", "SELECT"),
        ("review_responses", "INSERT"),
        ("review_responses", "SELECT"),
    ]

    # a clean downgrade (no complaint or review data, default settings) restores the 0011 state exactly
    command.downgrade(config, "0011_payroll_payments")
    assert {r[0] for r in _query(scratch_url, TABLES)} == tables_0011
    assert set(_query(scratch_url, BUNDLES)) == bundles_0011
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_0011
    assert set(_query(scratch_url, POLICIES)) == policies_0011
    assert set(_query(scratch_url, TRIGGERS)) == triggers_0011
    assert (
        _scalar(
            scratch_url,
            "SELECT count(*) FROM pg_proc WHERE pronamespace = 'salonos_private'::regnamespace "
            "AND proname IN ('guard_complaint', 'guard_review', 'complaint_involves_me', 'complaint_customer_names', "
            "'review_customer_names', 'customer_login', 'seed_organization_feedback')",
        )
        == 0
    )

    # re-upgrading works and re-seeds the existing organization
    command.upgrade(config, "0012_complaints_reviews")
    assert (
        _scalar(
            scratch_url,
            f"SELECT count(*) FROM salonos.complaint_categories WHERE organization_id = '{org}'",
        )
        == 8
    )


def test_0012_downgrade_refuses_to_lose_complaints_reviews_or_settings(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0012_complaints_reviews")
    org = _org(scratch_url)
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        c.execute(
            text(
                "UPDATE salonos.feedback_settings SET public_review_url = 'https://reviews.example.test/x' "
                "WHERE organization_id = :o"
            ),
            {"o": org},
        )
    engine.dispose()
    with pytest.raises(Exception, match="downgrade refused"):
        command.downgrade(config, "0011_payroll_payments")
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM pg_tables WHERE tablename = 'complaints'") == 1
    )
    # a recorded complaint refuses it as well
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        c.execute(
            text(
                "UPDATE salonos.feedback_settings SET public_review_url = NULL WHERE organization_id = :o"
            ),
            {"o": org},
        )
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'B', 'B1') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        customer = c.execute(
            text(
                "INSERT INTO salonos.customers (organization_id, full_name) VALUES (:o, 'C') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        category = c.execute(
            text("SELECT id FROM salonos.complaint_categories WHERE organization_id = :o LIMIT 1"),
            {"o": org},
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO salonos.complaints (organization_id, branch_id, customer_id, category_id, subject, "
                "description) VALUES (:o, :b, :c, :k, 'S', 'D')"
            ),
            {"o": org, "b": branch, "c": customer, "k": category},
        )
    engine.dispose()
    with pytest.raises(Exception, match="downgrade refused"):
        command.downgrade(config, "0011_payroll_payments")
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM salonos.complaints") == 1
    )  # nothing was dropped: the refusal comes first
    with pytest.raises(DBAPIError):  # and the table still enforces its rules
        engine = create_engine(scratch_url)
        with engine.begin() as c:
            c.execute(text("UPDATE salonos.complaint_status_history SET reason = 'x'"))
