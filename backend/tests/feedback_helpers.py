"""Phase 9 fixtures: complaints and reviews. Synthetic data only."""

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.helpers import Person, World, _grant, _person
from tests.phase4_helpers import P4


@dataclass(frozen=True)
class Fb:
    manager_a2: Person  # Manager at A2 only
    front_desk: Person  # Staff + billing-desk add-on (the reception duties) at A1
    appt_done: uuid.UUID  # COMPLETED, customer_login, A1, stylist self_staff, svc_known
    appt_done_2: uuid.UUID  # a second completed appointment of the same customer at A1
    appt_pending: uuid.UUID  # PENDING (not reviewable)
    appt_other: uuid.UUID  # COMPLETED for the OTHER customer at A1
    appt_a2: uuid.UUID  # COMPLETED for customer_login at A2 (stylist_a2)
    categories: dict[str, uuid.UUID]  # the eight default categories by name


def one(conn: Connection, sql: str, **params: Any) -> uuid.UUID:
    return uuid.UUID(str(conn.execute(text(sql), params).scalar_one()))


def appointment(
    admin: Connection,
    world: World,
    branch: uuid.UUID,
    customer: uuid.UUID,
    staff: uuid.UUID | None,
    service: uuid.UUID,
    status: str,
    day: str = "2026-02-02",
) -> uuid.UUID:
    appt = one(
        admin,
        "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, "
        "starts_at, ends_at, confirmed_at) VALUES (:o, :b, :c, :s, :st, 'internal', :t, :e, now()) RETURNING id",
        o=world.org_a,
        b=branch,
        c=customer,
        s=staff,
        st=status,
        t=f"{day}T10:00:00+00",
        e=f"{day}T11:00:00+00",
    )
    admin.execute(
        text(
            "INSERT INTO salonos.appointment_services (organization_id, appointment_id, service_id) "
            "VALUES (:o, :a, :s)"
        ),
        {"o": world.org_a, "a": appt, "s": service},
    )
    return appt


@pytest.fixture
def fb(admin: Connection, world: World, p4: P4) -> Fb:
    a = world.org_a
    manager_a2 = _person(admin, "fb_manager_a2")
    _grant(admin, manager_a2, a, "branch_manager", world.branch_a2)
    front_desk = _person(admin, "fb_front_desk")
    # Reception work is Staff plus the technical billing-desk add-on (role consolidation, migration 0014).
    _grant(admin, front_desk, a, "staff", world.branch_a1)
    _grant(admin, front_desk, a, "addon_billing_desk", world.branch_a1)
    done = appointment(
        admin, world, world.branch_a1, p4.customer_login, p4.self_staff, p4.svc_known, "COMPLETED"
    )
    done_2 = appointment(
        admin,
        world,
        world.branch_a1,
        p4.customer_login,
        p4.self_staff,
        p4.svc_known,
        "COMPLETED",
        "2026-02-03",
    )
    pending = appointment(
        admin,
        world,
        world.branch_a1,
        p4.customer_login,
        p4.self_staff,
        p4.svc_known,
        "PENDING",
        "2026-02-04",
    )
    other = appointment(
        admin,
        world,
        world.branch_a1,
        p4.other_customer_record,
        p4.stylist1,
        p4.svc_known,
        "COMPLETED",
    )
    a2 = appointment(
        admin,
        world,
        world.branch_a2,
        p4.customer_login,
        p4.stylist_a2,
        p4.svc_known,
        "COMPLETED",
        "2026-02-05",
    )
    categories = {
        r[0]: uuid.UUID(str(r[1]))
        for r in admin.execute(
            text("SELECT name, id FROM salonos.complaint_categories WHERE organization_id = :o"),
            {"o": a},
        )
    }
    admin.commit()
    return Fb(
        manager_a2=manager_a2,
        front_desk=front_desk,
        appt_done=done,
        appt_done_2=done_2,
        appt_pending=pending,
        appt_other=other,
        appt_a2=a2,
        categories=categories,
    )


def complaint_body(fb: Fb, **extra: Any) -> dict[str, Any]:
    return {
        "category_id": str(fb.categories["Service quality"]),
        "subject": "Colour came out uneven",
        "description": "My colour looked patchy after the visit.",
        "branch_id": None,
        **extra,
    }


def submit_complaint(api: Api, who: Person, world: World, fb: Fb, **extra: Any) -> dict[str, Any]:
    body = complaint_body(fb, **extra)
    if body.get("appointment_id") is None:
        body["branch_id"] = str(world.branch_a1)
    response = api.post(who, "/portal/complaints", body)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result
