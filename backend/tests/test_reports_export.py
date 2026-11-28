"""Stage 10.7: CSV and PDF exports, the CSV formula-injection fix (also for the existing expenses export), audit, rate limit.

An export is generated from the same dataset as the screen, so it can never contain more than the screen shows.
"""

import csv
import io
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text

from app.core.throttle import reset_lookup_allowance
from app.services.csv_safety import csv_safe
from app.services.reporting.registry import REPORTS
from tests.api_helpers import Api, auth
from tests.finance_helpers import Fin
from tests.helpers import World
from tests.phase6_helpers import pdf_text
from tests.reports_helpers import Rp, local_today, metrics, rep, report_path
from tests.test_finance_api import TODAY, _category, _expense
from tests.test_reports_margin import _approved

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")

D = Decimal


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


@pytest.fixture(autouse=True)
def _fresh_allowance() -> None:
    reset_lookup_allowance()


def export(api: Api, who: Any, key: str, kind: str = "csv", **params: Any) -> Any:
    today = local_today().isoformat()
    return api.get(who, f"/reports/{key}/export.{kind}", **{"from": today, "to": today, **params})


def parse(response: Any) -> list[list[str]]:
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


# ---------------------------------------------------------------------------------------------- csv_safe
@pytest.mark.parametrize(
    "text_value",
    [
        "=1+1",
        "+1",
        "-1",
        "@SUM(A1)",
        "  =1+1",
        "\t=1",
        "\r=1",
        "\n=1",
        " =1",
        "＝1+1",
        "＠SUM(1)",
        "－1",
        '=HYPERLINK("http://x","y")',
    ],
)
def test_dangerous_text_cells_are_prefixed(text_value: str) -> None:
    assert csv_safe(text_value) == "'" + text_value


@pytest.mark.parametrize(
    "text_value",
    ["", "Towels", "5 towels", "a=b", "Rent - March", "x+y", "#1", "'quoted", "é-1", "Branch (A1)"],
)
def test_ordinary_text_is_unchanged(text_value: str) -> None:
    assert csv_safe(text_value) == text_value


def test_typed_values_are_never_changed_so_a_negative_amount_stays_numeric() -> None:
    for value in (D("-12.50"), -5, 0, 3.5, date(2026, 1, 1), None, True):
        assert csv_safe(value) is value


# ---------------------------------------------------------------------------------------------- existing expenses export
def test_the_existing_expense_export_neutralises_text_cells_and_keeps_its_structure(
    api: Api, world: World, fin: Fin
) -> None:
    category = _category(api, world.owner_a)
    created = _expense(
        api,
        fin.submitter,
        world.branch_a1,
        "120.50",
        category_id=category,
        title='=HYPERLINK("http://example.test","click")',
        payee="+CMD|' /C calc'!A0",
        reference_number="@SUM(1+1)",
    )
    assert created.status_code == 201, created.text
    response = api.client.get(
        api.url("/expenses/export.csv"), headers=auth(api.keys, world.owner_a)
    )
    assert response.status_code == 200
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == [
        "date",
        "branch",
        "category",
        "title",
        "payee",
        "amount",
        "status",
        "payment_method",
        "payment_date",
        "reference",
    ]
    row = rows[1]
    assert (
        row[3] == '\'=HYPERLINK("http://example.test","click")'
        and row[4].startswith("'+CMD")
        and row[9] == "'@SUM(1+1)"
    )
    assert row[5] == "120.50" and row[6] == "SUBMITTED"  # the amount is still a plain number
    assert row[1] == "Test Branch A1" and row[0] == TODAY.isoformat()  # branch and date unchanged
    assert response.headers["content-disposition"] == 'attachment; filename="expenses.csv"'


