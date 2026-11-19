"""The Receptionist (front desk) role: billing within configured limits at one branch, nothing financial beyond.

Examples 4 and 5 of the brief: a discount within the limit succeeds and is audited; above it the front desk is
refused and a manager-level approval is needed. Branch overrides of the discount/refund limits apply there only.
"""

from typing import Any

from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.finance_helpers import Fin
from tests.helpers import World
from tests.phase4_helpers import P4, at, monday
from tests.phase6_helpers import (
    P6,
    configure_tax,
    inv_body,
    issue,
    line,
    pay,
    post_with_key,
)


def _issue_cash(
    api: Api, who: Any, world: World, p4: P4, variant: str, amount: str
) -> dict[str, Any]:
    return dict(
        issue(
            api, who, world.branch_a1, inv_body(p4.customer, [line(variant)], [pay("cash", amount)])
        ).json()
    )


def test_the_front_desk_bills_and_discounts_within_the_branch_limit(
    api6: Api,
    world: World,
    p4: P4,
    p6: P6,
    fin: Fin,
    admin: Connection,
) -> None:
    api = api6
    configure_tax(api, world)
    assert (
        api.put(
            world.owner_a,
            f"/finance/settings/branches/{world.branch_a1}",
            {"discount_limit_percent": "10.00"},
        ).status_code
        == 200
    )
    within = inv_body(
        p4.customer,
        [line(p6.short, discount_percent="10", discount_reason="regular guest")],
        [pay("cash", "1350.00")],
    )
    created = issue(api, fin.front_desk, world.branch_a1, within)
    assert created.json()["lines"][0]["discount_by"] == str(fin.front_desk.profile_id)
    above = inv_body(
        p4.customer,
        [line(p6.short, discount_percent="20", discount_reason="large")],
        [pay("cash", "1200.00")],
    )
    refused = issue(api, fin.front_desk, world.branch_a1, above, expect=403)
    assert refused.json()["error"]["issues"][0]["code"] == "discount_limit_exceeded"
    assert (
        issue(api, world.manager_a1, world.branch_a1, above).status_code == 201
    )  # manager-level right
    # the override applies to branch A1 only: A2 still has no limit (organization setting unset)
    assert (
        api.get(world.owner_a, "/finance/settings").json()["organization"]["discount_limit_percent"]
        is None
    )
    changes = admin.execute(
        text(
            "SELECT count(*) FROM salonos.audit_logs WHERE action = 'finance.branch_settings_changed' "
            "AND organization_id = :o"
        ),
        {"o": world.org_a},
    ).scalar_one()
    assert changes == 1


def test_the_front_desk_approves_refunds_within_the_branch_limit_only(
    api6: Api,
    world: World,
    p4: P4,
    p6: P6,
    fin: Fin,
) -> None:
    api = api6
    configure_tax(api, world)
    api.put(
        world.owner_a,
        f"/finance/settings/branches/{world.branch_a1}",
        {"refund_limit_amount": "50.00"},
    )
    invoice = _issue_cash(api, fin.front_desk, world, p4, p6.short, "1500.00")
    path = f"/invoices/{invoice['id']}/refunds"
    big = {"method": "cash", "amount": "200.00", "reason": "above the limit"}
    refused = post_with_key(api, fin.front_desk, path, big)
    assert (
        refused.status_code == 403
        and refused.json()["error"]["issues"][0]["code"] == "refund_limit_exceeded"
    )
    assert post_with_key(api, world.manager_a1, path, big).status_code == 201
    small = {"method": "cash", "amount": "50.00", "reason": "within the limit"}
    assert post_with_key(api, fin.front_desk, path, small).status_code == 201


