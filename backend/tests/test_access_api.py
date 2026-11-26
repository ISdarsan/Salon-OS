"""Role & access management API, end to end through HTTP, for every persona. Synthetic data only."""

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.helpers import KeyPair, Person, World, _grant, _person, legacy_holders
from tests.phase4_helpers import P4

DELEGATE = "delegate_staff_admin"


@dataclass(frozen=True)
class Cast:
    owner: Person
    manager_a1: Person
    manager_a2: Person
    manager_both: Person
    delegate_a1: Person  # Manager at A1 holding Staff administration there
    staff_a1: Person
    staff_a2: Person
    customer: Person
    suspended_manager: Person
    revoked_staff: Person
    reception: Person  # legacy Receptionist at A1
    accountant: Person  # legacy Accountant, organization-wide
    other_owner: Person
    nobody: Person


@pytest.fixture
def cast(admin: Connection, world: World, p4: P4) -> Cast:
    def make(label: str, role: str, *branches: uuid.UUID | None) -> Person:
        person = _person(admin, label)
        for branch in branches:
            _grant(admin, person, world.org_a, role, branch)
        return person

    # Legacy shape on purpose: several managers per branch exist in today's data and must keep working. The
    # single-holder trigger (0023) only guards new writes, so it is switched off for this seeding.
    with legacy_holders(admin):
        manager_a2 = make("api_mgr_a2", "branch_manager", world.branch_a2)
        both = make("api_mgr_both", "branch_manager", world.branch_a1, world.branch_a2)
        delegate = make("api_delegate", "branch_manager", world.branch_a1)
        _grant(admin, delegate, world.org_a, DELEGATE, world.branch_a1)
        staff_a2 = make("api_staff_a2", "staff", world.branch_a2)
        suspended = make("api_suspended", "branch_manager", world.branch_a1)
    revoked = make("api_revoked", "staff", world.branch_a1)
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'suspended' WHERE user_id = :u"),
        {"u": suspended.profile_id},
    )
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'revoked' WHERE user_id = :u"),
        {"u": revoked.profile_id},
    )
    admin.commit()
    return Cast(
        owner=world.owner_a, manager_a1=world.manager_a1, manager_a2=manager_a2, manager_both=both,
        delegate_a1=delegate, staff_a1=world.staff_a1, staff_a2=staff_a2, customer=world.customer_a,
        suspended_manager=suspended, revoked_staff=revoked, reception=p4.reception,
        accountant=world.accountant_a_all, other_owner=world.owner_b, nobody=world.no_access,
    )  # fmt: skip


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World) -> Api:
    return Api(client, keys, world.org_a)


def new_signed_in_person(admin: Connection, label: str) -> Person:
    person = _person(admin, label)
    admin.commit()
    return person


def codes(api: Api, method: str, path: str, people: list[Person], body: Any = None) -> list[int]:
    out = []
    for person in people:
        call = getattr(api, method)
        response = call(person, path, body) if method != "get" else call(person, path)
        out.append(response.status_code)
    return out


# =========================================================================== who may use the area at all
def test_only_owners_and_delegates_reach_user_management(api: Api, cast: Cast) -> None:
    allowed = [cast.owner, cast.delegate_a1]
    refused = [cast.manager_a1, cast.manager_a2, cast.manager_both, cast.staff_a1, cast.customer, cast.suspended_manager,
               cast.revoked_staff, cast.reception, cast.accountant, cast.other_owner, cast.nobody]  # fmt: skip
    for path in ("/access/roles", "/access/users"):
        assert codes(api, "get", path, allowed) == [200, 200]
        assert set(codes(api, "get", path, refused)) == {403}, path


def test_roles_follow_the_four_role_model_with_retired_roles_marked(api: Api, cast: Cast) -> None:
    owner_view = {r["key"]: r for r in api.get(cast.owner, "/access/roles").json()}
    assert (
        owner_view["branch_manager"]["label"] == "Manager"
    )  # D-03: the key stays, the label is Manager
    assert "customer" not in owner_view
    for key in ("owner", "branch_manager", "staff"):
        assert owner_view[key]["assignable"] and owner_view[key]["can_assign"]
    # Stage 3: the Accountant is a current role again (exactly one, organization-wide)
    assert (
        owner_view["accountant"]["assignable"] and owner_view["accountant"]["label"] == "Accountant"
    )
    for key in ("receptionist",):
        assert owner_view[key]["assignable"] is False and owner_view[key]["can_assign"] is False
        assert (
            owner_view[key]["label"].endswith("(retired)") and owner_view[key]["kind"] == "legacy"
        )
    assert owner_view[DELEGATE]["kind"] == "delegation"
    delegate_view = {r["key"]: r for r in api.get(cast.delegate_a1, "/access/roles").json()}
    assert [k for k, r in delegate_view.items() if r["can_assign"]] == ["staff"]


# =========================================================================== listing and scope
def test_the_owner_sees_everyone_and_a_delegate_only_staff_in_their_branch(
    api: Api, cast: Cast, admin: Connection
) -> None:
    owner_list = {
        u["profile_id"] for u in api.get(cast.owner, "/access/users", limit=200).json()["items"]
    }
    assert (
        str(cast.manager_a1.profile_id) in owner_list
        and str(cast.staff_a2.profile_id) in owner_list
    )
    assert str(cast.customer.profile_id) not in owner_list  # customers are not "users" here
    delegate_list = api.get(cast.delegate_a1, "/access/users", limit=200).json()["items"]
    ids = {u["profile_id"] for u in delegate_list}
    assert str(cast.staff_a1.profile_id) in ids
    assert str(cast.staff_a2.profile_id) not in ids  # another branch
    assert str(cast.manager_a1.profile_id) not in ids  # Managers are managed by Owners only
    assert str(cast.owner.profile_id) not in ids
    for item in delegate_list:  # staff, or the delegate's own row
        assert item["is_self"] or all(m["role_key"] == "staff" for m in item["memberships"])


