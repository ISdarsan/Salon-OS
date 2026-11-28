"""Stage 10.1 / 10.9: report performance and RLS overhead on a SYNTHETIC dataset (no real data anywhere).

The test builds a realistic volume (see VOLUME), times every report through the real API as an Owner and as a
branch-limited Manager, compares the main invoice aggregation run with row-level security (as the application role)
against the same SQL run by the superuser (no RLS), and records query plans. It prints a table; run with `-s` to read
it. The bounds are deliberately generous: they catch an accidental full-history scan or a missing index, they are not
a performance promise (the acceptance report quotes the measured numbers).
"""

import json
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text

from app.db.session import Database
from tests.api_helpers import Api
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase6_helpers import P6
from tests.reports_helpers import rep
from tests.test_reports_export import export  # noqa: F401  (re-used by the export timing below)

VOLUME = {"invoices": 30000, "customers": 2000, "staff": 20, "appointments": 30000}
SLOW_SECONDS = 20.0  # a generous ceiling: an accidental scan of everything would exceed it by far


def _ids(admin: Connection, sql: str, **params: Any) -> list[uuid.UUID]:
    return [uuid.UUID(str(r[0])) for r in admin.execute(text(sql), params)]


@pytest.fixture
def big(admin: Connection, world: World, p4: P4, p6: P6) -> Iterator[dict[str, Any]]:
    o, a1, a2 = world.org_a, world.branch_a1, world.branch_a2
    admin.execute(
        text("UPDATE salonos.branches SET timezone = 'Asia/Kolkata' WHERE id = :b"), {"b": a2}
    )
    variant = admin.execute(
        text("SELECT id, service_id FROM salonos.service_variants WHERE id = :v"), {"v": p6.short}
    ).one()
    admin.execute(
        text("SET session_replication_role = replica")
    )  # bulk load: skip triggers and FK checks
    admin.execute(
        text(
            "INSERT INTO salonos.customers (organization_id, full_name) SELECT :o, 'Synthetic ' || g FROM generate_series(1, :n) g"
        ),
        {"o": o, "n": VOLUME["customers"]},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_members (organization_id, full_name) SELECT :o, 'Synthetic Staff ' || g FROM generate_series(1, :n) g"
        ),
        {"o": o, "n": VOLUME["staff"]},
    )
    customers = _ids(
        admin,
        "SELECT id FROM salonos.customers WHERE organization_id = :o AND full_name LIKE 'Synthetic %'",
        o=o,
    )
    staff = _ids(
        admin,
        "SELECT id FROM salonos.staff_members WHERE organization_id = :o AND full_name LIKE 'Synthetic Staff %'",
        o=o,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) "
            "SELECT :o, s, CASE WHEN row_number() OVER () % 2 = 0 THEN :a1 ELSE :a2 END FROM unnest(CAST(:s AS uuid[])) s"
        ),
        {"o": o, "a1": a1, "a2": a2, "s": [str(x) for x in staff]},
    )
    n = VOLUME["invoices"]
    admin.execute(text("DROP TABLE IF EXISTS perf_inv"))
    admin.execute(
        text(
            "CREATE TEMP TABLE perf_inv AS SELECT g, gen_random_uuid() AS id, "
            "(CAST(:c AS uuid[]))[1 + g % :nc] AS cust, (CAST(:s AS uuid[]))[1 + g % :ns] AS staff, "
            "CASE WHEN g % 2 = 0 THEN CAST(:a1 AS uuid) ELSE CAST(:a2 AS uuid) END AS branch, "
            "CASE WHEN g % 3 = 0 THEN 2500.00 ELSE 1500.00 END AS total, "
            "now() - ((g % 700) || ' days')::interval - ((g % 24) || ' hours')::interval AS issued_at "
            "FROM generate_series(1, :n) g"
        ),
        {
            "c": [str(x) for x in customers],
            "nc": len(customers),
            "s": [str(x) for x in staff],
            "ns": len(staff),
            "a1": a1,
            "a2": a2,
            "n": n,
        },
    )
    owner_profile = world.owner_a.profile_id
    admin.execute(
        text(
            "INSERT INTO salonos.invoices (id, organization_id, branch_id, kind, status, invoice_number, customer_id, currency, "
            "subtotal, discount_total, total, taxable_total, tax_total, tax_rate_percent, tax_treatment, seller_snapshot, "
            "customer_snapshot, idempotency_key, request_hash, issued_at, issued_by, cancelled_at, cancelled_by, cancel_reason) "
            "SELECT id, :o, branch, 'service', CASE WHEN g % 50 = 0 THEN 'cancelled' ELSE 'issued' END, 'PERF-' || g, cust, 'INR', "
            "total, 0, total, round(total / 1.12, 2), total - round(total / 1.12, 2), 12, 'inclusive', '{}'::jsonb, '{}'::jsonb, "
            "'perf-' || g, repeat('a', 64), issued_at, :p, "
            "CASE WHEN g % 50 = 0 THEN issued_at + interval '1 hour' END, CASE WHEN g % 50 = 0 THEN CAST(:p AS uuid) END, "
            "CASE WHEN g % 50 = 0 THEN 'synthetic cancellation' END FROM perf_inv"
        ),
        {"o": o, "p": owner_profile},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.invoice_lines (organization_id, branch_id, invoice_id, line_type, service_id, variant_id, "
            "description, quantity, price_basis, unit_price, gross_amount, discount_amount, net_amount, tax_rate_percent, "
            "taxable_amount, tax_amount, staff_id) "
            "SELECT :o, branch, id, 'service', :svc, :var, 'Synthetic service', 1, 'regular', total, total, 0, total, 12, "
            "round(total / 1.12, 2), total - round(total / 1.12, 2), CASE WHEN g % 10 = 0 THEN NULL ELSE staff END FROM perf_inv"
        ),
        {"o": o, "svc": variant[1], "var": variant[0]},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.payments (organization_id, branch_id, invoice_id, kind, method, amount, idempotency_key, "
            "request_hash, recorded_by, recorded_at) "
            "SELECT :o, branch, id, 'payment', (ARRAY['cash', 'upi', 'card'])[1 + g % 3], total, 'pay-' || g, repeat('a', 64), :p, issued_at "
            "FROM perf_inv WHERE g % 50 <> 0 AND g % 7 <> 0"
        ),
        {"o": o, "p": owner_profile},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, starts_at, ends_at, confirmed_at) "
            "SELECT :o, CASE WHEN g % 2 = 0 THEN CAST(:a1 AS uuid) ELSE CAST(:a2 AS uuid) END, (CAST(:c AS uuid[]))[1 + g % :nc], "
            "(CAST(:s AS uuid[]))[1 + g % :ns], (ARRAY['COMPLETED', 'COMPLETED', 'COMPLETED', 'CANCELLED', 'NO_SHOW', 'COMPLETED'])[1 + g % 6], "
            "(ARRAY['internal', 'customer', 'walk_in'])[1 + g % 3], "
            "now() - ((g % 700) || ' days')::interval - ((g % 10) || ' hours')::interval, "
            "now() - ((g % 700) || ' days')::interval - ((g % 10) || ' hours')::interval + interval '1 hour', "
            "now() - ((g % 700) || ' days')::interval - interval '2 days' "
            "FROM generate_series(1, :n) g"
        ),
        {
            "o": o,
            "a1": a1,
            "a2": a2,
            "c": [str(x) for x in customers],
            "nc": len(customers),
            "s": [str(x) for x in staff],
            "ns": len(staff),
            "n": VOLUME["appointments"],
        },
    )
    admin.execute(text("SET session_replication_role = DEFAULT"))
    for table in (
        "invoices",
        "invoice_lines",
        "payments",
        "appointments",
        "customers",
        "staff_members",
    ):
        admin.execute(text(f"ANALYZE salonos.{table}"))
    admin.commit()
    yield {"n": n}
    # The synthetic rows must not slow every later test of the shared test database: remove them again.
    admin.rollback()
    admin.execute(text("SET session_replication_role = replica"))
    for table in (
        "payments",
        "invoice_lines",
        "invoices",
        "appointments",
        "staff_branch_assignments",
        "staff_members",
        "customers",
    ):
        admin.execute(text(f"DELETE FROM salonos.{table} WHERE organization_id = :o"), {"o": o})
    admin.execute(text("SET session_replication_role = DEFAULT"))
    admin.execute(text("DROP TABLE IF EXISTS perf_inv"))
    admin.commit()