def test_the_front_desk_has_no_financial_administration(
    api6: Api,
    world: World,
    p4: P4,
    fin: Fin,
) -> None:
    api = api6
    for path in (
        "/payroll/runs",
        "/salaries",
        "/advances",
        "/advances/summary",
        "/expenses",
        "/payroll/my",
    ):
        assert api.get(fin.front_desk, path).status_code == 403, path
    assert (
        api.put(
            fin.front_desk, "/finance/settings", {"salary_divisor": "calendar_days"}
        ).status_code
        == 403
    )
    assert (
        api.post(
            fin.front_desk, f"/branches/{world.branch_a1}/payroll/runs", {"period": "2026-01"}
        ).status_code
        == 403
    )
    assert (
        api.get(fin.front_desk, "/staff").status_code == 200
    )  # names for bill lines; contact details are masked
    assert all(s["phone"] is None for s in api.get(fin.front_desk, "/staff").json()["items"])
    assert api.get(fin.front_desk, "/access/users").status_code == 403
    assert api.get(fin.front_desk, "/audit-logs").status_code == 403
    # one branch only
    assert (
        api.get(fin.front_desk, f"/branches/{world.branch_a2}/billing/catalogue").status_code == 403
    )


def test_the_front_desk_role_is_assignable_by_an_owner_at_one_branch(
    api6: Api,
    world: World,
    admin: Connection,
) -> None:
    api = api6
    roles = {r["key"]: r for r in api.get(world.owner_a, "/access/roles").json()}
    assert (
        roles["front_desk"]["label"] == "Receptionist (front desk)"
        and roles["front_desk"]["can_assign"] is True
    )
    assert roles["front_desk"]["scope"] == "branch"
    assert roles["receptionist"]["assignable"] is False  # the retired legacy role stays retired
    keys = [
        r[0]
        for r in admin.execute(
            text(
                "SELECT p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
                "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = 'front_desk' ORDER BY 1"
            )
        )
    ]
    assert not any(
        k.startswith(("payroll", "salary", "advance", "expense", "finance", "user.", "inventory"))
        for k in keys
    )
    assert {"invoice.create", "payment.record", "discount.apply", "refund.approve"} <= set(keys)
    assert "discount.override" not in keys and "refund.override" not in keys
    # legacy memberships are untouched: nobody was converted
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id "
                "WHERE r.key = 'front_desk' AND m.organization_id = :o"
            ),
            {"o": world.org_a},
        ).scalar_one()
        == 0
    )


