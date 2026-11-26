"""Stage 10.8: deterministic insights. Every rule is tested positively and negatively; thresholds are owner-set.

Scenario (all synthetic). Current period: 2026-09-01 .. 2026-09-30 (30 days); previous period: 2026-08-02 .. 2026-08-31.
  revenue     previous I1+I2 (A1, 2500.00 ex-GST, 2 invoices)         current I3 (89.29, 1 invoice)
  cancels     previous 9 completed + 1 cancelled (10%)                current 5 completed + 5 cancelled (50%)
  ratings     previous five 5-star reviews                            current five 3-star reviews
  complaints  previous 2                                              current 6
  expenses    'Rent and Maintenance' previous 3 x 100.00              current 3 x 200.00
  wastage     previous 3 x 10 g @ 1.0 (30.00)                         current 3 x 40 g (120.00)
  expiry      previous 3 x 10 g (30.00)                               current 3 x 20 g (60.00)
  productivity stylist2: previous 4 services / 4 attended days (1.00) current 8 services / 4 days (2.00)
"""

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.finance_helpers import Fin
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase6_helpers import P6, issue, line, pay
from tests.phase7_helpers import P7
from tests.reports_helpers import Rp
from tests.test_reports_appointments import appt
from tests.test_reports_staff import _complaint, _review

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")

D = Decimal
PERIOD = {"from": "2026-09-01", "to": "2026-09-30"}
RULES = (
    "revenue_decline",
    "expense_increase",
    "cancellation_increase",
    "rating_decline",
    "complaint_increase",
    "wastage_increase",
    "expiry_loss_increase",
    "staff_productivity_change",
)


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


def set_rule(
    api: Api,
    who: Any,
    rule: str,
    enabled: bool = True,
    pct: str | None = "20",
    sample: int | None = 1,
) -> Any:
    return api.put(
        who,
        f"/reports/insights/settings/{rule}",
        {"enabled": enabled, "change_percent": pct, "min_sample": sample},
    )


def insights(api: Api, who: Any, **params: Any) -> Any:
    return api.get(who, "/reports/insights", **{**PERIOD, **params})


def fired(response: Any) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    return {i["rule_key"]: i for i in response.json()["insights"]}


def _ledger(admin: Connection, world: World, product: str, kind: str, qty: str, when: str) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.stock_movements (organization_id, branch_id, product_id, movement_type, quantity, unit, "
            "entered_quantity, entered_unit, reason, actor_id, idempotency_key, request_hash, occurred_at) "
            "VALUES (:o, :b, :p, :t, CAST(:q AS numeric), 'g', abs(CAST(:q AS numeric)), 'g', 'synthetic', :a, :k, repeat('a', 64), "
            "CAST(:w AS timestamptz))"
        ),
        {
            "o": world.org_a,
            "b": world.branch_a1,
            "p": product,
            "t": kind,
            "q": qty,
            "a": world.owner_a.profile_id,
            "k": uuid.uuid4().hex,
            "w": when,
        },
    )


