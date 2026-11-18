"""Migration 0005 is additive and reversible on a scratch database (never a hosted one)."""

from alembic import command

from tests.test_phase4_migration import _config, _scalar, _tables, scratch_url  # noqa: F401

PHASE6_TABLES = {
    "billing_settings",
    "branch_tax_settings",
    "invoice_counters",
    "invoices",
    "invoice_lines",
    "payments",
    "membership_cards",
    "cash_reconciliations",
}


def test_0005_is_additive_reversible_and_seeds_nothing(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0004_customer_portal")
    before = _tables(scratch_url)
    permissions_before = int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
    history_before = str(
        _scalar(
            scratch_url,
            "SELECT with_check FROM pg_policies WHERE policyname = 'appointment_status_history_insert'",
        )
    )
    assert not PHASE6_TABLES & before

    command.upgrade(config, "0005_billing_payments")
    assert _tables(scratch_url) >= PHASE6_TABLES
    assert (
        int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
        == permissions_before + 15
    )
    for table in PHASE6_TABLES:  # no tax rate, GST number, limit or counter is seeded
        assert _scalar(scratch_url, f"SELECT count(*) FROM salonos.{table}") == 0, table
    assert "appointment.request" in str(
        _scalar(
            scratch_url,
            "SELECT with_check FROM pg_policies WHERE policyname = 'appointment_status_history_insert'",
        )
    )

    command.downgrade(config, "0004_customer_portal")
    assert _tables(scratch_url) == before
    assert (
        int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
        == permissions_before
    )
    assert (
        str(
            _scalar(
                scratch_url,
                "SELECT with_check FROM pg_policies WHERE policyname = 'appointment_status_history_insert'",
            )
        )
        == history_before
    )
    command.upgrade(config, "head")
    assert _tables(scratch_url) >= PHASE6_TABLES
