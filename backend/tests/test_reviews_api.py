"""Phase 9: customer reviews, moderation, the public-review link and the feedback settings. Synthetic data only."""

from typing import Any

from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.feedback_helpers import Fb
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.test_complaints_api import audit_actions, notifications


def review(api: Api, who: Any, appointment: Any, rating: int = 5, **extra: Any) -> Any:
    return api.post(
        who, "/portal/reviews", {"appointment_id": str(appointment), "rating": rating, **extra}
    )


def test_a_customer_reviews_a_completed_appointment_once(
    fapi: Api, admin: Connection, world: World, p4: P4, fb: Fb
) -> None:
    eligible = fapi.get(world.customer_a, "/portal/reviews/eligible").json()
    ids = {e["appointment_id"] for e in eligible}
    assert ids == {
        str(fb.appt_done),
        str(fb.appt_done_2),
        str(fb.appt_a2),
    }  # not the pending one, not someone else's
    assert eligible[0]["services"] == ["Known Duration Service"]

    created = review(
        fapi, world.customer_a, fb.appt_done, 4, feedback="Lovely cut", service_id=str(p4.svc_known)
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["rating"] == 4 and body["original_rating"] == 4 and body["can_edit"] is True
    assert body["branch_name"] == "Test Branch A1" and body["staff_name"] == "Staff Login A1"
    assert "status" not in body  # the customer never sees or chooses a moderation status

    assert (
        review(fapi, world.customer_a, fb.appt_done, 2).status_code == 409
    )  # one review per appointment
    assert review(fapi, world.customer_a, fb.appt_pending).status_code == 409  # not completed
    assert review(fapi, world.customer_a, fb.appt_other).status_code == 404  # someone else's visit
    assert review(fapi, p4.other_customer_login, fb.appt_done).status_code == 404
    assert review(fapi, world.customer_a, fb.appt_done_2, 6).status_code == 422
    assert review(fapi, world.customer_a, fb.appt_done_2, 0).status_code == 422
    assert (
        review(fapi, world.customer_a, fb.appt_done_2, 3, status="PUBLISHED").status_code == 422
    )  # cannot set it
    assert (
        review(
            fapi, world.customer_a, fb.appt_done_2, 3, branch_id=str(world.branch_a2)
        ).status_code
        == 422
    )
    other_service = review(
        fapi, world.customer_a, fb.appt_done_2, 3, service_id="00000000-0000-0000-0000-000000000000"
    )
    assert other_service.status_code in (409, 422)  # a service that was not on the appointment

    mine = fapi.get(world.customer_a, "/portal/reviews").json()
    assert [r["id"] for r in mine] == [body["id"]]
    assert fapi.get(p4.other_customer_login, "/portal/reviews").json() == []
    assert "review.submitted" in audit_actions(admin, body["id"])
    assert eligible and str(fb.appt_done) not in {
        e["appointment_id"] for e in fapi.get(world.customer_a, "/portal/reviews/eligible").json()
    }


def test_a_review_can_be_edited_once_within_24_hours_and_the_original_is_kept(
    fapi: Api, admin: Connection, world: World, fb: Fb
) -> None:
    created = review(fapi, world.customer_a, fb.appt_done, 2, feedback="Not great").json()
    edited = fapi.patch(
        world.customer_a,
        f"/portal/reviews/{created['id']}",
        {"rating": 4, "feedback": "Better on reflection"},
    )
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["rating"] == 4 and body["feedback"] == "Better on reflection"
    assert body["original_rating"] == 2 and body["original_feedback"] == "Not great"  # preserved
    assert body["edited_at"] is not None and body["can_edit"] is False
    assert (
        fapi.patch(world.customer_a, f"/portal/reviews/{created['id']}", {"rating": 5}).status_code
        == 409
    )
    manager_view = fapi.get(world.manager_a1, f"/reviews/{created['id']}").json()
    assert manager_view["original_rating"] == 2 and manager_view["original_feedback"] == "Not great"
    assert "review.edited" in audit_actions(admin, created["id"])

    late = review(fapi, world.customer_a, fb.appt_done_2, 1).json()
    # created_at is immutable through the application; the test backdates it with the guard switched off
    admin.execute(text("ALTER TABLE salonos.reviews DISABLE TRIGGER USER"))
    admin.execute(
        text("UPDATE salonos.reviews SET created_at = now() - interval '25 hours' WHERE id = :r"),
        {"r": late["id"]},
    )
    admin.execute(text("ALTER TABLE salonos.reviews ENABLE TRIGGER USER"))
    admin.commit()
    refused = fapi.patch(world.customer_a, f"/portal/reviews/{late['id']}", {"rating": 5})
    assert refused.status_code == 409 and "24 hours" in refused.json()["error"]["message"]
    assert fapi.get(world.customer_a, "/portal/reviews").json()[0]["can_edit"] in (True, False)


def test_a_review_can_be_withdrawn_but_never_deleted(
    fapi: Api, admin: Connection, world: World, fb: Fb
) -> None:
    created = review(fapi, world.customer_a, fb.appt_done, 1, feedback="Awful").json()
    withdrawn = fapi.post(world.customer_a, f"/portal/reviews/{created['id']}/withdraw")
    assert (
        withdrawn.status_code == 200
        and withdrawn.json()["withdrawn"] is True
        and withdrawn.json()["can_edit"] is False
    )
    assert (
        fapi.post(world.customer_a, f"/portal/reviews/{created['id']}/withdraw").status_code == 409
    )
    assert (
        fapi.patch(world.customer_a, f"/portal/reviews/{created['id']}", {"rating": 3}).status_code
        == 409
    )
    row = fapi.get(world.manager_a1, f"/reviews/{created['id']}").json()
    assert (
        row["withdrawn_at"] is not None and row["feedback"] == "Awful"
    )  # management keeps the record
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.reviews WHERE id = :r"), {"r": created["id"]}
        ).scalar_one()
        == 1
    )
    assert "review.withdrawn" in audit_actions(admin, created["id"])


