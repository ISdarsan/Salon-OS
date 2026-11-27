"""Index review (final build Phase 4): the hot lookups have an index that serves them.

Scope, stated plainly: this checks the parent-to-child lookups the application really performs (rows of a document by the document's id,
a person's login by their profile, the work queues the worker polls, recent history). An index serves a lookup when its first column is
the key, or its second after the tenant column `organization_id` (every query carries the tenant). Secondary reference columns
(for example `branch_id` on a history row, `product_id` on a line) are deliberately NOT indexed: nothing looks rows up by them, their
parents are never deleted (they are deactivated), and an index would only slow every write.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.db.session import Database

# (table, key column) looked up by the application. Stock history is always read per branch and product, which the
# (organization, branch, product, time) index serves; the outbox is polled by availability time (a partial index on pending rows).
HOT: list[tuple[str, str]] = [
    ("invoice_lines", "invoice_id"),
    ("payments", "invoice_id"),
    ("payments", "branch_id"),
    ("appointment_services", "appointment_id"),
    ("appointments", "branch_id"),
    ("appointments", "customer_id"),
    ("appointments", "staff_id"),
    ("goods_receipt_lines", "receipt_id"),
    ("purchase_order_lines", "purchase_order_id"),
    ("service_consumption_lines", "consumption_id"),
    ("stock_movements", "branch_id"),
    ("customers", "user_profile_id"),
    ("staff_members", "user_profile_id"),
    ("memberships", "user_id"),
    ("scenario_steps", "case_id"),
    ("complaint_messages", "complaint_id"),
    ("review_responses", "review_id"),
    ("payroll_lines", "run_id"),
    ("attendance_records", "staff_id"),
    ("leave_requests", "staff_id"),
    ("expenses", "branch_id"),
    ("agent_proposals", "run_id"),
    ("agent_runs", "parent_run_id"),
    ("notification_outbox", "available_at"),
    ("audit_logs", "organization_id"),
]

QUERY = """
SELECT EXISTS (
    SELECT 1 FROM pg_index i
    JOIN pg_class t ON t.oid = i.indrelid
    JOIN pg_namespace n ON n.oid = t.relnamespace AND n.nspname = 'salonos'
    JOIN pg_attribute k ON k.attrelid = t.oid AND k.attname = :col
    LEFT JOIN pg_attribute o ON o.attrelid = t.oid AND o.attname = 'organization_id'
    WHERE t.relname = :tbl AND i.indisvalid
      AND (i.indkey[0] = k.attnum OR (i.indkey[0] = o.attnum AND i.indkey[1] = k.attnum))
), EXISTS (SELECT 1 FROM pg_class t JOIN pg_namespace n ON n.oid = t.relnamespace AND n.nspname = 'salonos'
           WHERE t.relname = :tbl AND t.relkind = 'r')
"""


def test_the_hot_lookups_are_served_by_an_index(database: Database) -> None:
    missing: list[tuple[str, str]] = []
    unknown: list[tuple[str, str]] = []
    with database.admin_connection() as connection:
        for table, column in HOT:
            indexed, exists = connection.execute(text(QUERY), {"tbl": table, "col": column}).one()
            if not exists:
                unknown.append((table, column))
            elif not indexed:
                missing.append((table, column))
        connection.rollback()
    assert not unknown, f"stale entries (table does not exist): {unknown}"
    assert not missing, f"lookups without a serving index: {missing}"


@pytest.mark.parametrize(
    "table", ["audit_logs", "notification_outbox", "agent_runs", "business_events"]
)
def test_the_queue_and_history_tables_have_more_than_a_primary_key(
    database: Database, table: str
) -> None:
    with database.admin_connection() as connection:
        count = connection.execute(
            text("SELECT count(*) FROM pg_indexes WHERE schemaname = 'salonos' AND tablename = :t"),
            {"t": table},
        ).scalar_one()
        connection.rollback()
    assert count >= 2
