"""Stage 10.2: expenses, payroll cost and the operating margin (management estimate).

The payroll formula is PROVED here: the cost of a line is gross_earnings - unpaid_deduction + adjustments, which is NOT
the run-level net_total + advance_recovery_total (that sum leaves out adjustments made after finalization).
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection

from tests import payroll_flow
from tests.api_helpers import Api, add_custom_role
from tests.finance_helpers import Fin, line_for
from tests.helpers import World
from tests.reports_helpers import Rp, local_today, metrics, rep, table_rows
from tests.test_finance_api import TODAY, _category, _expense
from tests.test_payroll_payments import finalize_branch, make_legacy_paid, pay_body, pay_line

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")


@pytest.fixture(autouse=True)
def _bind_payroll_flow(admin: Connection) -> None:
    payroll_flow.bind(admin)


D = Decimal
MONTH_START = TODAY.replace(day=1)
THIS_MONTH = TODAY.strftime("%Y-%m")


def _approved(
    api: Api,
    world: World,
    fin: Fin,
    branch: object,
    amount: str,
    category: str,
    *,
    pay: bool = False,
) -> dict[str, Any]:
    submitter = (
        fin.submitter if branch == world.branch_a1 else fin.manager_a2
    )  # never the approver themselves
    created = _expense(
        api,
        submitter,
        branch,
        amount,
        submit=True,
        category_id=_category(api, world.owner_a, category),
    )
    assert created.status_code == 201, created.text
    exp = created.json()
    assert api.post(world.owner_a, f"/expenses/{exp['id']}/verify").status_code == 200
    if pay:
        body = {
            "payment_date": TODAY.isoformat(),
            "payment_method": "upi",
            "payment_reference": "UPI1",
        }
        assert api.post(world.owner_a, f"/expenses/{exp['id']}/pay", body).status_code == 200
    return dict(exp)


def _money_report(api: Api, who: object, key: str, **params: object) -> dict[str, Any]:
    # the period ends on the later of the machine's date and the branches' date, so it holds both (they differ at night)
    response = rep(api, who, key, MONTH_START, max(TODAY, local_today()), **params)  # type: ignore[arg-type]
    assert response.status_code == 200, response.text
    return dict(response.json())


def test_payroll_cost_is_the_line_level_formula_and_differs_from_the_run_totals_by_the_adjustments(
    fapi: Api, world: World, fin: Fin, rp: Rp, admin: Connection
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1, THIS_MONTH)
    emp, other = line_for(run, fin.emp), line_for(run, fin.other_emp)
    # a bonus correction and a deduction after finalization: run-level totals do NOT move
    assert (
        api.post(
            world.owner_a,
            f"/payroll/lines/{emp['id']}/adjustments",
            {"amount": "500.00", "reason": "bonus correction"},
        ).status_code
        == 201
    )
    assert (
        api.post(
            world.owner_a,
            f"/payroll/lines/{other['id']}/adjustments",
            {"amount": "-100.00", "reason": "overpaid advance"},
        ).status_code
        == 201
    )
    detail = api.get(world.owner_a, f"/payroll/runs/{run['id']}").json()
    run_net = D(detail["net_total"])
    recovery = D(detail["advance_recovery_total"])
    # (a) every line: net_payable + advance_recovery == gross - unpaid deduction (fails loudly if other_* ever change)
    for ln in detail["lines"]:
        assert D(ln["net_payable"]) + D(ln["advance_recovery"]) == D(ln["gross_earnings"]) - D(
            ln["unpaid_deduction"]
        )
    result = _money_report(
        api, world.owner_a, "financial-profitability", branch_id=str(world.branch_a1)
    )
    cost = D(metrics(result)["payroll_cost"])
    # (b) the cost is gross - deduction + adjustments: 73000 + 500 - 100
    assert cost == D("73400.00")
    # (c) the run-level shortcut misses exactly the adjustments
    assert run_net + recovery == D("73000.00") and cost - (run_net + recovery) == D("400.00")


def test_a_draft_run_adds_nothing_and_advance_recovery_is_not_a_cost(
    fapi: Api, world: World, fin: Fin, rp: Rp
) -> None:
    api = fapi
    draft = api.post(
        world.owner_a, f"/branches/{world.branch_a1}/payroll/runs", {"period": THIS_MONTH}
    )
    assert draft.status_code in (200, 201), draft.text
    result = _money_report(
        api, world.owner_a, "financial-profitability", branch_id=str(world.branch_a1)
    )
    assert metrics(result)["payroll_cost"] == "0.00"
    assert any(
        c["code"] == "pending_items" and "1 payroll run" in c["message"]
        for c in result["completeness"]
    )


def test_the_operating_margin_with_hand_calculated_figures(
    fapi: Api, world: World, fin: Fin, rp: Rp
) -> None:
    api = fapi
    finalize_branch(api, world, world.branch_a1, THIS_MONTH)
    _approved(api, world, fin, world.branch_a1, "500.00", "Rent and Maintenance")  # approved
    _approved(api, world, fin, world.branch_a1, "300.00", "Product Purchases", pay=True)  # paid
    _approved(api, world, fin, world.branch_a1, "200.00", "Salon Supplies")
    pending = _expense(
        api,
        fin.submitter,
        world.branch_a1,
        "700.00",
        submit=True,
        category_id=_category(api, world.owner_a, "Electricity and Water"),
    )
    assert pending.status_code == 201  # SUBMITTED, awaiting approval
    result = _money_report(
        api, world.owner_a, "financial-profitability", branch_id=str(world.branch_a1)
    )
    m = metrics(result)
    assert m["net_revenue_ex_gst"] == "2553.57"  # 2589.29 - 35.72 (see reports_helpers)
    assert m["expenses_operating"] == "1000.00"  # 500 + 300 + 200 (approved or paid)
    assert m["expenses_pending"] == "700.00"  # SUBMITTED: shown apart, not a cost
    assert m["payroll_cost"] == "73000.00" and m["stock_cost"] == "0.00"
    assert m["operating_margin"] == "-71446.43"  # 2553.57 - 0 - 73000 - 1000
    assert {x["key"]: x["estimate"] for x in result["metrics"]}["operating_margin"] is True
    label = next(x["label"] for x in result["metrics"] if x["key"] == "operating_margin")
    assert label == "Operating margin (management estimate)"
    assert (
        "audited"
        in " ".join(
            c["message"] for c in result["completeness"] if c["code"] == "not_audited"
        ).lower()
    )
    codes = {c["code"] for c in result["completeness"]}
    assert {
        "not_audited",
        "uncosted_stock",
        "employer_costs",
        "no_overhead",
        "unmodelled",
        "pending_items",
        "stock_purchase_expenses",
    } <= codes
    warning = next(
        c["message"] for c in result["completeness"] if c["code"] == "stock_purchase_expenses"
    )
    assert "Product Purchases: 300.00" in warning and "Salon Supplies: 200.00" in warning
    assert "Nothing was excluded or reclassified" in warning
    by_category = {r["category"]: r["amount"] for r in table_rows(result, "expenses_by_category")}
    assert by_category["Product Purchases"] == "300.00"  # included, not excluded or reclassified
    assert "Electricity and Water" not in by_category


def test_cash_payroll_and_legacy_settled_are_kept_apart(
    fapi: Api, world: World, fin: Fin, rp: Rp, admin: Connection
) -> None:
    api = fapi
    run = finalize_branch(api, world, world.branch_a1, THIS_MONTH)
    emp = line_for(run, fin.emp)
    assert pay_line(api, world.owner_a, emp["id"], pay_body("10000.00")).status_code == 201
    legacy = finalize_branch(api, world, world.branch_a2, THIS_MONTH)
    make_legacy_paid(admin, legacy["id"], world.owner_a.profile_id)
    result = _money_report(api, world.owner_a, "financial-profitability")
    m = metrics(result)
    assert m["payroll_paid"] == "10000.00"  # only the dated payment
    assert (
        m["payroll_legacy_settled"] == "20000.00"
    )  # the legacy run, undated, never a dated cash transaction
    assert m["payroll_cost"] == "93000.00"  # accrual: 73000 (A1) + 20000 (A2)
    assert m["payroll_outstanding"] == "63000.00"  # A1: 73000 - 10000; the legacy run owes nothing
    note = next(x["note"] for x in result["metrics"] if x["key"] == "payroll_legacy_settled")
    assert note == "Legacy settled"
    assert "payment_date" not in str(result).lower()  # no payment date is invented for a legacy run


def test_the_margin_needs_revenue_expense_and_payroll_access_for_the_branch(
    api6: Api, world: World, rp: Rp, admin: Connection
) -> None:
    api = api6
    only_revenue = add_custom_role(
        admin,
        world,
        key="rp_rev_only",
        permissions=["report.financial", "branch.read"],
        branch=world.branch_a1,
        label="rp_rev_only",
    )
    result = _money_report(api, only_revenue, "financial-profitability")
    assert result["branches"] == []
    assert next(m for m in result["metrics"] if m["key"] == "operating_margin")["value"] is None
    assert any(c["code"] == "margin_permissions" for c in result["completeness"]), result[
        "completeness"
    ]
    # since C4 fixes (D-055) the Manager has no payroll rights, so the margin (which includes payroll) is not theirs
    manager = _money_report(api, world.manager_a1, "financial-profitability")
    assert manager["branches"] == []
    assert any(c["code"] == "margin_permissions" for c in manager["completeness"])
    # a person with all three permissions for the branch still gets it
    all_three = add_custom_role(
        admin,
        world,
        key="rp_all_three",
        permissions=["report.financial", "branch.read", "expense.read", "payroll.read"],
        branch=world.branch_a1,
        label="rp_all_three",
    )
    full = _money_report(api, all_three, "financial-profitability")
    assert [b["name"] for b in full["branches"]] == ["Test Branch A1"]
    assert full["metrics"][5]["value"] is not None


def test_expenses_use_the_expense_date_and_branch(
    api6: Api, world: World, rp: Rp, fin: Fin
) -> None:
    api = api6
    _approved(api, world, fin, world.branch_a2, "250.00", "Rent and Maintenance")
    a1 = _money_report(
        api, world.owner_a, "financial-profitability", branch_id=str(world.branch_a1)
    )
    a2 = _money_report(
        api, world.owner_a, "financial-profitability", branch_id=str(world.branch_a2)
    )
    assert (
        metrics(a1)["expenses_operating"] == "0.00"
        and metrics(a2)["expenses_operating"] == "250.00"
    )
    earlier = rep(
        api,
        world.owner_a,
        "financial-profitability",
        date(2026, 1, 1),
        date(2026, 1, 31),
        branch_id=str(world.branch_a2),
    )
    assert metrics(earlier.json())["expenses_operating"] == "0.00"  # a different month


def test_sql_aggregation_sources_contain_no_float_arithmetic() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "app" / "services" / "reporting"
    offenders = [p.name for p in root.glob("*.py") if "float(" in p.read_text(encoding="utf-8")]
    assert offenders == []


def test_the_manager_sees_revenue_less_material_cost_and_no_payroll_or_expense_data(
    api6: Api, world: World, rp: Rp, admin: Connection
) -> None:
    api = api6
    manager = _money_report(api, world.manager_a1, "financial-materials-margin")
    assert [b["name"] for b in manager["branches"]] == ["Test Branch A1"]
    keys = {m["key"] for m in manager["metrics"]}
    assert {"net_revenue_ex_gst", "stock_cost", "materials_margin"} <= keys
    columns = {str(k).lower() for r in manager["tables"][0]["rows"] for k in r}
    assert columns == {"branch", "net_revenue_ex_gst", "material_cost", "materials_margin"}
    assert not any(w in k for k in keys for w in ("payroll", "salary", "expense", "profit"))
    row = manager["tables"][0]["rows"][0]
    assert Decimal(row["materials_margin"]) == Decimal(row["net_revenue_ex_gst"]) - Decimal(
        row["material_cost"]
    )
    assert any(c["code"] == "not_profit" for c in manager["completeness"])
    # no revenue right, or no inventory report right, for the branch: the branch is hidden, never half shown
    no_stock = add_custom_role(
        admin,
        world,
        key="rp_mm_no_stock",
        permissions=["report.financial", "branch.read"],
        branch=world.branch_a1,
        label="rp_mm_no_stock",
    )
    hidden = _money_report(api, no_stock, "financial-materials-margin")
    assert hidden["branches"] == []
    assert any(c["code"] == "materials_permissions" for c in hidden["completeness"])