def test_filters_search_and_unknown_people(api: Api, cast: Cast) -> None:
    by_role = api.get(cast.owner, "/access/users", role="staff", limit=200).json()["items"]
    assert by_role and all(any(m["role_key"] == "staff" for m in u["memberships"]) for u in by_role)
    by_status = api.get(cast.owner, "/access/users", status="suspended").json()["items"]
    assert [u["profile_id"] for u in by_status] == [str(cast.suspended_manager.profile_id)]
    assert api.get(cast.owner, "/access/users", q="zzz-nobody").json()["total"] == 0
    assert api.get(cast.owner, f"/access/users/{uuid.uuid4()}").status_code == 404
    assert api.get(cast.owner, "/access/users", status="bogus").status_code == 422


# =========================================================================== lookup of a signed-in account
def test_lookup_finds_only_existing_accounts_and_is_audited(
    api: Api, cast: Cast, admin: Connection
) -> None:
    person = new_signed_in_person(admin, "api_lookup")
    email = admin.execute(
        text("SELECT email FROM salonos.user_profiles WHERE id = :p"), {"p": person.profile_id}
    ).scalar_one()
    found = api.post(cast.owner, "/access/lookup", {"email": email}).json()
    assert found["found"] is True and found["profile_id"] == str(person.profile_id)
    missing = api.post(cast.owner, "/access/lookup", {"email": "nobody.here@example.test"}).json()
    assert missing["found"] is False and "sign in" in missing["note"]
    assert api.post(cast.delegate_a1, "/access/lookup", {"email": email}).json()["found"] is True
    for blocked in (
        cast.manager_a1,
        cast.staff_a1,
        cast.customer,
        cast.reception,
        cast.nobody,
        cast.other_owner,
    ):
        assert api.post(blocked, "/access/lookup", {"email": email}).status_code == 403
    assert api.post(cast.owner, "/access/lookup", {"email": "not-an-email"}).status_code == 422
    rows = admin.execute(
        text("SELECT metadata FROM salonos.audit_logs WHERE action = 'identity.lookup'")
    ).fetchall()
    assert rows and all(
        "email" not in r[0] and "email_sha256" in r[0] for r in rows
    )  # the address itself is never stored


# =========================================================================== assigning access
def assign(api: Api, who: Person, user: Person, role: str, *branches: uuid.UUID) -> Any:
    return api.post(
        who,
        "/access/memberships",
        {
            "user_id": str(user.profile_id),
            "role_key": role,
            "branch_ids": [str(b) for b in branches],
        },
    )


def test_the_owner_assigns_roles_and_branches(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    person = new_signed_in_person(admin, "api_assign_mgr")
    # Stage 3 rule: one active Manager per branch, so a seat that is taken is refused
    taken = assign(api, cast.owner, person, "branch_manager", world.branch_a1)
    assert taken.status_code == 409 and "only one active manager" in taken.text.lower()
    response = assign(api, cast.owner, person, "staff", world.branch_a1, world.branch_a2)
    assert (
        response.status_code == 201 and len(response.json()["changed"]) == 2
    )  # one membership per branch (D-08)
    again = assign(api, cast.owner, person, "staff", world.branch_a1)
    assert (
        again.status_code == 201
        and again.json()["changed"] == []
        and len(again.json()["unchanged"]) == 1
    )  # idempotent
    owner_candidate = new_signed_in_person(admin, "api_assign_owner")
    assert (
        assign(api, cast.owner, owner_candidate, "owner").status_code == 201
    )  # organization-wide, no branches
    assert (
        assign(api, cast.owner, owner_candidate, "owner", world.branch_a1).status_code == 422
    )  # not for an org-wide role
    assert (
        assign(api, cast.owner, person, "staff").status_code == 422
    )  # a branch role needs a branch


@pytest.mark.parametrize("role", ["receptionist", "accountant", "customer", "no_such_role"])
def test_retired_customer_and_unknown_roles_cannot_be_assigned(
    api: Api, cast: Cast, world: World, admin: Connection, role: str
) -> None:
    person = new_signed_in_person(admin, f"api_bad_{role}")
    assert assign(api, cast.owner, person, role, world.branch_a1).status_code in (404, 422)
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.memberships WHERE user_id = :u"),
            {"u": person.profile_id},
        ).scalar_one()
        == 0
    )