@pytest.fixture
def scenario(
    api: Api, world: World, p4: P4, p6: P6, p7: P7, rp: Rp, fin: Fin, admin: Connection
) -> None:
    owner = world.owner_a
    ids = {"prev": [rp.i1["id"], rp.i2["id"]], "cur": [rp.i3["id"]]}
    # productivity invoices for stylist2 (cash, one cheap service line each)
    for period, n in (("prev", 4), ("cur", 8)):
        for _ in range(n):
            body = {
                "customer_id": str(p4.customer_login),
                "lines": [line(p6.cheap, staff_id=str(p4.stylist2))],
                "payments": [pay("cash", "100.00")],
            }
            ids[period].append(issue(api, owner, world.branch_a1, body).json()["id"])
    admin.execute(text("ALTER TABLE salonos.invoices DISABLE TRIGGER USER"))
    for period, when in (("prev", "2026-08-10 06:00:00+00"), ("cur", "2026-09-10 06:00:00+00")):
        admin.execute(
            text(
                "UPDATE salonos.invoices SET issued_at = CAST(:w AS timestamptz) WHERE id = ANY(CAST(:i AS uuid[]))"
            ),
            {"w": when, "i": [str(x) for x in ids[period]]},
        )
    admin.execute(text("ALTER TABLE salonos.invoices ENABLE TRIGGER USER"))
    # the invoices of A2 stay today (outside both periods)
    for day in (
        "2026-08-10",
        "2026-08-11",
        "2026-08-12",
        "2026-08-13",
        "2026-09-10",
        "2026-09-11",
        "2026-09-12",
        "2026-09-13",
    ):
        admin.execute(
            text(
                "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, punched_in_at, "
                "punched_out_at, status, source) VALUES (:o, :s, :b, :d, CAST(:i AS timestamptz), CAST(:u AS timestamptz), 'PRESENT', 'manual')"
            ),
            {
                "o": world.org_a,
                "s": p4.stylist2,
                "b": world.branch_a1,
                "d": day,
                "i": f"{day} 03:30:00+00",
                "u": f"{day} 11:30:00+00",
            },
        )
    # appointments: previous 9 completed + 1 cancelled, current 5 completed + 5 cancelled
    for i in range(9):
        appt(
            admin,
            world,
            p4.customer_login,
            p4.stylist1,
            "COMPLETED",
            f"2026-08-{10 + i} 10:00:00+00",
        )
    appt(admin, world, p4.customer_login, p4.stylist1, "CANCELLED", "2026-08-20 10:00:00+00")
    for i in range(5):
        appt(
            admin,
            world,
            p4.customer_login,
            p4.stylist1,
            "COMPLETED",
            f"2026-09-{10 + i} 10:00:00+00",
        )
        appt(
            admin,
            world,
            p4.customer_login,
            p4.stylist1,
            "CANCELLED",
            f"2026-09-{16 + i} 10:00:00+00",
        )
    for i in range(5):
        _review(admin, world, p4, p4.stylist1, 5, "PUBLISHED", f"2026-08-{10 + i}")
        _review(admin, world, p4, p4.stylist1, 3, "PUBLISHED", f"2026-09-{20 + i}")
    for day in ("2026-08-10", "2026-08-11"):
        _complaint(admin, world, p4, day=day)
    for i in range(6):
        _complaint(admin, world, p4, day=f"2026-09-{10 + i}")
    # stock: a costed product and its losses
    admin.commit()
    from tests.test_reports_inventory import _receipt

    _receipt(api, world, p7.colour, "1000", "g", "1.0000")
    for i in range(3):
        _ledger(admin, world, p7.colour, "wastage", "-10", f"2026-08-1{i} 06:00:00+00")
        _ledger(admin, world, p7.colour, "wastage", "-40", f"2026-09-1{i} 06:00:00+00")
        _ledger(admin, world, p7.colour, "expiry_writeoff", "-10", f"2026-08-1{i} 07:00:00+00")
        _ledger(admin, world, p7.colour, "expiry_writeoff", "-20", f"2026-09-1{i} 07:00:00+00")
    admin.commit()
    from tests.test_finance_api import _category, _expense

    for amount, day in (
        ("100.00", "2026-08-10"),
        ("100.00", "2026-08-11"),
        ("100.00", "2026-08-12"),
        ("200.00", "2026-09-10"),
        ("200.00", "2026-09-11"),
        ("200.00", "2026-09-12"),
    ):
        created = _expense(
            api,
            fin.submitter,
            world.branch_a1,
            amount,
            category_id=_category(api, owner, "Rent and Maintenance"),
            expense_date=day,
        )
        assert created.status_code == 201, created.text
        assert api.post(owner, f"/expenses/{created.json()['id']}/approve").status_code == 200


# ---------------------------------------------------------------------------------------------- configuration and gating
def test_every_rule_is_disabled_until_the_owner_sets_thresholds(
    api: Api, world: World, scenario: None
) -> None:
    result = insights(api, world.owner_a)
    assert result.status_code == 200
    body = result.json()
    assert (
        body["insights"] == []
    )  # data that would qualify produces nothing: no defaults are applied
    assert [
        (r["rule_key"], r["enabled"], r["change_percent"], r["min_sample"]) for r in body["rules"]
    ] == [(k, False, None, None) for k in RULES]
    assert any("disabled until" in n for n in body["notes"])


def test_only_the_owner_configures_and_a_rule_needs_both_thresholds(
    api: Api, world: World, p4: P4, scenario: None
) -> None:
    assert set_rule(api, world.manager_a1, "revenue_decline").status_code == 403
    assert set_rule(api, world.accountant_a_all, "revenue_decline").status_code == 403
    assert set_rule(api, world.owner_a, "revenue_decline", True, None, 3).status_code == 422
    assert set_rule(api, world.owner_a, "revenue_decline", True, "20", None).status_code == 422
    assert set_rule(api, world.owner_a, "no_such_rule").status_code == 422
    assert (
        api.put(
            world.owner_a,
            "/reports/insights/settings/revenue_decline",
            {"enabled": True, "change_percent": "20", "min_sample": 1, "organization_id": "x"},
        ).status_code
        == 422
    )
    ok = set_rule(api, world.owner_a, "revenue_decline")
    assert (
        ok.status_code == 200
        and ok.json()["enabled"] is True
        and ok.json()["change_percent"] == "20.00"
    )
    assert [r["enabled"] for r in api.get(world.manager_a1, "/reports/insights/settings").json()][
        0
    ] is True
    for who in (world.staff_a1, p4.reception, world.customer_a):
        assert insights(api, who).status_code == 403


