"""Phase 9: complaints through the API. Synthetic data only."""

import uuid
from typing import Any

from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.feedback_helpers import Fb, complaint_body, submit_complaint
from tests.helpers import Person, World
from tests.phase4_helpers import P4


def notifications(
    admin: Connection, who: Person, kind: str | None = None
) -> list[tuple[str, str, str | None]]:
    sql = "SELECT kind, title, body FROM salonos.notifications WHERE recipient_profile_id = :p"
    params: dict[str, Any] = {"p": who.profile_id}
    if kind:
        sql += " AND kind = :k"
        params["k"] = kind
    return [(r[0], r[1], r[2]) for r in admin.execute(text(sql + " ORDER BY created_at"), params)]


def audit_actions(admin: Connection, resource_id: str) -> list[str]:
    rows = admin.execute(
        text("SELECT action FROM salonos.audit_logs WHERE resource_id = :r ORDER BY occurred_at"),
        {"r": resource_id},
    )
    return [r[0] for r in rows]


def status_of(api: Api, who: Person, cid: str, to: str, **extra: Any) -> Any:
    return api.post(who, f"/complaints/{cid}/status", {"to_status": to, **extra})


# ------------------------------------------------------------------------------------------ customer side
def test_customer_submits_and_tracks_a_complaint(
    fapi: Api, admin: Connection, world: World, p4: P4, fb: Fb
) -> None:
    categories = fapi.get(world.customer_a, "/portal/complaint-categories")
    assert categories.status_code == 200
    names = {c["name"] for c in categories.json()}
    assert {
        "Service quality",
        "Staff behaviour",
        "Appointment delays",
        "Billing issues",
        "Product issues",
    } <= names
    assert (
        "Hygiene and cleanliness" in names and "Customer experience" in names and "Other" in names
    )

    created = submit_complaint(fapi, world.customer_a, world, fb)
    assert created["status"] == "SUBMITTED" and created["can_reply"] is True
    assert (
        created["branch_name"] == "Test Branch A1" and created["category_name"] == "Service quality"
    )
    # the customer view is deliberately narrow: no priority, no due date, no assignee, no internal fields
    assert not {"priority", "due_at", "assigned_staff_id", "internal"} & set(created)

    mine = fapi.get(world.customer_a, "/portal/complaints").json()
    assert [c["id"] for c in mine] == [created["id"]]
    assert fapi.get(world.customer_a, f"/portal/complaints/{created['id']}").status_code == 200

    # managers of the branch (and the owner) are told, with a generic title that carries no complaint text
    for manager in (world.manager_a1, world.owner_a):
        sent = notifications(admin, manager, "complaint_submitted")
        assert len(sent) == 1 and "Colour" not in sent[0][1] + (sent[0][2] or "")
    assert (
        notifications(admin, fb.manager_a2, "complaint_submitted") == []
    )  # another branch's manager
    assert "complaint.submitted" in audit_actions(admin, created["id"])


def test_a_complaint_about_an_appointment_takes_the_appointment_branch(
    fapi: Api, world: World, fb: Fb
) -> None:
    created = fapi.post(
        world.customer_a,
        "/portal/complaints",
        complaint_body(fb, appointment_id=str(fb.appt_a2), branch_id=str(world.branch_a1)),
    )
    assert created.status_code == 201 and created.json()["branch_name"] == "Test Branch A2"


def test_a_customer_cannot_complain_about_someone_elses_appointment(
    fapi: Api, world: World, fb: Fb
) -> None:
    response = fapi.post(
        world.customer_a,
        "/portal/complaints",
        complaint_body(fb, appointment_id=str(fb.appt_other)),
    )
    assert response.status_code == 404


