"""Service consumption: staff-confirmed actual usage against APPROVED mappings. Nothing is ever deducted silently."""

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api, error_code, make_service
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase6_helpers import configure_tax, inv_body, issue, line, pay
from tests.phase7_helpers import (
    P7,
    appointment_service,
    confirm_usage,
    entry,
    key,
    level,
    mapping,
    post_key,
    stock,
)

OPEN = "1000"


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


@pytest.fixture
def stocked(api: Api, world: World, p7: P7) -> P7:
    for product, qty, unit in (
        (p7.colour, OPEN, "g"),
        (p7.colour_b, OPEN, "g"),
        (p7.cream_ml, OPEN, "ml"),
    ):
        stock(api, world.manager_a1, world.branch_a1, entry("opening", product, qty, unit))
    return p7


def consumption_rows(admin: Connection, world: World) -> int:
    return int(
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.stock_movements WHERE organization_id = :o AND movement_type = 'consumption'"
            ),
            {"o": world.org_a},
        ).scalar_one()
    )


def appt(
    api: Api, world: World, p4: P4, admin: Connection, service: dict[str, Any], **kw: Any
) -> str:
    return appointment_service(api, world, p4, admin, service, **kw)[1]


# --------------------------------------------------------------------------- fixed, length, range, actual, kit, group
def test_fixed_quantity_is_deducted_only_when_a_person_confirms(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_fixed)
    assert (
        level(api, world.manager_a1, world.branch_a1, stocked.colour) == "1000.000"
    )  # completing the visit took nothing
    assert consumption_rows(admin, world) == 0
    preview = api.get(
        world.manager_a1, "/consumption/preview", appointment_service_id=target
    ).json()
    comp = preview["components"][0]
    assert (comp["quantity_mode"], comp["quantity"], comp["unit"], comp["needs_entry"]) == (
        "fixed",
        "20.000",
        "g",
        False,
    )
    assert preview["already_confirmed"] is False
    done = confirm_usage(api, world.manager_a1, {"appointment_service_id": target})
    assert done.status_code == 201, done.text
    body = done.json()
    assert body["status"] == "confirmed" and body["confirmed_by"] == str(
        world.manager_a1.profile_id
    )
    assert (
        body["staff_id"] == str(p4.stylist1) and body["trigger_policy"] == "appointment_completed"
    )
    assert [(ln["quantity"], ln["unit"], ln["quantity_source"]) for ln in body["lines"]] == [
        ("20.000", "g", "mapping_fixed")
    ]
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "980.000"
    moves = api.get(world.manager_a1, "/stock/movements", movement_type="consumption").json()[
        "items"
    ]
    assert (
        moves[0]["reference_type"] == "service_consumption"
        and moves[0]["reference_id"] == body["id"]
    )


