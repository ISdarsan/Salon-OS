"""Billing API: pricing, tax, payments, discounts, refunds, membership, invoices, PDF and idempotency."""

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api, error_code, make_product
from tests.helpers import World
from tests.phase4_helpers import P4, at, monday
from tests.phase6_helpers import (
    P6,
    configure_membership,
    configure_tax,
    inv_body,
    issue,
    key,
    line,
    pay,
    pdf_text,
    post_with_key,
)

D = Decimal
DAY = monday()


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


@pytest.fixture
def ready(api: Api, world: World, p6: P6) -> P6:
    configure_tax(api, world)
    # Role consolidation (T-96): the discount and refund limits bind everyone but the Owner and, with none configured,
    # a non-Owner cannot discount or refund. These scenarios are about billing mechanics, so generous limits are set;
    # the tests about the limits themselves set their own (and test_role_addons.py covers "no limit configured").
    api.put(
        world.owner_a,
        "/billing/settings",
        {"discount_limit_percent": "100.00", "refund_limit_amount": "100000.00"},
    )
    return p6


def _issue_cash(
    api: Api, world: World, p4: P4, variant: str, amount: str, **line_extra: Any
) -> dict[str, Any]:
    response = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(p4.customer, [line(variant, **line_extra)], [pay("cash", amount)]),
    )
    return dict(response.json())


def _enable_balances(api: Api, world: World) -> None:
    r = api.put(world.owner_a, "/billing/settings", {"allow_outstanding_balance": True})
    assert r.status_code == 200, r.text


