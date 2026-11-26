"""Synthetic fixtures for the Phase 4 tests. No real salon, staff or customer data."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Connection, text

from tests.helpers import Person, World, _grant, _person

TZ_NAME = "Asia/Kolkata"  # a real IANA zone used purely as test input
TZ = ZoneInfo(TZ_NAME)


def monday(offset_weeks: int = 0) -> datetime:
    """00:00 local on a Monday far in the future (tests never depend on today's date)."""
    return datetime(2031, 3, 3, tzinfo=TZ) + timedelta(weeks=offset_weeks)


def at(day: datetime, hour: int, minute: int = 0) -> str:
    return day.replace(hour=hour, minute=minute).isoformat()


def local(day: datetime, hour: int, minute: int = 0) -> datetime:
    return day.replace(hour=hour, minute=minute)


@dataclass(frozen=True)
class P4:
    reception: Person  # receptionist at branch A1
    reception_a2: Person  # receptionist at branch A2
    other_staff: Person  # another login with the staff role at A1
    stylist1: uuid.UUID  # no login, assigned to A1
    stylist2: uuid.UUID  # no login, assigned to A1
    self_staff: uuid.UUID  # the staff member linked to world.staff_a1's login
    other_staff_member: uuid.UUID  # linked to other_staff's login
    stylist_a2: uuid.UUID  # assigned to A2 only
    svc_known: uuid.UUID  # 60 minutes
    svc_unknown: uuid.UUID  # duration NOT confirmed (NULL)
    customer: uuid.UUID  # walk-in style customer without a login
    customer_login: uuid.UUID  # the customer record linked to world.customer_a
    other_customer_login: Person
    other_customer_record: uuid.UUID


def _one(conn: Connection, sql: str, **params: Any) -> uuid.UUID:
    return uuid.UUID(str(conn.execute(text(sql), params).scalar_one()))


@pytest.fixture
def p4(admin: Connection, world: World) -> P4:
    a = world.org_a

    def staff(name: str, branch: uuid.UUID, profile: Person | None = None) -> uuid.UUID:
        sid = _one(
            admin,
            "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id) "
            "VALUES (:o, :n, :p) RETURNING id",
            o=a,
            n=name,
            p=profile.profile_id if profile else None,
        )
        admin.execute(
            text(
                "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) "
                "VALUES (:o, :s, :b)"
            ),
            {"o": a, "s": sid, "b": branch},
        )
        return sid

    def service(name: str, minutes: int | None) -> uuid.UUID:
        return _one(
            admin,
            "INSERT INTO salonos.services (organization_id, name, status, duration_minutes) "
            "VALUES (:o, :n, 'active', :d) RETURNING id",
            o=a,
            n=name,
            d=minutes,
        )

    def customer(name: str, profile: Person | None = None) -> uuid.UUID:
        created = _one(
            admin,
            "INSERT INTO salonos.customers (organization_id, full_name, user_profile_id) "
            "VALUES (:o, :n, :p) RETURNING id",
            o=a,
            n=name,
            p=profile.profile_id if profile else None,
        )
        # D-07: customers are branch-limited. These fixtures stand for customers the two branches serve.
        for branch in (world.branch_a1, world.branch_a2):
            admin.execute(
                text(
                    "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) "
                    "VALUES (:c, :b, :o)"
                ),
                {"c": created, "b": branch, "o": a},
            )
        return created

    admin.execute(
        text("UPDATE salonos.branches SET timezone = :tz WHERE id = :b"),
        {"tz": TZ_NAME, "b": world.branch_a1},
    )
    reception = _person(admin, "reception_a1")
    reception_a2 = _person(admin, "reception_a2")
    other_staff = _person(admin, "other_staff")
    other_customer = _person(admin, "other_customer")
    _grant(admin, reception, a, "receptionist", world.branch_a1)
    _grant(admin, reception_a2, a, "receptionist", world.branch_a2)
    _grant(admin, other_staff, a, "staff", world.branch_a1)
    _grant(admin, other_customer, a, "customer")
    result = P4(
        reception=reception,
        reception_a2=reception_a2,
        other_staff=other_staff,
        stylist1=staff("Test Stylist One", world.branch_a1),
        stylist2=staff("Test Stylist Two", world.branch_a1),
        self_staff=staff("Staff Login A1", world.branch_a1, world.staff_a1),
        other_staff_member=staff("Staff Login Other", world.branch_a1, other_staff),
        stylist_a2=staff("Test Stylist A2", world.branch_a2),
        svc_known=service("Known Duration Service", 60),
        svc_unknown=service("Unconfirmed Duration Service", None),
        customer=customer("Test Walk In Customer"),
        customer_login=customer("Customer Login", world.customer_a),
        other_customer_login=other_customer,
        other_customer_record=customer("Other Customer Login", other_customer),
    )
    admin.commit()
    return result


def make_branch_ready(admin: Connection, world: World, p4: "P4") -> None:
    """Synthetic: make Branch A1 pass the public-booking readiness check (Stage 2 rule, master prompt 3.1).

    Opening hours for every weekday (0 = Monday, 08:00-22:00), the branch manager already in the world seed, and an
    active schedule for a staff member no test books. The schedule row takes effect only in 2099, so it counts for readiness but changes
    no availability a test relies on (tests that need working hours set their own with `monday_hours`)."""
    for weekday in range(7):
        admin.execute(
            text(
                "INSERT INTO salonos.branch_business_hours "
                "(organization_id, branch_id, weekday, is_open, opens_at, closes_at) "
                "VALUES (:o, :b, :w, true, '08:00', '22:00')"
            ),
            {"o": world.org_a, "b": world.branch_a1, "w": weekday},
        )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_schedules "
            "(organization_id, staff_id, branch_id, weekday, start_time, end_time, effective_from) "
            "VALUES (:o, :s, :b, 1, '10:00', '18:00', '2099-01-01')"
        ),
        {"o": world.org_a, "s": p4.other_staff_member, "b": world.branch_a1},
    )
    admin.commit()


@pytest.fixture
def ready_a1(admin: Connection, world: World, p4: P4) -> None:
    """Use in tests where a customer submits an online booking request."""
    make_branch_ready(admin, world, p4)
