"""Phase 10 fixtures: a small, hand-calculated ledger across two branches. Synthetic data only.

Branch A1 charges 12% GST, branch A2 18%. All amounts below are GST-INCLUSIVE prices; the expected figures in the tests
are computed by hand from them (never by calling the code under test):

  A1  I1  Test Colour (short)  1500.00, staff stylist1           paid cash 1500.00
      I2  Test Colour (short)  1500.00 - 200.00 discount = 1300.00, staff self_staff
                                                                   paid UPI 800.00 (500.00 outstanding)
      I3  Cheap Service         100.00, no staff                    paid card 100.00, then 40.00 refunded in cash
      I4  Test Colour (long)   2500.00                             paid cash 1000.00, refunded 1000.00, CANCELLED
  A2  I5  Test Colour (short)  1500.00, staff stylist_a2          paid cash 1500.00

  taxable = total / (1 + rate), rounded half-up; tax = total - taxable:
      I1 1339.29 + 160.71   I2 1160.71 + 139.29   I3 89.29 + 10.71   I5 1271.19 + 228.81
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.feedback_helpers import one
from tests.helpers import Person, World, _grant, _person
from tests.phase4_helpers import P4, TZ_NAME
from tests.phase6_helpers import P6, configure_tax, issue, line, pay, post_with_key


def report_path(key: str) -> str:
    """'financial-summary' -> '/reports/financial/summary' (the first hyphen separates the family)."""
    return "/reports/" + key.replace("-", "/", 1)


def local_today() -> date:
    return datetime.now(ZoneInfo(TZ_NAME)).date()


def rep(
    api: Api,
    who: Person,
    key: str,
    start: date | None = None,
    end: date | None = None,
    **params: Any,
) -> Any:
    start = start or local_today()
    end = end or start
    return api.get(
        who, report_path(key), **{"from": start.isoformat(), "to": end.isoformat()}, **params
    )


def metrics(result: dict[str, Any]) -> dict[str, Any]:
    return {m["key"]: m["value"] for m in result["metrics"]}


def table_rows(result: dict[str, Any], key: str) -> list[dict[str, Any]]:
    return next(t["rows"] for t in result["tables"] if t["key"] == key)


@dataclass(frozen=True)
class Rp:
    i1: dict[str, Any]
    i2: dict[str, Any]
    i3: dict[str, Any]
    i4: dict[str, Any]
    i5: dict[str, Any]
    manager_a2: Person  # Manager at A2 only
    a3: uuid.UUID  # a branch WITHOUT a time zone


@pytest.fixture
def rp(api6: Api, world: World, p4: P4, p6: P6, admin: Connection) -> Rp:
    api, owner = api6, world.owner_a
    admin.execute(
        text("UPDATE salonos.branches SET timezone = :tz WHERE id = :b"),
        {"tz": TZ_NAME, "b": world.branch_a2},
    )
    a3 = one(
        admin,
        "INSERT INTO salonos.branches (organization_id, name, branch_code, city) "
        "VALUES (:o, 'Test Branch A3', 'A3', 'Testville') RETURNING id",
        o=world.org_a,
    )
    manager_a2 = _person(admin, "rp_manager_a2")
    _grant(admin, manager_a2, world.org_a, "branch_manager", world.branch_a2)
    admin.commit()
    configure_tax(api, world, branch=world.branch_a1, rate="12.00")
    configure_tax(api, world, branch=world.branch_a2, rate="18.00", membership=False)
    enabled = api.put(owner, "/billing/settings", {"allow_outstanding_balance": True})
    assert enabled.status_code == 200, enabled.text
    c = p4.customer_login

    def make(
        branch: uuid.UUID, lines: list[dict[str, Any]], payments: list[dict[str, Any]]
    ) -> dict[str, Any]:
        body = {"customer_id": str(c), "lines": lines, "payments": payments}
        return dict(issue(api, owner, branch, body).json())

    i1 = make(
        world.branch_a1, [line(p6.short, staff_id=str(p4.stylist1))], [pay("cash", "1500.00")]
    )
    i2 = make(
        world.branch_a1,
        [
            line(
                p6.short,
                staff_id=str(p4.self_staff),
                discount_amount="200.00",
                discount_reason="regular guest",
            )
        ],
        [pay("upi", "800.00")],
    )
    i3 = make(world.branch_a1, [line(p6.cheap)], [pay("card", "100.00")])
    refund = post_with_key(
        api,
        owner,
        f"/invoices/{i3['id']}/refunds",
        {"method": "cash", "amount": "40.00", "reason": "service redone"},
    )
    assert refund.status_code == 201, refund.text
    i4 = make(world.branch_a1, [line(p6.long)], [pay("cash", "1000.00")])
    refund = post_with_key(
        api,
        owner,
        f"/invoices/{i4['id']}/refunds",
        {"method": "cash", "amount": "1000.00", "reason": "entered twice"},
    )
    assert refund.status_code == 201, refund.text
    cancelled = api.post(owner, f"/invoices/{i4['id']}/cancel", {"reason": "entered twice"})
    assert cancelled.status_code == 200, cancelled.text
    i5 = make(
        world.branch_a2, [line(p6.short, staff_id=str(p4.stylist_a2))], [pay("cash", "1500.00")]
    )
    return Rp(i1, i2, i3, i4, i5, manager_a2, a3)


def backdate(admin: Connection, table: str, column: str, row_id: Any, when: str) -> None:
    """Move a ledger timestamp (the database owner, with the table's user triggers switched off for one statement)."""
    admin.execute(text(f"ALTER TABLE salonos.{table} DISABLE TRIGGER USER"))
    admin.execute(
        text(f"UPDATE salonos.{table} SET {column} = :t WHERE id = :i"), {"t": when, "i": row_id}
    )
    admin.execute(text(f"ALTER TABLE salonos.{table} ENABLE TRIGGER USER"))
    admin.commit()