# --------------------------------------------------------------------------- tax configuration
def test_an_unconfigured_branch_cannot_issue_and_says_why(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    body = inv_body(p4.customer, [line(p6.short)], [pay("cash", "1500.00")])
    preview = api.post(p4.reception, f"/branches/{world.branch_a1}/invoices/preview", body).json()
    assert preview["can_issue"] is False
    assert preview["tax_rate_percent"] is None
    assert [i["code"] for i in preview["issues"]] == ["tax_not_configured"]
    refused = issue(api, p4.reception, world.branch_a1, body, expect=422)
    assert error_code(refused) == "invoice_blocked"
    assert refused.json()["error"]["issues"][0]["code"] == "tax_not_configured"
    # nothing was written
    assert api.get(p4.reception, "/invoices").json()["total"] == 0


def test_tax_is_configured_per_branch_by_the_owner_only(api: Api, world: World, p4: P4) -> None:
    configure_tax(api, world)
    body = {"tax_rate_percent": "5.00"}
    for person in (
        p4.reception,
        world.manager_a1,
        world.accountant_a_all,
        world.staff_a1,
        world.customer_a,
    ):
        assert (
            api.put(person, f"/branches/{world.branch_a1}/billing/tax-settings", body).status_code
            == 403
        )
    # branch A2 stays unconfigured: a rate is never inherited from another branch
    assert (
        api.get(world.owner_a, f"/branches/{world.branch_a2}/billing/tax-settings").json()[
            "configured"
        ]
        is False
    )
    bad = api.put(
        world.owner_a,
        f"/branches/{world.branch_a1}/billing/tax-settings",
        {"gst_registration_number": "NOT-A-GSTIN"},
    )
    assert bad.status_code == 422


def test_prices_are_gst_inclusive_and_tax_is_extracted(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    invoice = _issue_cash(api, world, p4, ready.short, "1500.00")
    assert invoice["total"] == "1500.00"
    assert invoice["taxable_total"] == "1339.29" and invoice["tax_total"] == "160.71"
    assert invoice["tax_rate_percent"] == "12.00"
    (ln,) = invoice["lines"]
    assert (ln["unit_price"], ln["net_amount"], ln["tax_amount"], ln["price_basis"]) == (
        "1500.00",
        "1500.00",
        "160.71",
        "regular",
    )


def test_the_tax_rate_is_frozen_on_the_invoice_when_settings_change(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    first = _issue_cash(api, world, p4, ready.short, "1500.00")
    configure_tax(api, world, rate="18.00")
    again = api.get(p4.reception, f"/invoices/{first['id']}").json()
    assert again["tax_rate_percent"] == "12.00" and again["tax_total"] == "160.71"
    second = _issue_cash(api, world, p4, ready.short, "1500.00")
    assert second["tax_rate_percent"] == "18.00" and second["tax_total"] == "228.81"


def test_zero_rate_is_a_deliberate_setting(api: Api, world: World, p4: P4, p6: P6) -> None:
    configure_tax(api, world, rate="0.00")
    invoice = _issue_cash(api, world, p4, p6.short, "1500.00")
    assert invoice["tax_total"] == "0.00" and invoice["taxable_total"] == "1500.00"


# --------------------------------------------------------------------------- pricing
def test_regular_price_then_member_price_after_membership(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    pos = api.get(
        p4.reception, f"/branches/{world.branch_a1}/billing/catalogue", customer_id=str(p4.customer)
    ).json()
    assert pos["is_member"] is False and pos["tax_configured"] is True
    card = post_with_key(
        api,
        p4.reception,
        f"/branches/{world.branch_a1}/memberships",
        {"customer_id": str(p4.customer), "payments": [pay("upi", "100.00")]},
    )
    assert card.status_code == 201, card.text
    member_invoice = _issue_cash(api, world, p4, ready.short, "1300.00")
    assert member_invoice["lines"][0]["price_basis"] == "member"
    assert member_invoice["lines"][0]["unit_price"] == "1300.00"
    assert member_invoice["member_pricing_applied"] is True
    pos = api.get(
        p4.reception, f"/branches/{world.branch_a1}/billing/catalogue", customer_id=str(p4.customer)
    ).json()
    assert pos["is_member"] is True


def test_a_member_price_of_na_is_blocked_until_the_receptionist_chooses(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    post_with_key(
        api,
        p4.reception,
        f"/branches/{world.branch_a1}/memberships",
        {"customer_id": str(p4.customer), "payments": [pay("cash", "100.00")]},
    )
    body = inv_body(p4.customer, [line(ready.long)], [pay("cash", "2500.00")])
    preview = api.post(p4.reception, f"/branches/{world.branch_a1}/invoices/preview", body).json()
    assert preview["lines"][0]["status"] == "needs_choice"
    assert preview["lines"][0]["unit_price"] is None  # never defaulted
    assert (
        error_code(issue(api, p4.reception, world.branch_a1, body, expect=422)) == "invoice_blocked"
    )
    chosen = inv_body(
        p4.customer, [line(ready.long, accept_regular_price=True)], [pay("cash", "2500.00")]
    )
    invoice = issue(api, p4.reception, world.branch_a1, chosen).json()
    assert invoice["lines"][0]["price_basis"] == "regular"
    assert "Member price not defined" in invoice["lines"][0]["pricing_note"]


def test_a_non_member_pays_regular_for_na_services_without_a_prompt(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    invoice = _issue_cash(api, world, p4, ready.long, "2500.00")
    assert invoice["lines"][0]["price_basis"] == "regular"


def test_unpriced_and_onwards_services_need_a_typed_amount_and_note(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    for variant in (ready.unpriced, ready.onwards):
        body = inv_body(p4.customer, [line(variant)], [pay("cash", "500.00")])
        preview = api.post(
            p4.reception, f"/branches/{world.branch_a1}/invoices/preview", body
        ).json()
        assert (
            preview["lines"][0]["status"] == "needs_amount"
            and preview["lines"][0]["unit_price"] is None
        )
        assert (
            error_code(issue(api, p4.reception, world.branch_a1, body, expect=422))
            == "invoice_blocked"
        )
    # a typed price needs a note
    missing = inv_body(p4.customer, [line(ready.unpriced, unit_price="650.00")])
    assert issue(api, p4.reception, world.branch_a1, missing, expect=422).status_code == 422
    typed = inv_body(
        p4.customer,
        [line(ready.unpriced, unit_price="650.00", price_note="agreed at the desk")],
        [pay("cash", "650.00")],
    )
    invoice = issue(api, p4.reception, world.branch_a1, typed).json()
    assert invoice["lines"][0]["price_basis"] == "manual"
    assert invoice["lines"][0]["pricing_note"] == "agreed at the desk"


def test_changing_a_published_price_needs_the_override_permission(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    body = inv_body(
        p4.customer,
        [line(ready.short, unit_price="999.00", price_note="special case")],
        [pay("cash", "999.00")],
    )
    refused = issue(api, p4.reception, world.branch_a1, body, expect=403)
    assert refused.json()["error"]["issues"][0]["code"] == "price_override_not_permitted"
    # only the Owner holds the price override now (T-96); a Manager is refused like the receptionist
    issue(api, world.manager_a1, world.branch_a1, body, expect=403)
    allowed = issue(api, world.owner_a, world.branch_a1, body).json()
    assert allowed["lines"][0]["price_basis"] == "manual"


def test_retired_branch_overrides_are_ignored_one_price_and_one_menu(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.branch_variant_overrides (organization_id, branch_id, variant_id, regular_price) "
            "VALUES (:o, :b, :v, 1400.00)"
        ),
        {"o": world.org_a, "b": world.branch_a1, "v": ready.short},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.branch_variant_overrides (organization_id, branch_id, variant_id, is_available) "
            "VALUES (:o, :b, :v, false)"
        ),
        {"o": world.org_a, "b": world.branch_a1, "v": ready.cheap},
    )
    admin.commit()
    # Stage 2 rule (3.1): overrides are retired, so legacy rows change neither the price nor the availability.
    assert (
        _issue_cash(api, world, p4, ready.short, "1500.00")["lines"][0]["unit_price"] == "1500.00"
    )
    body = inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "100.00")])
    assert issue(api, p4.reception, world.branch_a1, body).status_code == 201


def test_quantity_and_several_services(api: Api, world: World, p4: P4, ready: P6) -> None:
    body = inv_body(
        p4.customer, [line(ready.cheap, quantity=3), line(ready.short)], [pay("cash", "1800.00")]
    )
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    assert invoice["subtotal"] == "1800.00"
    assert [ln["gross_amount"] for ln in invoice["lines"]] == ["300.00", "1500.00"]


# --------------------------------------------------------------------------- payments
@pytest.mark.parametrize("method", ["cash", "upi", "card"])
def test_each_payment_method(api: Api, world: World, p4: P4, ready: P6, method: str) -> None:
    body = inv_body(p4.customer, [line(ready.cheap)], [pay(method, "100.00", "REF-1001")])
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    assert invoice["payment_status"] == "paid" and invoice["balance_due"] == "0.00"
    (p,) = invoice["payments"]
    assert (p["method"], p["kind"], p["amount"]) == (method, "payment", "100.00")
    assert p["recorded_by"] == str(p4.reception.profile_id)


def test_split_payments_across_methods(api: Api, world: World, p4: P4, ready: P6) -> None:
    body = inv_body(
        p4.customer,
        [line(ready.short)],
        [pay("cash", "500.00"), pay("upi", "700.00"), pay("card", "300.00")],
    )
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    assert sorted(p["method"] for p in invoice["payments"]) == ["card", "cash", "upi"]
    assert invoice["payment_status"] == "paid"


def test_payments_must_match_the_total_unless_balances_are_enabled(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    short = inv_body(p4.customer, [line(ready.short)], [pay("cash", "1000.00")])
    assert (
        error_code(issue(api, p4.reception, world.branch_a1, short, expect=422))
        == "payment_invalid"
    )
    over = inv_body(p4.customer, [line(ready.short)], [pay("cash", "1600.00")])
    assert (
        error_code(issue(api, p4.reception, world.branch_a1, over, expect=422)) == "payment_invalid"
    )
    none = inv_body(p4.customer, [line(ready.short)])
    assert (
        error_code(issue(api, p4.reception, world.branch_a1, none, expect=422)) == "payment_invalid"
    )
    assert api.get(p4.reception, "/invoices").json()["total"] == 0


def test_partial_payment_and_outstanding_balance_when_the_owner_allows_it(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    _enable_balances(api, world)
    body = inv_body(p4.customer, [line(ready.short)], [pay("cash", "1000.00")])
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    assert invoice["payment_status"] == "partial" and invoice["balance_due"] == "500.00"
    more = post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/payments",
        {"payments": [pay("upi", "500.00")]},
    )
    assert more.status_code == 201, more.text
    assert more.json()["payment_status"] == "paid" and more.json()["balance_due"] == "0.00"
    # nothing left to pay
    again = post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/payments",
        {"payments": [pay("cash", "1.00")]},
    )
    assert again.status_code == 422


def test_overpaying_an_invoice_is_refused(api: Api, world: World, p4: P4, ready: P6) -> None:
    _enable_balances(api, world)
    invoice = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(p4.customer, [line(ready.short)], [pay("cash", "1000.00")]),
    ).json()
    response = post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/payments",
        {"payments": [pay("cash", "600.00")]},
    )
    assert response.status_code == 422


def test_a_card_number_is_never_stored_in_a_reference(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    body = inv_body(
        p4.customer, [line(ready.cheap)], [pay("card", "100.00", "4111 1111 1111 1111")]
    )
    assert issue(api, p4.reception, world.branch_a1, body, expect=422).status_code == 422
    ok = inv_body(p4.customer, [line(ready.cheap)], [pay("upi", "100.00", "402345678901")])
    assert issue(api, p4.reception, world.branch_a1, ok).status_code == 201


def test_the_idempotency_header_is_required_and_a_retry_does_not_double_charge(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    body = inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "100.00")])
    no_key = api.post(p4.reception, f"/branches/{world.branch_a1}/invoices", body)
    assert no_key.status_code == 422
    assert issue(api, p4.reception, world.branch_a1, body, "short", expect=422).status_code == 422
    same_key = key()
    first = issue(api, p4.reception, world.branch_a1, body, same_key)
    retry = issue(api, p4.reception, world.branch_a1, body, same_key, expect=200)
    assert retry.headers["Idempotent-Replay"] == "true"
    assert retry.json()["id"] == first.json()["id"]
    assert api.get(p4.reception, "/invoices").json()["total"] == 1
    # the same key with a different request is refused, not silently replayed
    other = inv_body(p4.customer, [line(ready.cheap, quantity=2)], [pay("cash", "200.00")])
    clash = issue(api, p4.reception, world.branch_a1, other, same_key, expect=409)
    assert error_code(clash) == "idempotency_key_reused"


