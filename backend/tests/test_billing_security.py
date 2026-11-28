"""Billing: branch isolation, accountant scope, role permissions, collections, reconciliation and concurrency."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api, error_code
from tests.helpers import World
from tests.phase4_helpers import P4, TZ_NAME
from tests.phase6_helpers import (
    P6,
    configure_tax,
    inv_body,
    issue,
    key,
    line,
    pay,
    post_with_key,
)

D = Decimal


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


@pytest.fixture
def ready(api: Api, world: World, p6: P6) -> P6:
    configure_tax(api, world)
    # Role consolidation (T-96): limits bind everyone but the Owner; generous ones keep these scenarios about mechanics.
    api.put(
        world.owner_a,
        "/billing/settings",
        {"discount_limit_percent": "100.00", "refund_limit_amount": "100000.00"},
    )
    return p6


def _cash(
    api: Api,
    world: World,
    p4: P4,
    variant: str,
    amount: str,
    branch: uuid.UUID | None = None,
    who: Any = None,
) -> dict[str, Any]:
    return dict(
        issue(
            api,
            who or p4.reception,
            branch or world.branch_a1,
            inv_body(p4.customer, [line(variant)], [pay("cash", amount)]),
        ).json()
    )


# --------------------------------------------------------------------------- isolation and roles
def test_an_invoice_is_invisible_outside_its_branch_and_organization(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    invoice = _cash(api, world, p4, ready.cheap, "100.00")
    path = f"/invoices/{invoice['id']}"
    assert api.get(p4.reception, path).status_code == 200
    for person in (p4.reception_a2, world.accountant_a_a2):
        assert api.get(person, path).status_code == 404, person.email
        assert api.get(person, f"{path}/pdf").status_code == 404
        assert api.get(person, "/invoices").json()["total"] == 0
    assert api.get(world.owner_b, path).status_code == 403  # not even a member of this organization
    # branch-scoped people cannot name another branch in the list either
    assert api.get(p4.reception_a2, "/invoices", branch_id=str(world.branch_a1)).status_code == 403


def test_the_accountant_reads_only_the_assigned_branches_and_changes_nothing(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    configure_tax(api, world, world.branch_a2)
    a1 = _cash(api, world, p4, ready.cheap, "100.00")
    a2 = _cash(api, world, p4, ready.cheap, "100.00", world.branch_a2, p4.reception_a2)
    only_a2 = world.accountant_a_a2
    listing = api.get(only_a2, "/invoices").json()
    assert [i["id"] for i in listing["items"]] == [a2["id"]]
    assert api.get(only_a2, f"/invoices/{a1['id']}").status_code == 404
    everywhere = api.get(world.accountant_a_all, "/invoices").json()
    assert {i["id"] for i in everywhere["items"]} == {a1["id"], a2["id"]}
    # reading is all an accountant does with invoices
    body = inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "100.00")])
    assert issue(api, only_a2, world.branch_a2, body, expect=403).status_code == 403
    assert issue(api, world.accountant_a_all, world.branch_a1, body, expect=403).status_code == 403
    assert (
        post_with_key(
            api,
            world.accountant_a_all,
            f"/invoices/{a1['id']}/refunds",
            {"method": "cash", "amount": "5.00", "reason": "nope"},
        ).status_code
        == 403
    )
    assert (
        api.post(
            world.accountant_a_all, f"/invoices/{a1['id']}/cancel", {"reason": "nope"}
        ).status_code
        == 403
    )
    # branch A2 needs its own time zone before a business day exists; the accountant's scope still applies
    admin.execute(
        text("UPDATE salonos.branches SET timezone = :tz WHERE id = :b"),
        {"tz": TZ_NAME, "b": world.branch_a2},
    )
    admin.commit()
    assert api.get(only_a2, f"/branches/{world.branch_a2}/billing/summary").status_code == 200
    assert api.get(only_a2, f"/branches/{world.branch_a1}/billing/summary").status_code == 403


def test_staff_and_customers_have_no_financial_access_by_default(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    invoice = _cash(api, world, p4, ready.cheap, "100.00")
    for person in (
        world.staff_a1,
        p4.other_staff,
        world.customer_a,
        p4.other_customer_login,
        world.no_access,
    ):
        assert api.get(person, "/invoices").status_code == 403, person.email
        assert api.get(person, f"/invoices/{invoice['id']}").status_code == 403
        assert api.get(person, f"/customers/{p4.customer}/invoices").status_code == 403
        assert api.get(person, f"/branches/{world.branch_a1}/billing/summary").status_code in (
            403,
            404,
        )
        assert api.get(person, "/billing/settings").status_code == 403
        assert api.post(
            person,
            f"/branches/{world.branch_a1}/invoices/preview",
            inv_body(p4.customer, [line(ready.cheap)]),
        ).status_code in (403, 404)
        assert api.get(person, f"/customers/{p4.customer}/membership").status_code == 403


def test_every_billing_endpoint_enforces_its_permission(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    """One matrix over eight people: who may do what at branch A1 (Phase 6 permission model)."""
    invoice = _cash(api, world, p4, ready.short, "1500.00")
    b = f"/branches/{world.branch_a1}"
    new = inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "100.00")])
    calls: list[tuple[str, Any, set[str]]] = [
        (
            "read",
            lambda who: api.get(who, f"/invoices/{invoice['id']}"),
            {"owner", "manager", "reception", "accountant"},
        ),
        (
            "pdf",
            lambda who: api.get(who, f"/invoices/{invoice['id']}/pdf"),
            {"owner", "manager", "reception", "accountant"},
        ),
        (
            "create",
            lambda who: issue(api, who, world.branch_a1, new, expect=None),
            {"owner", "manager", "reception"},
        ),
        (
            "summary",
            lambda who: api.get(who, f"{b}/billing/summary"),
            {"owner", "manager", "accountant"},
        ),
        (
            "reconcile",
            lambda who: api.post(
                who,
                f"{b}/billing/reconciliations",
                {
                    "business_date": datetime.now(ZoneInfo(TZ_NAME)).date().isoformat(),
                    "counted_cash": "0.00",
                    "note": "permission probe",  # Stage 6: a difference needs a reason
                },
            ),
            {"owner", "manager", "accountant"},
        ),
        (
            "tax_write",
            lambda who: api.put(who, f"{b}/billing/tax-settings", {"tax_rate_percent": "12.00"}),
            {"owner"},
        ),
        (
            "settings_write",
            lambda who: api.put(who, "/billing/settings", {"allow_outstanding_balance": False}),
            {"owner"},
        ),
        (
            "cancel_unpaid",
            lambda who: api.post(who, f"/invoices/{uuid.uuid4()}/cancel", {"reason": "matrix"}),
            set(),
        ),
    ]
    people = {
        "owner": world.owner_a,
        "manager": world.manager_a1,
        "reception": p4.reception,
        "accountant": world.accountant_a_all,
        "staff": world.staff_a1,
        "customer": world.customer_a,
        "other_branch": p4.reception_a2,
        "other_org": world.owner_b,
    }
    for name, call, allowed in calls:
        for label, person in people.items():
            status = call(person).status_code
            should = label in allowed
            assert (status < 300) == should, (name, label, status)


def test_receptionist_billing_rights_are_confirmed_and_data(admin: Connection) -> None:
    """The receptionist bundle is data. It carries exactly the confirmed rights and no unconfirmed financial extras."""
    granted = {
        r[0]
        for r in admin.execute(
            text(
                "SELECT p.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = 'receptionist'"
            )
        )
    }
    assert {
        "invoice.create",
        "invoice.read",
        "payment.record",
        "discount.apply",
        "refund.approve",
        "membership.issue",
    } <= granted
    for extra in (
        "invoice.cancel",
        "invoice.price_override",
        "discount.override",
        "refund.override",
        "billing.configure",
        "report.financial",
        "cash.reconcile",
    ):
        assert extra not in granted, extra
    accountant = {
        r[0]
        for r in admin.execute(
            text(
                "SELECT p.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = 'accountant' AND p.key ~ '^(invoice|payment|discount|refund|membership|cash|report|billing)'"
            )
        )
    }
    # report.export (Phase 10, migration 0013) lets the accountant export the reports they may already view
    assert accountant == {
        "invoice.read",
        "cash.reconcile",
        "cash.verify",  # Stage 6: the Accountant verifies the daily closing
        "report.financial",
        "report.export",
    }
    # Staff and customers have no billing or financial-report right. The only match is Phase 10's report.read_own
    # (staff only): the staff member's own activity counts, no money (migration 0013).
    allowed = {"staff": {"report.read_own"}, "customer": set()}
    for role in ("staff", "customer"):
        held = {
            r[0]
            for r in admin.execute(
                text(
                    "SELECT p.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                    "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = :r "
                    "AND p.key ~ '^(invoice|payment|discount|refund|membership|cash|report|billing)'"
                ),
                {"r": role},
            )
        }
        assert held == allowed[role], role


def test_a_role_made_of_data_can_be_given_a_billing_right_without_code(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    from tests.api_helpers import add_custom_role

    viewer = add_custom_role(
        admin,
        world,
        key="billing_viewer",
        permissions=["invoice.read"],
        branch=world.branch_a1,
        label="billing_viewer",
    )
    invoice = _cash(api, world, p4, ready.cheap, "100.00")
    assert api.get(viewer, f"/invoices/{invoice['id']}").status_code == 200
    assert (
        issue(
            api, viewer, world.branch_a1, inv_body(p4.customer, [line(ready.cheap)]), expect=403
        ).status_code
        == 403
    )


# --------------------------------------------------------------------------- collections
def _today() -> str:
    return datetime.now(ZoneInfo(TZ_NAME)).date().isoformat()


def test_the_daily_collection_summary_by_method_with_refunds(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    api.put(world.owner_a, "/billing/settings", {"allow_outstanding_balance": True})
    issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(
            p4.customer,
            [line(ready.short, discount_amount="100.00", discount_reason="festival")],
            [pay("cash", "700.00"), pay("upi", "500.00"), pay("card", "200.00")],
        ),
    )
    unpaid = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "40.00")]),
    ).json()
    post_with_key(
        api,
        p4.reception,
        f"/invoices/{unpaid['id']}/refunds",
        {"method": "cash", "amount": "10.00", "reason": "partial return"},
    )
    card = post_with_key(
        api,
        p4.reception,
        f"/branches/{world.branch_a1}/memberships",
        {"customer_id": str(p4.customer), "payments": [pay("upi", "100.00")]},
    )
    assert card.status_code == 201
    summary = api.get(
        world.manager_a1, f"/branches/{world.branch_a1}/billing/summary", date=_today()
    ).json()
    by = {m["method"]: m for m in summary["methods"]}
    assert (by["cash"]["received"], by["cash"]["refunded"], by["cash"]["net"]) == (
        "740.00",
        "10.00",
        "730.00",
    )
    assert (by["upi"]["net"], by["card"]["net"]) == ("600.00", "200.00")
    assert (summary["received_total"], summary["refunded_total"], summary["net_total"]) == (
        "1540.00",
        "10.00",
        "1530.00",
    )
    assert (
        summary["invoices_issued"] == 3
        and summary["membership_invoices"] == 1
        and summary["membership_fees"] == "100.00"
    )
    assert summary["discount_total"] == "100.00" and summary["outstanding_from_day"] == "60.00"
    assert summary["timezone"] == TZ_NAME
    # another day is empty, and one branch never sees another's money
    assert (
        api.get(
            world.manager_a1, f"/branches/{world.branch_a1}/billing/summary", date="2020-01-01"
        ).json()["net_total"]
        == "0.00"
    )
    assert (
        api.get(world.manager_a1, f"/branches/{world.branch_a2}/billing/summary").status_code == 403
    )


def test_a_business_day_is_never_guessed_without_a_branch_time_zone(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    configure_tax(api, world, world.branch_a2)
    response = api.get(world.owner_a, f"/branches/{world.branch_a2}/billing/summary")
    assert (
        response.status_code == 422
        and response.json()["error"]["reason"] == "branch_timezone_missing"
    )


def test_cash_reconciliation_compares_counted_with_expected_cash(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    _cash(api, world, p4, ready.short, "1500.00")
    issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(p4.customer, [line(ready.cheap)], [pay("upi", "100.00")]),
    )
    path = f"/branches/{world.branch_a1}/billing/reconciliations"
    first = api.post(
        world.accountant_a_all,
        path,
        {"business_date": _today(), "counted_cash": "1490.00", "note": "short by ten"},
    )
    assert first.status_code == 201, first.text
    assert (
        first.json()["expected_cash"],
        first.json()["counted_cash"],
        first.json()["variance"],
    ) == ("1500.00", "1490.00", "-10.00")
    recount = api.post(
        world.manager_a1, path, {"business_date": _today(), "counted_cash": "1500.00"}
    ).json()
    assert recount["variance"] == "0.00"
    summary = api.get(world.manager_a1, f"/branches/{world.branch_a1}/billing/summary").json()
    assert (
        summary["reconciliation"]["id"] == recount["id"]
    )  # the latest count wins; the first stays on record
    assert (
        api.post(
            p4.reception, path, {"business_date": _today(), "counted_cash": "0.00"}
        ).status_code
        == 403
    )
    assert (
        api.post(
            world.owner_a, path, {"business_date": "2999-01-01", "counted_cash": "0.00"}
        ).status_code
        == 422
    )
    assert (
        api.post(
            world.owner_a, path, {"business_date": _today(), "counted_cash": "-1.00"}
        ).status_code
        == 422
    )


# --------------------------------------------------------------------------- concurrency
def _race(count: int, work: Any) -> list[Any]:
    barrier = threading.Barrier(count)

    def run(i: int) -> Any:
        barrier.wait()
        return work(i)

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(run, range(count)))


def test_concurrent_payments_never_exceed_the_amount_due(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    api.put(world.owner_a, "/billing/settings", {"allow_outstanding_balance": True})
    invoice = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(p4.customer, [line(ready.short)], [pay("cash", "1000.00")]),
    ).json()
    results = _race(
        4,
        lambda i: (
            post_with_key(
                api,
                p4.reception,
                f"/invoices/{invoice['id']}/payments",
                {"payments": [pay("upi", "500.00")]},
            ).status_code
        ),
    )
    assert sorted(results).count(201) == 1 and all(c in (201, 409, 422) for c in results), results
    final = api.get(p4.reception, f"/invoices/{invoice['id']}").json()
    assert final["amount_paid"] == "1500.00" and final["balance_due"] == "0.00"


def test_concurrent_refunds_never_exceed_what_was_received(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    invoice = _cash(api, world, p4, ready.cheap, "100.00")
    results = _race(
        4,
        lambda i: (
            post_with_key(
                api,
                p4.reception,
                f"/invoices/{invoice['id']}/refunds",
                {"method": "cash", "amount": "60.00", "reason": "race test"},
            ).status_code
        ),
    )
    assert sorted(results).count(201) == 1, results
    assert api.get(p4.reception, f"/invoices/{invoice['id']}").json()["amount_refunded"] == "60.00"


def test_concurrent_membership_issuance_creates_one_card_and_takes_one_fee(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    body = {"customer_id": str(p4.customer), "payments": [pay("cash", "100.00")]}
    results = _race(
        5,
        lambda i: (
            post_with_key(
                api, p4.reception, f"/branches/{world.branch_a1}/memberships", body
            ).status_code
        ),
    )
    assert sorted(results).count(201) == 1 and all(c in (201, 409) for c in results), results
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.membership_cards WHERE customer_id = :c"),
            {"c": p4.customer},
        ).scalar_one()
        == 1
    )
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.invoices WHERE customer_id = :c AND kind = 'membership'"
            ),
            {"c": p4.customer},
        ).scalar_one()
        == 1
    )
    assert admin.execute(
        text(
            "SELECT coalesce(sum(amount), 0) FROM salonos.payments p JOIN salonos.invoices i ON i.id = p.invoice_id WHERE i.customer_id = :c"
        ),
        {"c": p4.customer},
    ).scalar_one() == D("100.00")


def test_concurrent_invoices_get_unique_gap_free_numbers(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    def make(i: int) -> str:
        return str(
            issue(
                api,
                p4.reception,
                world.branch_a1,
                inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "100.00")]),
            ).json()["invoice_number"]
        )

    numbers = _race(6, make)
    assert sorted(numbers) == [f"A1-{n:06d}" for n in range(1, 7)]


def test_concurrent_requests_with_one_idempotency_key_make_one_invoice(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    shared = key()
    body = inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "100.00")])
    results = _race(
        4, lambda i: issue(api, p4.reception, world.branch_a1, body, shared, expect=None)
    )
    assert sorted(r.status_code for r in results) == [200, 200, 200, 201], [
        r.status_code for r in results
    ]
    assert len({r.json()["id"] for r in results}) == 1
    assert api.get(p4.reception, "/invoices").json()["total"] == 1


def test_concurrent_invoices_for_one_appointment_make_one(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    appointment = uuid.uuid4()
    admin.execute(
        text(
            "INSERT INTO salonos.appointments (id, organization_id, branch_id, customer_id, staff_id, source, status, starts_at, started_at, confirmed_at) "
            "VALUES (:a, :o, :b, :c, :s, 'internal', 'IN_PROGRESS', now(), now(), now())"
        ),
        {
            "a": appointment,
            "o": world.org_a,
            "b": world.branch_a1,
            "c": p4.customer,
            "s": p4.stylist1,
        },
    )
    admin.execute(
        text(
            "INSERT INTO salonos.appointment_services (organization_id, appointment_id, service_id, variant_id) VALUES (:o, :a, :s, :v)"
        ),
        {"o": world.org_a, "a": appointment, "s": ready.short_service, "v": ready.short},
    )
    admin.commit()
    body = {"appointment_id": str(appointment), "payments": [pay("cash", "1500.00")]}
    results = _race(
        4, lambda i: issue(api, p4.reception, world.branch_a1, body, expect=None).status_code
    )
    assert sorted(results).count(201) == 1 and all(c in (201, 409, 422) for c in results), results
    assert api.get(p4.reception, "/invoices").json()["total"] == 1


def test_error_responses_never_leak_database_details(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    invoice = _cash(api, world, p4, ready.cheap, "100.00")
    response = post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/payments",
        {"payments": [pay("cash", "5.00")]},
    )
    assert response.status_code == 422
    text_ = response.text.lower()
    for leak in ("constraint", "salonos.", "psycopg", "trigger", "sqlstate", "select "):
        assert leak not in text_
    assert error_code(response) == "payment_invalid"
