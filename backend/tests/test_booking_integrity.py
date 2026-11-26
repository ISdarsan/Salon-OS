"""Stage 4: the database refuses overlapping active bookings for one stylist, even when many writers race.

The trigger takes the same per-stylist advisory lock as the application, so these tests write straight to the table
(owner connection, RLS bypassed on purpose): whatever the application does or forgets, the database holds the line."""

import threading
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db.session import Database
from tests.helpers import World
from tests.phase4_helpers import P4, monday
from tests.test_phase4_migration import _config, scratch_url  # noqa: F401

EXCLUSION_VIOLATION = "23P01"


def _insert(
    conn: Connection,
    world: World,
    p4: P4,
    staff: uuid.UUID | None,
    start: datetime,
    minutes: int | None = 60,
    status: str = "CONFIRMED",
) -> uuid.UUID:
    ends = start + timedelta(minutes=minutes) if minutes else None
    return uuid.UUID(
        str(
            conn.execute(
                text(
                    "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, "
                    "starts_at, ends_at, status, confirmed_at) VALUES (:o, :b, :c, :s, :st, :en, :status, "
                    ":confirmed) RETURNING id"
                ),
                {
                    "o": world.org_a,
                    "b": world.branch_a1,
                    "c": p4.customer,
                    "s": staff,
                    "st": start,
                    "en": ends,
                    "status": status,
                    "confirmed": start
                    if status in ("CONFIRMED", "IN_PROGRESS", "COMPLETED")
                    else None,
                },
            ).scalar_one()
        )
    )


@pytest.fixture
def racing(database: Database) -> Iterator[Database]:
    """The shared pool holds four connections; racing writers each need their own."""
    url = database.engine.url.render_as_string(hide_password=False)
    racing = Database(url, app_role="salonos_app", pool_size=12, max_overflow=4)
    try:
        yield racing
    finally:
        racing.dispose()


def _sqlstate(error: DBAPIError) -> str | None:
    return getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)


def test_overlap_is_refused_and_edges_are_allowed(admin: Connection, world: World, p4: P4) -> None:
    start = monday(40).replace(hour=10, minute=0, second=0, microsecond=0)
    _insert(admin, world, p4, p4.stylist1, start)
    admin.commit()
    with pytest.raises(DBAPIError) as caught:
        _insert(admin, world, p4, p4.stylist1, start + timedelta(minutes=30))
    assert _sqlstate(caught.value) == EXCLUSION_VIOLATION
    admin.rollback()
    _insert(admin, world, p4, p4.stylist1, start + timedelta(minutes=60))  # back to back is fine
    _insert(admin, world, p4, p4.stylist1, start - timedelta(minutes=60))
    _insert(admin, world, p4, p4.stylist2, start)  # another stylist, same time
    admin.commit()


def test_inactive_and_unknown_end_bookings_hold_no_range(
    admin: Connection, world: World, p4: P4
) -> None:
    start = monday(41).replace(hour=10, minute=0, second=0, microsecond=0)
    for status in ("CANCELLED", "NO_SHOW", "REJECTED", "EXPIRED"):
        _insert(admin, world, p4, p4.stylist1, start, status=status)
    _insert(admin, world, p4, p4.stylist1, start, minutes=None, status="PENDING")  # end unknown
    _insert(admin, world, p4, p4.stylist1, start)  # still free
    admin.commit()
    with pytest.raises(DBAPIError):
        _insert(admin, world, p4, p4.stylist1, start, status="PENDING")
    admin.rollback()


def test_moving_a_booking_into_another_is_refused(admin: Connection, world: World, p4: P4) -> None:
    start = monday(42).replace(hour=10, minute=0, second=0, microsecond=0)
    _insert(admin, world, p4, p4.stylist1, start)
    other = _insert(admin, world, p4, p4.stylist1, start + timedelta(hours=3))
    admin.commit()
    with pytest.raises(DBAPIError) as caught:
        admin.execute(
            text("UPDATE salonos.appointments SET starts_at = :s, ends_at = :e WHERE id = :i"),
            {"s": start + timedelta(minutes=15), "e": start + timedelta(minutes=75), "i": other},
        )
    assert _sqlstate(caught.value) == EXCLUSION_VIOLATION
    admin.rollback()
    # an unrelated change to a booking is never blocked
    admin.execute(
        text("UPDATE salonos.appointments SET customer_note = 'x' WHERE id = :i"), {"i": other}
    )
    admin.commit()


def test_existing_overlaps_are_left_alone(admin: Connection, world: World, p4: P4) -> None:
    """Data that overlapped before the guard existed is never rewritten and stays editable."""
    start = monday(43).replace(hour=10, minute=0, second=0, microsecond=0)
    admin.execute(
        text("ALTER TABLE salonos.appointments DISABLE TRIGGER trg_appointments_no_overlap")
    )
    try:
        first = _insert(admin, world, p4, p4.stylist1, start)
        _insert(admin, world, p4, p4.stylist1, start + timedelta(minutes=30))
    finally:
        admin.execute(
            text("ALTER TABLE salonos.appointments ENABLE TRIGGER trg_appointments_no_overlap")
        )
    admin.commit()
    admin.execute(
        text("UPDATE salonos.appointments SET customer_note = 'kept' WHERE id = :i"), {"i": first}
    )
    admin.execute(
        text("UPDATE salonos.appointments SET status = 'IN_PROGRESS' WHERE id = :i"), {"i": first}
    )
    admin.commit()