def test_only_the_customer_can_edit_or_withdraw_their_review(
    fapi: Api, world: World, p4: P4, fb: Fb
) -> None:
    created = review(fapi, world.customer_a, fb.appt_done, 3).json()
    path = f"/portal/reviews/{created['id']}"
    for who in (p4.other_customer_login,):
        assert fapi.patch(who, path, {"rating": 1}).status_code == 404
        assert fapi.post(who, path + "/withdraw").status_code == 404
    for who in (world.manager_a1, world.staff_a1, fb.front_desk):
        assert fapi.patch(who, path, {"rating": 1}).status_code == 403
        assert fapi.post(who, path + "/withdraw").status_code == 403
    assert (
        fapi.patch(world.owner_a, path, {"rating": 1}).status_code == 404
    )  # no customer record of their own


def test_moderation_workflow_and_history(
    fapi: Api, admin: Connection, world: World, fb: Fb
) -> None:
    rid = review(fapi, world.customer_a, fb.appt_done, 5, feedback="Wonderful").json()["id"]
    manager = world.manager_a1
    assert fapi.get(manager, f"/reviews/{rid}").json()["status"] == "PENDING"
    hidden = fapi.post(manager, f"/reviews/{rid}/moderate", {"to_status": "HIDDEN"})
    assert hidden.status_code == 422  # a reason is required
    assert (
        fapi.post(manager, f"/reviews/{rid}/moderate", {"to_status": "PENDING"}).status_code == 409
    )  # no such move
    published = fapi.post(manager, f"/reviews/{rid}/moderate", {"to_status": "PUBLISHED"})
    assert published.status_code == 200 and published.json()["status"] == "PUBLISHED"
    flagged = fapi.post(
        manager, f"/reviews/{rid}/moderate", {"to_status": "FLAGGED", "reason": "Possible spam"}
    )
    assert flagged.status_code == 200
    assert (
        fapi.post(
            manager, f"/reviews/{rid}/moderate", {"to_status": "FLAGGED", "reason": "again"}
        ).status_code
        == 409
    )
    detail = fapi.post(
        manager, f"/reviews/{rid}/moderate", {"to_status": "REJECTED", "reason": "Not a customer"}
    ).json()
    assert [h["to_status"] for h in detail["history"]] == [
        "PENDING",
        "PUBLISHED",
        "FLAGGED",
        "REJECTED",
    ]
    assert detail["history"][-1]["reason"] == "Not a customer"
    assert detail["feedback"] == "Wonderful"  # moderation never touches the customer's words
    assert "review.moderated" in audit_actions(admin, rid)
    # nobody is told about moderation decisions
    assert notifications(admin, world.customer_a, "review_moderated") == []


