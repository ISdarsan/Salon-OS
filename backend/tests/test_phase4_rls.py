"""Row Level Security and database guarantees for the Phase 4 tables.

Every read/write below runs through `Database.transaction(...)`: the restricted NOBYPASSRLS role with a
transaction-local identity, exactly like API requests. The owner connection is used only to arrange data (and to
prove that database triggers/constraints hold even for a connection that bypasses RLS).
"""

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db.session import Database
from tests.helpers import Person, World, affected_rows
from tests.phase4_helpers import P4
from tests.test_rls_isolation import ids, rows

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")

NEW_TABLES = [
    "customers",
    "appointments",
    "appointment_services",
    "appointment_status_history",
    "appointment_internal_notes",
    "staff_schedules",
    "staff_schedule_breaks",
    "staff_schedule_overrides",
    "attendance_records",
    "attendance_corrections",
    "leave_types",
    "leave_requests",
    "notifications",
]


@dataclass(frozen=True)
class S4:
    appt_a1: uuid.UUID  # branch A1, stylist = self_staff, customer = customer_login
    appt_a1_other: uuid.UUID  # branch A1, stylist1, customer = walk-in customer
    appt_a2: uuid.UUID  # branch A2
    appt_b: uuid.UUID  # organization B
    attendance_self: uuid.UUID
    attendance_other: uuid.UUID
    leave_self: uuid.UUID
    notification_manager: uuid.UUID
    notification_staff: uuid.UUID
    org_b_customer: uuid.UUID
    org_b_staff: uuid.UUID


def _id(conn: Connection, sql: str, **params: Any) -> uuid.UUID:
    return uuid.UUID(str(conn.execute(text(sql), params).scalar_one()))


@pytest.fixture
def s4(admin: Connection, world: World, p4: P4) -> S4:
    a, b = world.org_a, world.org_b

    def appointment(
        org: uuid.UUID, branch: uuid.UUID, customer: uuid.UUID, staff: uuid.UUID | None, hour: int
    ) -> uuid.UUID:
        return _id(
            admin,
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, starts_at, confirmed_at) "
            "VALUES (:o, :b, :c, :s, 'CONFIRMED', 'internal', make_timestamptz(2031, 3, 3, :h, 0, 0, 'UTC'), now()) RETURNING id",
            o=org,
            b=branch,
            c=customer,
            s=staff,
            h=hour,
        )

    org_b_customer = _id(
        admin,
        "INSERT INTO salonos.customers (organization_id, full_name) VALUES (:o, 'B Customer') RETURNING id",
        o=b,
    )
    org_b_staff = _id(
        admin,
        "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, 'B Staff') RETURNING id",
        o=b,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)"
        ),
        {"o": b, "s": org_b_staff, "b": world.branch_b1},
    )
    appt_a1 = appointment(a, world.branch_a1, p4.customer_login, p4.self_staff, 9)
    appt_a1_other = appointment(a, world.branch_a1, p4.customer, p4.stylist1, 11)
    appt_a2 = appointment(a, world.branch_a2, p4.customer, p4.stylist_a2, 13)
    appt_b = appointment(b, world.branch_b1, org_b_customer, org_b_staff, 9)
    for appt, org, branch in (
        (appt_a1, a, world.branch_a1),
        (appt_a2, a, world.branch_a2),
        (appt_b, b, world.branch_b1),
    ):
        admin.execute(
            text(
                "INSERT INTO salonos.appointment_services (organization_id, appointment_id, service_id) "
                "SELECT :o, :a, id FROM salonos.services WHERE organization_id = :o LIMIT 1"
            ),
            {"o": org, "a": appt},
        ) if org == a else None
        admin.execute(
            text(
                "INSERT INTO salonos.appointment_status_history (organization_id, branch_id, appointment_id, event_type) VALUES (:o, :b, :a, 'created')"
            ),
            {"o": org, "b": branch, "a": appt},
        )
        admin.execute(
            text(
                "INSERT INTO salonos.appointment_internal_notes (organization_id, branch_id, appointment_id, body) VALUES (:o, :b, :a, 'staff only')"
            ),
            {"o": org, "b": branch, "a": appt},
        )
    schedule = _id(
        admin,
        "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, end_time, effective_from) "
        "VALUES (:o, :s, :b, 1, '10:00', '18:00', '2031-01-01') RETURNING id",
        o=a,
        s=p4.self_staff,
        b=world.branch_a1,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_schedule_breaks (organization_id, branch_id, schedule_id, start_time, end_time) VALUES (:o, :b, :s, '13:00', '14:00')"
        ),
        {"o": a, "b": world.branch_a1, "s": schedule},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_schedule_overrides (organization_id, staff_id, branch_id, on_date, kind) VALUES (:o, :s, :b, '2031-03-10', 'day_off')"
        ),
        {"o": a, "s": p4.self_staff, "b": world.branch_a1},
    )
    attendance_self = _id(
        admin,
        "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, punched_in_at) VALUES (:o, :s, :b, '2031-03-03', now()) RETURNING id",
        o=a,
        s=p4.self_staff,
        b=world.branch_a1,
    )
    attendance_other = _id(
        admin,
        "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, punched_in_at) VALUES (:o, :s, :b, '2031-03-03', now()) RETURNING id",
        o=a,
        s=p4.stylist_a2,
        b=world.branch_a2,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.attendance_corrections (organization_id, branch_id, attendance_id, corrected_by, reason, before_state, after_state) VALUES (:o, :b, :r, :u, 'test reason', '{}', '{}')"
        ),
        {"o": a, "b": world.branch_a1, "r": attendance_self, "u": world.manager_a1.profile_id},
    )
    leave_type = _id(
        admin,
        "INSERT INTO salonos.leave_types (organization_id, name) VALUES (:o, 'RLS Leave') RETURNING id",
        o=a,
    )
    admin.execute(
        text("INSERT INTO salonos.leave_types (organization_id, name) VALUES (:o, 'B Leave')"),
        {"o": b},
    )
    leave_self = _id(
        admin,
        "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, requested_by) VALUES (:o, :s, :t, '2031-04-01', '2031-04-02', :p) RETURNING id",
        o=a,
        s=p4.self_staff,
        t=leave_type,
        p=world.staff_a1.profile_id,
    )
    notification_manager = _id(
        admin,
        "INSERT INTO salonos.notifications (organization_id, recipient_profile_id, kind, title) VALUES (:o, :p, 'test', 'for manager') RETURNING id",
        o=a,
        p=world.manager_a1.profile_id,
    )
    notification_staff = _id(
        admin,
        "INSERT INTO salonos.notifications (organization_id, recipient_profile_id, kind, title) VALUES (:o, :p, 'test', 'for staff') RETURNING id",
        o=a,
        p=world.staff_a1.profile_id,
    )
    admin.commit()
    return S4(
        appt_a1,
        appt_a1_other,
        appt_a2,
        appt_b,
        attendance_self,
        attendance_other,
        leave_self,
        notification_manager,
        notification_staff,
        org_b_customer,
        org_b_staff,
    )


