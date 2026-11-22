"""The business date of service mappings and service usage: one rule (the branch's local day), fixed clocks only.

Root cause (found in Phase 10): a mapping's default `effective_from` was the SERVER-LOCAL date (`date.today()`), while the
usage queue resolved the service date in UTC. Between 00:00 and 05:30 in India the two dates differ, so a mapping created
"today" was not yet effective for a visit completed the same Indian day. Both now use the branch's local date
(`app/services/business_date.py`). Every test here fixes the clock; none depends on the machine's time zone.
"""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.services import business_date
from app.services.business_date import current_business_date, local_date
from tests.api_helpers import Api, make_service
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase7_helpers import P7, appointment_service, mapping

IST = "Asia/Kolkata"
# 00:15, 05:29 and 05:30 on 2026-11-21 in India, as UTC instants
AT_0015_IST = datetime(2026, 11, 20, 18, 45, tzinfo=UTC)
AT_0529_IST = datetime(2026, 11, 20, 23, 59, tzinfo=UTC)
AT_0530_IST = datetime(2026, 11, 21, 0, 0, tzinfo=UTC)
NOV_20, NOV_21 = date(2026, 11, 20), date(2026, 11, 21)


def freeze(monkeypatch: pytest.MonkeyPatch, instant: datetime) -> None:
    monkeypatch.setattr(business_date, "_now", lambda: instant)


# ------------------------------------------------------------------------------------------ the rule itself
def test_the_two_old_bases_really_disagree_in_the_window_and_agree_after_it() -> None:
    """The defect window: the UTC date is the day before the Indian date until 05:30 IST."""
    assert (AT_0015_IST.date(), local_date(AT_0015_IST, IST)) == (NOV_20, NOV_21)
    assert (AT_0529_IST.date(), local_date(AT_0529_IST, IST)) == (NOV_20, NOV_21)
    assert (AT_0530_IST.date(), local_date(AT_0530_IST, IST)) == (NOV_21, NOV_21)


def test_local_date_uses_the_branch_zone_and_never_assumes_one() -> None:
    assert (
        local_date(AT_0015_IST, "America/Los_Angeles") == NOV_20
    )  # 10:45 on the 20th in California
    assert local_date(AT_0015_IST, "Pacific/Auckland") == NOV_21  # 07:45 on the 21st in New Zealand
    assert (
        local_date(AT_0015_IST, None) == NOV_20
    )  # no zone: UTC, as payroll does (nothing is assumed)
    assert local_date(AT_0015_IST, "Not/AZone") == NOV_20  # an unusable zone is treated as no zone
    assert local_date(AT_0015_IST, "") == NOV_20