def test_configuration_is_audited_and_can_be_switched_off_again(
    api: Api, world: World, admin: Connection, scenario: None
) -> None:
    set_rule(api, world.owner_a, "revenue_decline")
    assert "revenue_decline" in fired(insights(api, world.owner_a))
    off = set_rule(api, world.owner_a, "revenue_decline", False, None, None)
    assert off.status_code == 200 and off.json()["enabled"] is False
    assert fired(insights(api, world.owner_a)) == {}
    rows = admin.execute(
        text(
            "SELECT metadata FROM salonos.audit_logs WHERE action = 'report.insight_configured' AND organization_id = :o"
        ),
        {"o": world.org_a},
    ).all()
    assert len(rows) == 2 and rows[0][0]["rule"] == "revenue_decline"


# ---------------------------------------------------------------------------------------------- the rules
def test_revenue_decline_fires_with_evidence_and_not_below_threshold_or_sample(
    api: Api, world: World, scenario: None
) -> None:
    set_rule(api, world.owner_a, "revenue_decline", True, "20", 1)
    hit = fired(insights(api, world.owner_a, branch_id=str(world.branch_a1)))["revenue_decline"]
    e = hit["evidence"]
    # current A1: I3 + 8 productivity invoices = 9 x 89.29 = 803.61; previous: I1 + I2 + 4 productivity = 1339.29 + 1160.71 + 4 x 89.29 = 2857.16
    assert (
        (e["current_sample"], e["previous_sample"]) == (9, 6)
        and e["threshold_percent"] == "20.00"
        and e["min_sample"] == 1
    )
    assert hit["report"] == "financial-summary" and "Net billed ex-GST" in e["metric"]
    assert (
        D(e["current"]) == D("803.61")
        and D(e["previous"]) == D("2857.16")
        and e["change_percent"] == "-71.9"
    )
    assert (
        D(e["change_percent"]) < 0
        and "a change of" in hit["message"]
        and "does not" not in hit["message"]
    )
    set_rule(api, world.owner_a, "revenue_decline", True, "90", 1)
    assert "revenue_decline" not in fired(
        insights(api, world.owner_a, branch_id=str(world.branch_a1))
    )  # -71.9% is not 90%
    set_rule(api, world.owner_a, "revenue_decline", True, "20", 10)
    assert "revenue_decline" not in fired(
        insights(api, world.owner_a, branch_id=str(world.branch_a1))
    )  # samples 9 and 6 < 10


def test_cancellation_increase(api: Api, world: World, scenario: None) -> None:
    set_rule(api, world.owner_a, "cancellation_increase", True, "50", 10)
    hit = fired(insights(api, world.owner_a))["cancellation_increase"]
    # the ten review visits are completed appointments too: previous 14 + 1 cancelled, current 10 + 5 cancelled (15 each)
    assert (
        hit["evidence"]["current"],
        hit["evidence"]["previous"],
        hit["evidence"]["change_percent"],
    ) == ("33.3%", "6.7%", "397.0")
    assert (hit["evidence"]["current_sample"], hit["evidence"]["previous_sample"]) == (15, 15)
    set_rule(api, world.owner_a, "cancellation_increase", True, "500", 10)
    assert fired(insights(api, world.owner_a)) == {}
    set_rule(api, world.owner_a, "cancellation_increase", True, "50", 16)
    assert fired(insights(api, world.owner_a)) == {}


def test_rating_decline(api: Api, world: World, scenario: None) -> None:
    set_rule(api, world.owner_a, "rating_decline", True, "30", 5)
    hit = fired(insights(api, world.owner_a))["rating_decline"]
    assert (
        hit["evidence"]["current"],
        hit["evidence"]["previous"],
        hit["evidence"]["change_percent"],
    ) == ("3.00", "5.00", "-40.0")
    set_rule(api, world.owner_a, "rating_decline", True, "45", 5)
    assert fired(insights(api, world.owner_a)) == {}
    set_rule(api, world.owner_a, "rating_decline", True, "30", 6)
    assert fired(insights(api, world.owner_a)) == {}


def test_complaint_increase(api: Api, world: World, scenario: None) -> None:
    set_rule(api, world.owner_a, "complaint_increase", True, "100", 2)
    hit = fired(insights(api, world.owner_a))["complaint_increase"]
    assert (
        hit["evidence"]["current"],
        hit["evidence"]["previous"],
        hit["evidence"]["change_percent"],
    ) == ("6", "2", "200.0")
    set_rule(api, world.owner_a, "complaint_increase", True, "250", 2)
    assert fired(insights(api, world.owner_a)) == {}
    set_rule(api, world.owner_a, "complaint_increase", True, "100", 3)
    assert fired(insights(api, world.owner_a)) == {}


