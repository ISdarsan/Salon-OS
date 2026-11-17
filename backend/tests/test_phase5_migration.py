"""Migration 0004 is additive and reversible on a scratch database (never a hosted one)."""

from alembic import command

from tests.test_phase4_migration import _config, _scalar, _tables, scratch_url  # noqa: F401  (fixture re-used)

PHASE5_TABLES = {
    "organization_portal_settings",
    "customer_link_requests",
    "customer_link_candidates",
    "consent_versions",
    "customer_consents",
    "privacy_requests",
    "privacy_request_events",
}


def test_0004_is_additive_and_reversible(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0003_scheduling_workforce")
    before = _tables(scratch_url)
    permissions_before = int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
    assert not PHASE5_TABLES & before

    command.upgrade(config, "0004_customer_portal")
    assert _tables(scratch_url) >= PHASE5_TABLES
    assert (
        int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
        == permissions_before + 4
    )
    # nothing business-specific or legal is seeded
    for table in (
        "consent_versions",
        "customer_consents",
        "privacy_requests",
        "organization_portal_settings",
        "customer_link_requests",
    ):
        assert _scalar(scratch_url, f"SELECT count(*) FROM salonos.{table}") == 0, table
    # Phase 4 tables are untouched
    assert {"appointments", "customers", "leave_requests"} <= _tables(scratch_url)

    command.downgrade(config, "0003_scheduling_workforce")
    assert _tables(scratch_url) == before, "downgrade must remove exactly the tables 0004 added"
    assert (
        int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
        == permissions_before
    )
    # the helper widened by 0004 is restored to its Phase 4 behaviour
    body = str(
        _scalar(scratch_url, "SELECT prosrc FROM pg_proc WHERE proname = 'can_check_availability'")
    )
    assert "appointment.request" not in body

    command.upgrade(config, "0004_customer_portal")
    assert _tables(scratch_url) >= PHASE5_TABLES