def test_hair_length_changes_the_quantity_through_variant_specific_lines(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    short, long_ = (v["id"] for v in stocked.svc_length["variants"])
    a = appt(api, world, p4, admin, stocked.svc_length, variant=short)
    b = appt(api, world, p4, admin, stocked.svc_length, variant=long_)
    assert (
        confirm_usage(api, world.manager_a1, {"appointment_service_id": a}).json()["lines"][0][
            "quantity"
        ]
        == "30.000"
    )
    assert (
        confirm_usage(api, world.manager_a1, {"appointment_service_id": b}).json()["lines"][0][
            "quantity"
        ]
        == "60.000"
    )
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "910.000"


def test_an_unknown_hair_length_is_reported_and_never_guessed(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_length)
    preview = api.get(
        world.manager_a1, "/consumption/preview", appointment_service_id=target
    ).json()
    assert (
        preview["components"] == []
        and "no option was chosen" in (preview["message"] or "")
        or preview["message"]
    )
    refused = confirm_usage(api, world.manager_a1, {"appointment_service_id": target})
    assert refused.status_code == 422 and error_code(refused) == "no_approved_mapping"
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "1000.000"


def test_a_range_needs_an_entered_amount_and_flags_amounts_outside_it(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    assert (
        api.put(
            world.owner_a, "/inventory/settings", {"overuse_tolerance_percent": "10"}
        ).status_code
        == 200
    )
    mid = appt(api, world, p4, admin, stocked.svc_range)
    comp = api.get(world.manager_a1, "/consumption/preview", appointment_service_id=mid).json()[
        "components"
    ][0]
    assert (
        comp["quantity_mode"],
        comp["quantity_min"],
        comp["quantity_max"],
        comp["needs_entry"],
    ) == ("range", "15.000", "25.000", True)
    assert (
        confirm_usage(api, world.manager_a1, {"appointment_service_id": mid}).status_code == 422
    )  # no amount entered
    ok = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": mid},
        [{"mapping_id": comp["mapping_id"], "quantity": "22", "unit": "g"}],
    )
    assert (
        ok.status_code == 201
        and ok.json()["lines"][0]["quantity_source"] == "entered_in_range"
        and ok.json()["warnings"] == []
    )
    high = appt(api, world, p4, admin, stocked.svc_range)
    over = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": high},
        [{"mapping_id": comp["mapping_id"], "quantity": "40", "unit": "g"}],
    )
    assert (
        over.status_code == 201 and over.json()["lines"][0]["quantity_source"] == "entered_actual"
    )
    assert any(
        "above the standard" in w for w in over.json()["warnings"]
    )  # flagged for a manager, not blocked
    low = appt(api, world, p4, admin, stocked.svc_range)
    under = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": low},
        [{"mapping_id": comp["mapping_id"], "quantity": "5", "unit": "g"}],
    )
    assert any("below" in w for w in under.json()["warnings"])
    kg = appt(api, world, p4, admin, stocked.svc_range)
    grams = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": kg},
        [{"mapping_id": comp["mapping_id"], "quantity": "0.02", "unit": "kg"}],
    )
    assert (
        grams.json()["lines"][0]["quantity"] == "20.000"
        and grams.json()["lines"][0]["quantity_source"] == "entered_in_range"
    )


def test_depends_requires_the_actual_quantity_never_a_guess(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_actual)
    comp = api.get(world.manager_a1, "/consumption/preview", appointment_service_id=target).json()[
        "components"
    ][0]
    assert (
        comp["quantity_mode"] == "actual"
        and comp["needs_entry"] is True
        and comp["quantity"] is None
    )
    assert (
        confirm_usage(api, world.manager_a1, {"appointment_service_id": target}).status_code == 422
    )
    wrong = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": target},
        [{"mapping_id": comp["mapping_id"], "quantity": "10", "unit": "ml"}],
    )
    assert wrong.status_code == 422  # the product is counted in g
    ok = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": target},
        [{"mapping_id": comp["mapping_id"], "quantity": "37.5", "unit": "g"}],
    )
    assert ok.status_code == 201 and ok.json()["lines"][0]["quantity"] == "37.500"
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour_b) == "962.500"


def test_a_group_mapping_records_which_actual_product_was_used(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_group)
    comp = api.get(world.manager_a1, "/consumption/preview", appointment_service_id=target).json()[
        "components"
    ][0]
    assert {o["product_id"] for o in comp["options"]} == {stocked.colour, stocked.colour_b}
    assert all(o["stock"] == "1000.000" for o in comp["options"])
    entry_ = {"mapping_id": comp["mapping_id"], "quantity": "30", "unit": "g"}
    assert (
        confirm_usage(
            api, world.manager_a1, {"appointment_service_id": target}, [entry_]
        ).status_code
        == 422
    )  # which product?
    stranger = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": target},
        [{**entry_, "product_id": stocked.cream_ml}],
    )
    assert stranger.status_code == 422  # not a member of the group
    ok = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": target},
        [{**entry_, "product_id": stocked.colour_b}],
    )
    assert ok.status_code == 201 and ok.json()["lines"][0]["product_id"] == stocked.colour_b
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour_b) == "970.000"
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "1000.000"