def test_expense_increase_is_per_category(api: Api, world: World, scenario: None) -> None:
    set_rule(api, world.owner_a, "expense_increase", True, "50", 3)
    hit = fired(insights(api, world.owner_a))["expense_increase"]
    assert (
        hit["evidence"]["current"],
        hit["evidence"]["previous"],
        hit["evidence"]["change_percent"],
    ) == ("600.00", "300.00", "100.0")
    assert "Rent and Maintenance" in hit["title"]
    set_rule(api, world.owner_a, "expense_increase", True, "150", 3)
    assert fired(insights(api, world.owner_a)) == {}


def test_wastage_and_expiry_loss_increase(api: Api, world: World, scenario: None) -> None:
    set_rule(api, world.owner_a, "wastage_increase", True, "100", 3)
    set_rule(api, world.owner_a, "expiry_loss_increase", True, "50", 3)
    hits = fired(insights(api, world.owner_a))
    assert (
        hits["wastage_increase"]["evidence"]["current"],
        hits["wastage_increase"]["evidence"]["previous"],
    ) == ("120.00", "30.00")
    assert hits["wastage_increase"]["evidence"]["change_percent"] == "300.0"
    assert (
        hits["expiry_loss_increase"]["evidence"]["current"],
        hits["expiry_loss_increase"]["evidence"]["previous"],
    ) == ("60.00", "30.00")
    set_rule(api, world.owner_a, "wastage_increase", True, "400", 3)
    set_rule(api, world.owner_a, "expiry_loss_increase", True, "50", 4)
    assert fired(insights(api, world.owner_a)) == {}


def test_staff_productivity_change_is_neutral_context(
    api: Api, world: World, scenario: None
) -> None:
    set_rule(api, world.owner_a, "staff_productivity_change", True, "50", 4)
    hit = fired(insights(api, world.owner_a))["staff_productivity_change"]
    assert (
        hit["evidence"]["current"],
        hit["evidence"]["previous"],
        hit["evidence"]["change_percent"],
    ) == ("2.00", "1.00", "100.0")
    assert (
        "Test Stylist Two" in hit["title"] and "not a conclusion about a person" in hit["message"]
    )
    banned = (
        "fire",
        "dismiss",
        "discipline",
        "salary",
        "pay cut",
        "underperform",
        "poor",
        "bad",
        "rank",
        "score",
    )
    assert not any(word in hit["message"].lower().split() for word in banned)
    set_rule(api, world.owner_a, "staff_productivity_change", True, "150", 4)
    assert fired(insights(api, world.owner_a)) == {}
    set_rule(api, world.owner_a, "staff_productivity_change", True, "50", 5)
    assert fired(insights(api, world.owner_a)) == {}


def test_insights_follow_branch_scope_and_permissions(
    api: Api, world: World, rp: Rp, scenario: None
) -> None:
    for rule in RULES:
        set_rule(api, world.owner_a, rule, True, "10", 1)
    mine = insights(api, world.manager_a1)
    assert mine.status_code == 200 and [b["name"] for b in mine.json()["branches"]] == [
        "Test Branch A1"
    ]
    assert insights(api, world.manager_a1, branch_id=str(world.branch_a2)).status_code == 403
    a2 = insights(api, rp.manager_a2).json()
    assert [b["name"] for b in a2["branches"]] == ["Test Branch A2"] and a2[
        "insights"
    ] == []  # A2 had no activity then


def test_insights_never_notify_or_act(
    api: Api, world: World, admin: Connection, scenario: None
) -> None:
    before = admin.execute(text("SELECT count(*) FROM salonos.notifications")).scalar_one()
    for rule in RULES:
        set_rule(api, world.owner_a, rule, True, "10", 1)
    assert insights(api, world.owner_a).status_code == 200
    after = admin.execute(text("SELECT count(*) FROM salonos.notifications")).scalar_one()
    assert after == before


def test_the_insight_module_has_no_external_calls_notifications_or_scoring() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "app" / "services" / "reporting"
    source = (root / "insights.py").read_text(encoding="utf-8")
    code = source.split('"""', 2)[
        2
    ]  # without the module docstring, which states these rules in words
    for banned in (
        "requests",
        "httpx",
        "openai",
        "anthropic",
        "urllib",
        "notification_service",
        "notify(",
        "rank(",
        "score(",
    ):
        assert banned not in code, banned