def test_customer_isolation_between_customers(fapi: Api, world: World, p4: P4, fb: Fb) -> None:
    created = submit_complaint(fapi, world.customer_a, world, fb)
    other = p4.other_customer_login
    assert fapi.get(other, "/portal/complaints").json() == []
    assert fapi.get(other, f"/portal/complaints/{created['id']}").status_code == 404
    assert (
        fapi.post(other, f"/portal/complaints/{created['id']}/messages", {"body": "hi"}).status_code
        == 404
    )
    assert (
        fapi.post(
            other, f"/portal/complaints/{created['id']}/reopen", {"reason": "please"}
        ).status_code
        == 404
    )


def test_people_without_a_customer_role_cannot_use_the_portal_routes(
    fapi: Api, world: World, fb: Fb
) -> None:
    assert fapi.post(world.no_access, "/portal/complaints", complaint_body(fb)).status_code == 403
    assert (
        fapi.get(world.staff_a1, "/portal/complaints").status_code == 403
    )  # staff are not customers
    assert fapi.get(world.manager_a1, "/portal/reviews").status_code == 403


# -------------------------------------------------------------------------------------- the lifecycle
def test_full_lifecycle_with_internal_notes_that_the_customer_never_sees(
    fapi: Api, admin: Connection, world: World, p4: P4, fb: Fb
) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    manager, customer = world.manager_a1, world.customer_a

    assert status_of(fapi, manager, cid, "UNDER_REVIEW").status_code == 200
    assigned = fapi.post(
        manager,
        f"/complaints/{cid}/assign",
        {"staff_id": str(p4.self_staff), "note": "please check"},
    )
    assert assigned.status_code == 200, assigned.text
    assert (
        assigned.json()["status"] == "ASSIGNED"
        and assigned.json()["assigned_staff_name"] == "Staff Login A1"
    )
    assert len(notifications(admin, world.staff_a1, "complaint_assigned")) == 1
    assert status_of(fapi, manager, cid, "IN_PROGRESS").status_code == 200

    internal = fapi.post(
        manager,
        f"/complaints/{cid}/messages",
        {"visibility": "internal", "body": "Stylist was rushed."},
    )
    assert internal.status_code == 201
    reply = fapi.post(
        manager,
        f"/complaints/{cid}/messages",
        {"visibility": "customer", "body": "We are looking into it."},
    )
    assert reply.status_code == 201
    assert len(notifications(admin, customer, "complaint_message")) == 1

    seen = fapi.get(customer, f"/portal/complaints/{cid}").json()
    assert [m["body"] for m in seen["messages"]] == [
        "We are looking into it."
    ]  # never the internal note
    assert "rushed" not in str(seen)

    # asking for information needs the question, tells the customer, and the customer's reply reopens the review
    assert status_of(fapi, manager, cid, "WAITING_FOR_CUSTOMER").status_code == 422
    asked = status_of(
        fapi, manager, cid, "WAITING_FOR_CUSTOMER", reason="Which day was your visit?"
    )
    assert asked.status_code == 200
    assert len(notifications(admin, customer, "complaint_info_requested")) == 1
    answered = fapi.post(customer, f"/portal/complaints/{cid}/messages", {"body": "Last Monday."})
    assert answered.status_code == 200 and answered.json()["status"] == "UNDER_REVIEW"

    # resolving needs the resolution, only then is it shown to the customer
    assert status_of(fapi, manager, cid, "RESOLVED").status_code == 422
    resolved = status_of(fapi, manager, cid, "RESOLVED", resolution_notes="Redone free of charge.")
    assert resolved.status_code == 200, resolved.text
    assert len(notifications(admin, customer, "complaint_resolved")) == 1
    view = fapi.get(customer, f"/portal/complaints/{cid}").json()
    assert view["status"] == "RESOLVED" and view["resolution_notes"] == "Redone free of charge."
    assert view["can_reopen"] is True

    history = fapi.get(manager, f"/complaints/{cid}").json()["history"]
    assert [h["to_status"] for h in history] == [
        "SUBMITTED",
        "UNDER_REVIEW",
        "ASSIGNED",
        "IN_PROGRESS",
        "WAITING_FOR_CUSTOMER",
        "UNDER_REVIEW",
        "RESOLVED",
    ]
    assert (
        history[-1]["reason"] == "Redone free of charge." and history[-1]["actor_name"] is not None
    )
    actions = audit_actions(admin, cid)
    assert "complaint.assigned" in actions and "complaint.status_changed" in actions
    assert (
        actions.count("complaint.message_added") == 3
    )  # internal, customer-visible, the customer's reply

    # the customer reopens within the window; the manager closes it; a closed complaint is final
    reopened = fapi.post(customer, f"/portal/complaints/{cid}/reopen", {"reason": "Still patchy"})
    assert reopened.status_code == 200 and reopened.json()["status"] == "REOPENED"
    assert (
        status_of(fapi, manager, cid, "RESOLVED", resolution_notes="Second fix done.").status_code
        == 200
    )
    assert status_of(fapi, manager, cid, "CLOSED").status_code == 200
    assert status_of(fapi, manager, cid, "UNDER_REVIEW").status_code == 409
    closed = fapi.post(customer, f"/portal/complaints/{cid}/messages", {"body": "one more"})
    assert closed.status_code == 409
    assert (
        fapi.post(
            manager, f"/complaints/{cid}/messages", {"visibility": "internal", "body": "late note"}
        ).status_code
        == 409
    )