def test_a_retried_payment_is_recorded_once(api: Api, world: World, p4: P4, ready: P6) -> None:
    _enable_balances(api, world)
    invoice = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(p4.customer, [line(ready.short)], [pay("cash", "1000.00")]),
    ).json()
    k = key()
    body = {"payments": [pay("upi", "500.00")]}
    first = post_with_key(api, p4.reception, f"/invoices/{invoice['id']}/payments", body, k)
    retry = post_with_key(api, p4.reception, f"/invoices/{invoice['id']}/payments", body, k)
    assert (first.status_code, retry.status_code) == (201, 200)
    assert len(retry.json()["payments"]) == 2 and retry.json()["amount_paid"] == "1500.00"
    clash = post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/payments",
        {"payments": [pay("upi", "400.00")]},
        k,
    )
    assert error_code(clash) == "idempotency_key_reused"


# --------------------------------------------------------------------------- discounts
def test_a_discount_records_who_why_how_much_and_when(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    body = inv_body(
        p4.customer,
        [line(ready.short, discount_amount="200.00", discount_reason="regular guest")],
        [pay("cash", "1300.00")],
    )
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    ln = invoice["lines"][0]
    assert (ln["discount_amount"], ln["net_amount"], ln["discount_reason"]) == (
        "200.00",
        "1300.00",
        "regular guest",
    )
    assert ln["discount_by"] == str(p4.reception.profile_id) and ln["discount_at"]
    assert (
        invoice["discount_total"] == "200.00"
        and invoice["subtotal"] == "1500.00"
        and invoice["total"] == "1300.00"
    )
    assert invoice["tax_total"] == "139.29"  # tax is on the discounted amount


def test_percent_discount_and_validation(api: Api, world: World, p4: P4, ready: P6) -> None:
    body = inv_body(
        p4.customer,
        [line(ready.short, discount_percent="10", discount_reason="festival")],
        [pay("cash", "1350.00")],
    )
    assert (
        issue(api, p4.reception, world.branch_a1, body).json()["lines"][0]["discount_amount"]
        == "150.00"
    )
    # validation is checked as the Owner: a discount above the line total would otherwise hit the limit first (T-96)
    for bad in (
        line(ready.short, discount_amount="10.00"),  # no reason
        line(ready.short, discount_amount="10.00", discount_percent="5", discount_reason="both"),
        line(ready.short, discount_amount="1500.01", discount_reason="too much"),
    ):
        assert (
            issue(
                api, world.owner_a, world.branch_a1, inv_body(p4.customer, [bad]), expect=None
            ).status_code
            == 422
        )


def test_roles_without_the_discount_permission_cannot_discount(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    body = inv_body(
        p4.customer,
        [line(ready.short, discount_amount="100.00", discount_reason="no right")],
        [pay("cash", "1400.00")],
    )
    for person in (world.accountant_a_all, world.staff_a1, world.customer_a):
        assert issue(api, person, world.branch_a1, body, expect=None).status_code == 403


def test_a_configurable_discount_limit_escalates_to_a_manager(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    assert (
        api.put(world.owner_a, "/billing/settings", {"discount_limit_percent": "10.00"}).status_code
        == 200
    )
    big = inv_body(
        p4.customer,
        [line(ready.short, discount_percent="20", discount_reason="large")],
        [pay("cash", "1200.00")],
    )
    refused = issue(api, p4.reception, world.branch_a1, big, expect=403)
    assert refused.json()["error"]["issues"][0]["code"] == "discount_limit_exceeded"
    # the limit binds the Manager too; only the Owner can go past it (T-96)
    assert issue(api, world.manager_a1, world.branch_a1, big, expect=None).status_code == 403
    assert issue(api, world.owner_a, world.branch_a1, big).status_code == 201
    small = inv_body(
        p4.customer,
        [line(ready.short, discount_percent="10", discount_reason="within limit")],
        [pay("cash", "1350.00")],
    )
    assert issue(api, p4.reception, world.branch_a1, small).status_code == 201
    api.put(world.owner_a, "/billing/settings", {"clear_discount_limit": True})
    # with no limit configured a non-Owner cannot discount at all (T-96); the Owner still can
    blocked = issue(api, p4.reception, world.branch_a1, big, expect=403)
    assert blocked.json()["error"]["issues"][0]["code"] == "discount_limit_not_configured"
    assert issue(api, world.owner_a, world.branch_a1, big).status_code == 201


# --------------------------------------------------------------------------- refunds and cancellation
def test_a_receptionist_approves_a_refund_with_reason_and_it_is_in_the_ledger(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    invoice = _issue_cash(api, world, p4, ready.short, "1500.00")
    response = post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/refunds",
        {"method": "cash", "amount": "400.00", "reason": "service redone"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["amount_refunded"] == "400.00" and body["payment_status"] == "partially_refunded"
    refund = [p for p in body["payments"] if p["kind"] == "refund"][0]
    assert (refund["amount"], refund["reason"], refund["recorded_by"]) == (
        "400.00",
        "service redone",
        str(p4.reception.profile_id),
    )
    assert refund["recorded_at"]
    assert (
        body["balance_due"] == "0.00"
    )  # a refund returns money; the original payment row is untouched
    assert [p["kind"] for p in body["payments"]] == ["payment", "refund"]


def test_refund_validation(api: Api, world: World, p4: P4, ready: P6) -> None:
    invoice = _issue_cash(api, world, p4, ready.short, "1500.00")
    path = f"/invoices/{invoice['id']}/refunds"
    assert (
        post_with_key(api, p4.reception, path, {"method": "cash", "amount": "10.00"}).status_code
        == 422
    )  # no reason
    assert (
        post_with_key(
            api, p4.reception, path, {"method": "cash", "amount": "10.00", "reason": "x"}
        ).status_code
        == 422
    )  # too short
    over = post_with_key(
        api, p4.reception, path, {"method": "cash", "amount": "1500.01", "reason": "too much"}
    )
    assert over.status_code == 422 and error_code(over) == "payment_invalid"
    assert (
        post_with_key(
            api, p4.reception, path, {"method": "cash", "amount": "0.00", "reason": "zero"}
        ).status_code
        == 422
    )
    for person in (world.accountant_a_all, world.staff_a1, world.customer_a):
        assert post_with_key(
            api, person, path, {"method": "cash", "amount": "5.00", "reason": "not allowed"}
        ).status_code in (403, 404)


def test_refunds_cannot_exceed_what_was_received_in_total(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    invoice = _issue_cash(api, world, p4, ready.cheap, "100.00")
    path = f"/invoices/{invoice['id']}/refunds"
    assert (
        post_with_key(
            api, p4.reception, path, {"method": "cash", "amount": "60.00", "reason": "first part"}
        ).status_code
        == 201
    )
    second = post_with_key(
        api, p4.reception, path, {"method": "upi", "amount": "60.00", "reason": "second part"}
    )
    assert second.status_code == 422


def test_a_configurable_refund_limit_escalates(api: Api, world: World, p4: P4, ready: P6) -> None:
    api.put(world.owner_a, "/billing/settings", {"refund_limit_amount": "50.00"})
    invoice = _issue_cash(api, world, p4, ready.short, "1500.00")
    path = f"/invoices/{invoice['id']}/refunds"
    big = {"method": "cash", "amount": "200.00", "reason": "above the limit"}
    refused = post_with_key(api, p4.reception, path, big)
    assert (
        refused.status_code == 403
        and refused.json()["error"]["issues"][0]["code"] == "refund_limit_exceeded"
    )
    assert (
        post_with_key(api, world.manager_a1, path, big).status_code == 403
    )  # the limit binds a Manager too
    assert post_with_key(api, world.owner_a, path, big).status_code == 201
    assert (
        post_with_key(
            api, p4.reception, path, {"method": "cash", "amount": "50.00", "reason": "within limit"}
        ).status_code
        == 201
    )


def test_cancelling_needs_all_payments_refunded_first(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    invoice = _issue_cash(api, world, p4, ready.cheap, "100.00")
    cancel = f"/invoices/{invoice['id']}/cancel"
    assert (
        api.post(p4.reception, cancel, {"reason": "entered twice"}).status_code == 403
    )  # receptionist has no cancel right
    paid = api.post(world.manager_a1, cancel, {"reason": "entered twice"})
    assert paid.status_code == 409 and "Refund" in paid.json()["error"]["message"]
    post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/refunds",
        {"method": "cash", "amount": "100.00", "reason": "cancelled sale"},
    )
    done = api.post(world.manager_a1, cancel, {"reason": "entered twice"})
    assert done.status_code == 200 and done.json()["status"] == "cancelled"
    assert (
        done.json()["cancelled_by"] == str(world.manager_a1.profile_id)
        and done.json()["balance_due"] == "0.00"
    )
    assert api.post(world.manager_a1, cancel, {"reason": "again"}).status_code == 409
    after = post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/payments",
        {"payments": [pay("cash", "100.00")]},
    )
    assert after.status_code == 409
    listed = api.get(p4.reception, "/invoices", status="cancelled").json()
    assert listed["total"] == 1


def test_a_free_invoice_needs_no_payment(api: Api, world: World, p4: P4, ready: P6) -> None:
    body = inv_body(
        p4.customer, [line(ready.cheap, discount_percent="100", discount_reason="complimentary")]
    )
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    assert (
        invoice["total"] == "0.00"
        and invoice["payment_status"] == "unpaid"
        and invoice["balance_due"] == "0.00"
    )


# --------------------------------------------------------------------------- membership
def _issue_card(
    api: Api,
    who: Any,
    world: World,
    customer: uuid.UUID,
    payments: list[dict[str, Any]] | None = None,
    idem: str | None = None,
) -> Any:
    body = {
        "customer_id": str(customer),
        "payments": payments if payments is not None else [pay("cash", "100.00")],
    }
    return post_with_key(api, who, f"/branches/{world.branch_a1}/memberships", body, idem)


def test_membership_costs_100_is_lifetime_and_records_who_when_and_the_payment(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    response = _issue_card(api, p4.reception, world, p4.customer, [pay("upi", "100.00")])
    assert response.status_code == 201, response.text
    card = response.json()
    assert card["status"] == "active" and card["lifetime"] is True
    assert (
        card["issued_by"] == str(p4.reception.profile_id)
        and card["issued_at"]
        and card["issued_by_name"]
    )
    assert "expires_at" not in card and "valid_until" not in card
    invoice = api.get(p4.reception, f"/invoices/{card['invoice_id']}").json()
    assert (
        invoice["kind"] == "membership"
        and invoice["total"] == "100.00"
        and invoice["payments"][0]["method"] == "upi"
    )
    assert invoice["lines"][0]["description"] == "Membership card (lifetime)"
    status = api.get(p4.reception, f"/customers/{p4.customer}/membership").json()
    assert status["is_member"] is True and status["card"]["id"] == card["id"]


def test_the_membership_fee_must_be_collected_in_full(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    for payments in ([], [pay("cash", "99.00")], [pay("cash", "101.00")]):
        assert _issue_card(api, p4.reception, world, p4.customer, payments).status_code == 422
    assert (
        _issue_card(
            api, p4.reception, world, p4.customer, [pay("cash", "40.00"), pay("upi", "60.00")]
        ).status_code
        == 201
    )


def test_a_second_card_or_a_second_fee_cannot_be_taken(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    first = _issue_card(api, p4.reception, world, p4.customer)
    assert first.status_code == 201
    second = _issue_card(api, p4.reception, world, p4.customer)
    assert second.status_code == 409 and error_code(second) == "membership_exists"
    assert (
        api.get(p4.reception, "/invoices", customer_id=str(p4.customer)).json()["total"] == 1
    )  # only one fee invoice


def test_retrying_the_same_issuance_returns_the_same_card(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    k = key()
    first = _issue_card(api, p4.reception, world, p4.customer, idem=k)
    retry = _issue_card(api, p4.reception, world, p4.customer, idem=k)
    assert (first.status_code, retry.status_code) == (201, 200) and retry.json()[
        "id"
    ] == first.json()["id"]
    assert api.get(p4.reception, "/invoices", customer_id=str(p4.customer)).json()["total"] == 1


def test_membership_needs_the_permission_and_a_configured_branch(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    assert (
        error_code(_issue_card(api, p4.reception, world, p4.customer, [pay("cash", "100.00")]))
        == "invoice_blocked"
    )
    configure_tax(api, world)
    for person in (world.accountant_a_all, world.staff_a1, world.customer_a):
        assert _issue_card(api, person, world, p4.customer).status_code in (403, 404)


def test_a_card_cannot_be_issued_until_the_owner_decides_scope_and_fee_tax(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    configure_tax(api, world, membership=False)
    settings = api.get(p4.reception, "/billing/settings").json()
    assert settings["membership_branch_scope"] is None and settings["membership_fee_tax"] is None
    blocked = _issue_card(api, p4.reception, world, p4.customer)
    assert blocked.status_code == 422 and error_code(blocked) == "invoice_blocked"
    codes = {i["code"] for i in blocked.json()["error"]["issues"]}
    assert codes == {"membership_scope_not_configured", "membership_fee_tax_not_configured"}
    configure_membership(api, world, scope="all_branches", fee_tax=None)
    one = _issue_card(api, p4.reception, world, p4.customer)
    assert [i["code"] for i in one.json()["error"]["issues"]] == [
        "membership_fee_tax_not_configured"
    ]
    # nothing was written, no number burned and no card exists
    assert (
        api.get(p4.reception, f"/customers/{p4.customer}/membership").json()["is_member"] is False
    )
    assert api.get(p4.reception, "/invoices", customer_id=str(p4.customer)).json()["total"] == 0
    configure_membership(api, world, scope=None, fee_tax="taxable")
    assert _issue_card(api, p4.reception, world, p4.customer).status_code == 201


def test_only_an_owner_can_set_membership_scope_and_fee_tax(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    body = {"membership_branch_scope": "issuing_branch", "membership_fee_tax": "not_applied"}
    for person in (p4.reception, world.manager_a1, world.accountant_a_all):
        assert api.put(person, "/billing/settings", body).status_code in (403, 404)
    assert (
        api.put(
            world.owner_a, "/billing/settings", {"membership_branch_scope": "anywhere"}
        ).status_code
        == 422
    )
    assert api.put(world.owner_a, "/billing/settings", body).status_code == 200


def test_membership_valid_at_all_branches_gives_member_prices_everywhere(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    configure_tax(api, world, branch=world.branch_a2)
    assert _issue_card(api, p4.reception, world, p4.customer).status_code == 201
    catalogue = api.get(
        p4.reception_a2,
        f"/branches/{world.branch_a2}/billing/catalogue",
        customer_id=str(p4.customer),
    ).json()
    assert catalogue["is_member"] is True and catalogue["card_not_valid_here"] is False


def test_membership_limited_to_the_issuing_branch_is_regular_price_elsewhere(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    configure_membership(api, world, scope="issuing_branch")
    configure_tax(api, world, branch=world.branch_a2, membership=False)
    assert _issue_card(api, p4.reception, world, p4.customer).status_code == 201
    here = api.get(
        p4.reception, f"/branches/{world.branch_a1}/billing/catalogue", customer_id=str(p4.customer)
    ).json()
    assert here["is_member"] is True and here["card_not_valid_here"] is False
    there = api.get(
        p4.reception_a2,
        f"/branches/{world.branch_a2}/billing/catalogue",
        customer_id=str(p4.customer),
    ).json()
    assert there["is_member"] is False and there["card_not_valid_here"] is True
    # at the other branch the bill is at the regular price and is not marked as member pricing
    bill = issue(
        api,
        p4.reception_a2,
        world.branch_a2,
        inv_body(p4.customer, [line(ready.short)], [pay("cash", "1500.00")]),
    ).json()
    assert bill["lines"][0]["price_basis"] == "regular" and bill["member_pricing_applied"] is False
    # the second card is still refused: one active card per customer, wherever it was issued
    again = post_with_key(
        api,
        p4.reception_a2,
        f"/branches/{world.branch_a2}/memberships",
        {"customer_id": str(p4.customer), "payments": [pay("cash", "100.00")]},
    )
    assert again.status_code == 409 and error_code(again) == "membership_exists"


def test_membership_fee_is_taxed_like_a_service_when_the_owner_says_so(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    card = _issue_card(api, p4.reception, world, p4.customer).json()
    invoice = api.get(p4.reception, f"/invoices/{card['invoice_id']}").json()
    assert invoice["tax_treatment"] == "inclusive" and invoice["tax_rate_percent"] == "12.00"
    assert (invoice["taxable_total"], invoice["tax_total"], invoice["total"]) == (
        "89.29",
        "10.71",
        "100.00",
    )


def test_membership_fee_without_gst_is_marked_on_the_invoice_and_pdf(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    configure_membership(api, world, fee_tax="not_applied")
    # no branch GST is needed for a fee the owner says carries none
    card = _issue_card(api, p4.reception, world, p4.customer)
    assert card.status_code == 201, card.text
    invoice = api.get(p4.reception, f"/invoices/{card.json()['invoice_id']}").json()
    assert invoice["tax_treatment"] == "not_applied" and invoice["tax_rate_percent"] == "0.00"
    assert (invoice["taxable_total"], invoice["tax_total"], invoice["total"]) == (
        "100.00",
        "0.00",
        "100.00",
    )
    assert "not applied" in invoice["lines"][0]["pricing_note"].lower()
    text_ = pdf_text(api.get(p4.reception, f"/invoices/{invoice['id']}/pdf").content)
    assert "Not applied to this item" in text_ and "included in prices" not in text_


def test_membership_fee_taxed_but_branch_gst_missing_is_blocked(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    configure_membership(api, world)  # taxable, scope set, but the branch has no GST rate
    blocked = _issue_card(api, p4.reception, world, p4.customer)
    assert blocked.status_code == 422
    assert [i["code"] for i in blocked.json()["error"]["issues"]] == ["tax_not_configured"]


def test_the_fee_is_a_setting_with_100_as_the_confirmed_default(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    settings = api.get(p4.reception, "/billing/settings").json()
    assert settings["membership_fee"] == "100.00" and settings["membership_fee_is_default"] is True
    configure_tax(api, world)
    api.put(world.owner_a, "/billing/settings", {"membership_fee": "150.00"})
    assert (
        _issue_card(api, p4.reception, world, p4.customer, [pay("cash", "100.00")]).status_code
        == 422
    )
    assert (
        _issue_card(api, p4.reception, world, p4.customer, [pay("cash", "150.00")]).status_code
        == 201
    )


def test_old_invoices_keep_their_price_when_the_membership_changes(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    before = _issue_cash(api, world, p4, ready.short, "1500.00")
    card = _issue_card(api, p4.reception, world, p4.customer).json()
    after = _issue_cash(api, world, p4, ready.short, "1300.00")
    revoked = api.post(
        world.manager_a1, f"/memberships/{card['id']}/revoke", {"reason": "issued in error"}
    )
    assert revoked.status_code == 200 and revoked.json()["status"] == "revoked"
    latest = _issue_cash(api, world, p4, ready.short, "1500.00")
    assert latest["lines"][0]["price_basis"] == "regular"
    for original, expected in ((before, "1500.00"), (after, "1300.00")):
        again = api.get(p4.reception, f"/invoices/{original['id']}").json()
        assert again["lines"][0]["unit_price"] == expected
    assert (
        api.post(
            p4.reception, f"/memberships/{card['id']}/revoke", {"reason": "not allowed"}
        ).status_code
        == 403
    )
    assert (
        api.post(
            world.manager_a1, f"/memberships/{card['id']}/revoke", {"reason": "again"}
        ).status_code
        == 409
    )


def test_cancelling_a_membership_invoice_revokes_its_card(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    card = _issue_card(api, p4.reception, world, p4.customer).json()
    post_with_key(
        api,
        p4.reception,
        f"/invoices/{card['invoice_id']}/refunds",
        {"method": "cash", "amount": "100.00", "reason": "card returned"},
    )
    assert (
        api.post(
            world.manager_a1, f"/invoices/{card['invoice_id']}/cancel", {"reason": "card returned"}
        ).status_code
        == 200
    )
    assert (
        api.get(p4.reception, f"/customers/{p4.customer}/membership").json()["is_member"] is False
    )
    assert (
        _issue_card(api, p4.reception, world, p4.customer).status_code == 201
    )  # a fresh card, a fresh fee


# --------------------------------------------------------------------------- walk-ins, appointments, history
def test_walk_in_billing_creates_a_customer_record_without_an_account(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    body = {
        "walk_in": {"full_name": "Walk In Person", "phone": "9000000001"},
        "lines": [line(ready.cheap)],
        "payments": [pay("cash", "100.00")],
    }
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    assert (
        invoice["customer"]["full_name"] == "Walk In Person"
        and invoice["member_pricing_applied"] is False
    )
    row = admin.execute(
        text("SELECT user_profile_id, created_by FROM salonos.customers WHERE id = :c"),
        {"c": invoice["customer_id"]},
    ).one()
    assert row[0] is None and row[1] == p4.reception.profile_id
    # a blocked walk-in invoice leaves no orphan customer behind
    blocked = {"walk_in": {"full_name": "Ghost Person"}, "lines": [line(ready.unpriced)]}
    assert issue(api, p4.reception, world.branch_a1, blocked, expect=422).status_code == 422
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.customers WHERE full_name = 'Ghost Person'")
        ).scalar_one()
        == 0
    )


def _appointment(api: Api, world: World, p4: P4, p6: P6, *, status: str | None) -> dict[str, Any]:
    created = api.post(
        p4.reception,
        "/appointments",
        {
            "branch_id": str(world.branch_a1),
            "customer_id": str(p4.customer),
            "services": [{"service_id": p6.short_service, "variant_id": p6.short}],
            "starts_at": at(DAY, 11),
            "staff_id": str(p4.stylist1),
        },
    )
    assert created.status_code == 201, created.text
    appointment = dict(created.json())
    if status:
        if appointment["status"] == "PENDING":
            assert (
                api.post(
                    p4.reception,
                    f"/appointments/{appointment['id']}/confirm",
                    # Stage 4: confirming needs a known end; this service's duration is not known
                    {"staff_id": str(p4.stylist1), "ends_at": at(DAY, 12)},
                ).status_code
                == 200
            )
        if status != "CONFIRMED":
            assert (
                api.post(
                    p4.reception,
                    f"/appointments/{appointment['id']}/status",
                    {"status": "IN_PROGRESS"},
                ).status_code
                == 200
            )
        if status == "COMPLETED":
            assert (
                api.post(
                    p4.reception,
                    f"/appointments/{appointment['id']}/status",
                    {"status": "COMPLETED"},
                ).status_code
                == 200
            )
    return appointment


def test_an_appointment_becomes_an_invoice_with_its_services_and_times(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    appointment = _appointment(api, world, p4, ready, status="COMPLETED")
    body = {"appointment_id": appointment["id"], "payments": [pay("cash", "1500.00")]}
    preview = api.post(p4.reception, f"/branches/{world.branch_a1}/invoices/preview", body).json()
    assert preview["can_issue"] is True and preview["total"] == "1500.00"
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    assert invoice["appointment_id"] == appointment["id"] and invoice["customer_id"] == str(
        p4.customer
    )
    assert (
        invoice["lines"][0]["staff_id"] == str(p4.stylist1)
        and invoice["lines"][0]["staff_name"] == "Test Stylist One"
    )
    assert (
        invoice["lines"][0]["service_started_at"] is not None
        and invoice["lines"][0]["service_ended_at"] is not None
    )
    # a second invoice for the same appointment is refused
    again = issue(api, p4.reception, world.branch_a1, body, expect=422)
    assert any(i["code"] == "appointment_already_invoiced" for i in again.json()["error"]["issues"])


def test_only_a_started_or_finished_appointment_can_be_billed(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    appointment = _appointment(api, world, p4, ready, status="CONFIRMED")
    body = {"appointment_id": appointment["id"], "payments": [pay("cash", "1500.00")]}
    refused = issue(api, p4.reception, world.branch_a1, body, expect=422)
    assert any(i["code"] == "appointment_not_billable" for i in refused.json()["error"]["issues"])
    other_branch = issue(api, world.owner_a, world.branch_a2, body, expect=404)
    assert other_branch.status_code == 404


def test_customer_invoice_history_and_filters(api: Api, world: World, p4: P4, ready: P6) -> None:
    first = _issue_cash(api, world, p4, ready.cheap, "100.00")
    _issue_cash(api, world, p4, ready.short, "1500.00")
    other = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(p4.other_customer_record, [line(ready.cheap)], [pay("cash", "100.00")]),
    ).json()
    history = api.get(p4.reception, f"/customers/{p4.customer}/invoices").json()
    assert history["total"] == 2 and all(
        i["customer_id"] == str(p4.customer) for i in history["items"]
    )
    assert api.get(p4.reception, "/invoices", q=first["invoice_number"]).json()["total"] == 1
    assert (
        api.get(p4.reception, "/invoices", customer_id=str(p4.other_customer_record)).json()[
            "items"
        ][0]["id"]
        == other["id"]
    )
    assert {"id", "invoice_number", "total", "payment_status", "customer_name"} <= set(
        history["items"][0]
    )
    assert "payments" not in history["items"][0]  # summaries never carry the ledger


# --------------------------------------------------------------------------- numbering and PDF
def test_invoice_numbers_are_unique_sequential_per_branch(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    configure_tax(api, world, world.branch_a2)
    numbers = [
        _issue_cash(api, world, p4, ready.cheap, "100.00")["invoice_number"] for _ in range(3)
    ]
    assert numbers == ["A1-000001", "A1-000002", "A1-000003"]
    a2 = issue(
        api,
        p4.reception_a2,
        world.branch_a2,
        inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "100.00")]),
    ).json()
    assert a2["invoice_number"] == "A2-000001"
    # a blocked attempt does not burn a number
    issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(p4.customer, [line(ready.unpriced)]),
        expect=422,
    )
    assert _issue_cash(api, world, p4, ready.cheap, "100.00")["invoice_number"] == "A1-000004"


def test_the_invoice_pdf_carries_the_job_card_fields(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    body = inv_body(
        p4.customer,
        [
            line(
                ready.short,
                staff_id=str(p4.stylist1),
                discount_amount="100.00",
                discount_reason="festival",
            )
        ],
        [pay("cash", "1000.00"), pay("upi", "1300.00")],
        sales=[{"description": "Test Shampoo 250ml", "quantity": 2, "unit_price": "450.00"}],
        client_feedback="Happy with the cut",
        client_source="Instagram",
    )
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    response = api.get(p4.reception, f"/invoices/{invoice['id']}/pdf")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "no-store"
    pdf = response.content
    assert pdf.startswith(b"%PDF") and pdf.rstrip().endswith(b"%%EOF")
    text = pdf_text(pdf)
    assert "\u20b9" in text and "Rs." not in text  # the real rupee sign, from an embedded font
    assert b"DejaVuSans" in pdf  # the font is embedded, not assumed on the viewer's machine
    # every field of the owner-confirmed job card
    for needle in (
        invoice["invoice_number"],  # Serial No.
        "Serial No.",
        "Date:",
        "Client Information",
        "Full Name",
        "Customer Status",
        "Contact Details",
        "Service Requested",
        "Technician Assigned",
        "Sl.",
        "No",
        "Service",
        "Provider",
        "ST",
        "ET",
        "Cash",
        "GPay",
        "Card",
        "Sale",
        "Service Total",
        "Sales Total",
        "Client Feedback",
        "Client Source",
        "Product Purchased",
        "Test Stylist One",
        "Test Shampoo 250ml",
        "Happy with the cut",
        "Instagram",
        "festival",
        "GST included",
        "Balance due",
        "GST registration: 29ABCDE1234F1Z5",
        "Test Salon Private Limited",
    ):
        assert needle in text, needle
    # the fields appear in the order printed on the owner's job card photograph
    order = [
        "Serial No.",
        "Client Information",
        "Full Name",
        "Customer Status",
        "Contact Details",
        "Service Requested",
        "Technician Assigned",
        "Provider",
        "Service Total",
        "Sales Total",
        "Client Feedback",
        "Client Source",
        "Product Purchased",
    ]
    positions = [text.index(label) for label in order]
    assert positions == sorted(positions), dict(zip(order, positions, strict=True))
    # the figures on paper are the backend's figures (service 1400 + sales 900 = 2300; received 1000 + 1300)
    assert (invoice["service_total"], invoice["sales_total"], invoice["total"]) == (
        "1400.00",
        "900.00",
        "2300.00",
    )
    for figure in ("1,400.00", "900.00", "2,300.00", "1,000.00", "1,300.00"):
        assert figure in text, figure
    # not on the paper copy: third-party branding and the sensitive health questions
    lowered = text.lower()
    for forbidden in ("naturals", "skin sensitivity", "rashes", "surger", "medical"):
        assert forbidden not in lowered, forbidden
    # a reprint is the same invoice and leaves an audit entry
    again = api.get(p4.reception, f"/invoices/{invoice['id']}/pdf")
    assert again.status_code == 200 and invoice["invoice_number"] in pdf_text(again.content)


def test_product_sales_are_lines_in_the_same_gst_inclusive_invoice(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    sale = {"description": "Test Serum", "quantity": 3, "unit_price": "333.33"}
    body = inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "1099.99")], sales=[sale])
    preview = api.post(p4.reception, f"/branches/{world.branch_a1}/invoices/preview", body).json()
    assert preview["can_issue"] is True and preview["total"] == "1099.99"
    assert preview["sales"][0]["net_amount"] == "999.99"
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    kinds = [(ln["line_type"], ln["price_basis"]) for ln in invoice["lines"]]
    assert kinds == [("service", "regular"), ("product", "sale")]
    product = invoice["lines"][1]
    assert product["service_id"] is None and product["quantity"] == 3
    assert product["discount_amount"] == "0.00"
    assert D(product["taxable_amount"]) + D(product["tax_amount"]) == D(product["net_amount"])
    # the header is exactly the sum of its lines and splits into service + sales
    assert D(invoice["service_total"]) + D(invoice["sales_total"]) == D(invoice["total"])
    assert D(invoice["taxable_total"]) + D(invoice["tax_total"]) == D(invoice["total"])
    assert invoice["sales_total"] == "999.99" and invoice["service_total"] == "100.00"


def test_a_sales_only_invoice_is_allowed_and_a_non_retail_product_is_refused(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    only = inv_body(
        p4.customer,
        [],
        [pay("upi", "250.00")],
        sales=[{"description": "Test Comb", "unit_price": "250.00"}],
    )
    done = issue(api, p4.reception, world.branch_a1, only).json()
    assert done["service_total"] == "0.00" and done["sales_total"] == "250.00"
    assert [ln["line_type"] for ln in done["lines"]] == ["product"]
    consumable = make_product(api, world.owner_a, "Test Dye")  # a salon-use product, not for sale
    blocked = inv_body(
        p4.customer,
        [],
        [pay("cash", "10.00")],
        sales=[{"description": "Test Dye", "unit_price": "10.00", "product_id": consumable["id"]}],
    )
    refused = issue(api, p4.reception, world.branch_a1, blocked, expect=422)
    assert refused.json()["error"]["issues"][0]["code"] == "product_not_sellable"
    retail = make_product(api, world.owner_a, "Test Shampoo", unit="piece", kind="retail")
    linked = inv_body(
        p4.customer,
        [],
        [pay("cash", "99.00")],
        sales=[{"description": "Test Shampoo", "unit_price": "99.00", "product_id": retail["id"]}],
    )
    ok = issue(api, p4.reception, world.branch_a1, linked).json()
    assert ok["lines"][0]["product_id"] == retail["id"]  # the hook Phase 7 will use


def test_a_menu_price_of_1000_is_the_final_price_and_gst_is_not_added_on_top(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    # the owner's confirmed rule (Option A): GST is inside the price. The 12% rate here is only a test input.
    body = inv_body(
        p4.customer,
        [],
        [pay("cash", "1000.00")],
        sales=[{"description": "Test Item", "unit_price": "1000.00"}],
    )
    invoice = issue(api, p4.reception, world.branch_a1, body).json()
    assert invoice["total"] == "1000.00"  # the customer pays 1000, not 1120
    assert (invoice["taxable_total"], invoice["tax_total"]) == ("892.86", "107.14")
    assert invoice["tax_treatment"] == "inclusive" and invoice["balance_due"] == "0.00"
    # 1120 (price plus GST on top) is refused outright as an overpayment
    over = inv_body(
        p4.customer,
        [],
        [pay("cash", "1120.00")],
        sales=[{"description": "Test Item", "unit_price": "1000.00"}],
    )
    refused = issue(api, p4.reception, world.branch_a1, over, expect=422)
    assert error_code(refused) == "payment_invalid"
    text = pdf_text(api.get(p4.reception, f"/invoices/{invoice['id']}/pdf").content)
    for figure in ("1,000.00", "892.86", "107.14"):
        assert figure in text, figure
    assert "1,120.00" not in text and "GST is not added on top" in text


def test_sensitive_health_fields_are_not_accepted_on_an_invoice(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    for field in ("skin_sensitivity", "rashes", "medical_conditions", "recent_surgeries"):
        body = inv_body(p4.customer, [line(ready.cheap)], [pay("cash", "100.00")], **{field: "x"})
        assert issue(api, p4.reception, world.branch_a1, body, expect=422).status_code == 422
    invoice = _issue_cash(api, world, p4, ready.cheap, "100.00")
    assert not {"skin_sensitivity", "rashes", "medical_conditions"} & set(invoice)


def test_client_feedback_and_source_are_optional_limited_and_immutable(
    api: Api, world: World, p4: P4, ready: P6
) -> None:
    plain = _issue_cash(api, world, p4, ready.cheap, "100.00")
    assert plain["client_feedback"] is None and plain["client_source"] is None
    too_long = inv_body(
        p4.customer, [line(ready.cheap)], [pay("cash", "100.00")], client_source="x" * 121
    )
    assert issue(api, p4.reception, world.branch_a1, too_long, expect=422).status_code == 422
    full = inv_body(
        p4.customer,
        [line(ready.cheap)],
        [pay("cash", "100.00")],
        client_feedback="Great",
        client_source="Referral",
    )
    got = issue(api, p4.reception, world.branch_a1, full).json()
    assert (got["client_feedback"], got["client_source"]) == ("Great", "Referral")
    assert api.get(p4.reception, f"/invoices/{got['id']}").json()["client_source"] == "Referral"


def test_pdf_marks_cancelled_invoices_and_missing_gst_number(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    r = api.put(
        world.owner_a,
        f"/branches/{world.branch_a1}/billing/tax-settings",
        {"tax_rate_percent": "0.00"},  # a deliberate zero rate needs no registration number
    )
    assert r.status_code == 200
    # Role consolidation (T-96): limits bind everyone but the Owner; generous ones keep these scenarios about mechanics.
    api.put(
        world.owner_a,
        "/billing/settings",
        {"discount_limit_percent": "100.00", "refund_limit_amount": "100000.00"},
    )
    invoice = _issue_cash(api, world, p4, p6.cheap, "100.00")
    post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/refunds",
        {"method": "cash", "amount": "100.00", "reason": "wrong bill"},
    )
    api.post(world.manager_a1, f"/invoices/{invoice['id']}/cancel", {"reason": "wrong bill"})
    text = pdf_text(api.get(p4.reception, f"/invoices/{invoice['id']}/pdf").content)
    assert "CANCELLED" in text and "GST registration: not configured" in text


def test_a_branch_that_charges_gst_needs_its_registration_number(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    owner = world.owner_a
    path = f"/branches/{world.branch_a1}/billing/tax-settings"
    assert api.put(owner, path, {"tax_rate_percent": "5.00"}).status_code == 200
    preview = api.post(
        p4.reception,
        f"/branches/{world.branch_a1}/invoices/preview",
        inv_body(p4.customer, [line(p6.cheap)]),
    ).json()
    assert [i["code"] for i in preview["issues"]] == ["gst_registration_missing"]
    refused = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(p4.customer, [line(p6.cheap)], [pay("cash", "100.00")]),
        expect=422,
    )
    assert refused.json()["error"]["issues"][0]["code"] == "gst_registration_missing"
    catalogue = api.get(p4.reception, f"/branches/{world.branch_a1}/billing/catalogue").json()
    assert catalogue["tax_configured"] is False
    assert api.put(owner, path, {"gst_registration_number": "29ABCDE1234F1Z5"}).status_code == 200
    paid = inv_body(p4.customer, [line(p6.cheap)], [pay("cash", "100.00")])
    assert issue(api, p4.reception, world.branch_a1, paid).status_code == 201


# --------------------------------------------------------------------------- audit
def test_financial_actions_are_audited_with_actor_branch_and_details(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    invoice = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(
            p4.customer,
            [line(ready.short, discount_amount="50.00", discount_reason="loyal customer")],
            [pay("cash", "1450.00")],
        ),
    ).json()
    post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/refunds",
        {"method": "cash", "amount": "50.00", "reason": "damaged product"},
    )
    api.get(p4.reception, f"/invoices/{invoice['id']}/pdf")
    rows = admin.execute(
        text(
            "SELECT action, actor_user_id, branch_id, metadata FROM salonos.audit_logs WHERE resource_id = :r ORDER BY occurred_at"
        ),
        {"r": invoice["id"]},
    ).all()
    # invoice.created and payment.recorded are written in one transaction and share its timestamp, so their relative
    # order is not defined by the database; every event with its own timestamp keeps its position.
    actions = [r[0] for r in rows]
    assert sorted(actions[:2]) == ["invoice.created", "payment.recorded"]
    assert actions[2:] == ["refund.recorded", "invoice.pdf_generated"]
    assert all(r[1] == p4.reception.profile_id and r[2] == world.branch_a1 for r in rows)
    by_action = {r[0]: r[3] for r in rows}
    assert by_action["invoice.created"]["discounts"] == [
        {"amount": "50.00", "reason": "loyal customer"}
    ]
    refund = by_action["refund.recorded"]
    assert refund["reason"] == "damaged product" and refund["amount"] == "50.00"
    # card numbers and tokens never enter the audit trail
    assert "reference" not in str(by_action["payment.recorded"])