def test_many_writers_racing_for_one_slot_produce_exactly_one_booking(
    racing: Database, admin: Connection, world: World, p4: P4
) -> None:
    start = monday(44).replace(hour=15, minute=0, second=0, microsecond=0)
    writers = 8
    barrier = threading.Barrier(writers)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker(offset_minutes: int) -> None:
        with racing.admin_connection() as connection:
            barrier.wait(timeout=30)
            try:
                _insert(
                    connection, world, p4, p4.stylist1, start + timedelta(minutes=offset_minutes)
                )
                connection.commit()
                result = "won"
            except DBAPIError as error:
                connection.rollback()
                result = f"refused:{_sqlstate(error)}"
        with lock:
            outcomes.append(result)

    # all eight overlap each other (offsets of 0..35 minutes against a 60 minute booking)
    threads = [threading.Thread(target=worker, args=(i * 5,)) for i in range(writers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert len(outcomes) == writers
    assert outcomes.count("won") == 1, outcomes
    assert set(outcomes) - {"won"} == {f"refused:{EXCLUSION_VIOLATION}"}
    count = admin.execute(
        text(
            "SELECT count(*) FROM salonos.appointments WHERE staff_id = :s AND starts_at >= :a AND starts_at < :b"
        ),
        {"s": p4.stylist1, "a": start, "b": start + timedelta(hours=2)},
    ).scalar_one()
    assert count == 1


def test_racing_writers_for_different_stylists_all_succeed(
    racing: Database, admin: Connection, world: World, p4: P4
) -> None:
    start = monday(45).replace(hour=15, minute=0, second=0, microsecond=0)
    stylists = [p4.stylist1, p4.stylist2, p4.self_staff, p4.other_staff_member]
    barrier = threading.Barrier(len(stylists))
    failures: list[str] = []

    def worker(staff: uuid.UUID) -> None:
        with racing.admin_connection() as connection:
            barrier.wait(timeout=30)
            try:
                _insert(connection, world, p4, staff, start)
                connection.commit()
            except (DBAPIError, IntegrityError) as error:  # pragma: no cover - would be a bug
                connection.rollback()
                failures.append(str(error))

    threads = [threading.Thread(target=worker, args=(s,)) for s in stylists]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert failures == []


def test_status_guard_knows_the_new_final_states(admin: Connection, world: World, p4: P4) -> None:
    start = monday(46).replace(hour=10, minute=0, second=0, microsecond=0)
    for final in ("REJECTED", "EXPIRED"):
        pending = _insert(admin, world, p4, p4.stylist2, start, status="PENDING")
        admin.execute(
            text("UPDATE salonos.appointments SET status = :s WHERE id = :i"),
            {"s": final, "i": pending},
        )
        admin.commit()
        with pytest.raises(DBAPIError):  # final: nothing leaves it
            admin.execute(
                text("UPDATE salonos.appointments SET status = 'CONFIRMED' WHERE id = :i"),
                {"i": pending},
            )
        admin.rollback()
    confirmed = _insert(admin, world, p4, p4.stylist2, start + timedelta(hours=3))
    admin.commit()
    for target in ("REJECTED", "EXPIRED"):  # only a pending request can be rejected or expire
        with pytest.raises(DBAPIError):
            admin.execute(
                text("UPDATE salonos.appointments SET status = :s WHERE id = :i"),
                {"s": target, "i": confirmed},
            )
        admin.rollback()


def test_0024_round_trip_and_downgrade_refuses_new_states(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0023_role_model")
    command.upgrade(config, "0024_booking_integrity")
    engine = create_engine(scratch_url)
    with engine.begin() as connection:
        org = connection.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Mig', 'mig-0024') RETURNING id"
            )
        ).scalar_one()
        branch = connection.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) "
                "VALUES (:o, 'B', 'M1') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        customer = connection.execute(
            text(
                "INSERT INTO salonos.customers (organization_id, full_name) VALUES (:o, 'C') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, starts_at, status) "
                "VALUES (:o, :b, :c, now() + interval '2 days', 'REJECTED')"
            ),
            {"o": org, "b": branch, "c": customer},
        )
    with pytest.raises(Exception, match="downgrade refused"):
        command.downgrade(config, "0023_role_model")
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM salonos.appointments"))
    command.downgrade(config, "0023_role_model")
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM pg_trigger WHERE tgname = 'trg_appointments_no_overlap'")
            ).scalar_one()
            == 0
        )
    command.upgrade(config, "0024_booking_integrity")
    engine.dispose()


def test_a_lapsed_pending_hold_no_longer_blocks_the_slot_before_the_job_runs(
    admin: Connection, world: World, p4: P4
) -> None:
    start = monday(47).replace(hour=10, minute=0, second=0, microsecond=0)
    held = _insert(admin, world, p4, p4.stylist1, start, status="PENDING")
    admin.execute(
        text(
            "UPDATE salonos.appointments SET expires_at = now() + interval '1 hour' WHERE id = :i"
        ),
        {"i": held},
    )
    admin.commit()
    with pytest.raises(DBAPIError):  # the hold is live: overlap refused
        _insert(admin, world, p4, p4.stylist1, start + timedelta(minutes=15))
    admin.rollback()
    admin.execute(
        text(
            "UPDATE salonos.appointments SET expires_at = now() - interval '1 minute' WHERE id = :i"
        ),
        {"i": held},
    )
    _insert(
        admin, world, p4, p4.stylist1, start + timedelta(minutes=15)
    )  # lapsed: free, job or not
    admin.commit()