# =========================================================================== final policy reconciliation
def test_without_a_configured_limit_the_front_desk_cannot_approve_discounts_or_refunds(
    api6: Api, world: World, p4: P4, p6: P6, fin: Fin
) -> None:
    """T-52 kept: limits are empty by default. Until the Owner sets one, the Receptionist cannot approve that kind of
    transaction on their own; managers (override rights) are unaffected, and so is the retired legacy role."""
    api = api6
    configure_tax(api, world)
    discount = inv_body(
        p4.customer,
        [line(p6.short, discount_percent="5", discount_reason="regular guest")],
        [pay("cash", "1425.00")],
    )
    refused = issue(api, fin.front_desk, world.branch_a1, discount, expect=403)
    assert refused.json()["error"]["issues"][0]["code"] == "discount_limit_not_configured"
    assert issue(api, world.manager_a1, world.branch_a1, discount).status_code == 201
    # a plain bill without a discount is not affected
    plain = inv_body(p4.customer, [line(p6.short)], [pay("cash", "1500.00")])
    invoice = issue(api, fin.front_desk, world.branch_a1, plain).json()
    # refunds: same rule, with its own code
    path = f"/invoices/{invoice['id']}/refunds"
    request = {"method": "cash", "amount": "10.00", "reason": "no limit configured"}
    blocked = post_with_key(api, fin.front_desk, path, request)
    assert blocked.status_code == 403
    assert blocked.json()["error"]["issues"][0]["code"] == "refund_limit_not_configured"
    assert post_with_key(api, world.manager_a1, path, request).status_code == 201

    # the discount and refund limits are configured separately: setting one does not enable the other
    api.put(
        world.owner_a,
        f"/finance/settings/branches/{world.branch_a1}",
        {"discount_limit_percent": "10.00"},
    )
    assert issue(api, fin.front_desk, world.branch_a1, discount).status_code == 201
    still = post_with_key(
        api,
        fin.front_desk,
        path,
        {"method": "cash", "amount": "5.00", "reason": "still no refund limit"},
    )
    assert still.json()["error"]["issues"][0]["code"] == "refund_limit_not_configured"
    api.put(
        world.owner_a,
        f"/finance/settings/branches/{world.branch_a1}",
        {"refund_limit_amount": "20.00"},
    )
    assert (
        post_with_key(
            api,
            fin.front_desk,
            path,
            {"method": "cash", "amount": "5.00", "reason": "within the limit"},
        ).status_code
        == 201
    )
    over = post_with_key(
        api,
        fin.front_desk,
        path,
        {"method": "cash", "amount": "50.00", "reason": "above the limit"},
    )
    assert over.json()["error"]["issues"][0]["code"] == "refund_limit_exceeded"
    # an organization-wide limit (Billing settings) counts as configured for every branch without an override
    api.put(
        world.owner_a,
        f"/finance/settings/branches/{world.branch_a1}",
        {"clear_discount_limit": True, "clear_refund_limit": True},
    )
    assert issue(api, fin.front_desk, world.branch_a1, discount, expect=403).status_code == 403
    assert (
        api.put(world.owner_a, "/billing/settings", {"discount_limit_percent": "10.00"}).status_code
        == 200
    )
    assert issue(api, fin.front_desk, world.branch_a1, discount).status_code == 201
    # no value is hard-coded anywhere: the owner's number is what counts
    assert api.get(world.owner_a, "/billing/settings").json()["discount_limit_percent"] == "10.00"
    # the retired legacy receptionist keeps its previous behaviour (nothing is converted or changed)
    assert issue(api, p4.reception, world.branch_a1, discount).status_code == 201


def test_the_front_desk_creates_customers_and_appointments_at_its_own_branch_only(
    api6: Api, world: World, p4: P4, fin: Fin, admin: Connection
) -> None:
    api = api6
    created = api.post(
        fin.front_desk, "/customers", {"full_name": "Front Desk Guest", "phone": "9876500011"}
    )
    assert created.status_code == 201, created.text
    customer = created.json()["id"]
    booking = {
        "branch_id": str(world.branch_a1),
        "customer_id": customer,
        "services": [{"service_id": str(p4.svc_known)}],
        "starts_at": at(monday(), 11),
    }
    made = api.post(fin.front_desk, "/appointments", booking)
    assert made.status_code == 201, made.text
    assert made.json()["branch_id"] == str(world.branch_a1)
    # not at another branch: no organization-wide access
    elsewhere = api.post(
        fin.front_desk, "/appointments", {**booking, "branch_id": str(world.branch_a2)}
    )
    assert elsewhere.status_code in (403, 404, 422), elsewhere.text
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.appointments WHERE organization_id = :o AND branch_id = :b "
                "AND customer_id = :c"
            ),
            {"o": world.org_a, "b": world.branch_a2, "c": customer},
        ).scalar_one()
        == 0
    )
    # the new customer is linked to the creator's branch only
    links = [
        str(r[0])
        for r in admin.execute(
            text("SELECT branch_id FROM salonos.customer_branch_links WHERE customer_id = :c"),
            {"c": customer},
        )
    ]
    assert links == [str(world.branch_a1)]
    # appointments of the other branch stay invisible
    own = api.get(fin.front_desk, "/appointments").json()["items"]
    assert own and all(a["branch_id"] == str(world.branch_a1) for a in own)
    # the financial limits of the role are unchanged: still nothing financial beyond billing
    for path in ("/payroll/runs", "/salaries", "/advances", "/expenses", "/payroll/my"):
        assert api.get(fin.front_desk, path).status_code == 403, path