def test_moderation_is_limited_to_authorized_people_and_branches(
    fapi: Api, world: World, p4: P4, fb: Fb
) -> None:
    rid = review(fapi, world.customer_a, fb.appt_done, 5).json()["id"]
    body = {"to_status": "PUBLISHED"}
    assert fapi.post(world.customer_a, f"/reviews/{rid}/moderate", body).status_code == 403
    assert fapi.post(world.staff_a1, f"/reviews/{rid}/moderate", body).status_code == 403
    assert fapi.post(fb.front_desk, f"/reviews/{rid}/moderate", body).status_code == 403
    assert (
        fapi.post(fb.manager_a2, f"/reviews/{rid}/moderate", body).status_code == 404
    )  # another branch
    assert fapi.get(fb.manager_a2, f"/reviews/{rid}").status_code == 404
    assert fapi.get(fb.manager_a2, "/reviews").json()["total"] == 0
    assert fapi.get(fb.manager_a2, "/reviews", branch_id=str(world.branch_a1)).json()["total"] == 0
    assert fapi.get(world.owner_b, f"/reviews/{rid}").status_code == 403
    assert fapi.post(world.manager_a1, f"/reviews/{rid}/moderate", body).status_code == 200
    assert (
        fapi.post(
            world.owner_a, f"/reviews/{rid}/moderate", {"to_status": "HIDDEN", "reason": "test"}
        ).status_code
        == 200
    )


def test_staff_see_only_published_reviews_about_themselves_without_the_customer(
    fapi: Api, world: World, p4: P4, fb: Fb
) -> None:
    about_me = review(fapi, world.customer_a, fb.appt_done, 4, feedback="Great stylist").json()[
        "id"
    ]  # self_staff
    about_other = review(fapi, p4.other_customer_login, fb.appt_other, 5, feedback="Nice").json()[
        "id"
    ]  # stylist1
    staff = world.staff_a1
    assert fapi.get(staff, "/reviews").json()["items"] == []  # nothing is shown before moderation
    assert fapi.get(staff, f"/reviews/{about_me}").status_code == 404
    for rid in (about_me, about_other):
        assert (
            fapi.post(
                world.manager_a1, f"/reviews/{rid}/moderate", {"to_status": "PUBLISHED"}
            ).status_code
            == 200
        )
    listing = fapi.get(staff, "/reviews").json()
    assert [r["id"] for r in listing["items"]] == [about_me]  # never another staff member's review
    row = listing["items"][0]
    assert (
        row["customer_name"] is None and row["rating"] == 4 and row["feedback"] == "Great stylist"
    )
    assert row["can_moderate"] is False and row["can_respond"] is False
    assert fapi.get(staff, f"/reviews/{about_other}").status_code == 404
    assert fapi.get(p4.other_staff, "/reviews").json()["items"] == []
    # hiding it again removes it from the staff member's view
    assert (
        fapi.post(
            world.manager_a1,
            f"/reviews/{about_me}/moderate",
            {"to_status": "HIDDEN", "reason": "not suitable"},
        ).status_code
        == 200
    )
    assert fapi.get(staff, "/reviews").json()["items"] == []
    # management sees the customer; staff cannot respond, moderate or open complaints from reviews
    assert (
        fapi.get(world.manager_a1, f"/reviews/{about_me}").json()["customer_name"]
        == "Customer Login"
    )
    assert fapi.post(staff, f"/reviews/{about_me}/responses", {"body": "thanks"}).status_code == 403


def test_management_response_keeps_the_original_and_tells_the_customer(
    fapi: Api, admin: Connection, world: World, fb: Fb
) -> None:
    rid = review(fapi, world.customer_a, fb.appt_done, 2, feedback="Long wait").json()["id"]
    responded = fapi.post(
        world.manager_a1, f"/reviews/{rid}/responses", {"body": "Sorry about the wait."}
    )
    assert responded.status_code == 201
    detail = responded.json()
    assert (
        detail["feedback"] == "Long wait"
        and detail["responses"][0]["body"] == "Sorry about the wait."
    )
    assert len(notifications(admin, world.customer_a, "review_responded")) == 1
    mine = fapi.get(world.customer_a, "/portal/reviews").json()[0]
    assert mine["responses"][0]["body"] == "Sorry about the wait."
    assert fapi.post(world.staff_a1, f"/reviews/{rid}/responses", {"body": "x"}).status_code == 403
    assert (
        fapi.post(world.customer_a, f"/reviews/{rid}/responses", {"body": "x"}).status_code == 403
    )
    assert fapi.post(fb.manager_a2, f"/reviews/{rid}/responses", {"body": "x"}).status_code == 404
    assert (
        fapi.post(world.manager_a1, f"/reviews/{rid}/responses", {"body": "  "}).status_code == 422
    )
    assert "review.responded" in audit_actions(admin, rid)