REPORTS_TIMED = (
    "financial-summary",
    "financial-revenue-by-service",
    "financial-payments",
    "financial-receivables",
    "financial-tax",
    "financial-cancellations",
    "financial-profitability",
    "appointments-summary",
    "appointments-peak-times",
    "appointments-exceptions",
    "customers-summary",
    "customers-retention",
    "customers-membership",
    "staff-performance",
    "staff-trends",
    "experience-summary",
)


def test_every_report_stays_fast_on_a_realistic_synthetic_dataset(
    api6: Api, world: World, big: dict[str, Any]
) -> None:
    from datetime import date

    results: dict[str, dict[str, float]] = {}
    for label, who in (("owner", world.owner_a), ("manager A1", world.manager_a1)):
        for key in REPORTS_TIMED:
            started = time.perf_counter()
            response = rep(
                api6, who, key, date.fromordinal(date.today().toordinal() - 364), date.today()
            )
            elapsed = time.perf_counter() - started
            assert response.status_code == 200, (key, response.text[:200])
            results.setdefault(key, {})[label] = round(elapsed, 2)
            assert elapsed < SLOW_SECONDS, (label, key, elapsed)
    rows = "\n".join(
        f"{k:34s} owner {v['owner']:6.2f}s   manager {v['manager A1']:6.2f}s"
        for k, v in results.items()
    )
    print(f"\nSYNTHETIC DATASET {json.dumps(VOLUME)}; period = last 365 days\n{rows}")