def test_nobody_assigns_themselves_and_foreign_branches_are_refused(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    assert assign(api, cast.owner, cast.owner, "branch_manager", world.branch_a1).status_code == 403
    person = new_signed_in_person(admin, "api_foreign_branch")
    assert assign(api, cast.owner, person, "staff", world.branch_b1).status_code == 422
    assert (
        assign(api, cast.other_owner, person, "staff", world.branch_a1).status_code == 403
    )  # another tenant's owner


def test_a_delegate_assigns_staff_in_their_own_branch_only(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    person = new_signed_in_person(admin, "api_delegate_hire")
    assert assign(api, cast.delegate_a1, person, "staff", world.branch_a1).status_code == 201
    other = new_signed_in_person(admin, "api_delegate_far")
    assert (
        assign(api, cast.delegate_a1, other, "staff", world.branch_a2).status_code == 403
    )  # another branch
    for role in (
        "branch_manager",
        "owner",
        DELEGATE,
    ):  # never Managers, Owners or delegation (D-05, D-06)
        target = new_signed_in_person(admin, f"api_delegate_up_{role}")
        assert assign(api, cast.delegate_a1, target, role, world.branch_a1).status_code in (
            403,
            422,
        )
        assert (
            admin.execute(
                text("SELECT count(*) FROM salonos.memberships WHERE user_id = :u"),
                {"u": target.profile_id},
            ).scalar_one()
            == 0
        )
    assert (
        assign(api, cast.manager_a1, other, "staff", world.branch_a1).status_code == 403
    )  # no delegation, no authority


def test_a_revoked_membership_can_be_assigned_again_without_a_twin_row(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    result = assign(api, cast.owner, cast.revoked_staff, "staff", world.branch_a1)
    assert result.status_code == 201 and len(result.json()["changed"]) == 1
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.memberships WHERE user_id = :u"),
            {"u": cast.revoked_staff.profile_id},
        ).scalar_one()
        == 1
    )


# =========================================================================== lifecycle
def test_suspending_a_person_suspends_every_membership_and_blocks_them(
    api: Api, cast: Cast, world: World
) -> None:
    assert api.get(cast.manager_both, "/branches").status_code == 200
    done = api.post(cast.owner, f"/access/users/{cast.manager_both.profile_id}/suspend")
    assert (
        done.status_code == 200
        and len(done.json()["changed"]) == 2
        and "next request" in done.json()["message"]
    )
    assert api.get(cast.manager_both, "/branches").status_code in (200, 403)
    assert api.get(cast.manager_both, "/access/roles").status_code == 403
    visible = api.get(cast.manager_both, "/branches")
    assert (
        visible.status_code == 403 or visible.json() == []
    )  # no business data on the next request
    again = api.post(cast.owner, f"/access/users/{cast.manager_both.profile_id}/suspend").json()
    assert again["changed"] == [] and len(again["unchanged"]) == 2  # idempotent
    # Stage 3 rule: reactivating would give each branch a second active Manager, so the database refuses it
    back = api.post(cast.owner, f"/access/users/{cast.manager_both.profile_id}/reactivate")
    assert back.status_code == 409 and "only one active manager" in back.text.lower()


def test_revocation_is_distinct_and_permanent_until_reassigned(
    api: Api, cast: Cast, world: World
) -> None:
    done = api.post(cast.owner, f"/access/users/{cast.staff_a1.profile_id}/revoke").json()
    assert len(done["changed"]) == 1
    assert (
        api.post(cast.owner, f"/access/users/{cast.staff_a1.profile_id}/reactivate").json()[
            "changed"
        ]
        == []
    )  # revoked stays revoked
    states = {
        u["profile_id"]: u["summary_status"]
        for u in api.get(cast.owner, "/access/users", limit=200).json()["items"]
    }
    assert states[str(cast.staff_a1.profile_id)] == "revoked"
    assert (
        assign(api, cast.owner, cast.staff_a1, "staff", world.branch_a1).status_code == 201
    )  # access can be given again


def test_one_membership_can_be_changed_on_its_own(api: Api, cast: Cast) -> None:
    detail = api.get(cast.owner, f"/access/users/{cast.manager_both.profile_id}").json()
    first, second = detail["memberships"][0]["id"], detail["memberships"][1]["id"]
    assert len(api.post(cast.owner, f"/access/memberships/{first}/suspend").json()["changed"]) == 1
    after = {
        m["id"]: m["status"]
        for m in api.get(cast.owner, f"/access/users/{cast.manager_both.profile_id}").json()[
            "memberships"
        ]
    }
    assert after[first] == "suspended" and after[second] == "active"
    assert api.post(cast.owner, f"/access/memberships/{uuid.uuid4()}/suspend").status_code == 404


def test_the_last_owner_and_your_own_access_are_protected(api: Api, cast: Cast) -> None:
    assert (
        api.post(cast.owner, f"/access/users/{cast.owner.profile_id}/suspend").status_code == 403
    )  # yourself
    helper_response = api.post(cast.delegate_a1, f"/access/users/{cast.owner.profile_id}/suspend")
    assert helper_response.status_code in (403, 404)  # a delegate never reaches an Owner


def test_a_delegate_can_suspend_staff_but_not_managers(api: Api, cast: Cast) -> None:
    ok = api.post(cast.delegate_a1, f"/access/users/{cast.staff_a1.profile_id}/suspend")
    assert ok.status_code == 200 and len(ok.json()["changed"]) == 1
    for victim in (cast.manager_a1, cast.manager_both, cast.owner, cast.staff_a2):
        assert api.post(
            cast.delegate_a1, f"/access/users/{victim.profile_id}/suspend"
        ).status_code in (403, 404)
    assert (
        api.get(cast.owner, f"/access/users/{cast.manager_a1.profile_id}").json()["summary_status"]
        == "active"
    )


# =========================================================================== delegation (Owner only)
def test_only_an_owner_grants_and_revokes_delegation_and_only_to_a_manager_of_that_branch(
    api: Api, cast: Cast, world: World
) -> None:
    body = {"user_id": str(cast.manager_a1.profile_id), "branch_id": str(world.branch_a1)}
    for blocked in (
        cast.delegate_a1,
        cast.manager_a1,
        cast.staff_a1,
        cast.customer,
        cast.reception,
        cast.other_owner,
    ):
        assert api.post(blocked, "/access/delegations", body).status_code == 403
    assert (
        api.get(cast.manager_a1, "/access/roles").status_code == 403
    )  # no authority before the grant
    assert api.post(cast.owner, "/access/delegations", body).status_code == 201
    assert api.post(cast.owner, "/access/delegations", body).json()["message"] == "Already granted."
    assert (
        api.get(cast.manager_a1, "/access/roles").status_code == 200
    )  # now they administer Staff at A1
    wrong_branch = {"user_id": str(cast.manager_a1.profile_id), "branch_id": str(world.branch_a2)}
    assert (
        api.post(cast.owner, "/access/delegations", wrong_branch).status_code == 422
    )  # not their branch
    not_manager = {"user_id": str(cast.staff_a1.profile_id), "branch_id": str(world.branch_a1)}
    assert api.post(cast.owner, "/access/delegations", not_manager).status_code == 422
    assert api.post(cast.delegate_a1, "/access/delegations/revoke", body).status_code == 403
    assert api.post(cast.owner, "/access/delegations/revoke", body).status_code == 200
    assert api.get(cast.manager_a1, "/access/roles").status_code == 403  # authority ends at once


# =========================================================================== access history (Owner only)
def test_access_history_is_owner_only_and_records_who_did_what(
    api: Api, cast: Cast, world: World
) -> None:
    api.post(cast.owner, f"/access/users/{cast.staff_a1.profile_id}/suspend")
    history = api.get(cast.owner, f"/access/users/{cast.staff_a1.profile_id}/history").json()
    assert (
        history
        and history[0]["action"] == "access.suspended"
        and history[0]["actor_profile_id"] == str(cast.owner.profile_id)
    )
    assert history[0]["status_before"] == "active" and history[0]["status_after"] == "suspended"
    for blocked in (
        cast.delegate_a1,
        cast.manager_a1,
        cast.staff_a1,
        cast.customer,
        cast.reception,
        cast.accountant,
        cast.other_owner,
    ):
        assert (
            api.get(blocked, f"/access/users/{cast.staff_a1.profile_id}/history").status_code == 403
        )


# =========================================================================== legacy migration (D-02)
def test_the_legacy_dry_run_changes_nothing_and_shows_the_full_permission_diff(
    api: Api, cast: Cast, admin: Connection
) -> None:
    before = admin.execute(
        text("SELECT count(*), count(*) FILTER (WHERE status = 'active') FROM salonos.memberships")
    ).one()
    report = api.get(cast.owner, "/access/legacy").json()
    assert report["dry_run"] is True
    rows = {r["user_id"]: r for r in report["rows"]}
    receptionist = rows[str(cast.reception.profile_id)]
    assert (
        receptionist["suggested_role_key"] == "staff"
        and receptionist["needs_branch_choice"] is False
    )
    assert receptionist["convertible"] is True
    assert receptionist["target_roles"] == ["staff", "addon_billing_desk", "addon_booking_desk"]
    # the complete before/after diff: what the person would GAIN and LOSE
    added, lost = set(receptionist["permissions_added"]), set(receptionist["permissions_lost"])
    assert lost == set()  # nothing the old role did is lost
    assert {"attendance.punch", "leave.request", "payroll.read_own", "advance.request"} <= added
    assert set(receptionist["permissions_after"]) == set(receptionist["permissions_before"]) | added
    # no payroll (beyond the person's OWN payslips), salary, expense, report, override or user-administration
    # permission is ever gained
    never = {
        "payroll.read",
        "payroll.generate",
        "payroll.review",
        "report.financial",
        "report.export",
        "cash.reconcile",
    }
    assert not added & never
    assert not [
        p
        for p in added
        if p.startswith(("expense.", "user.", "salary", "advance.approve", "advance.pay"))
    ]
    assert not [p for p in added if p.endswith(".override") or p == "invoice.price_override"]
    # Accountant is never convertible: no target, no gain, no loss, no branch choice
    accountant = rows[str(cast.accountant.profile_id)]
    assert accountant["organization_wide"] is True and accountant["convertible"] is False
    assert accountant["suggested_role_key"] is None and accountant["target_roles"] == []
    assert accountant["permissions_added"] == [] and accountant["permissions_lost"] == []
    assert accountant["needs_branch_choice"] is False
    after = admin.execute(
        text("SELECT count(*), count(*) FILTER (WHERE status = 'active') FROM salonos.memberships")
    ).one()
    assert tuple(before) == tuple(after)
    for blocked in (
        cast.manager_a1,
        cast.delegate_a1,
        cast.reception,
        cast.accountant,
        cast.staff_a1,
        cast.other_owner,
    ):
        assert api.get(blocked, "/access/legacy").status_code == 403


def _roles_of(admin: Connection, person: Any) -> set[tuple[str, str, str | None]]:
    return {
        (str(k), str(st), str(br) if br else None)
        for k, st, br in admin.execute(
            text(
                "SELECT r.key, m.status, m.branch_id FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id "
                "WHERE m.user_id = :u"
            ),
            {"u": person.profile_id},
        )
    }


def test_legacy_apply_needs_confirmation_acceptance_and_chosen_branches_and_never_converts_accountant(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    report = api.get(cast.owner, "/access/legacy").json()
    rows = {r["user_id"]: r for r in report["rows"]}
    rec, acc = rows[str(cast.reception.profile_id)], rows[str(cast.accountant.profile_id)]
    apply = "/access/legacy/apply"

    def skipped(mapping: dict[str, Any]) -> str:
        done = api.post(cast.owner, apply, {"mappings": [mapping]}).json()
        assert done["applied"] == [] and done["created_memberships"] == 0
        return str(done["skipped"][0])

    assert "not confirmed" in skipped({"membership_id": rec["membership_id"], "confirm": False})
    # confirmed, but the owner has not accepted the permissions that would be gained: nothing happens
    assert "not accepted the permissions" in skipped(
        {"membership_id": rec["membership_id"], "confirm": True}
    )
    # Accountant is never converted, however it is confirmed
    for extra in ({}, {"accept_added_permissions": True, "branch_ids": [str(world.branch_a1)]}):
        assert "never converted" in skipped(
            {"membership_id": acc["membership_id"], "confirm": True, **extra}
        )
    assert _roles_of(admin, cast.accountant) == {("accountant", "active", None)}
    assert _roles_of(admin, cast.reception) == {("receptionist", "active", str(world.branch_a1))}

    done = api.post(
        cast.owner,
        apply,
        {
            "mappings": [
                {
                    "membership_id": rec["membership_id"],
                    "confirm": True,
                    "accept_added_permissions": True,
                }
            ]
        },
    ).json()
    assert (
        len(done["applied"]) == 1
        and done["created_memberships"] == 3
        and done["revoked_memberships"] == 1
    )
    a1 = str(world.branch_a1)
    assert _roles_of(admin, cast.reception) == {
        ("receptionist", "revoked", a1),  # kept, not deleted
        ("staff", "active", a1),
        ("addon_billing_desk", "active", a1),
        ("addon_booking_desk", "active", a1),
    }
    assert _roles_of(admin, cast.accountant) == {("accountant", "active", None)}  # untouched
    again = api.post(
        cast.owner,
        apply,
        {
            "mappings": [
                {
                    "membership_id": rec["membership_id"],
                    "confirm": True,
                    "accept_added_permissions": True,
                }
            ]
        },
    ).json()
    assert (
        again["created_memberships"] == 0
        and again["revoked_memberships"] == 0
        and again["applied"] == []
    )
    for blocked in (cast.manager_a1, cast.delegate_a1, cast.staff_a1, cast.other_owner):
        assert (
            api.post(
                blocked,
                apply,
                {"mappings": [{"membership_id": rec["membership_id"], "confirm": True}]},
            ).status_code
            == 403
        )


def test_an_organization_wide_receptionist_needs_chosen_branches_and_a_suspended_one_is_never_reactivated(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    wide = _person(admin, "legacy_wide")
    _grant(admin, wide, world.org_a, "receptionist", None)
    held = _person(admin, "legacy_held")
    _grant(admin, held, world.org_a, "receptionist", world.branch_a1)
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'suspended' WHERE user_id = :u"),
        {"u": held.profile_id},
    )
    # an existing, deliberately suspended Staff membership at the chosen branch must not be reactivated either
    blocked_person = _person(admin, "legacy_blocked")
    _grant(admin, blocked_person, world.org_a, "receptionist", None)
    _grant(admin, blocked_person, world.org_a, "staff", world.branch_a2)
    admin.execute(
        text(
            "UPDATE salonos.memberships SET status = 'suspended' WHERE user_id = :u AND branch_id IS NOT NULL"
        ),
        {"u": blocked_person.profile_id},
    )
    admin.commit()
    rows = {r["user_id"]: r for r in api.get(cast.owner, "/access/legacy").json()["rows"]}
    assert rows[str(wide.profile_id)]["needs_branch_choice"] is True
    apply = "/access/legacy/apply"

    def run(person: Any, **extra: Any) -> dict[str, Any]:
        mapping = {
            "membership_id": rows[str(person.profile_id)]["membership_id"],
            "confirm": True,
            "accept_added_permissions": True,
            **extra,
        }
        return dict(api.post(cast.owner, apply, {"mappings": [mapping]}).json())

    assert "not chosen any branch" in run(wide)["skipped"][0]  # never invented
    assert _roles_of(admin, wide) == {("receptionist", "active", None)}
    assert "suspended" in run(held)["skipped"][0].lower()
    assert _roles_of(admin, held) == {("receptionist", "suspended", str(world.branch_a1))}
    blocked = run(blocked_person, branch_ids=[str(world.branch_a2)])
    assert "never reactivated" in blocked["skipped"][0]
    assert ("receptionist", "active", None) in _roles_of(admin, blocked_person)
    done = run(wide, branch_ids=[str(world.branch_a1), str(world.branch_a2)])
    assert (
        len(done["applied"]) == 1
        and done["created_memberships"] == 6
        and done["revoked_memberships"] == 1
    )
    assert _roles_of(admin, wide) >= {
        ("receptionist", "revoked", None),
        ("staff", "active", str(world.branch_a1)),
        ("addon_booking_desk", "active", str(world.branch_a2)),
    }


def test_legacy_users_keep_working_until_they_are_migrated(api: Api, cast: Cast) -> None:
    assert (
        api.get(cast.reception, "/customers").status_code == 200
    )  # the retired role still functions today
    assert api.get(cast.accountant, "/branches").status_code == 200


# =========================================================================== customers (D-07)
def make_customer(
    admin: Connection, world: World, name: str, phone: str, branch: uuid.UUID | None
) -> uuid.UUID:
    cid = uuid.UUID(
        str(
            admin.execute(
                text(
                    "INSERT INTO salonos.customers (organization_id, full_name, phone) VALUES (:o, :n, :p) RETURNING id"
                ),
                {"o": world.org_a, "n": name, "p": phone},
            ).scalar_one()
        )
    )
    if branch:
        admin.execute(
            text(
                "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) VALUES (:c, :b, :o)"
            ),
            {"c": cid, "b": branch, "o": world.org_a},
        )
    admin.commit()
    return cid


def test_the_directory_is_branch_limited_and_lookup_then_association_connects_a_customer(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    other = make_customer(admin, world, "Divya Raman Iyer", "9444411111", world.branch_a2)

    def ids(who: Person) -> set[str]:
        return {c["id"] for c in api.get(who, "/customers", limit=100).json()["items"]}

    assert (
        str(other) not in ids(cast.manager_a1)
        and str(other) in ids(cast.manager_a2)
        and str(other) in ids(cast.owner)
    )
    miss = api.post(cast.manager_a1, "/customers/lookup", {"phone": "9444411111"}).json()
    assert [m["display_name"] for m in miss["matches"]] == ["Divya I."]
    assert (
        miss["matches"][0]["phone_tail"] == "111" and miss["matches"][0]["in_my_branches"] is False
    )
    assert set(miss["matches"][0]) == {
        "customer_id",
        "display_name",
        "phone_tail",
        "in_my_branches",
    }
    wrong = api.post(
        cast.manager_a1,
        f"/customers/{other}/associate",
        {"branch_id": str(world.branch_a1), "phone": "9444499999"},
    )
    assert wrong.status_code == 404  # no way to probe by id: the exact details must be repeated
    assert (
        api.post(
            cast.manager_a1,
            f"/customers/{other}/associate",
            {"branch_id": str(world.branch_a2), "phone": "9444411111"},
        ).status_code
        == 403
    )
    ok = api.post(
        cast.manager_a1,
        f"/customers/{other}/associate",
        {"branch_id": str(world.branch_a1), "phone": "9444411111"},
    )
    assert ok.status_code == 200 and ok.json()["in_my_branches"] is True
    assert str(other) in ids(cast.manager_a1)
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.audit_logs WHERE action IN ('customer.lookup', 'customer.branch_linked')"
            )
        ).scalar_one()
        >= 2
    )