def test_a_kit_is_consumed_whole(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    stock(api, world.manager_a1, world.branch_a1, entry("opening", stocked.kit, "3", "kit"))
    target = appt(api, world, p4, admin, stocked.svc_kit)
    done = confirm_usage(api, world.manager_a1, {"appointment_service_id": target})
    assert (
        done.status_code == 201
        and done.json()["lines"][0]["unit"] == "kit"
        and done.json()["lines"][0]["quantity"] == "1.000"
    )
    assert level(api, world.manager_a1, world.branch_a1, stocked.kit) == "2.000"
    other = appt(api, world, p4, admin, stocked.svc_kit)
    comp = api.get(world.manager_a1, "/consumption/preview", appointment_service_id=other).json()[
        "components"
    ][0]
    half = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": other},
        [{"mapping_id": comp["mapping_id"], "quantity": "0.5", "unit": "kit"}],
    )
    assert half.status_code == 422  # partial kits are not allowed until the owner decides (P7-06)


def test_skipping_a_component_needs_a_note_and_something_must_remain(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_fixed)
    comp = api.get(world.manager_a1, "/consumption/preview", appointment_service_id=target).json()[
        "components"
    ][0]
    no_note = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": target},
        [{"mapping_id": comp["mapping_id"], "skip": True}],
    )
    assert no_note.status_code == 422
    all_skipped = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": target},
        [{"mapping_id": comp["mapping_id"], "skip": True, "note": "client declined"}],
    )
    assert (
        all_skipped.status_code == 422
        and level(api, world.manager_a1, world.branch_a1, stocked.colour) == "1000.000"
    )


# --------------------------------------------------------------------------- missing, draft and out-of-date mappings
def test_a_service_without_a_usable_approved_mapping_records_nothing(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    expired = make_service(api, world.owner_a, "Test Expired Mapping Service")
    mapping(
        api,
        world.owner_a,
        expired,
        product_id=stocked.colour,
        quantity="5",
        unit="g",
        effective_from="2020-01-01",
        effective_to="2020-12-31",
    )
    for service in (stocked.svc_none, stocked.svc_draft, expired):
        target = appt(api, world, p4, admin, service)
        preview = api.get(
            world.manager_a1, "/consumption/preview", appointment_service_id=target
        ).json()
        assert preview["components"] == [] and "No approved product mapping" in preview["message"]
        refused = confirm_usage(api, world.manager_a1, {"appointment_service_id": target})
        assert refused.status_code == 422 and error_code(refused) == "no_approved_mapping"
    assert (
        consumption_rows(admin, world) == 0
        and level(api, world.manager_a1, world.branch_a1, stocked.colour) == "1000.000"
    )


def test_a_branch_override_replaces_the_default_line(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    mapping(
        api,
        world.owner_a,
        stocked.svc_fixed,
        product_id=stocked.colour,
        quantity="12",
        unit="g",
        branch_id=str(world.branch_a1),
        effective_from="2026-01-02",
    )
    target = appt(api, world, p4, admin, stocked.svc_fixed)
    done = confirm_usage(api, world.manager_a1, {"appointment_service_id": target})
    assert done.json()["lines"][0]["quantity"] == "12.000"


# --------------------------------------------------------------------------- duplicates, retries, reversal
def test_usage_cannot_be_confirmed_twice_and_a_retry_is_a_replay(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_fixed)
    k = key()
    first = post_key(
        api, world.manager_a1, "/consumption", {"appointment_service_id": target, "entries": []}, k
    )
    retry = post_key(
        api, world.manager_a1, "/consumption", {"appointment_service_id": target, "entries": []}, k
    )
    assert (first.status_code, retry.status_code) == (201, 200) and retry.json()[
        "id"
    ] == first.json()["id"]
    again = confirm_usage(api, world.manager_a1, {"appointment_service_id": target})
    assert again.status_code == 409 and error_code(again) == "consumption_already_confirmed"
    changed = post_key(
        api,
        world.manager_a1,
        "/consumption",
        {"appointment_service_id": target, "entries": [], "note": "different"},
        k,
    )
    assert changed.status_code == 409 and error_code(changed) == "idempotency_key_reused"
    assert (
        consumption_rows(admin, world) == 1
        and level(api, world.manager_a1, world.branch_a1, stocked.colour) == "980.000"
    )


def test_concurrent_confirmations_deduct_once(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_fixed)
    barrier = threading.Barrier(5)

    def go(_: int) -> int:
        barrier.wait()
        return int(
            confirm_usage(api, world.manager_a1, {"appointment_service_id": target}).status_code
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        codes = list(pool.map(go, range(5)))
    assert codes.count(201) == 1 and all(c in (201, 409) for c in codes), codes
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "980.000"


def test_reversal_restores_stock_with_compensating_rows_and_allows_a_corrected_confirmation(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_actual)
    comp = api.get(world.manager_a1, "/consumption/preview", appointment_service_id=target).json()[
        "components"
    ][0]
    wrong = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": target},
        [{"mapping_id": comp["mapping_id"], "quantity": "300", "unit": "g"}],
    ).json()
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour_b) == "700.000"
    reversed_ = api.post(
        world.manager_a1,
        f"/consumption/{wrong['id']}/reverse",
        {"reason": "typed 300 instead of 30"},
    )
    assert reversed_.status_code == 200 and reversed_.json()["status"] == "reversed"
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour_b) == "1000.000"
    assert (
        api.post(
            world.manager_a1, f"/consumption/{wrong['id']}/reverse", {"reason": "again please"}
        ).status_code
        == 200
    )  # idempotent
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour_b) == "1000.000"
    right = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": target},
        [{"mapping_id": comp["mapping_id"], "quantity": "30", "unit": "g"}],
    )
    assert right.status_code == 201
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour_b) == "970.000"
    kinds = [
        m["movement_type"]
        for m in api.get(
            world.manager_a1, "/stock/movements", product_id=stocked.colour_b, limit=50
        ).json()["items"]
    ]
    assert (
        kinds.count("consumption") == 2 and kinds.count("reversal") == 1
    )  # history is kept, never edited
    # a consumption-linked ledger row cannot be reversed on its own (it must go through the usage record)
    row = next(
        m
        for m in api.get(
            world.manager_a1,
            "/stock/movements",
            product_id=stocked.colour_b,
            movement_type="consumption",
        ).json()["items"]
    )
    assert (
        post_key(
            api, world.manager_a1, f"/stock/movements/{row['id']}/reverse", {"reason": "direct try"}
        ).status_code
        == 422
    )


