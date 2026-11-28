"""Stage 10.2: financial reports. Expected figures are hand-calculated in tests/reports_helpers.py (never computed by
the code under test) and reconciled against the billing module's own daily collection summary."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api, auth
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.reports_helpers import Rp, backdate, local_today, metrics, rep, table_rows

D = Decimal


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


def test_the_summary_matches_the_hand_calculation(api: Api, world: World, rp: Rp) -> None:
    response = rep(api, world.owner_a, "financial-summary")
    assert response.status_code == 200, response.text
    m = metrics(response.json())
    # billed (issued invoices only; I4 was cancelled): A1 2900.00 + A2 1500.00
    assert m["billed_incl_gst"] == "4400.00"
    assert m["gross_billed"] == "4600.00" and m["discounts"] == "200.00"
    assert m["billed_ex_gst"] == "3860.48"  # 2589.29 + 1271.19
    assert m["gst"] == "539.52"  # 310.71 + 228.81
    assert D(m["billed_ex_gst"]) + D(m["gst"]) == D(m["billed_incl_gst"])
    # cash: received 3400 (A1) + 1500 (A2); refunded 40 + 1000; collected = received - refunded
    assert (
        m["payments_received"] == "4900.00"
        and m["refunds"] == "1040.00"
        and m["collected"] == "3860.00"
    )
    # only I3's refund reverses revenue: 40.00 x 89.29 / 100.00 = 35.716 -> 35.72 (I4 is cancelled already)
    assert m["refunds_ex_gst_estimate"] == "35.72"
    assert m["net_revenue_ex_gst"] == "3824.76"  # 3860.48 - 35.72
    assert m["outstanding"] == "500.00"  # I2: 1300.00 - 800.00
    assert m["membership_fees"] == "0.00"
    payload = response.json()
    assert {x["key"]: x["estimate"] for x in payload["metrics"]}["refunds_ex_gst_estimate"] is True
    assert {x["code"] for x in payload["completeness"]} >= {
        "refund_gst_estimate",
        "refunds_on_cancelled",
        "not_a_gst_return",
    }


def test_one_branch_and_the_branch_rows(api: Api, world: World, rp: Rp) -> None:
    response = rep(api, world.owner_a, "financial-summary", branch_id=str(world.branch_a1))
    m = metrics(response.json())
    assert (m["billed_incl_gst"], m["billed_ex_gst"], m["gst"]) == ("2900.00", "2589.29", "310.71")
    assert (m["collected"], m["net_revenue_ex_gst"], m["outstanding"]) == (
        "2360.00",
        "2553.57",
        "500.00",
    )
    rows = table_rows(response.json(), "by_branch")
    assert [r["branch"] for r in rows] == ["Test Branch A1"]
    row = rows[0]
    assert (row["billed_ex_gst"], row["gst"], row["refunds"], row["collected"]) == (
        "2589.29",
        "310.71",
        "1040.00",
        "2360.00",
    )


def test_the_gst_split_uses_each_invoices_own_rate_per_branch(
    api: Api, world: World, rp: Rp
) -> None:
    rows = table_rows(rep(api, world.owner_a, "financial-tax").json(), "by_rate")
    by_branch = {r["branch"]: r for r in rows}
    assert (by_branch["Test Branch A1"]["rate"], by_branch["Test Branch A1"]["gst"]) == (
        "12.00",
        "310.71",
    )
    assert (by_branch["Test Branch A2"]["rate"], by_branch["Test Branch A2"]["gst"]) == (
        "18.00",
        "228.81",
    )
    assert (by_branch["Test Branch A2"]["taxable"], by_branch["Test Branch A2"]["total"]) == (
        "1271.19",
        "1500.00",
    )


def test_it_reconciles_with_the_billing_modules_daily_collection_summary(
    api: Api, world: World, rp: Rp
) -> None:
    today = local_today().isoformat()
    for branch, name in ((world.branch_a1, "Test Branch A1"), (world.branch_a2, "Test Branch A2")):
        reference = api.get(world.owner_a, f"/branches/{branch}/billing/summary", date=today).json()
        mine = rep(api, world.owner_a, "financial-summary", branch_id=str(branch)).json()
        m = metrics(mine)
        assert D(m["payments_received"]) == D(reference["received_total"])
        assert D(m["refunds"]) == D(reference["refunded_total"])
        assert D(m["collected"]) == D(reference["net_total"])
        assert D(m["outstanding"]) == D(reference["outstanding_from_day"])
        methods = {
            r["method"].lower(): r
            for r in table_rows(
                rep(api, world.owner_a, "financial-payments", branch_id=str(branch)).json(),
                "by_method",
            )
        }
        for ref in reference["methods"]:
            row = methods[ref["method"]]
            assert (D(row["received"]), D(row["refunded"]), D(row["net"])) == (
                D(ref["received"]),
                D(ref["refunded"]),
                D(ref["net"]),
            ), name


def test_payments_are_broken_down_by_method_and_partial_payments_count_once(
    api: Api, world: World, rp: Rp
) -> None:
    result = rep(api, world.owner_a, "financial-payments", branch_id=str(world.branch_a1)).json()
    rows = {r["method"]: r for r in table_rows(result, "by_method")}
    assert (rows["Cash"]["received"], rows["Cash"]["refunded"]) == (
        "2500.00",
        "1040.00",
    )  # 1500 + 1000; 40 + 1000
    assert (rows["UPI"]["received"], rows["Card"]["received"]) == ("800.00", "100.00")
    assert metrics(result)["collected"] == "2360.00"


def test_outstanding_receivables_and_ageing_buckets(api: Api, world: World, rp: Rp) -> None:
    result = rep(api, world.owner_a, "financial-receivables").json()
    assert metrics(result)["outstanding"] == "500.00"
    buckets = {r["bucket"]: r["amount"] for r in table_rows(result, "ageing_total")}
    assert buckets == {"0-7": "500.00", "8-30": "0.00", "31-60": "0.00", "61+": "0.00"}
    # the same invoice seen from a later date has aged into the 8-30 day bucket
    later = rep(
        api,
        world.owner_a,
        "financial-receivables",
        start=local_today(),
        end=date.fromordinal(local_today().toordinal() + 10),
    )
    assert {r["bucket"]: r["amount"] for r in table_rows(later.json(), "ageing_total")}[
        "8-30"
    ] == "500.00"


def test_a_cancelled_invoice_is_excluded_from_billed_and_reported_by_cancellation_date(
    api: Api, world: World, rp: Rp
) -> None:
    cancelled = rep(
        api, world.owner_a, "financial-cancellations", branch_id=str(world.branch_a1)
    ).json()
    assert metrics(cancelled)["cancelled_invoices"] == "1"
    assert table_rows(cancelled, "by_branch")[0]["total"] == "2500.00"
    revenue = rep(api, world.owner_a, "financial-summary", branch_id=str(world.branch_a1)).json()
    assert metrics(revenue)["billed_incl_gst"] == "2900.00"  # without the cancelled 2500.00


def test_revenue_by_service_and_line_type(api: Api, world: World, rp: Rp) -> None:
    result = rep(api, world.owner_a, "financial-revenue-by-service").json()
    rows = {r["service"]: r for r in table_rows(result, "services")}
    assert (rows["Test Colour"]["lines"], rows["Test Colour"]["taxable"]) == (
        "3",
        "3771.19",
    )  # I1 + I2 + I5
    assert rows["Test Colour"]["discounts"] == "200.00"
    assert (rows["Cheap Service"]["lines"], rows["Cheap Service"]["taxable"]) == ("1", "89.29")
    assert "2500.00" not in {
        r["net"] for r in rows.values()
    }  # the cancelled long variant is not there


def test_billed_dates_are_the_branch_local_business_dates(
    api: Api, world: World, rp: Rp, admin: Connection
) -> None:
    # 2031-03-31 18:45 UTC is 2031-04-01 00:15 in Asia/Kolkata: April for the branch, March in UTC
    backdate(admin, "invoices", "issued_at", rp.i5["id"], "2031-03-31 18:45:00+00")
    march = rep(
        api,
        world.owner_a,
        "financial-summary",
        date(2031, 3, 1),
        date(2031, 3, 31),
        branch_id=str(world.branch_a2),
    )
    april = rep(
        api,
        world.owner_a,
        "financial-summary",
        date(2031, 4, 1),
        date(2031, 4, 30),
        branch_id=str(world.branch_a2),
    )
    assert metrics(march.json())["billed_incl_gst"] == "0.00"
    assert metrics(april.json())["billed_incl_gst"] == "1500.00"
    # the payment was recorded today, so collected shows up in today's period, not in April 2031
    assert metrics(april.json())["collected"] == "0.00"


def test_a_branch_without_a_time_zone_is_excluded_and_flagged(
    api: Api, world: World, rp: Rp
) -> None:
    result = rep(api, world.owner_a, "financial-summary").json()
    assert [(b["name"], b["reason"]) for b in result["excluded_branches"]] == [
        ("Test Branch A3", "time zone not set")
    ]
    assert {b["name"] for b in result["branches"]} == {"Test Branch A1", "Test Branch A2"}
    assert any(c["code"] == "branch_excluded" for c in result["completeness"])


def test_the_excluded_branch_count_is_zero_when_every_branch_has_a_time_zone(
    api: Api, world: World, rp: Rp, admin: Connection
) -> None:
    """The screen always shows the number of excluded branches; the API returns the list it is counted from."""
    admin.execute(
        text(
            "UPDATE salonos.branches SET timezone = 'Asia/Kolkata' WHERE organization_id = :o AND name = 'Test Branch A3'"
        ),
        {"o": world.org_a},
    )
    admin.commit()
    result = rep(api, world.owner_a, "financial-summary").json()
    assert result["excluded_branches"] == []
    assert {b["name"] for b in result["branches"]} == {
        "Test Branch A1",
        "Test Branch A2",
        "Test Branch A3",
    }
    assert not any(c["code"] == "branch_excluded" for c in result["completeness"])


def test_the_comparison_period_reports_the_change(api: Api, world: World, rp: Rp) -> None:
    today = local_today()
    result = rep(api, world.owner_a, "financial-summary", today, today, compare="true").json()
    yesterday = date.fromordinal(today.toordinal() - 1).isoformat()
    assert (result["period"]["compare_start"], result["period"]["compare_end"]) == (
        yesterday,
        yesterday,
    )
    billed = next(m for m in result["metrics"] if m["key"] == "billed_incl_gst")
    assert billed["change"] is None  # nothing was billed yesterday: there is no percentage to show


def test_every_financial_figure_is_decimal_text_with_two_places(
    api: Api, world: World, rp: Rp
) -> None:
    result = rep(api, world.owner_a, "financial-summary").json()
    for metric in result["metrics"]:
        if metric["kind"] == "money":
            assert metric["value"].count(".") == 1 and len(metric["value"].split(".")[1]) == 2


def test_the_manager_sees_only_their_branch_and_cannot_widen_it(
    api: Api, world: World, rp: Rp
) -> None:
    mine = rep(api, world.manager_a1, "financial-summary")
    assert mine.status_code == 200 and [b["name"] for b in mine.json()["branches"]] == [
        "Test Branch A1"
    ]
    assert metrics(mine.json())["billed_incl_gst"] == "2900.00"
    other = rep(api, world.manager_a1, "financial-summary", branch_id=str(world.branch_a2))
    assert other.status_code == 403
    both = rep(
        api,
        world.manager_a1,
        "financial-summary",
        branch_id=[str(world.branch_a1), str(world.branch_a2)],
    )
    assert both.status_code == 403  # naming one forbidden branch refuses the whole request
    assert rp.manager_a2  # a different manager is limited to A2 in the same way
    a2 = rep(api, rp.manager_a2, "financial-summary")
    assert metrics(a2.json())["billed_incl_gst"] == "1500.00"


def test_staff_front_desk_customer_and_other_organizations_are_refused(
    api: Api, world: World, rp: Rp, p4: P4
) -> None:
    for who in (world.staff_a1, p4.reception, world.customer_a, world.no_access):
        assert rep(api, who, "financial-summary").status_code == 403, who
    foreign = api.client.get(
        f"/api/v1/organizations/{world.org_b}/reports/financial/summary",
        headers=auth(api.keys, world.owner_a),
        params={"from": local_today().isoformat(), "to": local_today().isoformat()},
    )
    assert foreign.status_code == 403


def test_the_accountant_reads_financial_reports_but_not_staff_or_operations_reports(
    api: Api, world: World, rp: Rp
) -> None:
    assert rep(api, world.accountant_a_all, "financial-summary").status_code == 200
    assert (
        rep(api, world.accountant_a_a2, "financial-summary").json()["branches"][0]["name"]
        == "Test Branch A2"
    )
    for key in ("staff-performance", "appointments-summary", "customers-summary", "staff-trends"):
        assert rep(api, world.accountant_a_all, key).status_code == 403, key


def test_period_validation(api: Api, world: World) -> None:
    today = local_today()
    assert (
        rep(api, world.owner_a, "financial-summary", today, date(today.year - 3, 1, 1)).status_code
        == 422
    )
    assert (
        rep(api, world.owner_a, "financial-summary", date(today.year - 3, 1, 1), today).status_code
        == 422
    )  # > 24 months
    missing = api.get(world.owner_a, "/reports/financial/summary")
    assert missing.status_code == 422


def test_the_summary_equals_a_plain_sql_recount_of_the_source_rows(
    api: Api, world: World, rp: Rp, admin: Connection
) -> None:
    """Independent of the report code: add up the invoice and payment rows directly and compare, per branch and in total."""

    def source(branch: object | None) -> dict[str, Decimal]:
        where = "organization_id = :o" + (" AND branch_id = :b" if branch else "")
        args = {"o": world.org_a, **({"b": branch} if branch else {})}
        billed = admin.execute(
            text(
                f"SELECT COALESCE(sum(total), 0), COALESCE(sum(tax_total), 0) FROM salonos.invoices WHERE {where} AND status = 'issued'"
            ),
            args,
        ).one()
        paid = {
            k: v
            for k, v in admin.execute(
                text(
                    f"SELECT kind, COALESCE(sum(amount), 0) FROM salonos.payments WHERE {where} GROUP BY kind"
                ),
                args,
            )
        }
        admin.rollback()
        return {
            "billed_incl_gst": D(billed[0]),
            "gst": D(billed[1]),
            "payments_received": D(paid.get("payment", paid.get("received", 0))),
            "refunds": D(paid.get("refund", 0)),
        }

    for branch in (None, world.branch_a1, world.branch_a2):
        extra: dict[str, Any] = {"branch_id": str(branch)} if branch else {}
        mine = metrics(
            rep(
                api,
                world.owner_a,
                "financial-summary",
                **extra,
            ).json()
        )
        expected = source(branch)
        for key, value in expected.items():
            assert D(mine[key]) == value, (key, branch)
        assert D(mine["collected"]) == expected["payments_received"] - expected["refunds"]
    # the branches add up to the organization total: nothing is lost or counted twice
    parts = [source(world.branch_a1), source(world.branch_a2)]
    whole = source(None)
    for key in whole:
        assert sum(p[key] for p in parts) == whole[key]