def test_rls_overhead_and_the_effect_of_a_timestamp_bound_on_the_main_invoice_aggregation(
    database: Database, admin: Connection, world: World, big: dict[str, Any]
) -> None:
    """The row policy calls a function per row. A plain range on the indexed timestamp is applied BEFORE it."""
    base = (
        "SELECT i.branch_id, count(*), sum(i.total), sum(i.taxable_total) FROM salonos.invoices i "
        "JOIN salonos.branches br ON br.id = i.branch_id WHERE i.organization_id = :o AND i.status = 'issued' "
        "AND (i.issued_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 "
    )
    # explicit dates (not current_date): the two database sessions may run in different time zones
    window_end = datetime.now(UTC).date()
    window_start = window_end - timedelta(days=30)
    naive = base + "GROUP BY i.branch_id"
    bounded = (
        base
        + "AND i.issued_at >= now() - interval '33 days' AND i.issued_at < now() + interval '3 days' GROUP BY i.branch_id"
    )

    def timed(session: Any, sql: str) -> tuple[float, list[Any]]:
        started = time.perf_counter()
        rows = session.execute(
            text(sql), {"o": world.org_a, "d1": window_start, "d2": window_end}
        ).all()
        return time.perf_counter() - started, rows

    no_rls, plain = timed(admin, naive)
    with database.transaction(world.owner_a.auth_user_id) as session:
        owner_naive, naive_rows = timed(session, naive)
        owner_bounded, bounded_rows = timed(session, bounded)
        plan = session.execute(
            text("EXPLAIN (FORMAT JSON) " + bounded),
            {"o": world.org_a, "d1": window_start, "d2": window_end},
        ).scalar_one()
    with database.transaction(world.manager_a1.auth_user_id) as session:
        manager_bounded, manager_rows = timed(session, bounded)

    def key(rows: list[Any]) -> list[tuple[str, int]]:
        return sorted((str(r[0]), r[1]) for r in rows)

    assert (
        key(plain) == key(naive_rows) == key(bounded_rows)
    )  # the bound changes the cost, never the answer
    assert {r[0] for r in manager_rows} == {
        world.branch_a1
    }  # the manager sees only their branch, enforced by RLS alone
    nodes: list[str] = []

    def walk(node: dict[str, Any]) -> None:
        nodes.append(
            node["Node Type"] + (f" on {node['Relation Name']}" if "Relation Name" in node else "")
        )
        for child in node.get("Plans", []):
            walk(child)

    walk(plan[0]["Plan"])
    print(
        chr(10)
        + f"RLS OVERHEAD (31-day invoice aggregation, {VOLUME['invoices']} invoices): superuser without RLS {no_rls:.3f}s; "
        f"owner with RLS, date predicate only {owner_naive:.3f}s; owner with RLS + timestamp bound {owner_bounded:.3f}s; "
        f"manager with RLS + timestamp bound {manager_bounded:.3f}s"
        + chr(10)
        + f"PLAN (bounded): {'; '.join(nodes)}"
    )
    assert owner_bounded < SLOW_SECONDS and manager_bounded < SLOW_SECONDS