# --------------------------------------------------------------------------- billing never deducts; the invoice path
def test_invoicing_and_confirming_an_appointment_never_deduct_service_stock(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    configure_tax(api, world)
    appointment, target = appointment_service(
        api,
        world,
        p4,
        admin,
        stocked.svc_fixed,
        variant=stocked.svc_fixed["variants"][0]["id"],
        status="CONFIRMED",
    )
    assert (
        api.post(
            p4.reception, f"/appointments/{appointment['id']}/status", {"status": "IN_PROGRESS"}
        ).status_code
        == 200
    )
    bill = issue(
        api,
        p4.reception,
        world.branch_a1,
        {
            "customer_id": str(p4.customer),
            "appointment_id": appointment["id"],
            "lines": [],
            "payments": [pay("cash", "1500.00")],
        },
    )
    assert bill.status_code == 201
    assert (
        level(api, world.manager_a1, world.branch_a1, stocked.colour) == "1000.000"
        and consumption_rows(admin, world) == 0
    )


def test_usage_can_be_confirmed_against_an_invoice_line_and_never_twice_for_the_same_visit(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    configure_tax(api, world)
    appointment, target = appointment_service(
        api,
        world,
        p4,
        admin,
        stocked.svc_fixed,
        variant=stocked.svc_fixed["variants"][0]["id"],
        status="IN_PROGRESS",
    )
    invoice = issue(
        api,
        p4.reception,
        world.branch_a1,
        {
            "customer_id": str(p4.customer),
            "appointment_id": appointment["id"],
            "lines": [],
            "payments": [pay("cash", "1500.00")],
        },
    ).json()
    invoice_line = invoice["lines"][0]["id"]
    done = confirm_usage(api, world.manager_a1, {"invoice_line_id": invoice_line})
    assert done.status_code == 201 and done.json()["invoice_line_id"] == invoice_line
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "980.000"
    # the same visit through its appointment is the same service: refused, not double-counted
    assert (
        api.put(
            world.owner_a, "/inventory/settings", {"consumption_trigger": "appointment_completed"}
        ).status_code
        == 200
    )
    again = confirm_usage(api, world.manager_a1, {"appointment_service_id": target})
    assert again.status_code in (409, 422)
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "980.000"
    # a walk-in bill with no appointment works too, and a cancelled invoice cannot take usage
    walk = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(
            p4.customer, [line(stocked.svc_fixed["variants"][0]["id"])], [pay("cash", "1500.00")]
        ),
    ).json()
    ok = confirm_usage(api, world.manager_a1, {"invoice_line_id": walk["lines"][0]["id"]})
    assert (
        ok.status_code == 201
        and level(api, world.manager_a1, world.branch_a1, stocked.colour) == "960.000"
    )


def test_the_pending_queue_follows_the_configured_or_recommended_trigger(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    configure_tax(api, world)
    settings = api.get(world.manager_a1, "/inventory/settings").json()
    assert (
        settings["consumption_trigger"] is None
        and settings["effective_consumption_trigger"] == "appointment_completed"
    )
    assert settings["consumption_trigger_is_default"] is True
    done = appt(api, world, p4, admin, stocked.svc_fixed)
    appt(api, world, p4, admin, stocked.svc_none, status="IN_PROGRESS")  # not completed: not listed
    queue = api.get(world.manager_a1, f"/branches/{world.branch_a1}/consumption/pending").json()
    assert queue["trigger"] == "appointment_completed"
    assert [(i["appointment_service_id"], i["has_approved_mapping"]) for i in queue["items"]] == [
        (done, True)
    ]
    assert (
        api.put(
            world.owner_a, "/inventory/settings", {"consumption_trigger": "invoice_issued"}
        ).status_code
        == 200
    )
    walk = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(
            p4.customer, [line(stocked.svc_fixed["variants"][0]["id"])], [pay("cash", "1500.00")]
        ),
    ).json()
    queue = api.get(world.manager_a1, f"/branches/{world.branch_a1}/consumption/pending").json()
    assert queue["trigger"] == "invoice_issued"
    assert [i["invoice_line_id"] for i in queue["items"]] == [walk["lines"][0]["id"]]
    confirm_usage(api, world.manager_a1, {"invoice_line_id": walk["lines"][0]["id"]})
    assert (
        api.get(world.manager_a1, f"/branches/{world.branch_a1}/consumption/pending").json()[
            "items"
        ]
        == []
    )
    assert api.put(
        world.manager_a1, "/inventory/settings", {"consumption_trigger": "manual_only"}
    ).status_code in (403, 404)


# --------------------------------------------------------------------------- permissions and isolation
def test_only_authorized_people_at_the_branch_can_confirm_usage(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_fixed)
    for person in (
        p4.reception,
        world.staff_a1,
        world.customer_a,
        world.no_access,
        world.accountant_a_all,
        p7_other(stocked),
    ):
        assert confirm_usage(api, person, {"appointment_service_id": target}).status_code in (
            403,
            404,
        ), person
        assert api.get(
            person, "/consumption/preview", appointment_service_id=target
        ).status_code in (403, 404)
    assert confirm_usage(
        api, stocked.manager_a2, {"appointment_service_id": target}
    ).status_code in (403, 404)  # another branch
    assert confirm_usage(api, world.owner_b, {"appointment_service_id": target}).status_code in (
        403,
        404,
    )
    assert consumption_rows(admin, world) == 0
    owner = confirm_usage(api, world.owner_a, {"appointment_service_id": target})
    assert owner.status_code == 201
    # the accountant may read the usage history of the branches they are assigned to, never write
    assert api.get(world.accountant_a_all, "/consumption").json()["total"] == 1
    assert api.get(world.accountant_a_a2, "/consumption").json()["total"] == 0
    assert api.get(stocked.manager_a2, "/consumption").json()["total"] == 0
    reverse = api.post(
        world.accountant_a_all,
        f"/consumption/{owner.json()['id']}/reverse",
        {"reason": "not allowed"},
    )
    assert reverse.status_code in (403, 404)


def p7_other(p7: P7) -> Any:
    return p7.manager_a2