def test_a_low_rating_alerts_management_and_opens_one_complaint_by_itself(
    fapi: Api, admin: Connection, world: World, fb: Fb
) -> None:
    low = review(fapi, world.customer_a, fb.appt_done, 2, feedback="Rude").json()["id"]
    high = review(fapi, world.customer_a, fb.appt_done_2, 5).json()["id"]
    sent = notifications(admin, world.manager_a1, "review_submitted")
    assert [t for _, t, _ in sent] == ["A customer left a low rating", "A customer left a review"]
    assert all("Rude" not in (b or "") + t for _, t, b in sent)
    assert notifications(admin, fb.manager_a2, "review_submitted") == []  # another branch
    # Stage 8 (F14): a rating of 3 or below opens ONE complaint by itself; a good rating opens none
    auto = fapi.get(world.manager_a1, "/complaints").json()
    assert auto["total"] == 1
    complaint = auto["items"][0]
    assert (
        complaint["review_id"] == low
        and complaint["submitted_via"] == "system"
        and complaint["customer_name"] == "Customer Login"
    )
    assert len(notifications(admin, world.manager_a1, "complaint_submitted")) == 1
    assert fapi.get(world.manager_a1, "/reviews", low_only="true").json()["total"] == 1
    body = {
        "category_id": str(fb.categories["Staff behaviour"]),
        "subject": "Follow up on a low rating",
        "description": "Call the customer.",
    }
    # a person may still take a review into the workflow, but never a second complaint for the same review
    assert fapi.post(world.manager_a1, f"/reviews/{low}/complaint", body).status_code == 409
    assert fapi.post(world.staff_a1, f"/reviews/{low}/complaint", body).status_code == 403
    assert fapi.post(fb.manager_a2, f"/reviews/{high}/complaint", body).status_code == 404


def test_review_filters(fapi: Api, world: World, p4: P4, fb: Fb) -> None:
    review(
        fapi,
        world.customer_a,
        fb.appt_done,
        5,
        feedback="Brilliant colour",
        service_id=str(p4.svc_known),
    )
    review(fapi, world.customer_a, fb.appt_a2, 2, feedback="Slow")
    review(fapi, p4.other_customer_login, fb.appt_other, 3)
    owner = world.owner_a
    assert fapi.get(owner, "/reviews").json()["total"] == 3
    assert fapi.get(owner, "/reviews", branch_id=str(world.branch_a2)).json()["total"] == 1
    assert fapi.get(owner, "/reviews", rating_max=2).json()["total"] == 1
    assert fapi.get(owner, "/reviews", rating_min=3, rating_max=5).json()["total"] == 2
    assert fapi.get(owner, "/reviews", service_id=str(p4.svc_known)).json()["total"] == 1
    assert fapi.get(owner, "/reviews", staff_id=str(p4.self_staff)).json()["total"] == 1
    assert fapi.get(owner, "/reviews", q="colour").json()["total"] == 1
    assert fapi.get(owner, "/reviews", status="PENDING").json()["total"] == 3
    assert fapi.get(owner, "/reviews", status="PUBLISHED").json()["total"] == 0
    assert fapi.get(owner, "/reviews", date_to="2000-01-01").json()["total"] == 0
    assert fapi.get(owner, "/reviews", rating_min=9).status_code == 422
    assert fapi.get(world.manager_a1, "/reviews").json()["total"] == 2  # branch A1 only