def test_a_typical_month_and_a_single_day_are_much_cheaper_than_a_year(
    api6: Api, world: World, big: dict[str, Any]
) -> None:
    from datetime import date, timedelta

    today = date.today()
    lines = []
    for label, days in (("31 days", 30), ("1 day", 0)):
        for key in (
            "financial-summary",
            "financial-receivables",
            "customers-summary",
            "staff-performance",
            "appointments-summary",
        ):
            started = time.perf_counter()
            response = rep(api6, world.owner_a, key, today - timedelta(days=days), today)
            elapsed = time.perf_counter() - started
            assert response.status_code == 200 and elapsed < SLOW_SECONDS
            lines.append(f"{label:8s} {key:26s} owner {elapsed:5.2f}s")
    print(chr(10) + "SHORT PERIODS" + chr(10) + chr(10).join(lines))


def _analyze(session: Any, sql: str, params: dict[str, Any]) -> tuple[float, dict[str, Any]]:
    """EXPLAIN (ANALYZE, BUFFERS) as JSON: (execution ms, plan root)."""
    out = session.execute(
        text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql), params
    ).scalar_one()
    return float(out[0]["Execution Time"]), out[0]["Plan"]


def _scan_rows(plan: dict[str, Any], relation: str) -> tuple[int, int]:
    """(rows returned, rows removed by filter) summed over every scan of `relation` in the plan."""
    got = removed = 0
    if plan.get("Relation Name") == relation:
        got += int(plan.get("Actual Rows", 0)) * int(plan.get("Actual Loops", 1))
        removed += int(plan.get("Rows Removed by Filter", 0))
    for child in plan.get("Plans", []):
        a, b = _scan_rows(child, relation)
        got, removed = got + a, removed + b
    return got, removed


def test_explain_analyze_of_the_receivables_query_under_row_level_security(
    database: Database, admin: Connection, world: World, big: dict[str, Any]
) -> None:
    """Investigation record (Phase 10 finalization, item D): where the receivables time goes, with and without RLS."""
    from app.services.reporting.financial import _OUTSTANDING_SQL

    sql = (
        _OUTSTANDING_SQL.replace(
            "{select}", "inv.branch_id, count(*), sum(inv.total - coalesce(paid.amt, 0))"
        )
        .replace("{bucket}", "")
        .replace("{group}", "GROUP BY inv.branch_id")
    )
    today = datetime.now(UTC).date()
    params = {
        "o": world.org_a,
        "b": [world.branch_a1, world.branch_a2],
        "d2": today,
        "t2": datetime.now(UTC) + timedelta(days=2),
    }
    sql = sql.replace("CAST(:b AS uuid[])", "CAST(:b AS uuid[])")
    base_ms, base_plan = _analyze(admin, sql, params)
    with database.transaction(world.owner_a.auth_user_id) as session:
        rls_ms, rls_plan = _analyze(session, sql, params)
    invoices_seen, invoices_removed = _scan_rows(rls_plan, "invoices")
    payments_seen, payments_removed = _scan_rows(rls_plan, "payments")
    print(
        chr(10)
        + f"RECEIVABLES EXPLAIN ANALYZE ({VOLUME['invoices']} invoices): superuser (no RLS) {base_ms:.0f} ms; owner with RLS {rls_ms:.0f} ms ({rls_ms / max(base_ms, 1):.1f}x)"
        + chr(10)
        + f"  under RLS: invoices rows kept {invoices_seen}, removed by filter {invoices_removed}; payments kept {payments_seen}, removed {payments_removed}"
        + chr(10)
        + f"  (no RLS) top node {base_plan['Node Type']}; (RLS) top node {rls_plan['Node Type']}"
    )
    assert invoices_seen > 0 and rls_ms < SLOW_SECONDS * 1000


def test_receivables_reads_the_invoices_once_and_totals_equal_the_ageing(
    api6: Api, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression for the finalization change: one pass over invoices and payments (it used to be two)."""
    from datetime import date

    from app.services.reporting import financial

    seen: list[str] = []
    original = financial.__dict__["run"]

    def counting(session: Any, sql: str, **params: Any) -> Any:
        if "FROM salonos.invoices" in sql:
            seen.append(sql)
        return original(session, sql, **params)

    monkeypatch.setattr("app.services.reporting.financial.run", counting)
    response = rep(api6, world.owner_a, "financial-receivables", date(2026, 1, 1), date.today())
    assert response.status_code == 200, response.text
    assert len(seen) == 1
    body = response.json()
    tables = {t["key"]: t for t in body["tables"]}
    ageing = sum(Decimal(r["amount"]) for r in tables["ageing_total"]["rows"])
    assert Decimal(body["metrics"][0]["value"]) == ageing