def visible(
    database: Database, who: Person | None, table: str, column: str = "id"
) -> set[uuid.UUID]:
    return ids(rows(database, who, f"SELECT {column} FROM salonos.{table}"))


# --------------------------------------------------------------------------- tenant isolation
@pytest.mark.parametrize("table", NEW_TABLES)
def test_other_tenants_and_anonymous_callers_see_nothing(
    database: Database, world: World, s4: S4, table: str
) -> None:
    mine = rows(
        database,
        world.owner_a,
        f"SELECT id FROM salonos.{table} WHERE organization_id = :o",
        o=world.org_a,
    )
    if (
        table != "notifications"
    ):  # notifications are readable only by their recipient, even for the owner
        assert mine, f"owner A should see rows in {table}"
    foreign = rows(
        database,
        world.owner_b,
        f"SELECT id FROM salonos.{table} WHERE organization_id = :o",
        o=world.org_a,
    )
    assert foreign == [], f"organization B must not see organization A rows in {table}"
    assert rows(database, None, f"SELECT id FROM salonos.{table}") == []
    assert rows(database, world.no_access, f"SELECT id FROM salonos.{table}") == []


def test_every_new_table_is_protected(admin: Connection) -> None:
    for table in NEW_TABLES:
        flags = admin.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = CAST(:t AS regclass)"
            ),
            {"t": f"salonos.{table}"},
        ).one()
        assert tuple(flags) == (True, True), table
        policies = admin.execute(
            text("SELECT count(*) FROM pg_policies WHERE schemaname='salonos' AND tablename=:t"),
            {"t": table},
        ).scalar_one()
        assert policies >= 2, table


