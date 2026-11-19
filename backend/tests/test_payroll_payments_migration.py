"""Migration 0011 (individual payroll payments): additive, reversible, refuses to lose payment records."""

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
RUN_CHECKS = (
    "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
    "WHERE conrelid = 'salonos.payroll_runs'::regclass AND contype = 'c' ORDER BY 1"
)
STATUS_TYPE = (
    "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
    "WHERE attrelid = 'salonos.payroll_runs'::regclass AND attname = 'status'"
)
ADJUSTMENT_POLICY = (
    "SELECT pg_get_expr(polqual, polrelid) FROM pg_policy "
    "WHERE polrelid = 'salonos.payroll_adjustments'::regclass AND polname = 'payroll_adjustments_select'"
)


def test_0011_is_additive_reversible_and_keeps_earlier_security(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0010_payroll_expenses")
    tables_0010 = {r[0] for r in _query(scratch_url, TABLES)}
    guard_0010 = _squash(str(_scalar(scratch_url, GUARD)))
    policies_0010 = set(_query(scratch_url, POLICIES))
    triggers_0010 = set(_query(scratch_url, TRIGGERS))
    bundles_0010 = set(_query(scratch_url, BUNDLES))
    checks_0010 = _query(scratch_url, RUN_CHECKS)
    status_0010 = _scalar(scratch_url, STATUS_TYPE)
    adjustment_policy_0010 = _scalar(scratch_url, ADJUSTMENT_POLICY)

    command.upgrade(config, "0011_payroll_payments")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0011_payroll_payments"
    )
    tables_now = {r[0] for r in _query(scratch_url, TABLES)}
    assert tables_now == tables_0010 | {"payroll_payments"} and len(tables_now) == 78
    assert _query(
        scratch_url,
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = 'salonos.payroll_payments'::regclass",
    ) == [(True, True)]
    # the application role can read and insert payments, never change or delete them
    assert _query(
        scratch_url,
        "SELECT privilege_type FROM information_schema.role_table_grants "
        "WHERE table_schema = 'salonos' AND table_name = 'payroll_payments' AND grantee = 'salonos_app' "
        "ORDER BY 1",
    ) == [("INSERT",), ("SELECT",)]
    assert _scalar(scratch_url, STATUS_TYPE) == "character varying(20)"
    # earlier security objects are untouched or only extended
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_0010
    policies_now = set(_query(scratch_url, POLICIES))
    widened = {
        p for p in policies_0010 if p[:2] == ("payroll_adjustments", "payroll_adjustments_select")
    }
    assert len(widened) == 1 and policies_0010 - widened <= policies_now  # only that policy changed
    assert any(
        p[:2] == ("payroll_adjustments", "payroll_adjustments_select") and "payroll_lines" in p[3]
        for p in policies_now
    )
    assert triggers_0010 <= set(_query(scratch_url, TRIGGERS))
    assert bundles_0010 == set(_query(scratch_url, BUNDLES))  # no role gained or lost a permission

    # the run can now be PARTIALLY_PAID; a payment-free database downgrades cleanly to exactly 0010
    command.downgrade(config, "0010_payroll_expenses")
    assert {r[0] for r in _query(scratch_url, TABLES)} == tables_0010
    assert set(_query(scratch_url, POLICIES)) == policies_0010
    assert set(_query(scratch_url, TRIGGERS)) == triggers_0010
    assert set(_query(scratch_url, BUNDLES)) == bundles_0010
    assert _query(scratch_url, RUN_CHECKS) == checks_0010
    assert _scalar(scratch_url, STATUS_TYPE) == status_0010
    assert _scalar(scratch_url, ADJUSTMENT_POLICY) == adjustment_policy_0010

    # with a payment on record the downgrade refuses and nothing is lost
    command.upgrade(config, "0011_payroll_payments")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('P Org', 'p-org') RETURNING id"
            )
        ).scalar_one()
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'B', 'B') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        profile = c.execute(
            text(
                "INSERT INTO salonos.user_profiles (auth_user_id) VALUES (gen_random_uuid()) RETURNING id"
            )
        ).scalar_one()
        staff = c.execute(
            text(
                "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, 'S') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        run = c.execute(
            text(
                "INSERT INTO salonos.payroll_runs (organization_id, branch_id, period_start, period_end, "
                "salary_divisor, generated_by) "
                "VALUES (:o, :b, '2026-01-01', '2026-01-31', 'calendar_days', :p) RETURNING id"
            ),
            {"o": org, "b": branch, "p": profile},
        ).scalar_one()
        line = c.execute(
            text(
                "INSERT INTO salonos.payroll_lines (organization_id, run_id, staff_id, branch_id, period_start, "
                "monthly_salary, period_days, employed_days, gross_earnings, net_payable) "
                "VALUES (:o, :r, :s, :b, '2026-01-01', 1000, 31, 31, 1000, 1000) RETURNING id"
            ),
            {"o": org, "r": run, "s": staff, "b": branch},
        ).scalar_one()
        for status in ("REVIEWED", "APPROVED"):
            c.execute(
                text(f"UPDATE salonos.payroll_runs SET status = '{status}' WHERE id = :r"),
                {"r": run},
            )
        c.execute(
            text(
                "UPDATE salonos.payroll_runs SET status = 'FINALIZED', finalized_at = now() WHERE id = :r"
            ),
            {"r": run},
        )
        c.execute(
            text(
                "INSERT INTO salonos.payroll_payments (organization_id, branch_id, run_id, line_id, staff_id, amount, "
                "payment_date, payment_method, recorded_by) VALUES (:o, :b, :r, :l, :s, 400, current_date, 'cash', :p)"
            ),
            {"o": org, "b": branch, "r": run, "l": line, "s": staff, "p": profile},
        )
    engine.dispose()
    try:
        command.downgrade(config, "0010_payroll_expenses")
        raise AssertionError("the downgrade should refuse while payments exist")
    except Exception as exc:  # noqa: BLE001
        assert "downgrade refused" in str(exc)
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.payroll_payments") == 1


def _legacy_world(url: str) -> dict[str, object]:
    """Synthetic data written under the 0010 schema exactly as the 0010 application wrote it (identity-free admin)."""
    engine = create_engine(url)
    ids: dict[str, object] = {}
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('L Org', 'l-org') RETURNING id"
            )
        ).scalar_one()
        profile = c.execute(
            text(
                "INSERT INTO salonos.user_profiles (auth_user_id) VALUES (gen_random_uuid()) RETURNING id"
            )
        ).scalar_one()
        ids.update(org=org, profile=profile)

        def run_with_line(name: str, period: str, net: int) -> tuple[object, object, object]:
            branch = c.execute(
                text(
                    "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, :n, :c) RETURNING id"
                ),
                {"o": org, "n": name, "c": name[:2].upper()},
            ).scalar_one()
            staff = c.execute(
                text(
                    "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, :n) RETURNING id"
                ),
                {"o": org, "n": f"Employee {name}"},
            ).scalar_one()
            run = c.execute(
                text(
                    "INSERT INTO salonos.payroll_runs (organization_id, branch_id, period_start, period_end, "
                    "salary_divisor, generated_by) VALUES (:o, :b, :s, :e, 'calendar_days', :p) RETURNING id"
                ),
                {"o": org, "b": branch, "s": period + "-01", "e": period + "-28", "p": profile},
            ).scalar_one()
            line = c.execute(
                text(
                    "INSERT INTO salonos.payroll_lines (organization_id, run_id, staff_id, branch_id, period_start, "
                    "monthly_salary, period_days, employed_days, gross_earnings, net_payable) "
                    "VALUES (:o, :r, :s, :b, :ps, :n, 28, 28, :n, :n) RETURNING id"
                ),
                {"o": org, "r": run, "s": staff, "b": branch, "ps": period + "-01", "n": net},
            ).scalar_one()
            for status in ("REVIEWED", "APPROVED"):
                c.execute(
                    text(f"UPDATE salonos.payroll_runs SET status = '{status}' WHERE id = :r"),
                    {"r": run},
                )
            c.execute(
                text(
                    "UPDATE salonos.payroll_runs SET status = 'FINALIZED', finalized_at = '2026-02-01 09:00:00+00', "
                    "net_total = :n, gross_total = :n, employee_count = 1 WHERE id = :r"
                ),
                {"n": net, "r": run},
            )
            return branch, run, line

        for key, period, net in (
            ("paid", "2026-01", 1000),
            ("owed", "2026-02", 2000),
            ("unpaid", "2026-03", 3000),
        ):
            branch, run, line = run_with_line(key, period, net)
            ids.update({f"{key}_branch": branch, f"{key}_run": run, f"{key}_line": line})
        # the run that 0010 paid at run level (one date, method and reference for everybody)
        c.execute(
            text(
                "UPDATE salonos.payroll_runs SET status = 'PAID', paid_by = :p, paid_at = '2026-02-03 10:00:00+00', "
                "payment_date = '2026-02-03', payment_method = 'bank_transfer', payment_reference = 'LEGACY-1' "
                "WHERE id = :r"
            ),
            {"p": profile, "r": ids["paid_run"]},
        )
        # a second run, paid the same way, that later received a positive adjustment under 0010
        c.execute(
            text(
                "UPDATE salonos.payroll_runs SET status = 'PAID', paid_by = :p, paid_at = '2026-03-03 10:00:00+00', "
                "payment_date = '2026-03-03', payment_method = 'cash' WHERE id = :r"
            ),
            {"p": profile, "r": ids["owed_run"]},
        )
        c.execute(
            text(
                "INSERT INTO salonos.payroll_adjustments (organization_id, branch_id, run_id, line_id, amount, reason, "
                "created_by) VALUES (:o, :b, :r, :l, 150, 'late allowance', :p)"
            ),
            {
                "o": org,
                "b": ids["owed_branch"],
                "r": ids["owed_run"],
                "l": ids["owed_line"],
                "p": profile,
            },
        )
    engine.dispose()
    return ids