# --------------------------------------------------------------------------------------- the public link
def test_the_public_review_link_is_identical_for_every_customer_whatever_the_rating(
    fapi: Api, world: World, p4: P4, fb: Fb
) -> None:
    link = "https://reviews.example.test/our-salon"
    put = fapi.put(
        world.owner_a,
        "/feedback-settings",
        {"public_review_url": link, "complaint_reopen_days": 14},
    )
    assert put.status_code == 200 and put.json()["public_review_url"] == link
    before_any_review = fapi.get(world.customer_a, "/portal/review-link").json()
    assert before_any_review["url"] == link
    unhappy = review(fapi, world.customer_a, fb.appt_done, 1, feedback="Terrible")
    happy = review(fapi, p4.other_customer_login, fb.appt_other, 5, feedback="Great")
    assert unhappy.status_code == 201 and happy.status_code == 201
    for who in (world.customer_a, p4.other_customer_login):
        for branch in (None, world.branch_a1):
            params = {"branch_id": str(branch)} if branch else {}
            assert fapi.get(who, "/portal/review-link", **params).json()["url"] == link
    # the link never appears inside a review response, so it cannot depend on the review's rating
    assert "url" not in unhappy.json() and "url" not in happy.json()


def test_a_branch_link_overrides_the_organization_link_for_everyone_at_that_branch(
    fapi: Api, admin: Connection, world: World, p4: P4, fb: Fb
) -> None:
    org_link, branch_link = "https://reviews.example.test/org", "https://reviews.example.test/a1"
    assert (
        fapi.put(
            world.owner_a,
            "/feedback-settings",
            {"public_review_url": org_link, "complaint_reopen_days": 14},
        ).status_code
        == 200
    )
    put = fapi.put(
        world.owner_a,
        f"/feedback-settings/branches/{world.branch_a1}",
        {"public_review_url": branch_link},
    )
    assert put.status_code == 200
    assert {b["branch_name"]: b["public_review_url"] for b in put.json()["branches"]}[
        "Test Branch A1"
    ] == branch_link
    for who in (world.customer_a, p4.other_customer_login):
        assert (
            fapi.get(who, "/portal/review-link", branch_id=str(world.branch_a1)).json()["url"]
            == branch_link
        )
        assert (
            fapi.get(who, "/portal/review-link", branch_id=str(world.branch_a2)).json()["url"]
            == org_link
        )
        assert fapi.get(who, "/portal/review-link").json()["url"] == org_link
    cleared = fapi.put(
        world.owner_a, f"/feedback-settings/branches/{world.branch_a1}", {"public_review_url": None}
    )
    assert cleared.status_code == 200
    assert (
        fapi.get(world.customer_a, "/portal/review-link", branch_id=str(world.branch_a1)).json()[
            "url"
        ]
        == org_link
    )
    assert "feedback.branch_link_updated" in [
        r[0]
        for r in admin.execute(
            text("SELECT action FROM salonos.audit_logs WHERE action LIKE 'feedback.%'")
        )
    ]


def test_the_link_is_unset_until_the_owner_decides_and_must_be_a_safe_https_link(
    fapi: Api, world: World
) -> None:
    assert fapi.get(world.customer_a, "/portal/review-link").json() == {
        "url": None,
        "branch_id": None,
    }
    for bad in (
        "http://insecure.example.test/x",
        "javascript:alert(1)",
        "https://with space.test",
        "ftp://x.test/a",
        "https://" + "a" * 600,
    ):
        response = fapi.put(
            world.owner_a,
            "/feedback-settings",
            {"public_review_url": bad, "complaint_reopen_days": 14},
        )
        assert response.status_code == 422, bad
    assert (
        fapi.put(
            world.owner_a,
            "/feedback-settings",
            {"public_review_url": "", "complaint_reopen_days": 14},
        ).status_code
        == 200
    )
    assert (
        fapi.put(
            world.owner_a,
            "/feedback-settings",
            {"public_review_url": None, "complaint_reopen_days": 0},
        ).status_code
        == 422
    )


def test_feedback_settings_belong_to_the_owner_alone(fapi: Api, world: World, fb: Fb) -> None:
    body = {"public_review_url": "https://reviews.example.test/x", "complaint_reopen_days": 14}
    for who in (
        world.manager_a1,
        world.staff_a1,
        world.customer_a,
        fb.front_desk,
        world.accountant_a_all,
        world.no_access,
    ):
        assert fapi.get(who, "/feedback-settings").status_code == 403
        assert fapi.put(who, "/feedback-settings", body).status_code == 403
        assert (
            fapi.put(
                who, f"/feedback-settings/branches/{world.branch_a1}", {"public_review_url": None}
            ).status_code
            == 403
        )
    assert fapi.get(world.owner_a, "/feedback-settings").status_code == 200
    assert (
        fapi.put(
            world.owner_a,
            f"/feedback-settings/branches/{world.branch_b1}",
            {"public_review_url": None},
        ).status_code
        == 404
    )