def test_arbitrary_status_changes_are_rejected(fapi: Api, world: World, p4: P4, fb: Fb) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    manager = world.manager_a1
    assert status_of(fapi, manager, cid, "IN_PROGRESS").status_code == 409  # not from SUBMITTED
    assert (
        status_of(fapi, manager, cid, "CLOSED").status_code == 409
    )  # only after resolving or rejecting
    assert status_of(fapi, manager, cid, "REOPENED").status_code == 409
    assert status_of(fapi, manager, cid, "SUBMITTED").status_code == 409
    assert (
        status_of(fapi, manager, cid, "ASSIGNED").status_code == 403
    )  # needs a staff member: use /assign
    rejected = status_of(fapi, manager, cid, "REJECTED", resolution_notes="Not about our salon.")
    assert rejected.status_code == 200
    assert status_of(fapi, manager, cid, "IN_PROGRESS").status_code == 409
    # a manager may reopen a rejected complaint at any time; a customer may not reopen a rejected one
    assert (
        fapi.post(
            world.customer_a, f"/portal/complaints/{cid}/reopen", {"reason": "please"}
        ).status_code
        == 409
    )
    assert status_of(fapi, manager, cid, "REOPENED", reason="Reviewed again").status_code == 200


def test_the_customer_reopen_window_is_enforced_but_managers_can_always_reopen(
    fapi: Api, admin: Connection, world: World, fb: Fb
) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    assert (
        status_of(fapi, world.manager_a1, cid, "RESOLVED", resolution_notes="Done.").status_code
        == 200
    )
    admin.execute(
        text(
            "UPDATE salonos.complaints SET resolved_at = now() - interval '15 days' WHERE id = :c"
        ),
        {"c": cid},
    )
    admin.commit()
    late = fapi.post(world.customer_a, f"/portal/complaints/{cid}/reopen", {"reason": "Still bad"})
    assert late.status_code == 409 and "14 days" in late.json()["error"]["message"]
    assert fapi.get(world.customer_a, f"/portal/complaints/{cid}").json()["can_reopen"] is False
    reopened = status_of(fapi, world.manager_a1, cid, "REOPENED", reason="Goodwill")
    assert reopened.status_code == 200
    assert "complaint.reopened" in audit_actions(admin, cid)


