"""Stage 6 (master prompt 3.4): the daily cash closing needs a reason for a difference and the Accountant's check."""

from typing import Any

import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.api_helpers import Api
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase6_helpers import P6, configure_tax
from tests.test_billing_security import _cash, _race, _today
from tests.test_phase4_migration import _config, scratch_url  # noqa: F401


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


@pytest.fixture
def ready(api: Api, world: World, p6: P6) -> P6:
    configure_tax(api, world)
    return p6


def close(api: Api, world: World, who: Any, counted: str, note: str | None = None) -> Any:
    body: dict[str, Any] = {"business_date": _today(), "counted_cash": counted}
    if note:
        body["note"] = note
    return api.post(who, f"/branches/{world.branch_a1}/billing/reconciliations", body)


def test_a_difference_needs_a_reason(api: Api, world: World, p4: P4, ready: P6) -> None:
    _cash(api, world, p4, ready.short, "1500.00")
    refused = close(api, world, world.manager_a1, "1490.00")
    assert refused.status_code == 422
    assert close(api, world, world.manager_a1, "1490.00", "   ").status_code == 422
    assert close(api, world, world.manager_a1, "1490.00", "ten rupees short").status_code == 201
    assert (
        close(api, world, world.manager_a1, "1500.00").status_code == 201
    )  # no difference, no reason


def test_the_accountant_verifies_a_closing_once_and_not_one_she_recorded(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    _cash(api, world, p4, ready.short, "1500.00")
    made = close(api, world, world.manager_a1, "1500.00").json()
    path = f"/branches/{world.branch_a1}/billing/reconciliations/{made['id']}/verify"
    assert made["verified_at"] is None
    for denied in (p4.reception, world.staff_a1, world.manager_a1, p4.reception_a2):
        assert api.post(denied, path, {}).status_code in (403, 404), denied
    done = api.post(world.accountant_a_all, path, {"note": "Counted again with the manager"})
    assert done.status_code == 200, done.text
    assert done.json()["verified_by"] and done.json()["verified_at"]
    again = api.post(world.accountant_a_all, path, {"note": "second time"})
    assert again.status_code == 200 and again.json()["verify_note"].startswith("Counted again")
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.cash_closing_checks WHERE reconciliation_id = :r"),
            {"r": made["id"]},
        ).scalar_one()
        == 1
    )
    summary = api.get(world.manager_a1, f"/branches/{world.branch_a1}/billing/summary").json()
    assert summary["reconciliation"]["verified_at"] is not None
    # the Accountant's own count cannot be verified by the Accountant
    mine = close(api, world, world.accountant_a_all, "1500.00").json()
    own = f"/branches/{world.branch_a1}/billing/reconciliations/{mine['id']}/verify"
    assert api.post(world.accountant_a_all, own, {}).status_code in (403, 404)
    # the Admin may verify it
    assert api.post(world.owner_a, own, {}).status_code == 200


def test_a_replaced_count_cannot_be_verified(api: Api, world: World, p4: P4, ready: P6) -> None:
    _cash(api, world, p4, ready.short, "1500.00")
    old = close(api, world, world.manager_a1, "1400.00", "first count was wrong").json()
    close(api, world, world.manager_a1, "1500.00")
    path = f"/branches/{world.branch_a1}/billing/reconciliations/{old['id']}/verify"
    assert api.post(world.accountant_a_all, path, {}).status_code == 409


def test_the_database_refuses_self_verification_and_edits(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection, database: Database
) -> None:
    _cash(api, world, p4, ready.short, "1500.00")
    made = close(api, world, world.accountant_a_all, "1500.00").json()
    insert = (
        "INSERT INTO salonos.cash_closing_checks (organization_id, branch_id, reconciliation_id, verified_by) "
        "VALUES (:o, :b, :r, :me)"
    )
    params = {
        "o": world.org_a,
        "b": world.branch_a1,
        "r": made["id"],
        "me": world.accountant_a_all.profile_id,
    }
    with (
        pytest.raises(DBAPIError) as err,
        database.transaction(world.accountant_a_all.auth_user_id) as s,
    ):
        s.execute(text(insert), params)
    assert "cannot be verified by the person who recorded" in str(err.value)
    # nobody can change or delete a recorded closing or a check
    for sql in (
        "UPDATE salonos.cash_reconciliations SET counted_cash = 0 WHERE id = :r",
        "DELETE FROM salonos.cash_reconciliations WHERE id = :r",
    ):
        with pytest.raises(DBAPIError), database.transaction(world.owner_a.auth_user_id) as s:
            s.execute(text(sql), {"r": made["id"]})


def test_0027_round_trip(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0026_usage_review")
    command.upgrade(config, "0027_cash_closing_verify")
    engine = create_engine(scratch_url)
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM salonos.cash_closing_checks")).scalar_one() == 0
        assert (
            c.execute(
                text("SELECT count(*) FROM salonos.permissions WHERE key = 'cash.verify'")
            ).scalar_one()
            == 1
        )
    command.downgrade(config, "0026_usage_review")
    with engine.connect() as c:
        assert (
            c.execute(
                text("SELECT to_regclass('salonos.cash_closing_checks') IS NULL")
            ).scalar_one()
            is True
        )
    command.upgrade(config, "head")
    engine.dispose()


def test_concurrent_verifications_leave_exactly_one_check(
    api: Api, world: World, p4: P4, ready: P6, admin: Connection
) -> None:
    _cash(api, world, p4, ready.short, "1500.00")
    made = close(api, world, world.manager_a1, "1500.00").json()
    path = f"/branches/{world.branch_a1}/billing/reconciliations/{made['id']}/verify"
    results = _race(4, lambda i: api.post(world.accountant_a_all, path, {}).status_code)
    assert set(results) <= {200}, results
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.cash_closing_checks WHERE reconciliation_id = :r"),
            {"r": made["id"]},
        ).scalar_one()
        == 1
    )
