"""Stage 5 (master prompt 3.3): who may enter usage, the default tolerance, the manager's review queue, the ledger."""

from typing import Any

import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.api_helpers import Api
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase7_helpers import P7, appointment_service, confirm_usage, entry, level, stock
from tests.test_phase4_migration import _config, scratch_url  # noqa: F401


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


@pytest.fixture
def stocked(api: Api, world: World, p7: P7) -> P7:
    for product, unit in ((p7.colour, "g"), (p7.colour_b, "g")):
        stock(api, world.manager_a1, world.branch_a1, entry("opening", product, "1000", unit))
    return p7


def appt(
    api: Api, world: World, p4: P4, admin: Connection, service: dict[str, Any], **kw: Any
) -> str:
    return appointment_service(api, world, p4, admin, service, **kw)[1]


def comp_id(api: Api, who: Any, target: str) -> str:
    return str(
        api.get(who, "/consumption/preview", appointment_service_id=target).json()["components"][0][
            "mapping_id"
        ]
    )


def range_usage(api: Api, who: Any, target: str, quantity: str) -> Any:
    return confirm_usage(
        api,
        who,
        {"appointment_service_id": target},
        [{"mapping_id": comp_id(api, who, target), "quantity": quantity, "unit": "g"}],
    )


def switch(api: Api, world: World, role: str, permission: str, enabled: bool) -> None:
    done = api.put(
        world.owner_a,
        "/access/permission-switches",
        {
            "role_key": role,
            "permission_key": permission,
            "enabled": enabled,
            "reason": "Synthetic Stage 5 test",
        },
    )
    assert done.status_code == 200, done.text