def test_the_reopen_window_is_configurable_by_the_owner(
    fapi: Api, admin: Connection, world: World, fb: Fb
) -> None:
    put = fapi.put(
        world.owner_a, "/feedback-settings", {"public_review_url": None, "complaint_reopen_days": 2}
    )
    assert put.status_code == 200
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    assert (
        status_of(fapi, world.manager_a1, cid, "RESOLVED", resolution_notes="Done.").status_code
        == 200
    )
    admin.execute(
        text("UPDATE salonos.complaints SET resolved_at = now() - interval '3 days' WHERE id = :c"),
        {"c": cid},
    )
    admin.commit()
    assert (
        fapi.post(
            world.customer_a, f"/portal/complaints/{cid}/reopen", {"reason": "not ok"}
        ).status_code
        == 409
    )


# -------------------------------------------------------------------------------- branches and assignment
def test_cross_branch_assignment_is_rejected(fapi: Api, world: World, p4: P4, fb: Fb) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    response = fapi.post(
        world.manager_a1, f"/complaints/{cid}/assign", {"staff_id": str(p4.stylist_a2)}
    )
    assert (
        response.status_code == 409
        and "does not work at this complaint" in response.json()["error"]["message"]
    )
    same_branch = fapi.post(
        world.owner_a, f"/complaints/{cid}/assign", {"staff_id": str(p4.stylist1)}
    )
    assert (
        same_branch.status_code == 200
    )  # the Owner has organization-wide access, still the same branch rule


def test_a_manager_never_reaches_another_branchs_complaints(
    fapi: Api, world: World, p4: P4, fb: Fb
) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    foreign = fb.manager_a2
    assert fapi.get(foreign, "/complaints").json()["items"] == []
    assert fapi.get(foreign, f"/complaints/{cid}").status_code == 404
    assert (
        fapi.get(foreign, "/complaints", branch_id=str(world.branch_a1)).json()["total"] == 0
    )  # no id trick
    assert fapi.get(foreign, "/complaints/summary").json()["open_total"] == 0
    assert status_of(fapi, foreign, cid, "UNDER_REVIEW").status_code == 404
    assert (
        fapi.post(
            foreign, f"/complaints/{cid}/assign", {"staff_id": str(p4.stylist_a2)}
        ).status_code
        == 404
    )
    assert fapi.patch(foreign, f"/complaints/{cid}", {"priority": "urgent"}).status_code == 404
    assert (
        fapi.post(
            foreign, f"/complaints/{cid}/messages", {"visibility": "internal", "body": "x"}
        ).status_code
        == 404
    )
    # a complaint at A2 is invisible to the A1 manager the same way
    a2 = fapi.post(
        world.customer_a, "/portal/complaints", complaint_body(fb, appointment_id=str(fb.appt_a2))
    ).json()["id"]
    assert fapi.get(world.manager_a1, f"/complaints/{a2}").status_code == 404
    assert fapi.get(fb.manager_a2, f"/complaints/{a2}").status_code == 200


def test_another_organization_cannot_reach_the_complaints(
    fapi: Api, client: Any, world: World, fb: Fb
) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    assert fapi.get(world.owner_b, f"/complaints/{cid}").status_code == 403
    assert fapi.get(world.owner_b, "/complaints").status_code == 403
    assert fapi.get(world.owner_b, "/reviews").status_code == 403
    assert fapi.get(world.owner_b, "/feedback-settings").status_code == 403