def test_the_expense_export_keeps_its_permission_and_filters(
    api: Api, world: World, fin: Fin
) -> None:
    category = _category(api, world.owner_a)
    assert (
        _expense(api, fin.submitter, world.branch_a1, "10.00", category_id=category).status_code
        == 201
    )
    ok = api.client.get(
        api.url("/expenses/export.csv"),
        headers=auth(api.keys, world.manager_a1),
        params={"status": "SUBMITTED"},
    )
    none = api.client.get(
        api.url("/expenses/export.csv"),
        headers=auth(api.keys, world.manager_a1),
        params={"status": "PAID"},
    )
    assert (
        len(list(csv.reader(io.StringIO(ok.text)))) == 2
        and len(list(csv.reader(io.StringIO(none.text)))) == 1
    )
    assert (
        api.client.get(
            api.url("/expenses/export.csv"), headers=auth(api.keys, world.customer_a)
        ).status_code
        == 403
    )


# ---------------------------------------------------------------------------------------------- report exports
def test_csv_matches_the_screen_dataset_and_has_a_bom_and_header_block(
    api: Api, world: World, rp: Rp
) -> None:
    screen = rep(api, world.owner_a, "financial-summary").json()
    response = export(api, world.owner_a, "financial-summary")
    assert response.status_code == 200 and response.content.startswith(b"\xef\xbb\xbf")
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == 'attachment; filename="financial-summary.csv"'
    rows = parse(response)
    flat = [r[0] for r in rows if r and r[0].startswith("# ")]
    assert (
        flat[0] == "# Financial summary"
        and any(x.startswith("# Period: ") for x in flat)
        and any(x.startswith("# Basis: ") for x in flat)
    )
    assert any(x.startswith("# Definitions") for x in flat) and any(
        "Net billed ex-GST" in x for x in flat
    )
    start = rows.index(["Metric", "Value", "Basis", "Estimate", "Note"])
    exported = {r[0]: r[1] for r in rows[start + 1 : start + 1 + len(screen["metrics"])]}
    for m in screen["metrics"]:
        assert D(exported[m["label"]]) == D(m["value"]), m["key"]
    estimate = next(r for r in rows if r and r[0] == "Refund reversal ex-GST (estimate)")
    assert estimate[3] == "yes"
    table_start = rows.index(["By branch"]) + 1
    assert rows[table_start] == [c["label"] for c in screen["tables"][0]["columns"]]
    assert len(
        [r for r in rows[table_start + 1 :] if r][: len(screen["tables"][0]["rows"])]
    ) == len(screen["tables"][0]["rows"])


def test_every_report_exports_exactly_the_columns_the_screen_shows(
    api: Api, world: World, rp: Rp
) -> None:
    for key in REPORTS:
        reset_lookup_allowance()
        screen = rep(api, world.owner_a, key)
        assert screen.status_code == 200, (key, screen.text)
        csv_rows = parse(export(api, world.owner_a, key))
        headers = [r for r in csv_rows if r]
        for table in screen.json()["tables"]:
            assert [c["label"] for c in table["columns"]] in headers, (key, table["key"])
        assert export(api, world.owner_a, key, "pdf").status_code == 200, key


def test_a_negative_margin_is_exported_as_a_number_not_as_prefixed_text(
    api: Api, world: World, rp: Rp, fin: Fin
) -> None:
    _approved(api, world, fin, world.branch_a1, "5000.00", "Rent and Maintenance")
    # a two-day window: the expense carries the machine's date, the invoices the branch's date (they differ at night)
    start = local_today() - timedelta(days=1)
    window = {"from": start.isoformat(), "to": local_today().isoformat()}
    screen = rep(
        api,
        world.owner_a,
        "financial-profitability",
        start,
        local_today(),
        branch_id=str(world.branch_a1),
    ).json()
    assert metrics(screen)["operating_margin"] == "-2446.43"  # 2553.57 - 5000.00
    rows = parse(
        export(
            api, world.owner_a, "financial-profitability", branch_id=str(world.branch_a1), **window
        )
    )
    margin = next(r for r in rows if r and r[0] == "Operating margin (management estimate)")
    assert margin[1] == "-2446.43" and not margin[1].startswith("'")
    assert margin[3] == "yes"  # still labelled an estimate


def test_text_in_exports_is_formula_safe(api: Api, world: World, rp: Rp, admin: Connection) -> None:
    admin.execute(
        text("UPDATE salonos.branches SET name = '=cmd|calc' WHERE id = :b"), {"b": world.branch_a2}
    )
    admin.commit()
    rows = parse(export(api, world.owner_a, "financial-summary"))
    assert any(r and r[0] == "'=cmd|calc" for r in rows)
    assert not any(r and r[0].startswith("=") for r in rows)