@pytest.mark.parametrize(
    ("instant", "expected"),
    [(AT_0015_IST, NOV_21), (AT_0529_IST, NOV_21), (AT_0530_IST, NOV_21)],
)
def test_a_branch_in_india_is_on_the_indian_day_from_00_15_onwards(
    instant: datetime,
    expected: date,
    admin: Connection,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin.execute(
        text("UPDATE salonos.branches SET timezone = :z WHERE id = :b"),
        {"z": IST, "b": world.branch_a1},
    )
    admin.commit()
    freeze(monkeypatch, instant)
    with Session(bind=admin) as session:
        assert current_business_date(session, world.org_a, world.branch_a1) == expected


def test_branches_in_other_zones_and_without_a_zone(
    admin: Connection, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    for branch, zone in ((world.branch_a1, IST), (world.branch_a2, "America/Los_Angeles")):
        admin.execute(
            text("UPDATE salonos.branches SET timezone = :z WHERE id = :b"),
            {"z": zone, "b": branch},
        )
    admin.commit()
    freeze(monkeypatch, AT_0015_IST)
    with Session(bind=admin) as session:
        assert current_business_date(session, world.org_a, world.branch_a1) == NOV_21
        assert current_business_date(session, world.org_a, world.branch_a2) == NOV_20
        # an organization-wide mapping: the EARLIEST local date, so it is effective for a visit happening now anywhere
        assert current_business_date(session, world.org_a, None) == NOV_20
        # a branch without a zone: UTC; an organization with no zone anywhere: UTC
        assert current_business_date(session, world.org_b, world.branch_b1) == NOV_20
        assert current_business_date(session, world.org_b, None) == NOV_20
    freeze(monkeypatch, AT_0530_IST)
    with Session(bind=admin) as session:
        assert (
            current_business_date(session, world.org_a, None) == NOV_20
        )  # still the 20th in California
        assert current_business_date(session, world.org_a, world.branch_a1) == NOV_21


# ------------------------------------------------------------------------------------------ through the API
@pytest.fixture
def api(api7: Api) -> Api:
    return api7


def complete_at(admin: Connection, appointment_id: str, instant: datetime) -> None:
    """Put the completion of a visit at a chosen instant (the table's user triggers are off for one statement)."""
    admin.execute(text("ALTER TABLE salonos.appointments DISABLE TRIGGER USER"))
    admin.execute(
        text("UPDATE salonos.appointments SET completed_at = :t WHERE id = :a"),
        {"t": instant, "a": appointment_id},
    )
    admin.execute(text("ALTER TABLE salonos.appointments ENABLE TRIGGER USER"))
    admin.commit()


def applies(api: Api, world: World, svc_id: str) -> bool:
    preview = api.get(world.manager_a1, "/consumption/preview", appointment_service_id=svc_id)
    assert preview.status_code == 200, preview.text
    return bool(preview.json()["components"])


def visit(
    api: Api, world: World, p4: P4, admin: Connection, service: dict[str, Any], instant: datetime
) -> str:
    _, svc_id = appointment_service(api, world, p4, admin, service)
    appointment = admin.execute(
        text("SELECT appointment_id FROM salonos.appointment_services WHERE id = :s"), {"s": svc_id}
    ).scalar_one()
    complete_at(admin, str(appointment), instant)
    return svc_id


@pytest.mark.parametrize(
    "instant", [AT_0015_IST, AT_0529_IST, AT_0530_IST], ids=["00:15", "05:29", "05:30"]
)
def test_a_mapping_created_today_applies_to_a_visit_completed_the_same_indian_day(
    instant: datetime,
    api: Api,
    world: World,
    p4: P4,
    p7: P7,
    admin: Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fails with the old rule (server date vs UTC) at 00:15 and 05:29 IST; passes at every instant now."""
    freeze(monkeypatch, instant)
    service = make_service(api, world.owner_a, f"Same Day {instant.isoformat()}")
    made = mapping(
        api,
        world.owner_a,
        service,
        product_id=p7.colour,
        quantity="20",
        unit="g",
        branch_id=str(world.branch_a1),
    )
    assert (
        made["effective_from"] == "2026-11-21"
    )  # the Indian date, whatever the server's own date is
    svc_id = visit(api, world, p4, admin, service, instant)
    assert applies(api, world, svc_id)


def test_an_organization_wide_mapping_is_effective_for_a_visit_happening_now(
    api: Api, world: World, p4: P4, p7: P7, admin: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    freeze(monkeypatch, AT_0015_IST)
    service = make_service(api, world.owner_a, "Org Wide Same Day")
    made = mapping(api, world.owner_a, service, product_id=p7.colour, quantity="20", unit="g")
    assert made["effective_from"] == "2026-11-21"  # only branch A1 has a zone (India)
    assert applies(api, world, visit(api, world, p4, admin, service, AT_0015_IST))


def test_future_and_past_effective_mappings_keep_their_meaning(
    api: Api, world: World, p4: P4, p7: P7, admin: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    freeze(monkeypatch, AT_0015_IST)
    future = make_service(api, world.owner_a, "Future Effective")
    mapping(
        api,
        world.owner_a,
        future,
        product_id=p7.colour,
        quantity="20",
        unit="g",
        effective_from="2026-11-22",
    )
    past = make_service(api, world.owner_a, "Past Effective")
    mapping(
        api,
        world.owner_a,
        past,
        product_id=p7.colour,
        quantity="20",
        unit="g",
        effective_from="2026-01-01",
    )
    ended = make_service(api, world.owner_a, "Ended Yesterday")
    mapping(
        api,
        world.owner_a,
        ended,
        product_id=p7.colour,
        quantity="20",
        unit="g",
        effective_from="2026-01-01",
        effective_to="2026-11-20",
    )
    assert not applies(
        api, world, visit(api, world, p4, admin, future, AT_0015_IST)
    )  # starts tomorrow: not yet
    assert applies(api, world, visit(api, world, p4, admin, past, AT_0015_IST))
    # a mapping that ended on the 20th does not apply to a visit on the Indian 21st (it did under the UTC basis)
    assert not applies(api, world, visit(api, world, p4, admin, ended, AT_0015_IST))
    # ... and still applies to a visit that was on the 20th in India
    earlier = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    assert applies(api, world, visit(api, world, p4, admin, ended, earlier))


def test_the_basis_follows_the_branch_zone(
    api: Api, world: World, p4: P4, p7: P7, admin: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin.execute(
        text("UPDATE salonos.branches SET timezone = 'America/Los_Angeles' WHERE id = :b"),
        {"b": world.branch_a1},
    )
    admin.commit()
    freeze(monkeypatch, AT_0015_IST)  # 10:45 on the 20th in California
    service = make_service(api, world.owner_a, "California Branch")
    made = mapping(
        api,
        world.owner_a,
        service,
        product_id=p7.colour,
        quantity="20",
        unit="g",
        branch_id=str(world.branch_a1),
    )
    assert made["effective_from"] == "2026-11-20"
    assert applies(api, world, visit(api, world, p4, admin, service, AT_0015_IST))


def test_a_branch_without_a_zone_uses_utc_and_stays_consistent(
    api: Api, world: World, p4: P4, p7: P7, admin: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin.execute(
        text("UPDATE salonos.branches SET timezone = NULL WHERE id = :b"), {"b": world.branch_a1}
    )
    admin.commit()
    freeze(monkeypatch, AT_0015_IST)
    service = make_service(api, world.owner_a, "No Zone Branch")
    made = mapping(
        api,
        world.owner_a,
        service,
        product_id=p7.colour,
        quantity="20",
        unit="g",
        branch_id=str(world.branch_a1),
    )
    assert made["effective_from"] == "2026-11-20"  # UTC, never a guessed zone
    assert applies(api, world, visit(api, world, p4, admin, service, AT_0015_IST))


def test_explicit_effective_dates_are_never_altered(
    api: Api, world: World, p7: P7, monkeypatch: pytest.MonkeyPatch
) -> None:
    freeze(monkeypatch, AT_0015_IST)
    service = make_service(api, world.owner_a, "Explicit Date")
    made = mapping(
        api,
        world.owner_a,
        service,
        product_id=p7.colour,
        quantity="20",
        unit="g",
        effective_from="2026-11-20",
    )
    assert made["effective_from"] == "2026-11-20"