def test_owner_filters_search_and_summary(fapi: Api, world: World, p4: P4, fb: Fb) -> None:
    first = submit_complaint(fapi, world.customer_a, world, fb, subject="Colour uneven")
    second = fapi.post(
        world.customer_a,
        "/portal/complaints",
        complaint_body(
            fb,
            subject="Waited an hour",
            category_id=str(fb.categories["Appointment delays"]),
            appointment_id=str(fb.appt_a2),
        ),
    ).json()
    owner = world.owner_a
    assert (
        fapi.patch(owner, f"/complaints/{first['id']}", {"priority": "urgent"}).status_code == 200
    )
    everything = fapi.get(owner, "/complaints").json()
    assert everything["total"] == 2 and {i["id"] for i in everything["items"]} == {
        first["id"],
        second["id"],
    }
    assert everything["items"][0]["customer_name"] == "Customer Login"
    assert fapi.get(owner, "/complaints", branch_id=str(world.branch_a2)).json()["total"] == 1
    assert fapi.get(owner, "/complaints", priority="urgent").json()["total"] == 1
    assert (
        fapi.get(owner, "/complaints", category_id=str(fb.categories["Appointment delays"])).json()[
            "total"
        ]
        == 1
    )
    assert fapi.get(owner, "/complaints", q="waited").json()["total"] == 1
    assert (
        fapi.get(owner, "/complaints", q="Customer Login").json()["total"] == 2
    )  # customer name search
    assert fapi.get(owner, "/complaints", status="SUBMITTED").json()["total"] == 2
    assert fapi.get(owner, "/complaints", status="CLOSED").json()["total"] == 0
    assert fapi.get(owner, "/complaints", unassigned="true").json()["total"] == 2
    assert fapi.get(owner, "/complaints", date_from="2999-01-01").json()["total"] == 0
    summary = fapi.get(owner, "/complaints/summary").json()
    assert (
        summary["open_total"] == 2
        and summary["unassigned"] == 2
        and summary["by_priority"]["urgent"] == 1
    )
    assert fapi.get(owner, "/complaints", limit=1).json()["total"] == 2


def test_priority_due_date_and_category_are_manager_changes(
    fapi: Api, admin: Connection, world: World, fb: Fb
) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    changed = fapi.patch(
        world.manager_a1,
        f"/complaints/{cid}",
        {
            "priority": "high",
            "due_at": "2031-01-01T00:00:00Z",
            "category_id": str(fb.categories["Other"]),
        },
    )
    assert changed.status_code == 200
    body = changed.json()
    assert (
        body["priority"] == "high"
        and body["due_at"].startswith("2031-01-01")
        and body["category_name"] == "Other"
    )
    assert (
        fapi.patch(world.manager_a1, f"/complaints/{cid}", {"clear_due_at": True}).json()["due_at"]
        is None
    )
    assert (
        fapi.patch(world.customer_a, f"/complaints/{cid}", {"priority": "low"}).status_code == 403
    )
    assert fapi.patch(world.staff_a1, f"/complaints/{cid}", {"priority": "low"}).status_code == 403
    assert fapi.patch(fb.front_desk, f"/complaints/{cid}", {"priority": "low"}).status_code == 403
    assert "complaint.updated" in audit_actions(admin, cid)
    # a due date is only stored: nothing escalates or notifies on it
    assert notifications(admin, world.manager_a1, "complaint_overdue") == []