# --------------------------------------------------------------------------- who may enter usage
def test_staff_enter_usage_only_for_their_own_appointments(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    mine = appt(api, world, p4, admin, stocked.svc_fixed, stylist=p4.self_staff)
    theirs = appt(api, world, p4, admin, stocked.svc_fixed, stylist=p4.stylist2)
    assert (
        api.get(world.staff_a1, "/consumption/preview", appointment_service_id=mine).status_code
        == 200
    )
    assert confirm_usage(api, world.staff_a1, {"appointment_service_id": theirs}).status_code in (
        403,
        404,
    )
    assert api.get(
        world.staff_a1, "/consumption/preview", appointment_service_id=theirs
    ).status_code in (403, 404)
    done = confirm_usage(api, world.staff_a1, {"appointment_service_id": mine})
    assert done.status_code == 201, done.text
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "980.000"
    # staff cannot undo it, review it or read the whole history
    assert api.post(
        world.staff_a1, f"/consumption/{done.json()['id']}/reverse", {"reason": "not allowed"}
    ).status_code in (403, 404)
    assert api.get(world.staff_a1, "/consumption/review-queue").status_code in (403, 404)
    # the database agrees: with the application checks out of the way the ledger row still needs ownership
    row = admin.execute(
        text("SELECT confirmed_by FROM salonos.service_consumptions WHERE id = :i"),
        {"i": done.json()["id"]},
    ).scalar_one()
    assert str(row) == str(world.staff_a1.profile_id)


def test_the_database_refuses_staff_usage_for_someone_elses_appointment(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection, database: Database
) -> None:
    theirs = appt(api, world, p4, admin, stocked.svc_fixed, stylist=p4.stylist2)
    mine = appt(api, world, p4, admin, stocked.svc_fixed, stylist=p4.self_staff)
    insert = (
        "INSERT INTO salonos.service_consumptions (organization_id, branch_id, appointment_id, appointment_service_id, "
        "service_id, confirmed_by, idempotency_key, request_hash) "
        "VALUES (:o, :b, :ap, :t, :s, :me, :k, repeat('a', 64))"
    )

    def params(target: str, key: str) -> dict[str, Any]:
        sid, ap = admin.execute(
            text(
                "SELECT service_id, appointment_id FROM salonos.appointment_services WHERE id = :t"
            ),
            {"t": target},
        ).one()
        return {
            "o": world.org_a,
            "b": world.branch_a1,
            "t": target,
            "ap": ap,
            "s": sid,
            "me": world.staff_a1.profile_id,
            "k": key,
        }

    with pytest.raises(DBAPIError) as err, database.transaction(world.staff_a1.auth_user_id) as s:
        s.execute(text(insert), params(theirs, "k-s5-other"))
    assert "row-level security" in str(err.value)
    with database.transaction(world.staff_a1.auth_user_id) as s:  # their own is allowed
        s.execute(text(insert), params(mine, "k-s5-own"))


def test_the_accountant_enters_usage_only_when_the_admin_switches_it_on(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_fixed)
    assert confirm_usage(
        api, world.accountant_a_all, {"appointment_service_id": target}
    ).status_code in (403, 404)
    switch(api, world, "accountant", "inventory.consume", True)
    try:
        done = confirm_usage(api, world.accountant_a_all, {"appointment_service_id": target})
        assert done.status_code == 201, done.text
    finally:
        switch(api, world, "accountant", "inventory.consume", False)
    other = appt(api, world, p4, admin, stocked.svc_fixed)
    assert confirm_usage(
        api, world.accountant_a_all, {"appointment_service_id": other}
    ).status_code in (403, 404)


# --------------------------------------------------------------------------- tolerance and the review queue
def test_default_tolerance_is_twenty_percent_and_over_use_goes_to_the_review_queue(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    # range service: standard (maximum) 25 g, so the default limit is 30 g
    inside = range_usage(
        api, world.manager_a1, appt(api, world, p4, admin, stocked.svc_range), "29"
    )
    assert inside.status_code == 201 and inside.json()["review_status"] == "none"
    over = range_usage(api, world.manager_a1, appt(api, world, p4, admin, stocked.svc_range), "31")
    assert over.status_code == 201, over.text
    assert over.json()["review_status"] == "pending" and over.json()["warnings"]
    queue = api.get(world.manager_a1, "/consumption/review-queue").json()
    assert over.json()["id"] in [r["id"] for r in queue["items"]]
    assert inside.json()["id"] not in [r["id"] for r in queue["items"]]
    # the stock was still taken: a review never blocks the work, it checks it afterwards
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "940.000"


def test_the_admin_can_change_the_tolerance(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    assert (
        api.put(
            world.owner_a, "/inventory/settings", {"overuse_tolerance_percent": "50"}
        ).status_code
        == 200
    )
    try:
        fine = range_usage(
            api, world.manager_a1, appt(api, world, p4, admin, stocked.svc_range), "37"
        )
        assert fine.json()["review_status"] == "none"
        flagged = range_usage(
            api, world.manager_a1, appt(api, world, p4, admin, stocked.svc_range), "38"
        )
        assert flagged.json()["review_status"] == "pending"
    finally:
        api.put(world.owner_a, "/inventory/settings", {"overuse_tolerance_percent": "20"})


def test_a_manager_reviews_flagged_usage_once_and_only_at_their_branch(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    over = range_usage(
        api, world.manager_a1, appt(api, world, p4, admin, stocked.svc_range), "40"
    ).json()
    path = f"/consumption/{over['id']}/review"
    for denied in (world.staff_a1, p4.reception, world.accountant_a_all, stocked.manager_a2):
        assert api.post(denied, path, {"note": "looks fine"}).status_code in (403, 404), denied
    done = api.post(
        world.manager_a1, path, {"note": "Colour was mixed twice, confirmed with stylist"}
    )
    assert done.status_code == 200, done.text
    assert done.json()["review_status"] == "reviewed" and done.json()["reviewed_by"]
    assert (
        api.post(world.manager_a1, path, {"note": "again"})
        .json()["review_note"]
        .startswith("Colour was mixed")
    )  # a second call changes nothing
    queue = api.get(world.manager_a1, "/consumption/review-queue").json()
    assert over["id"] not in [r["id"] for r in queue["items"]]
    # usage that never needed a review cannot be "reviewed"
    fine = range_usage(
        api, world.manager_a1, appt(api, world, p4, admin, stocked.svc_range), "20"
    ).json()
    assert (
        api.post(
            world.manager_a1, f"/consumption/{fine['id']}/review", {"note": "Not needed here"}
        ).status_code
        == 409
    )
    # stock did not move because of the review
    assert level(api, world.manager_a1, world.branch_a1, stocked.colour) == "940.000"
    audited = admin.execute(
        text(
            "SELECT count(*) FROM salonos.audit_logs WHERE action = 'consumption.reviewed' AND resource_id = :i"
        ),
        {"i": over["id"]},
    ).scalar_one()
    assert audited == 1


# --------------------------------------------------------------------------- the ledger
def test_600_minus_150_is_450_and_reversal_brings_back_600(
    api: Api, world: World, p4: P4, admin: Connection, p7: P7
) -> None:
    stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour_b, "600", "g"))
    assert level(api, world.manager_a1, world.branch_a1, p7.colour_b) == "600.000"
    target = appt(api, world, p4, admin, p7.svc_actual)
    comp = comp_id(api, world.manager_a1, target)
    used = confirm_usage(
        api,
        world.manager_a1,
        {"appointment_service_id": target},
        [{"mapping_id": comp, "quantity": "150", "unit": "g"}],
    )
    assert used.status_code == 201, used.text
    assert level(api, world.manager_a1, world.branch_a1, p7.colour_b) == "450.000"
    undone = api.post(
        world.manager_a1,
        f"/consumption/{used.json()['id']}/reverse",
        {"reason": "Entered by mistake"},
    )
    assert undone.status_code == 200
    assert level(api, world.manager_a1, world.branch_a1, p7.colour_b) == "600.000"
    # the ledger reconciles: 600 opening, -150 consumption, +150 reversal, nothing rewritten or deleted
    rows = admin.execute(
        text(
            "SELECT movement_type, quantity FROM salonos.stock_movements "
            "WHERE organization_id = :o AND branch_id = :b AND product_id = :p ORDER BY occurred_at, id"
        ),
        {"o": world.org_a, "b": world.branch_a1, "p": p7.colour_b},
    ).all()
    assert [(r[0], int(r[1])) for r in rows] == [
        ("opening", 600),
        ("consumption", -150),
        ("reversal", 150),
    ]
    total = admin.execute(
        text(
            "SELECT sum(quantity) FROM salonos.stock_movements WHERE organization_id = :o AND branch_id = :b AND product_id = :p"
        ),
        {"o": world.org_a, "b": world.branch_a1, "p": p7.colour_b},
    ).scalar_one()
    assert int(total) == 600


def test_completed_services_without_confirmed_usage_are_listed(
    api: Api, world: World, p4: P4, stocked: P7, admin: Connection
) -> None:
    target = appt(api, world, p4, admin, stocked.svc_fixed)
    listed = api.get(world.manager_a1, f"/branches/{world.branch_a1}/consumption/pending").json()
    assert target in [str(i["appointment_service_id"]) for i in listed["items"]]
    assert (
        confirm_usage(api, world.manager_a1, {"appointment_service_id": target}).status_code == 201
    )
    listed = api.get(world.manager_a1, f"/branches/{world.branch_a1}/consumption/pending").json()
    assert target not in [str(i["appointment_service_id"]) for i in listed["items"]]


def test_0026_round_trip_keeps_existing_usage(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0025_public_booking")
    command.upgrade(config, "0026_usage_review")
    engine = create_engine(scratch_url)
    with engine.connect() as c:
        keys = {
            r[0]
            for r in c.execute(
                text(
                    "SELECT key FROM salonos.permissions WHERE key IN ('inventory.consume.own','inventory.consume.review')"
                )
            )
        }
        assert keys == {"inventory.consume.own", "inventory.consume.review"}
        assert (
            c.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'salonos' "
                    "AND table_name = 'service_consumptions' AND column_name = 'review_status'"
                )
            ).scalar_one()
            == 1
        )
    command.downgrade(config, "0025_public_booking")
    with engine.connect() as c:
        assert (
            c.execute(
                text(
                    "SELECT count(*) FROM salonos.permissions WHERE key LIKE 'inventory.consume.%'"
                )
            ).scalar_one()
            == 0
        )
        assert (
            c.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'salonos' "
                    "AND table_name = 'service_consumptions' AND column_name = 'review_status'"
                )
            ).scalar_one()
            == 0
        )
    command.upgrade(config, "head")  # and up again from the previous head
    engine.dispose()
