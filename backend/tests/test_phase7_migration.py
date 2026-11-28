"""Migration 0006 is additive and reversible on a scratch database (never a hosted one)."""

from alembic import command

from tests.test_phase4_migration import _config, _scalar, _tables, scratch_url  # noqa: F401

PHASE7_TABLES = {
    "unit_conversions",
    "inventory_settings",
    "suppliers",
    "product_inventory_profiles",
    "branch_stock_settings",
    "stock_batches",
    "stock_movements",
    "stock_levels",
    "purchase_orders",
    "purchase_order_lines",
    "goods_receipts",
    "goods_receipt_lines",
    "stock_transfers",
    "stock_transfer_lines",
    "service_consumptions",
    "service_consumption_lines",
    "invoice_stock_postings",
    "inventory_import_batches",
}


def test_0006_is_additive_reversible_and_seeds_only_unit_definitions(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0005_billing_payments")
    before = _tables(scratch_url)
    permissions_before = int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
    invoices_columns = str(
        _scalar(
            scratch_url,
            "SELECT string_agg(column_name, ',' ORDER BY column_name) FROM information_schema.columns "
            "WHERE table_schema = 'salonos' AND table_name = 'invoice_lines'",
        )
    )
    assert not PHASE7_TABLES & before

    command.upgrade(config, "head")
    assert _tables(scratch_url) >= PHASE7_TABLES
    assert (
        int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
        == permissions_before
        + 12
        + 2
        + 19  # inventory (12) + 0008: user.manage_staff, staff.contact.read + 0010: payroll/advances/expenses (19)
        + 16  # 0012: complaints and reviews (16)
        + 6  # 0013: reports (6)
        + 3  # 0016: agent.read, agent.run, agent.approve (3)
        + 1  # 0017: agent.configure (1)
        + 2  # 0026: inventory.consume.own and inventory.consume.review (2)
        + 1  # 0027: cash.verify (1)
        + 1  # 0028: advance.review (1)
        + 0  # 0029: expense.verify added, expense.approve removed (net 0)
        + 2  # 0030: review.invite and complaint.escalation (2)
        + 2  # 0031: churn.view and marketing.send (2)
        + 3  # 0035: leave.final, salary.draft and payroll.resolve_day (3)
    )
    # the physical unit definitions are the only seeded rows: no quantity, supplier, threshold, rule or price
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.unit_conversions") == 6
    for table in PHASE7_TABLES - {"unit_conversions"}:
        assert _scalar(scratch_url, f"SELECT count(*) FROM salonos.{table}") == 0, table

    command.downgrade(config, "0005_billing_payments")
    assert _tables(scratch_url) == before
    assert (
        int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
        == permissions_before
    )
    # the existing Phase 6 table was never altered by this migration
    assert (
        str(
            _scalar(
                scratch_url,
                "SELECT string_agg(column_name, ',' ORDER BY column_name) FROM information_schema.columns "
                "WHERE table_schema = 'salonos' AND table_name = 'invoice_lines'",
            )
        )
        == invoices_columns
    )

    command.upgrade(config, "head")  # and it can be applied again
    assert _tables(scratch_url) >= PHASE7_TABLES