# --------------------------------------------------------------------------------------- staff and front desk
def test_staff_see_only_the_complaints_they_are_involved_in(
    fapi: Api, admin: Connection, world: World, p4: P4, fb: Fb
) -> None:
    about_visit = fapi.post(
        world.customer_a,
        "/portal/complaints",
        complaint_body(fb, appointment_id=str(fb.appt_done)),  # the visit was served by self_staff
    ).json()["id"]
    unrelated = submit_complaint(fapi, world.customer_a, world, fb, subject="Parking")["id"]
    involved, outsider = world.staff_a1, p4.other_staff

    seen = fapi.get(involved, "/complaints").json()
    assert [c["id"] for c in seen["items"]] == [about_visit]
    assert fapi.get(outsider, "/complaints").json()["items"] == []
    assert fapi.get(involved, f"/complaints/{unrelated}").status_code == 404
    assert fapi.get(outsider, f"/complaints/{about_visit}").status_code == 404

    # involved staff: customer-visible thread yes, management's internal notes no, their own notes yes
    fapi.post(
        world.manager_a1,
        f"/complaints/{about_visit}/messages",
        {"visibility": "internal", "body": "Management only"},
    )
    fapi.post(
        world.manager_a1,
        f"/complaints/{about_visit}/messages",
        {"visibility": "customer", "body": "Hello customer"},
    )
    mine = fapi.post(
        involved,
        f"/complaints/{about_visit}/messages",
        {"visibility": "internal", "body": "My side of it"},
    )
    assert mine.status_code == 201
    detail = fapi.get(involved, f"/complaints/{about_visit}").json()
    assert [m["body"] for m in detail["messages"]] == ["Hello customer", "My side of it"]
    assert (
        detail["can_manage"] is False
        and detail["can_resolve"] is False
        and detail["can_note"] is True
    )
    assert detail["history"] == []  # the history belongs to management
    manager_view = fapi.get(world.manager_a1, f"/complaints/{about_visit}").json()
    assert [m["body"] for m in manager_view["messages"]] == [
        "Management only",
        "Hello customer",
        "My side of it",
    ]
    assert "Management only" not in str(
        fapi.get(world.customer_a, f"/portal/complaints/{about_visit}").json()
    )
    assert "My side of it" not in str(
        fapi.get(world.customer_a, f"/portal/complaints/{about_visit}").json()
    )

    # staff cannot reply to the customer, change a status, assign or log complaints
    assert (
        fapi.post(
            involved, f"/complaints/{about_visit}/messages", {"visibility": "customer", "body": "x"}
        ).status_code
        == 403
    )
    assert status_of(fapi, involved, about_visit, "IN_PROGRESS").status_code == 403
    assert (
        fapi.post(
            involved, f"/complaints/{about_visit}/assign", {"staff_id": str(p4.self_staff)}
        ).status_code
        == 403
    )
    assert fapi.get(involved, "/complaints/summary").status_code == 403
    # staff who is not involved cannot write notes on it
    assert (
        fapi.post(
            outsider, f"/complaints/{about_visit}/messages", {"visibility": "internal", "body": "x"}
        ).status_code
        == 404
    )


def test_a_staff_member_assigned_to_a_complaint_is_involved(
    fapi: Api, world: World, p4: P4, fb: Fb
) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    assert fapi.get(p4.other_staff, f"/complaints/{cid}").status_code == 404
    assert (
        fapi.post(
            world.manager_a1, f"/complaints/{cid}/assign", {"staff_id": str(p4.other_staff_member)}
        ).status_code
        == 200
    )
    assert fapi.get(p4.other_staff, f"/complaints/{cid}").status_code == 200
    assert fapi.get(world.staff_a1, f"/complaints/{cid}").status_code == 404


def test_front_desk_logs_a_complaint_for_a_walk_in_customer(
    fapi: Api, admin: Connection, world: World, p4: P4, fb: Fb
) -> None:
    body = {
        "customer_id": str(p4.customer),
        "branch_id": str(world.branch_a1),
        "category_id": str(fb.categories["Billing issues"]),
        "subject": "Charged twice",
        "description": "Walk-in customer says the card was charged twice.",
    }
    logged = fapi.post(fb.front_desk, "/complaints", body)
    assert logged.status_code == 201, logged.text
    detail = logged.json()
    assert (
        detail["submitted_via"] == "staff"
        and detail["status"] == "SUBMITTED"
        and detail["customer_name"] == "Test Walk In Customer"
    )
    assert detail["can_manage"] is False and detail["can_resolve"] is False
    assert len(notifications(admin, world.manager_a1, "complaint_submitted")) == 1
    # front desk sees the complaint but cannot assign, resolve, reprioritise or read internal notes
    cid = detail["id"]
    assert fapi.get(fb.front_desk, f"/complaints/{cid}").status_code == 200
    assert (
        fapi.post(
            fb.front_desk, f"/complaints/{cid}/assign", {"staff_id": str(p4.stylist1)}
        ).status_code
        == 403
    )
    assert (
        status_of(fapi, fb.front_desk, cid, "RESOLVED", resolution_notes="done").status_code == 403
    )
    fapi.post(
        world.manager_a1,
        f"/complaints/{cid}/messages",
        {"visibility": "internal", "body": "Manager only"},
    )
    assert "Manager only" not in str(fapi.get(fb.front_desk, f"/complaints/{cid}").json())
    # a manager can log one too; a customer, plain staff and another branch's front desk cannot
    assert fapi.post(world.manager_a1, "/complaints", body).status_code == 201
    assert fapi.post(world.customer_a, "/complaints", body).status_code == 403
    assert fapi.post(world.staff_a1, "/complaints", body).status_code == 403
    assert fapi.post(fb.manager_a2, "/complaints", body).status_code == 403  # logging is per branch
    # only a manager can set the priority while logging
    assert (
        fapi.post(fb.front_desk, "/complaints", {**body, "priority": "urgent"}).status_code == 403
    )
    assert (
        fapi.post(world.manager_a1, "/complaints", {**body, "priority": "urgent"}).status_code
        == 201
    )


