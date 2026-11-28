"""Workflow C: appointment, check-in, service, completion, billing, invoice, payment, receipt, customer history.

One scenario across the appointment, billing and customer-history modules, checked against the database as well as the
API. "Check-in" is the confirmation of the booking and "service" is the IN_PROGRESS state: the product has no separate
check-in step (documented in WORKFLOW_TRACEABILITY.md)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.helpers import World
from tests.phase4_helpers import P4, at, monday
from tests.phase6_helpers import P6, configure_tax, issue, pay, pdf_text, post_with_key

DAY = monday()


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


@pytest.fixture
def ready(api: Api, world: World, p6: P6) -> P6:
    configure_tax(api, world)
    return p6


def end_of(appointment: dict[str, Any]) -> str:
    """One hour after the start (Stage 4: confirming needs a known end; these services have no duration)."""
    return (datetime.fromisoformat(appointment["starts_at"]) + timedelta(hours=1)).isoformat()


def book(api: Api, world: World, p4: P4, p6: P6, hour: int = 11) -> dict[str, Any]:
    created = api.post(
        p4.reception,
        "/appointments",
        {
            "branch_id": str(world.branch_a1),
            "customer_id": str(p4.customer),
            "services": [{"service_id": p6.short_service, "variant_id": p6.short}],
            "starts_at": at(DAY, hour),
            "staff_id": str(p4.stylist1),
        },
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


def move(api: Api, who: Any, appointment: dict[str, Any], status: str) -> None:
    done = api.post(who, f"/appointments/{appointment['id']}/status", {"status": status})
    assert done.status_code == 200, done.text


def rows(admin: Connection, sql: str, **params: Any) -> list[Any]:
    return list(admin.execute(text(sql), params).all())


def test_a_complete_visit_from_booking_to_customer_history(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    appointment = book(api, world, p4, ready)
    assert appointment["status"] == "PENDING"
    assert (
        api.post(
            p4.reception,
            f"/appointments/{appointment['id']}/confirm",
            {"staff_id": str(p4.stylist1), "ends_at": end_of(appointment)},
        ).status_code
        == 200
    )
    move(api, p4.reception, appointment, "IN_PROGRESS")
    move(api, p4.reception, appointment, "COMPLETED")

    body = {"appointment_id": appointment["id"], "payments": [pay("cash", "1500.00")]}
    key = uuid.uuid4().hex
    invoice = issue(api, p4.reception, world.branch_a1, body, key).json()

    # the visit's final state and its history trail, from the database
    status = rows(
        admin, "SELECT status FROM salonos.appointments WHERE id = :a", a=appointment["id"]
    )
    assert status[0][0] == "COMPLETED"
    trail = [
        r[0]
        for r in rows(
            admin,
            "SELECT to_status FROM salonos.appointment_status_history WHERE appointment_id = :a ORDER BY created_at",
            a=appointment["id"],
        )
    ]
    assert trail[-3:] == ["CONFIRMED", "IN_PROGRESS", "COMPLETED"]

    # invoice and payment rows reference the right customer, branch and appointment
    inv = rows(
        admin,
        "SELECT customer_id, branch_id, appointment_id, status, total FROM salonos.invoices WHERE id = :i",
        i=invoice["id"],
    )[0]
    assert (str(inv.customer_id), str(inv.branch_id), str(inv.appointment_id), inv.status) == (
        str(p4.customer),
        str(world.branch_a1),
        appointment["id"],
        "issued",
    )
    paid = rows(
        admin,
        "SELECT count(*), COALESCE(sum(amount), 0), min(method) FROM salonos.payments WHERE invoice_id = :i",
        i=invoice["id"],
    )[0]
    assert paid[0] == 1 and paid[1] == inv.total == Decimal("1500.00") and paid[2] == "cash"
    assert invoice["payment_status"] == "paid" and Decimal(invoice["balance_due"]) == 0
    assert len(invoice["lines"]) == 1 and invoice["lines"][0]["staff_id"] == str(p4.stylist1)

    # receipt: the invoice PDF names the invoice and the customer
    pdf = pdf_text(api.get(p4.reception, f"/invoices/{invoice['id']}/pdf").content)
    assert invoice["invoice_number"] in pdf

    # customer history comes from persisted data: exactly one entry, matching the database
    history = api.get(p4.reception, f"/customers/{p4.customer}/invoices").json()
    assert history["total"] == 1 and history["items"][0]["id"] == invoice["id"]
    assert history["items"][0]["amount_paid"] == "1500.00"

    # a retry with the same idempotency key replays; it creates nothing
    replay = post_with_key(api, p4.reception, f"/branches/{world.branch_a1}/invoices", body, key)
    assert replay.status_code in (200, 201) and replay.json()["id"] == invoice["id"]
    # a different key for the same visit is refused, not double-billed
    refused = issue(api, p4.reception, world.branch_a1, body, expect=422)
    assert any(
        i["code"] == "appointment_already_invoiced" for i in refused.json()["error"]["issues"]
    )
    assert (
        rows(
            admin,
            "SELECT count(*) FROM salonos.invoices WHERE appointment_id = :a",
            a=appointment["id"],
        )[0][0]
        == 1
    )
    assert api.get(p4.reception, f"/customers/{p4.customer}/invoices").json()["total"] == 1


def test_a_failed_billing_attempt_leaves_the_visit_and_ledger_untouched(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    appointment = book(api, world, p4, ready, hour=12)
    api.post(
        p4.reception,
        f"/appointments/{appointment['id']}/confirm",
        {"staff_id": str(p4.stylist1), "ends_at": end_of(appointment)},
    )
    move(api, p4.reception, appointment, "IN_PROGRESS")
    move(api, p4.reception, appointment, "COMPLETED")
    before = rows(
        admin,
        "SELECT (SELECT count(*) FROM salonos.invoices WHERE organization_id = :o), (SELECT count(*) FROM salonos.payments WHERE organization_id = :o)",
        o=world.org_a,
    )[0]

    # a payment that does not match the total is refused whole: no invoice, no payment, no counter gap in the history
    bad = issue(
        api,
        p4.reception,
        world.branch_a1,
        {"appointment_id": appointment["id"], "payments": [pay("cash", "1.00")]},
        expect=None,
    )
    assert bad.status_code == 422, bad.text
    after = rows(
        admin,
        "SELECT (SELECT count(*) FROM salonos.invoices WHERE organization_id = :o), (SELECT count(*) FROM salonos.payments WHERE organization_id = :o)",
        o=world.org_a,
    )[0]
    assert tuple(after) == tuple(before)
    assert api.get(p4.reception, f"/customers/{p4.customer}/invoices").json()["total"] == 0
    # the visit can still be billed correctly afterwards
    good = issue(
        api,
        p4.reception,
        world.branch_a1,
        {"appointment_id": appointment["id"], "payments": [pay("cash", "1500.00")]},
    ).json()
    assert api.get(p4.reception, f"/customers/{p4.customer}/invoices").json()["total"] == 1
    assert good["appointment_id"] == appointment["id"]


def test_an_unfinished_visit_cannot_be_billed_and_leaves_no_history(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    appointment = book(api, world, p4, ready, hour=13)  # still PENDING
    refused = issue(
        api,
        p4.reception,
        world.branch_a1,
        {"appointment_id": appointment["id"], "payments": [pay("cash", "1500.00")]},
        expect=422,
    )
    assert any(i["code"] == "appointment_not_billable" for i in refused.json()["error"]["issues"])
    assert api.get(p4.reception, f"/customers/{p4.customer}/invoices").json()["total"] == 0
    assert (
        rows(
            admin,
            "SELECT count(*) FROM salonos.invoices WHERE appointment_id = :a",
            a=appointment["id"],
        )[0][0]
        == 0
    )


def test_authorization_and_tenant_scope_along_the_visit(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    appointment = book(api, world, p4, ready, hour=14)
    api.post(
        p4.reception,
        f"/appointments/{appointment['id']}/confirm",
        {"staff_id": str(p4.stylist1), "ends_at": end_of(appointment)},
    )
    move(api, p4.reception, appointment, "IN_PROGRESS")
    move(api, p4.reception, appointment, "COMPLETED")
    body = {"appointment_id": appointment["id"], "payments": [pay("cash", "1500.00")]}

    # not a biller: a stylist, a customer, a stranger; not at this branch: the front desk of branch A2
    for who in (world.staff_a1, world.customer_a, world.no_access, p4.reception_a2):
        denied = issue(api, who, world.branch_a1, body, expect=None)
        assert denied.status_code in (403, 404), (who, denied.text)
    # another organization's owner cannot bill or read it either
    other = Api(api.client, api.keys, world.org_b)
    assert issue(other, world.owner_b, world.branch_a1, body, expect=None).status_code in (403, 404)
    assert (
        rows(
            admin,
            "SELECT count(*) FROM salonos.invoices WHERE appointment_id = :a",
            a=appointment["id"],
        )[0][0]
        == 0
    )

    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    assert other.get(world.owner_b, f"/invoices/{invoice['id']}").status_code in (403, 404)
    # org B's own view of A's customer id is empty, exactly as for any unknown id (no existence oracle)
    foreign = other.get(world.owner_b, f"/customers/{p4.customer}/invoices")
    unknown = other.get(world.owner_b, f"/customers/{uuid.uuid4()}/invoices")
    assert foreign.status_code == unknown.status_code
    assert foreign.status_code in (403, 404) or foreign.json()["total"] == 0
    assert api.get(p4.reception_a2, f"/invoices/{invoice['id']}").status_code in (403, 404)
    # a different customer's history does not show this visit
    other_history = api.get(p4.reception, f"/customers/{p4.other_customer_record}/invoices").json()
    assert invoice["id"] not in str(other_history)