def test_pdf_is_readable_and_carries_the_definitions_footer(api: Api, world: World, rp: Rp) -> None:
    response = export(api, world.owner_a, "financial-profitability", "pdf")
    assert response.status_code == 200 and response.content.startswith(b"%PDF")
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="financial-profitability.pdf"'
    )
    content = pdf_text(response.content)
    assert "Operating margin (management estimate)" in content
    assert "Not audited" in content or "NOT audited" in content
    assert "Definitions" in content and "Source:" in content
    assert "2553.57" in content  # the net revenue of branch A1


def test_exports_need_the_report_permission_and_report_export(
    api: Api, world: World, rp: Rp, p4: Any
) -> None:
    assert export(api, world.manager_a1, "financial-summary").status_code == 200
    assert export(api, world.accountant_a_all, "financial-summary").status_code == 200
    assert export(api, world.accountant_a_all, "inventory-summary", "pdf").status_code == 200
    for key in ("staff-performance", "appointments-summary", "customers-summary", "staff-trends"):
        assert export(api, world.accountant_a_all, key).status_code == 403, (
            key
        )  # export right alone is not enough
    for who in (world.staff_a1, p4.reception, world.customer_a, world.no_access):
        assert export(api, who, "financial-summary").status_code == 403
    assert (
        export(
            api, world.manager_a1, "financial-summary", branch_id=str(world.branch_a2)
        ).status_code
        == 403
    )
    assert export(api, world.manager_a1, "not-a-report").status_code == 404


def test_an_export_is_limited_to_the_branches_of_the_screen(api: Api, world: World, rp: Rp) -> None:
    rows = parse(export(api, world.manager_a1, "financial-summary"))
    flat = " ".join(" ".join(r) for r in rows)
    assert "Test Branch A1" in flat and "Test Branch A2" not in flat


def test_exports_contain_no_customer_names_salary_or_text(
    api: Api, world: World, rp: Rp, p4: Any
) -> None:
    for key in REPORTS:
        for kind in ("csv",):
            reset_lookup_allowance()
            body = export(api, world.owner_a, key, kind).content.decode("utf-8-sig")
            for forbidden in (
                "Customer Login",
                "Test Walk In Customer",
                "salary",
                "Salary",
            ):
                assert forbidden not in body, (key, forbidden)


def test_views_and_exports_are_audited_without_any_report_data(
    api: Api, world: World, rp: Rp, admin: Connection
) -> None:
    rep(api, world.owner_a, "financial-summary")
    rep(api, world.owner_a, "staff-performance")
    rep(api, world.owner_a, "appointments-summary")  # not audited: neither financial nor staff
    export(api, world.owner_a, "financial-payments", "csv")
    export(api, world.owner_a, "financial-payments", "pdf")
    rows = admin.execute(
        text(
            "SELECT action, metadata FROM salonos.audit_logs WHERE organization_id = :o AND action LIKE 'report.%' ORDER BY occurred_at"
        ),
        {"o": world.org_a},
    ).all()
    actions = [r[0] for r in rows]
    assert actions.count("report.viewed") == 2 and actions.count("report.exported") == 2
    viewed = [r[1] for r in rows if r[0] == "report.viewed"]
    assert {v["report"] for v in viewed} == {"financial.summary", "staff.performance"}
    exported = [r[1] for r in rows if r[0] == "report.exported"]
    assert {e["format"] for e in exported} == {"csv", "pdf"} and all(
        e["rows"] > 0 for e in exported
    )
    blob = str(rows)
    for forbidden in ("2900.00", "3860", "Test Branch", "Customer", "1500.00"):
        assert forbidden not in blob  # ids, period, report key, counts only


def test_exports_are_rate_limited(api: Api, world: World, rp: Rp) -> None:
    statuses = [
        export(api, world.owner_a, "financial-cancellations").status_code for _ in range(22)
    ]
    assert statuses[:20] == [200] * 20 and statuses[20:] == [429, 429]
    assert report_path("financial-cancellations")