def test_unknown_fields_cannot_forge_tenant_keys_or_states(fapi: Api, world: World, fb: Fb) -> None:
    forged = complaint_body(
        fb,
        branch_id=str(world.branch_a1),
        organization_id=str(world.org_b),
        status="RESOLVED",
        priority="urgent",
    )
    assert fapi.post(world.customer_a, "/portal/complaints", forged).status_code == 422
    assert (
        fapi.post(
            world.customer_a,
            "/portal/complaints",
            complaint_body(fb, branch_id=str(world.branch_b1)),
        ).status_code
        == 404
    )


# ---------------------------------------------------------------------------------------------- categories
def test_category_management_is_owner_only_and_deactivated_categories_cannot_be_used(
    fapi: Api, admin: Connection, world: World, fb: Fb
) -> None:
    created = fapi.post(
        world.owner_a, "/complaint-categories", {"name": "Waiting room", "description": "Comfort"}
    )
    assert created.status_code == 201
    assert (
        fapi.post(world.owner_a, "/complaint-categories", {"name": " waiting ROOM "}).status_code
        == 409
    )
    assert fapi.post(world.manager_a1, "/complaint-categories", {"name": "Nope"}).status_code == 403
    assert (
        fapi.patch(
            world.manager_a1, f"/complaint-categories/{created.json()['id']}", {"is_active": False}
        ).status_code
        == 403
    )
    renamed = fapi.patch(
        world.owner_a, f"/complaint-categories/{created.json()['id']}", {"name": "Waiting area"}
    )
    assert renamed.json()["name"] == "Waiting area"
    assert (
        fapi.patch(
            world.owner_a, f"/complaint-categories/{created.json()['id']}", {"is_active": False}
        ).status_code
        == 200
    )
    names = {c["name"] for c in fapi.get(world.customer_a, "/portal/complaint-categories").json()}
    assert "Waiting area" not in names  # customers see active categories only
    assert "Waiting area" in {
        c["name"] for c in fapi.get(world.manager_a1, "/complaint-categories").json()
    }
    refused = fapi.post(
        world.customer_a,
        "/portal/complaints",
        complaint_body(fb, category_id=created.json()["id"], branch_id=str(world.branch_a1)),
    )
    assert refused.status_code == 409
    assert fapi.get(world.customer_a, "/complaint-categories").status_code == 403


def test_a_new_organization_gets_the_default_categories(admin: Connection) -> None:
    org = uuid.UUID(
        str(
            admin.execute(
                text(
                    "INSERT INTO salonos.organizations (name, slug) VALUES ('Cat Org', :s) RETURNING id"
                ),
                {"s": f"cat-{uuid.uuid4().hex[:8]}"},
            ).scalar_one()
        )
    )
    count = admin.execute(
        text("SELECT count(*) FROM salonos.complaint_categories WHERE organization_id = :o"),
        {"o": org},
    ).scalar_one()
    settings = admin.execute(
        text(
            "SELECT complaint_reopen_days FROM salonos.feedback_settings WHERE organization_id = :o"
        ),
        {"o": org},
    ).scalar_one()
    assert count == 8 and settings == 14
    admin.rollback()