# --------------------------------------------------------------------------- branch isolation
def test_appointments_follow_branch_and_ownership(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    assert {s4.appt_a1, s4.appt_a1_other, s4.appt_a2} <= visible(
        database, world.owner_a, "appointments"
    )
    assert s4.appt_b not in visible(database, world.owner_a, "appointments")
    assert visible(database, world.manager_a1, "appointments") == {s4.appt_a1, s4.appt_a1_other}
    assert visible(database, p4.reception, "appointments") == {s4.appt_a1, s4.appt_a1_other}
    assert visible(database, p4.reception_a2, "appointments") == {s4.appt_a2}
    assert visible(database, world.staff_a1, "appointments") == {s4.appt_a1}  # only their own work
    assert visible(database, p4.other_staff, "appointments") == set()
    assert visible(database, world.customer_a, "appointments") == {
        s4.appt_a1
    }  # only their own booking
    assert visible(database, p4.other_customer_login, "appointments") == set()
    # Stage 3 rule (2.1): the organization-wide Accountant views operational data in every branch
    assert {s4.appt_a1, s4.appt_a2} <= visible(database, world.accountant_a_all, "appointments")


def test_children_of_appointments_inherit_the_same_visibility(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    for table in ("appointment_status_history", "appointment_internal_notes"):
        rows_a1 = rows(database, p4.reception, f"SELECT appointment_id FROM salonos.{table}")
        assert {r[0] for r in rows_a1} == {s4.appt_a1, s4.appt_a2} - {s4.appt_a2}, table
        assert {
            r[0]
            for r in rows(database, p4.reception_a2, f"SELECT appointment_id FROM salonos.{table}")
        } == {s4.appt_a2}
        for person in (
            world.staff_a1,
            world.customer_a,
            p4.other_customer_login,
        ):
            assert rows(database, person, f"SELECT 1 FROM salonos.{table}") == [], (
                table,
                person.email,
            )
    # a customer sees the service lines of their own booking only
    assert {
        r[0]
        for r in rows(
            database, world.customer_a, "SELECT appointment_id FROM salonos.appointment_services"
        )
    } <= {s4.appt_a1}
    assert (
        rows(database, p4.other_customer_login, "SELECT 1 FROM salonos.appointment_services") == []
    )


def test_customers_see_themselves_and_staff_see_whom_they_serve(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    assert {p4.customer, p4.customer_login, p4.other_customer_record} <= visible(
        database, p4.reception, "customers"
    )
    assert s4.org_b_customer not in visible(database, p4.reception, "customers")
    assert visible(database, world.customer_a, "customers") == {p4.customer_login}
    assert visible(database, p4.other_customer_login, "customers") == {p4.other_customer_record}
    assert visible(database, world.staff_a1, "customers") == {
        p4.customer_login
    }  # the one customer booked with them
    assert visible(database, p4.other_staff, "customers") == set()
    # Stage 3 rule (2.1): the organization-wide Accountant views operational data in every branch
    assert p4.customer_login in visible(database, world.accountant_a_all, "customers")


def test_workforce_tables_follow_branch_and_ownership(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    assert visible(database, world.staff_a1, "staff_schedules") != set()  # own schedule
    assert visible(database, p4.other_staff, "staff_schedules") == set()
    assert (
        visible(database, p4.reception_a2, "staff_schedules") == set()
    )  # schedule.read is branch-scoped
    assert visible(database, p4.reception, "staff_schedules") != set()
    assert visible(database, world.staff_a1, "staff_schedule_overrides") != set()
    assert visible(database, p4.other_staff, "staff_schedule_overrides") == set()
    assert visible(database, world.staff_a1, "staff_schedule_breaks") != set()
    assert visible(database, p4.other_staff, "staff_schedule_breaks") == set()

    assert visible(database, world.staff_a1, "attendance_records") == {s4.attendance_self}
    assert visible(database, p4.other_staff, "attendance_records") == set()
    assert visible(database, world.manager_a1, "attendance_records") == {
        s4.attendance_self
    }  # branch A2's record is not theirs
    assert {s4.attendance_self, s4.attendance_other} <= visible(
        database, world.owner_a, "attendance_records"
    )
    assert visible(database, p4.reception, "attendance_records") == set()
    assert visible(database, world.staff_a1, "attendance_corrections") == set()
    assert visible(database, world.manager_a1, "attendance_corrections") != set()

    assert visible(database, world.staff_a1, "leave_requests") == {s4.leave_self}
    assert visible(database, p4.other_staff, "leave_requests") == set()
    assert visible(database, world.manager_a1, "leave_requests") == {s4.leave_self}
    assert visible(database, p4.reception, "leave_requests") == set()
    # Stage 3 rule (2.1): the organization-wide Accountant views operational data in every branch
    assert s4.leave_self in visible(database, world.accountant_a_all, "leave_requests")


def test_leave_types_are_visible_to_members_only(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    for person in (world.staff_a1, world.manager_a1, world.customer_a):
        assert len(visible(database, person, "leave_types")) == 1, person.email
    assert visible(database, world.no_access, "leave_types") == set()


def test_notifications_are_visible_to_their_recipient_only(
    database: Database, world: World, s4: S4
) -> None:
    assert visible(database, world.manager_a1, "notifications") == {s4.notification_manager}
    assert visible(database, world.staff_a1, "notifications") == {s4.notification_staff}
    assert (
        visible(database, world.owner_a, "notifications") == set()
    )  # not even the owner reads others' inbox
    assert (
        affected_rows(
            _exec(
                database,
                world.owner_a,
                "UPDATE salonos.notifications SET read_at = now() WHERE id = :i",
                i=s4.notification_staff,
            )
        )
        == 0
    )


def _exec(database: Database, who: Person | None, sql: str, **params: Any) -> Any:
    with database.transaction(who.auth_user_id if who else None) as session:
        return session.execute(text(sql), params)


def _denied(database: Database, who: Person | None, sql: str, **params: Any) -> bool:
    """True when the statement is refused (privilege/RLS/constraint error) or changes no rows."""
    try:
        result = _exec(database, who, sql, **params)
    except DBAPIError:
        return True
    return bool(getattr(result, "rowcount", 1) == 0)


# --------------------------------------------------------------------------- writes
def test_customers_can_only_create_their_own_pending_requests(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    insert = (
        "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, source, status, starts_at) "
        "VALUES (:o, :b, :c, :src, :st, make_timestamptz(2031, 5, 5, 10, 0, 0, 'UTC'))"
    )
    base = {
        "o": world.org_a,
        "b": world.branch_a1,
        "c": p4.customer_login,
        "src": "customer",
        "st": "PENDING",
    }
    assert not _denied(database, world.customer_a, insert, **base)
    assert _denied(database, world.customer_a, insert, **{**base, "st": "CONFIRMED"})
    assert _denied(database, world.customer_a, insert, **{**base, "src": "internal"})
    assert _denied(
        database, world.customer_a, insert, **{**base, "c": p4.other_customer_record}
    )  # someone else's record
    assert _denied(database, p4.other_customer_login, insert, **base)
    assert _denied(database, world.staff_a1, insert, **{**base, "src": "internal"})
    assert _denied(database, world.accountant_a_all, insert, **base)
    # a customer cannot assign a stylist on their own request
    assert _denied(
        database,
        world.customer_a,
        insert.replace("customer_id,", "customer_id, staff_id,").replace(":c,", ":c, :s,"),
        **base,
        s=p4.stylist1,
    )
    assert not _denied(
        database, p4.reception, insert, **{**base, "src": "internal", "st": "PENDING"}
    )
    assert _denied(database, p4.reception_a2, insert, **{**base, "src": "internal"})  # wrong branch


def test_appointment_updates_respect_permissions_and_ownership(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    start = "UPDATE salonos.appointments SET status = 'IN_PROGRESS' WHERE id = :i"
    assert not _denied(database, world.staff_a1, start, i=s4.appt_a1)  # their own
    assert _denied(
        database, world.staff_a1, start, i=s4.appt_a1_other
    )  # a colleague's: not even visible
    assert _denied(database, p4.other_staff, start, i=s4.appt_a1)
    assert _denied(database, world.customer_a, start, i=s4.appt_a1)
    assert _denied(database, p4.reception_a2, start, i=s4.appt_a1)
    assert _denied(database, world.accountant_a_all, start, i=s4.appt_a1)
    # staff cannot move or reassign anything through the progress right alone? progress only matches their own rows,
    # and the service layer restricts which fields they touch; but a customer can never alter a confirmed booking:
    assert _denied(
        database,
        world.customer_a,
        "UPDATE salonos.appointments SET starts_at = starts_at + interval '1 day' WHERE id = :i",
        i=s4.appt_a1,
    )
    assert _denied(
        database,
        world.staff_a1,
        "UPDATE salonos.appointments SET branch_id = :b WHERE id = :i",
        b=world.branch_a2,
        i=s4.appt_a1,
    )  # not even granted
    assert _denied(
        database,
        p4.reception,
        "UPDATE salonos.appointments SET customer_id = :c WHERE id = :i",
        c=p4.customer,
        i=s4.appt_a1,
    )


def test_internal_notes_and_history_can_only_be_appended_by_authorized_people(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    note = "INSERT INTO salonos.appointment_internal_notes (organization_id, branch_id, appointment_id, body, created_by) VALUES (:o, :b, :a, 'n', :u)"
    ok = dict(o=world.org_a, b=world.branch_a1, a=s4.appt_a1)
    assert not _denied(database, p4.reception, note, **ok, u=p4.reception.profile_id)
    assert _denied(
        database, p4.reception, note, **ok, u=world.manager_a1.profile_id
    )  # cannot forge another author
    assert _denied(database, world.staff_a1, note, **ok, u=world.staff_a1.profile_id)
    assert _denied(database, world.customer_a, note, **ok, u=world.customer_a.profile_id)
    assert _denied(database, p4.reception_a2, note, **ok, u=p4.reception_a2.profile_id)
    for table in (
        "appointment_internal_notes",
        "appointment_status_history",
        "attendance_corrections",
    ):
        assert _denied(database, world.owner_a, f"UPDATE salonos.{table} SET created_at = now()"), (
            table
        )  # append-only
        assert _denied(database, world.owner_a, f"DELETE FROM salonos.{table}"), table


def test_staff_can_punch_but_never_forge_attendance(
    database: Database, world: World, p4: P4, s4: S4, admin: Connection
) -> None:
    admin.execute(
        text(
            "UPDATE salonos.attendance_records SET punched_out_at = now() + interval '1 hour' WHERE id = :i"
        ),
        {"i": s4.attendance_self},
    )
    admin.commit()
    insert = (
        "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, punched_in_at, status, source{extra}) "
        "VALUES (:o, :s, :b, '2031-03-03', now(), :st, 'self'{vals})"
    )
    args = dict(o=world.org_a, s=p4.self_staff, b=world.branch_a1, st="PRESENT")
    assert not _denied(database, world.staff_a1, insert.format(extra="", vals=""), **args)
    assert _denied(
        database, p4.other_staff, insert.format(extra="", vals=""), **args
    )  # someone else's record
    assert _denied(
        database, world.staff_a1, insert.format(extra="", vals=""), **{**args, "st": "LATE"}
    )  # lateness is a manager decision
    assert _denied(
        database,
        world.staff_a1,
        insert.format(extra=", location_latitude, location_longitude", vals=", 1, 2"),
        **args,
    )  # no manual location
    assert _denied(
        database,
        world.staff_a1,
        insert.format(extra=", location_status", vals=", 'verified'"),
        **args,
    )
    assert _denied(database, p4.reception, insert.format(extra="", vals=""), **args)
    assert _denied(database, world.accountant_a_all, insert.format(extra="", vals=""), **args)


def test_a_punch_out_is_the_only_change_staff_can_make_to_their_record(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    for sql in (
        "UPDATE salonos.attendance_records SET punched_in_at = punched_in_at - interval '3 hours' WHERE id = :i",
        "UPDATE salonos.attendance_records SET status = 'PRESENT', notes = 'edited' WHERE id = :i",
        "UPDATE salonos.attendance_records SET source = 'manual' WHERE id = :i",
    ):
        assert _denied(database, world.staff_a1, sql, i=s4.attendance_self), sql
    assert not _denied(
        database,
        world.staff_a1,
        "UPDATE salonos.attendance_records SET punched_out_at = now() + interval '1 minute' WHERE id = :i",
        i=s4.attendance_self,
    )
    # once closed, even the punch-out time is locked for the person; only a correction can change it
    assert _denied(
        database,
        world.staff_a1,
        "UPDATE salonos.attendance_records SET punched_out_at = now() + interval '9 hours' WHERE id = :i",
        i=s4.attendance_self,
    )
    assert not _denied(
        database,
        world.manager_a1,
        "UPDATE salonos.attendance_records SET status = 'LATE' WHERE id = :i",
        i=s4.attendance_self,
    )
    assert _denied(
        database,
        world.manager_a1,
        "UPDATE salonos.attendance_records SET status = 'LATE' WHERE id = :i",
        i=s4.attendance_other,
    )  # other branch
    assert _denied(
        database,
        p4.other_staff,
        "UPDATE salonos.attendance_records SET punched_out_at = now() WHERE id = :i",
        i=s4.attendance_self,
    )


def test_nobody_approves_their_own_leave(
    database: Database, world: World, p4: P4, s4: S4, admin: Connection
) -> None:
    approve = "UPDATE salonos.leave_requests SET status = 'APPROVED', decided_by = :d, decided_at = now() WHERE id = :i"
    assert _denied(database, world.staff_a1, approve, d=world.staff_a1.profile_id, i=s4.leave_self)
    assert _denied(database, p4.other_staff, approve, d=p4.other_staff.profile_id, i=s4.leave_self)
    assert _denied(database, p4.reception, approve, d=p4.reception.profile_id, i=s4.leave_self)
    assert _denied(
        database,
        world.accountant_a_all,
        approve,
        d=world.accountant_a_all.profile_id,
        i=s4.leave_self,
    )

    # even a manager who is ALSO the requester is refused: policy (not own) and CHECK (decided_by <> requested_by)
    admin.execute(
        text("UPDATE salonos.staff_members SET user_profile_id = :p WHERE id = :s"),
        {"p": world.manager_a1.profile_id, "s": p4.stylist1},
    )
    other = admin.execute(
        text(
            "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, requested_by) "
            "SELECT :o, :s, id, '2031-06-01', '2031-06-02', :p FROM salonos.leave_types WHERE organization_id = :o AND name = 'RLS Leave' RETURNING id"
        ),
        {"o": world.org_a, "s": p4.stylist1, "p": world.manager_a1.profile_id},
    ).scalar_one()
    admin.commit()
    assert _denied(database, world.manager_a1, approve, d=world.manager_a1.profile_id, i=other)
    with pytest.raises(IntegrityError):
        admin.execute(
            text(
                "UPDATE salonos.leave_requests SET status='APPROVED', decided_by=requested_by, decided_at=now() WHERE id = :i"
            ),
            {"i": other},
        )
    admin.rollback()
    # a genuine approver still works, in two steps (C4 fixes): the Manager's first approval, then the Admin's final one
    first = (
        "UPDATE salonos.leave_requests SET status = 'MANAGER_APPROVED', first_decided_by = :d, "
        "first_decided_at = now() WHERE id = :i"
    )
    assert _denied(
        database, world.manager_a1, approve, d=world.manager_a1.profile_id, i=s4.leave_self
    )
    assert not _denied(
        database, world.manager_a1, first, d=world.manager_a1.profile_id, i=s4.leave_self
    )
    assert _denied(
        database, world.manager_a1, approve, d=world.manager_a1.profile_id, i=s4.leave_self
    )
    assert not _denied(
        database, world.owner_a, approve, d=world.owner_a.profile_id, i=s4.leave_self
    )


def test_leave_requests_can_only_be_filed_by_the_person_themselves(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    insert = (
        "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, requested_by{x}) "
        "SELECT :o, :s, id, '2031-07-01', '2031-07-02', :p{v} FROM salonos.leave_types WHERE organization_id = :o LIMIT 1"
    )
    args = dict(o=world.org_a, s=p4.self_staff, p=world.staff_a1.profile_id)
    assert not _denied(database, world.staff_a1, insert.format(x="", v=""), **args)
    assert _denied(
        database, p4.other_staff, insert.format(x="", v=""), **args
    )  # on a colleague's behalf
    assert _denied(
        database, world.staff_a1, insert.format(x=", status", v=", 'APPROVED'"), **args
    )  # born approved
    assert _denied(
        database,
        world.manager_a1,
        insert.format(x="", v=""),
        **{**args, "p": world.manager_a1.profile_id},
    )
    assert _denied(database, world.customer_a, insert.format(x="", v=""), **args)


def test_notifications_cannot_be_forged_or_tampered_with(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    insert = "INSERT INTO salonos.notifications (organization_id, recipient_profile_id, kind, title, created_by) VALUES (:o, :r, 'x', 't', :c)"
    me = world.staff_a1
    assert not _denied(
        database, me, insert, o=world.org_a, r=world.manager_a1.profile_id, c=me.profile_id
    )
    assert _denied(
        database,
        me,
        insert,
        o=world.org_a,
        r=world.manager_a1.profile_id,
        c=world.owner_a.profile_id,
    )  # forged sender
    assert _denied(
        database, me, insert, o=world.org_b, r=world.owner_b.profile_id, c=me.profile_id
    )  # other tenant
    assert _denied(
        database,
        world.no_access,
        insert,
        o=world.org_a,
        r=world.owner_a.profile_id,
        c=world.no_access.profile_id,
    )
    assert _denied(
        database,
        world.manager_a1,
        "UPDATE salonos.notifications SET title = 'changed' WHERE id = :i",
        i=s4.notification_manager,
    )
    assert not _denied(
        database,
        world.manager_a1,
        "UPDATE salonos.notifications SET read_at = now() WHERE id = :i",
        i=s4.notification_manager,
    )


def test_schedules_are_managed_only_inside_the_managers_branch(
    database: Database, world: World, p4: P4, s4: S4
) -> None:
    insert = (
        "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, end_time, effective_from) "
        "VALUES (:o, :s, :b, 2, '09:00', '12:00', '2031-01-01')"
    )
    mine = dict(o=world.org_a, s=p4.stylist1, b=world.branch_a1)
    assert not _denied(database, world.manager_a1, insert, **mine)
    assert _denied(
        database, world.manager_a1, insert, o=world.org_a, s=p4.stylist_a2, b=world.branch_a2
    )  # branch A2
    for person in (
        p4.reception,
        world.staff_a1,
        world.customer_a,
        world.accountant_a_all,
        world.owner_b,
    ):
        assert _denied(database, person, insert, **mine), person.email
    assert _denied(
        database, world.staff_a1, "UPDATE salonos.staff_schedules SET end_time = '23:00'"
    )  # staff cannot edit even their own


# --------------------------------------------------------------------------- guarantees that hold even for the owner connection
def test_final_appointment_states_cannot_change(
    admin: Connection, world: World, p4: P4, s4: S4
) -> None:
    for final in ("COMPLETED", "CANCELLED", "NO_SHOW"):
        admin.execute(
            text("UPDATE salonos.appointments SET status = :s WHERE id = :i"),
            {"s": final, "i": s4.appt_a1},
        )
        for target in ("PENDING", "CONFIRMED", "IN_PROGRESS"):
            with pytest.raises(DBAPIError):
                admin.execute(
                    text("UPDATE salonos.appointments SET status = :s WHERE id = :i"),
                    {"s": target, "i": s4.appt_a1},
                )
            admin.rollback()
            admin.execute(
                text("UPDATE salonos.appointments SET status = :s WHERE id = :i"),
                {"s": final, "i": s4.appt_a1},
            )
        admin.rollback()
    with pytest.raises(DBAPIError):  # a started appointment cannot go back to pending either
        admin.execute(
            text("UPDATE salonos.appointments SET status = 'IN_PROGRESS' WHERE id = :i"),
            {"i": s4.appt_a1_other},
        )
        admin.execute(
            text("UPDATE salonos.appointments SET status = 'PENDING' WHERE id = :i"),
            {"i": s4.appt_a1_other},
        )
    admin.rollback()


def test_a_person_can_only_be_placed_in_a_branch_they_are_assigned_to(
    admin: Connection, world: World, p4: P4, s4: S4
) -> None:
    for sql in (
        "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, starts_at) VALUES (:o, :b, :c, :s, now())",
        "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, end_time, effective_from) VALUES (:o, :s, :b, 1, '09:00', '10:00', '2031-01-01')",
        "INSERT INTO salonos.staff_schedule_overrides (organization_id, staff_id, branch_id, on_date, kind) VALUES (:o, :s, :b, '2031-01-01', 'day_off')",
        "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, punched_in_at) VALUES (:o, :s, :b, '2031-01-01', now())",
    ):
        with pytest.raises(DBAPIError):
            admin.execute(
                text(sql),
                {"o": world.org_a, "b": world.branch_a1, "c": p4.customer, "s": p4.stylist_a2},
            )
        admin.rollback()


def test_tenant_keys_prevent_cross_organization_links(
    admin: Connection, world: World, p4: P4, s4: S4
) -> None:
    attempts: list[tuple[str, dict[str, Any]]] = [
        (
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, starts_at) VALUES (:a, :b1, :bc, now())",
            {},
        ),
        (
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, starts_at) VALUES (:a, :bb, :c, now())",
            {},
        ),
        (
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, starts_at) VALUES (:a, :b1, :c, :bs, now())",
            {},
        ),
        (
            "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, requested_by) SELECT :a, :bs, id, '2031-01-01', '2031-01-01', :p FROM salonos.leave_types WHERE organization_id = :a LIMIT 1",
            {},
        ),
    ]
    for sql, extra in attempts:
        with pytest.raises(IntegrityError):
            admin.execute(
                text(sql),
                {
                    "a": world.org_a,
                    "b1": world.branch_a1,
                    "bb": world.branch_b1,
                    "c": p4.customer,
                    "bc": s4.org_b_customer,
                    "bs": s4.org_b_staff,
                    "p": world.staff_a1.profile_id,
                    **extra,
                },
            )
        admin.rollback()


def test_only_one_open_punch_in_per_person(admin: Connection, world: World, p4: P4, s4: S4) -> None:
    insert = "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, punched_in_at) VALUES (:o, :s, :b, '2031-03-04', now())"
    args = {"o": world.org_a, "s": p4.self_staff, "b": world.branch_a1}
    with pytest.raises(IntegrityError):  # attendance_self is still open
        admin.execute(text(insert), args)
    admin.rollback()
    admin.execute(
        text(
            "UPDATE salonos.attendance_records SET punched_out_at = now() + interval '1 hour' WHERE id = :i"
        ),
        {"i": s4.attendance_self},
    )
    admin.execute(text(insert), args)  # fine once closed
    admin.rollback()


def test_check_constraints_reject_inconsistent_rows(
    admin: Connection, world: World, p4: P4, s4: S4
) -> None:
    bad = [
        "UPDATE salonos.attendance_records SET punched_out_at = punched_in_at - interval '1 minute' WHERE id = :a",
        "UPDATE salonos.attendance_records SET punched_in_at = NULL, status = 'PRESENT' WHERE id = :a",
        "UPDATE salonos.attendance_records SET status = 'WHATEVER' WHERE id = :a",
        "UPDATE salonos.attendance_records SET location_status = 'verified_by_magic' WHERE id = :a",
        "UPDATE salonos.appointments SET ends_at = starts_at WHERE id = :p",
        "UPDATE salonos.appointments SET status = 'DONE' WHERE id = :p",
        "UPDATE salonos.leave_requests SET end_date = start_date - 1 WHERE id = :l",
        "UPDATE salonos.leave_requests SET status = 'APPROVED' WHERE id = :l",  # needs decided_by / decided_at
        "UPDATE salonos.staff_schedules SET end_time = start_time",
        "UPDATE salonos.staff_schedules SET weekday = 8",
        "UPDATE salonos.staff_schedule_overrides SET kind = 'custom_hours'",
        "UPDATE salonos.branches SET latitude = 100",
        "UPDATE salonos.branches SET geofence_radius_m = 0",
    ]
    for sql in bad:
        with pytest.raises(DBAPIError):
            admin.execute(text(sql), {"a": s4.attendance_self, "p": s4.appt_a1, "l": s4.leave_self})
        admin.rollback()


def test_no_delete_or_truncate_on_the_new_tables(admin: Connection) -> None:
    deletable = admin.execute(
        text(
            "SELECT table_name FROM information_schema.role_table_grants WHERE grantee = 'salonos_app' AND table_schema = 'salonos' "
            "AND privilege_type IN ('DELETE','TRUNCATE') AND table_name = ANY(:t)"
        ),
        {"t": NEW_TABLES},
    ).all()
    assert deletable == []


# --------------------------------------------------------------------------- definer helpers expose only what they promise
def test_directory_helpers_do_not_leak(database: Database, world: World, p4: P4, s4: S4) -> None:
    people = "SELECT id, name, designation FROM salonos_private.bookable_staff(:o, :b)"
    assert len(rows(database, world.customer_a, people, o=world.org_a, b=world.branch_a1)) >= 4
    assert (
        rows(database, world.no_access, people, o=world.org_a, b=world.branch_a1) == []
    )  # not a member
    assert (
        rows(database, world.owner_b, people, o=world.org_a, b=world.branch_a1) == []
    )  # other tenant
    assert rows(database, None, people, o=world.org_a, b=world.branch_a1) == []
    busy = "SELECT * FROM salonos_private.staff_busy_intervals(:o, :s, '2031-03-01', '2031-03-31', NULL)"
    # since Phase 5 customers may read a stylist's busy TIME RANGES (needed for slot display): two columns, no identities
    customer_view = rows(database, world.customer_a, busy, o=world.org_a, s=p4.self_staff)
    assert all(len(row) == 2 for row in customer_view)
    assert (
        rows(database, world.staff_a1, busy, o=world.org_a, s=p4.self_staff) == []
    )  # staff role cannot either
    assert rows(database, world.owner_b, busy, o=world.org_a, s=p4.self_staff) == []
    assert len(rows(database, p4.reception, busy, o=world.org_a, s=p4.self_staff)) == 1
    columns = rows(database, p4.reception, busy, o=world.org_a, s=p4.self_staff)[0]
    assert len(columns) == 2  # only the time range, never customers or notes
    leave = "SELECT * FROM salonos_private.approved_leave_spans(:o, :s, '2031-01-01', '2031-12-31')"
    assert rows(database, world.customer_a, leave, o=world.org_a, s=p4.self_staff) == []
    assert rows(database, world.owner_b, leave, o=world.org_a, s=p4.self_staff) == []


def test_branch_settings_need_organization_wide_branch_management(
    database: Database, world: World, p4: P4
) -> None:
    sql = "UPDATE salonos.branches SET timezone = 'Asia/Kolkata' WHERE id = :b"
    assert not _denied(database, world.owner_a, sql, b=world.branch_a2)
    for person in (world.manager_a1, p4.reception, world.staff_a1, world.customer_a, world.owner_b):
        assert _denied(database, person, sql, b=world.branch_a2), person.email


def test_new_roles_and_permissions_exist_as_data(admin: Connection) -> None:
    keys = {r[0] for r in admin.execute(text("SELECT key FROM salonos.permissions"))}
    expected = {
        "appointment.read",
        "appointment.create",
        "appointment.update",
        "appointment.confirm",
        "appointment.cancel",
        "appointment.assign",
        "appointment.progress",
        "appointment.request",
        "schedule.read",
        "schedule.manage",
        "attendance.read",
        "attendance.punch",
        "attendance.correct",
        "leave.read",
        "leave.request",
        "leave.approve",
        "leave.manage",
        "notification.read",
    }
    assert expected <= keys
    bundle = {
        r[0]
        for r in admin.execute(
            text(
                "SELECT p.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = 'receptionist'"
            )
        )
    }
    assert {"appointment.confirm", "appointment.create"} <= bundle
    assert not bundle & {
        "attendance.correct",
        "leave.approve",
        "schedule.manage",
        "user.manage",
        "branch.manage",
    }
    customer = {
        r[0]
        for r in admin.execute(
            text(
                "SELECT p.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = 'customer'"
            )
        )
    }
    assert not customer & {
        "appointment.read",
        "appointment.confirm",
        "appointment.create",
        "appointment.assign",
    }