def test_customer_lookup_is_for_people_who_can_book_and_validates_input(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    make_customer(admin, world, "Probe Target", "9555500000", world.branch_a2)
    for blocked in (
        cast.staff_a1,
        cast.customer,
        cast.accountant,
        cast.revoked_staff,
        cast.suspended_manager,
        cast.nobody,
        cast.other_owner,
    ):
        response = api.post(blocked, "/customers/lookup", {"phone": "9555500000"})
        assert response.status_code == 403, blocked
    assert api.post(cast.manager_a1, "/customers/lookup", {}).status_code == 422
    assert api.post(cast.manager_a1, "/customers/lookup", {"phone": "123"}).status_code == 422
    assert (
        api.post(cast.manager_a1, "/customers/lookup", {"phone": "9555500001"}).json()["matches"]
        == []
    )
    assert (
        api.post(cast.reception, "/customers/lookup", {"phone": "9555500000"}).status_code == 200
    )  # legacy front desk still books


def test_a_customer_created_at_a_branch_is_seen_by_its_other_managers(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    second_manager = _person(admin, "api_second_mgr_a1")
    with legacy_holders(admin):
        _grant(admin, second_manager, world.org_a, "branch_manager", world.branch_a1)
    admin.commit()
    created = api.post(
        cast.manager_a1, "/customers", {"full_name": "Registered Today", "phone": "9666600000"}
    )
    assert created.status_code == 201
    cid = created.json()["id"]
    assert cid in {
        c["id"] for c in api.get(second_manager, "/customers", limit=100).json()["items"]
    }  # same branch
    assert cid not in {
        c["id"] for c in api.get(cast.manager_a2, "/customers", limit=100).json()["items"]
    }  # not branch A2


# =========================================================================== staff administration through the staff API
def test_a_delegate_creates_and_edits_staff_only_in_their_branch(
    api: Api, cast: Cast, world: World
) -> None:
    created = api.post(
        cast.delegate_a1,
        "/staff",
        {"full_name": "Hired By Delegate", "branch_ids": [str(world.branch_a1)]},
    )
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    assert (
        api.patch(cast.delegate_a1, f"/staff/{sid}", {"display_name": "Hired"}).status_code == 200
    )
    assert (
        api.put(
            cast.delegate_a1, f"/staff/{sid}/branches", {"branch_ids": [str(world.branch_a1)]}
        ).status_code
        == 200
    )
    assert (
        api.post(
            cast.delegate_a1,
            "/staff",
            {"full_name": "Far Away", "branch_ids": [str(world.branch_a2)]},
        ).status_code
        == 403
    )
    assert (
        api.post(cast.delegate_a1, "/staff", {"full_name": "Nowhere", "branch_ids": []}).status_code
        == 403
    )
    assert (
        api.put(
            cast.delegate_a1,
            f"/staff/{sid}/branches",
            {"branch_ids": [str(world.branch_a1), str(world.branch_a2)]},
        ).status_code
        == 403
    )
    far = api.post(
        cast.owner, "/staff", {"full_name": "Owner Hire A2", "branch_ids": [str(world.branch_a2)]}
    ).json()["id"]
    assert api.patch(cast.delegate_a1, f"/staff/{far}", {"display_name": "x"}).status_code in (
        403,
        404,
    )
    for blocked in (
        cast.manager_a1,
        cast.manager_a2,
        cast.staff_a1,
        cast.customer,
        cast.accountant,
        cast.reception,
        cast.nobody,
    ):
        assert (
            api.post(
                blocked, "/staff", {"full_name": "Nope", "branch_ids": [str(world.branch_a1)]}
            ).status_code
            == 403
        )


def test_staff_contact_details_follow_the_branch(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    sid = api.post(
        cast.owner,
        "/staff",
        {
            "full_name": "Has Contact",
            "phone": "9777700000",
            "email": "has.contact@example.test",
            "branch_ids": [str(world.branch_a1)],
        },
    ).json()["id"]

    def contact(who: Person) -> tuple[str | None, str | None]:
        body = api.get(who, f"/staff/{sid}").json()
        return body["phone"], body["email"]

    assert contact(cast.owner) == ("9777700000", "has.contact@example.test")
    assert contact(cast.manager_a1) == (
        "9777700000",
        "has.contact@example.test",
    )  # D-13: their own branch
    assert contact(cast.delegate_a1)[0] == "9777700000"
    assert contact(cast.manager_both)[0] == "9777700000"  # assigned to one of their branches
    assert api.get(cast.manager_a2, f"/staff/{sid}").status_code in (403, 404) or contact(
        cast.manager_a2
    ) == (None, None)  # another branch: nothing
    assert contact(cast.accountant) == (None, None) or api.get(
        cast.accountant, f"/staff/{sid}"
    ).status_code in (403, 404)
    assert contact(cast.reception) == (
        None,
        None,
    )  # the retired front-desk role gets no contact details


# =========================================================================== D-12 and D-15 through the API
def test_managers_cannot_read_access_audit_through_the_audit_endpoint_but_report_views_are_logged(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    api.post(cast.owner, f"/access/users/{cast.staff_a1.profile_id}/suspend")
    manager_rows = api.get(cast.manager_a1, "/audit-logs", limit=200).json()["items"]
    assert not [
        r
        for r in manager_rows
        if r["action"].startswith("access.") or r["action"] == "membership.granted"
    ]
    owner_rows = api.get(cast.owner, "/audit-logs", limit=200).json()["items"]
    assert any(r["action"] == "access.suspended" for r in owner_rows)
    admin.execute(
        text("UPDATE salonos.branches SET timezone = 'Asia/Kolkata' WHERE id = :b"),
        {"b": world.branch_a1},
    )
    admin.commit()
    api.get(cast.manager_a1, f"/branches/{world.branch_a1}/billing/summary")
    api.get(
        cast.manager_a1,
        "/inventory/reports/movements",
        date_from="2026-01-01",
        date_to="2026-01-31",
        branch_id=str(world.branch_a1),
    )
    logged = admin.execute(
        text("SELECT metadata->>'report' FROM salonos.audit_logs WHERE action = 'report.viewed'")
    ).fetchall()
    assert {r[0] for r in logged} >= {"daily_collection", "inventory_movements"}  # D-15


def test_branch_settings_stay_owner_only(api: Api, cast: Cast, world: World) -> None:
    body = {"timezone": "Asia/Kolkata"}
    assert (
        api.patch(cast.manager_a1, f"/branches/{world.branch_a1}/settings", body).status_code == 403
    )  # D-14
    assert (
        api.patch(cast.delegate_a1, f"/branches/{world.branch_a1}/settings", body).status_code
        == 403
    )
    assert (
        api.get(cast.manager_a1, "/branches").status_code == 200
    )  # managers read what they need to operate


# =========================================================================== lookup privacy audit (acceptance)
def test_a_manager_cannot_use_repeated_lookups_as_an_enumeration_oracle(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    from app.core.throttle import MAX_LOOKUPS_PER_WINDOW

    make_customer(admin, world, "Oracle Target", "9777700000", world.branch_a2)
    for attempt in range(MAX_LOOKUPS_PER_WINDOW):
        ok = api.post(cast.manager_a1, "/customers/lookup", {"phone": f"97777{attempt:05d}"})
        assert ok.status_code == 200, attempt
    refused = api.post(cast.manager_a1, "/customers/lookup", {"phone": "9777700000"})
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 0
    assert refused.json()["error"]["code"] == "too_many_requests"
    assert "Oracle" not in refused.text and "9777700000" not in refused.text
    # linking by exact details is the same probe and shares the allowance
    probe = api.post(
        cast.manager_a1,
        f"/customers/{uuid.uuid4()}/associate",
        {"branch_id": str(world.branch_a1), "phone": "9777700000"},
    )
    assert probe.status_code == 429
    # the allowance is per person: a colleague is not affected, and a refused request found nothing
    assert (
        api.post(cast.manager_both, "/customers/lookup", {"phone": "9777700000"}).status_code == 200
    )
    # refusals for people who may not look up consume nothing and reveal nothing
    for blocked in (cast.staff_a1, cast.customer, cast.other_owner):
        for _ in range(MAX_LOOKUPS_PER_WINDOW + 2):
            assert (
                api.post(blocked, "/customers/lookup", {"phone": "9777700000"}).status_code == 403
            )


def test_the_account_lookup_is_throttled_too(api: Api, cast: Cast, admin: Connection) -> None:
    from app.core.throttle import MAX_LOOKUPS_PER_WINDOW

    for attempt in range(MAX_LOOKUPS_PER_WINDOW):
        assert (
            api.post(
                cast.owner, "/access/lookup", {"email": f"nobody{attempt}@example.test"}
            ).status_code
            == 200
        )
    assert api.post(cast.owner, "/access/lookup", {"email": "x@example.test"}).status_code == 429


def test_a_lookup_returns_the_minimum_and_nothing_from_the_customers_file(
    api: Api, cast: Cast, world: World, admin: Connection
) -> None:
    secret = "ALLERGY-SECRET-NOTE"
    target = make_customer(admin, world, "Kavya Menon Nair", "9888800000", world.branch_a2)
    admin.execute(
        text(
            "UPDATE salonos.customers SET notes = :n, email = 'kavya.private@example.test' WHERE id = :c"
        ),
        {"n": secret, "c": target},
    )
    admin.commit()
    response = api.post(cast.manager_a1, "/customers/lookup", {"phone": "9888800000"})
    body = response.json()
    assert response.status_code == 200 and len(body["matches"]) == 1
    match = body["matches"][0]
    assert set(match) == {"customer_id", "display_name", "phone_tail", "in_my_branches"}
    assert match["display_name"] == "Kavya N." and match["phone_tail"] == "000"
    assert match["in_my_branches"] is False
    for leaked in (secret, "kavya.private", "9888800000", "Menon", "invoice", "appointment"):
        assert leaked not in response.text, leaked
    # the same person is still invisible in the directory and cannot be opened, listed or billed from the lookup
    assert str(target) not in {
        c["id"] for c in api.get(cast.manager_a1, "/customers", limit=100).json()["items"]
    }
    # the history of a customer outside the branches is empty, and indistinguishable from an id that does not exist
    real = api.get(cast.manager_a1, f"/customers/{target}/invoices")
    unknown = api.get(cast.manager_a1, f"/customers/{uuid.uuid4()}/invoices")
    assert real.status_code == unknown.status_code
    assert real.status_code in (403, 404) or real.json()["items"] == unknown.json()["items"] == []
    # an e-mail lookup is just as exact and just as small
    by_mail = api.post(
        cast.manager_a1, "/customers/lookup", {"email": "KAVYA.PRIVATE@example.test"}
    )
    assert by_mail.status_code == 200 and secret not in by_mail.text
    assert set(by_mail.json()["matches"][0]) == set(match)


def test_a_lookup_is_exact_scoped_to_the_organization_and_needs_a_session(
    api: Api, cast: Cast, world: World, admin: Connection, client: TestClient
) -> None:
    make_customer(admin, world, "Wild Card", "9666600000", world.branch_a2)
    for fuzzy in (
        "96666",
        "966660000",
        "9666600001",
        "%",
        "+0",
    ):  # "%" is no wildcard: only digits count
        phone = api.post(cast.manager_a1, "/customers/lookup", {"phone": fuzzy})
        assert phone.status_code in (200, 422)
        if phone.status_code == 200:
            assert phone.json()["matches"] == [], fuzzy
    for fuzzy_mail in ("%@example.test", "wild%@example.test", "wild.card@example.%"):
        response = api.post(cast.manager_a1, "/customers/lookup", {"email": fuzzy_mail})
        assert response.status_code in (200, 422)
        if response.status_code == 200:
            assert response.json()["matches"] == [], fuzzy_mail
    # another organization's owner cannot reach this organization's lookup at all
    assert (
        api.post(cast.other_owner, "/customers/lookup", {"phone": "9666600000"}).status_code == 403
    )
    # a customer of ANOTHER organization with the same number is never returned to this organization
    other_org_customer = admin.execute(
        text(
            "INSERT INTO salonos.customers (organization_id, full_name, phone) VALUES (:o, 'Other Tenant', '9555000011') RETURNING id"
        ),
        {"o": world.org_b},
    ).scalar_one()
    admin.commit()
    found = api.post(cast.manager_a1, "/customers/lookup", {"phone": "9555000011"}).json()
    assert found["matches"] == [] and other_org_customer is not None
    # and nothing is answered without a session
    unauth = client.post(
        f"/api/v1/organizations/{world.org_a}/customers/lookup", json={"phone": "9666600000"}
    )
    assert unauth.status_code == 401


# =========================================================================== D-13 staff contact privacy audit
def _staff(
    api: Api, who: Person, name: str, branches: list[uuid.UUID], phone: str, mail: str
) -> str:
    response = api.post(
        who,
        "/staff",
        {
            "full_name": name,
            "phone": phone,
            "email": mail,
            "branch_ids": [str(b) for b in branches],
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _seen(api: Api, who: Person, staff_id: str) -> tuple[int, str | None, str | None]:
    response = api.get(who, f"/staff/{staff_id}")
    if response.status_code != 200:
        return response.status_code, None, None
    body = response.json()
    return 200, body["phone"], body["email"]


def test_staff_contact_details_follow_the_managers_own_branches_on_every_read_path(
    api: Api, cast: Cast, world: World
) -> None:
    only_a1 = _staff(
        api, cast.owner, "Contact A One", [world.branch_a1], "+91 90000 00001", "a1@example.test"
    )
    only_a2 = _staff(
        api, cast.owner, "Contact A Two", [world.branch_a2], "+91 90000 00002", "a2@example.test"
    )
    # Stage 3 rule (section 2): a staff member belongs to exactly one branch, so "staff in both" cannot exist.
    refused = api.post(
        cast.owner,
        "/staff",
        {"full_name": "Contact Both", "branch_ids": [str(world.branch_a1), str(world.branch_a2)]},
    )
    assert refused.status_code == 422
    nowhere = _staff(api, cast.owner, "Contact Nowhere", [], "+91 90000 00004", "none@example.test")

    # the Owner sees everything
    for sid, mail in ((only_a1, "a1"), (only_a2, "a2"), (nowhere, "none")):
        assert _seen(api, cast.owner, sid)[2] == f"{mail}@example.test"

    # a Manager of A1: own-branch staff, never A2-only or unassigned
    assert _seen(api, cast.manager_a1, only_a1)[1:] == ("+91 90000 00001", "a1@example.test")
    assert _seen(api, cast.manager_a1, only_a2)[0] == 404  # not even visible
    unassigned = _seen(api, cast.manager_a1, nowhere)
    assert unassigned[0] == 404 or unassigned[1:] == (None, None)

    # a Manager of A2 mirrors it
    assert _seen(api, cast.manager_a2, only_a2)[1:] == ("+91 90000 00002", "a2@example.test")
    assert _seen(api, cast.manager_a2, only_a1)[0] == 404

    # a Manager of both branches sees both
    assert _seen(api, cast.manager_both, only_a1)[2] == "a1@example.test"
    assert _seen(api, cast.manager_both, only_a2)[2] == "a2@example.test"

    # a delegated Manager sees contact only where they administer
    assert _seen(api, cast.delegate_a1, only_a1)[2] == "a1@example.test"
    assert _seen(api, cast.delegate_a1, only_a2)[0] == 404

    # roles without the contact right: refused or masked, never revealed
    for reader in (cast.accountant, cast.reception):
        status, phone, address = _seen(api, reader, only_a1)
        assert status in (200, 403, 404)
        assert phone is None and address is None
    for blocked in (cast.staff_a1, cast.customer, cast.nobody, cast.other_owner):
        assert _seen(api, blocked, only_a1) == (403, None, None)

    # the list and the write responses obey the same rule (direct API use, no frontend)
    listing = {
        s["id"]: (s["phone"], s["email"])
        for s in api.get(cast.manager_a1, "/staff", limit=200).json()["items"]
    }
    assert listing[only_a1] == ("+91 90000 00001", "a1@example.test")
    assert only_a2 not in listing
    assert listing.get(nowhere, (None, None)) == (None, None)
    listing_all = api.get(cast.accountant, "/staff", limit=200)
    if listing_all.status_code == 200:
        assert all(s["phone"] is None and s["email"] is None for s in listing_all.json()["items"])
    patched = api.patch(cast.delegate_a1, f"/staff/{only_a1}", {"display_name": "Renamed"})
    assert patched.status_code == 200 and patched.json()["email"] == "a1@example.test"
    # a delegate cannot widen their own view by assigning themselves a branch they do not administer
    moved = api.put(
        cast.delegate_a1, f"/staff/{only_a2}/branches", {"branch_ids": [str(world.branch_a2)]}
    )
    assert moved.status_code in (403, 404)