SNAPSHOT = (
    "SELECT id, to_jsonb(r) - 'paid_before_payment_records' FROM salonos.payroll_runs r ORDER BY id"
)


def test_runs_paid_under_0010_stay_paid_and_owe_nothing_after_0011(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0010_payroll_expenses")
    ids = _legacy_world(scratch_url)
    before = _query(scratch_url, SNAPSHOT)
    audits_before = _scalar(scratch_url, "SELECT count(*) FROM salonos.audit_logs")

    command.upgrade(config, "0011_payroll_payments")
    flags = {
        str(r[0]): r[1]
        for r in _query(
            scratch_url, "SELECT id, paid_before_payment_records FROM salonos.payroll_runs"
        )
    }
    assert flags[str(ids["paid_run"])] is True and flags[str(ids["owed_run"])] is True
    assert flags[str(ids["unpaid_run"])] is False  # finalized but never paid: an ordinary run
    # nothing was invented: no payment rows, no audit rows
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.payroll_payments") == 0
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.audit_logs") == audits_before
    # historical rows are byte-for-byte what 0010 left, except that the run with an unpaid adjustment is reopened
    after = {str(r[0]): r[1] for r in _query(scratch_url, SNAPSHOT)}
    for run_id, row in ((str(r[0]), r[1]) for r in before):
        if run_id == str(ids["owed_run"]):
            assert after[run_id].pop("status") == "PARTIALLY_PAID" and row.pop("status") == "PAID"
        assert after[run_id] == row, run_id  # including updated_at and the run-level payment record
    # balances: the paid run owes nothing, the adjusted one owes only the adjustment, the unpaid one owes its net
    balance = "SELECT salonos_private.payroll_line_balance(:l)"
    assert _scalar(scratch_url, balance.replace(":l", f"'{ids['paid_line']}'")) == 0
    assert _scalar(scratch_url, balance.replace(":l", f"'{ids['owed_line']}'")) == 150
    assert _scalar(scratch_url, balance.replace(":l", f"'{ids['unpaid_line']}'")) == 3000
    outstanding = "SELECT salonos_private.payroll_run_outstanding(:r)"
    assert _scalar(scratch_url, outstanding.replace(":r", f"'{ids['paid_run']}'")) == 0
    assert _scalar(scratch_url, outstanding.replace(":r", f"'{ids['owed_run']}'")) == 150

    engine = create_engine(scratch_url)
    payment = (
        "INSERT INTO salonos.payroll_payments (organization_id, branch_id, run_id, line_id, staff_id, amount, "
        "payment_date, payment_method, recorded_by) SELECT l.organization_id, l.branch_id, l.run_id, l.id, "
        "l.staff_id, :a, current_date, 'cash', :p FROM salonos.payroll_lines l WHERE l.id = :l"
    )
    with engine.connect() as c:
        # the historical salary cannot be paid a second time, not even a rupee of it
        with pytest.raises(
            DBAPIError, match="payments can only be recorded for a finalized payroll"
        ):
            c.execute(text(payment), {"a": 1, "p": ids["profile"], "l": ids["paid_line"]})
        c.rollback()
        # the reopened run accepts exactly its 150
        with pytest.raises(
            DBAPIError, match=r"more than the amount still payable \(150.00 remaining\)"
        ):
            c.execute(text(payment), {"a": 150.01, "p": ids["profile"], "l": ids["owed_line"]})
        c.rollback()
        c.execute(text(payment), {"a": 150, "p": ids["profile"], "l": ids["owed_line"]})
        c.execute(
            text("UPDATE salonos.payroll_runs SET status = 'PAID' WHERE id = :r"),
            {"r": ids["owed_run"]},
        )
        c.commit()
        # new behaviour on an ordinary run: a partial payment, then PARTIALLY_PAID, never PAID with a balance
        c.execute(text(payment), {"a": 1000, "p": ids["profile"], "l": ids["unpaid_line"]})
        c.execute(
            text("UPDATE salonos.payroll_runs SET status = 'PARTIALLY_PAID' WHERE id = :r"),
            {"r": ids["unpaid_run"]},
        )
        c.commit()
        with pytest.raises(DBAPIError, match="outstanding"):
            c.execute(
                text(
                    "UPDATE salonos.payroll_runs SET status = 'PAID', paid_at = now() WHERE id = :r"
                ),
                {"r": ids["unpaid_run"]},
            )
        c.rollback()
    engine.dispose()
    # the legacy run's own payment record survived being reopened and paid again
    legacy = _query(
        scratch_url,
        f"SELECT status, payment_date::text, payment_method, payment_reference FROM salonos.payroll_runs "
        f"WHERE id = '{ids['owed_run']}'",
    )
    assert legacy == [("PAID", "2026-03-03", "cash", None)]


def test_a_legacy_run_reopened_by_0011_makes_the_downgrade_refuse(
    scratch_url: str,  # noqa: F811
) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0010_payroll_expenses")
    ids = _legacy_world(scratch_url)
    command.upgrade(config, "0011_payroll_payments")
    # a legacy run that 0011 reopened (an unpaid adjustment) makes the downgrade refuse: it is PARTIALLY_PAID
    try:
        command.downgrade(config, "0010_payroll_expenses")
        raise AssertionError("the downgrade should refuse while a run is partially paid")
    except Exception as exc:  # noqa: BLE001
        assert "downgrade refused" in str(exc)
    assert (
        _scalar(
            scratch_url, "SELECT count(*) FROM salonos.payroll_runs WHERE status = 'PARTIALLY_PAID'"
        )
        == 1
    )
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM salonos.payroll_payments") == 0
    )  # still nothing invented
    assert (
        _scalar(
            scratch_url,
            "SELECT status FROM salonos.payroll_runs WHERE id = :r".replace(
                ":r", f"'{ids['owed_run']}'"
            ),
        )
        == "PARTIALLY_PAID"
    )


def test_a_plain_legacy_paid_run_downgrades_cleanly_and_is_reflagged_on_reupgrade(
    scratch_url: str,  # noqa: F811
) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0010_payroll_expenses")
    ids = _legacy_world(scratch_url)
    engine = create_engine(scratch_url)
    with (
        engine.begin() as c
    ):  # leave only the plain legacy paid run: drop the adjusted one's adjustment first
        c.execute(text("DELETE FROM salonos.payroll_adjustments"))
    engine.dispose()
    before = _query(scratch_url, SNAPSHOT)
    command.upgrade(config, "0011_payroll_payments")
    command.downgrade(config, "0010_payroll_expenses")
    assert _query(scratch_url, SNAPSHOT) == before  # byte-for-byte the 0010 state, flag column gone
    assert (
        _scalar(
            scratch_url,
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'payroll_runs' "
            "AND column_name = 'paid_before_payment_records'",
        )
        == 0
    )
    command.upgrade(config, "0011_payroll_payments")
    assert (
        _scalar(
            scratch_url,
            f"SELECT paid_before_payment_records FROM salonos.payroll_runs WHERE id = '{ids['paid_run']}'",
        )
        is True
    )
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.payroll_payments") == 0
