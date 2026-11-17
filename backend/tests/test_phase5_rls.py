"""Row Level Security and database guarantees for the Phase 5 tables, exercised as the restricted role."""

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db.session import Database
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase5_helpers import P5
from tests.test_phase4_rls import _denied, visible
from tests.test_rls_isolation import rows

NEW_TABLES = [
    "organization_portal_settings",
    "customer_link_requests",
    "customer_link_candidates",
    "consent_versions",
    "customer_consents",
    "privacy_requests",
    "privacy_request_events",
]


@dataclass(frozen=True)
class S5:
    link_request: uuid.UUID
    draft_version: uuid.UUID
    published_version: uuid.UUID
    privacy_request: uuid.UUID
    other_privacy_request: uuid.UUID
    org_b_customer: uuid.UUID


def _id(conn: Connection, sql: str, **params: Any) -> uuid.UUID:
    return uuid.UUID(str(conn.execute(text(sql), params).scalar_one()))


@pytest.fixture
def s5(admin: Connection, world: World, p4: P4, p5: P5) -> S5:
    a, b = world.org_a, world.org_b
    admin.execute(
        text(
            "INSERT INTO salonos.organization_portal_settings (organization_id, slot_minutes) VALUES (:o, 30)"
        ),
        {"o": a},
    )
    admin.execute(
        text("INSERT INTO salonos.organization_portal_settings (organization_id) VALUES (:o)"),
        {"o": b},
    )
    admin.execute(
        text("UPDATE salonos.customers SET email = :e WHERE id = :c"),
        {"e": p5.newcomer.email, "c": p4.customer},
    )
    link = _id(
        admin,
        "INSERT INTO salonos.customer_link_requests (organization_id, profile_id, candidate_count, requester_email) VALUES (:o, :p, 1, :e) RETURNING id",
        o=a,
        p=p5.newcomer.profile_id,
        e=p5.newcomer.email,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.customer_link_candidates (organization_id, request_id, customer_id) VALUES (:o, :r, :c)"
        ),
        {"o": a, "r": link, "c": p4.customer},
    )
    draft = _id(
        admin,
        "INSERT INTO salonos.consent_versions (organization_id, purpose, version, title, body, status) VALUES (:o, 'marketing', 2, 'T', 'B', 'draft') RETURNING id",
        o=a,
    )
    published = _id(
        admin,
        "INSERT INTO salonos.consent_versions (organization_id, purpose, version, title, body, status, published_at) VALUES (:o, 'marketing', 1, 'T', 'B', 'published', now()) RETURNING id",
        o=a,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.consent_versions (organization_id, purpose, version, title, body, status, published_at) VALUES (:o, 'marketing', 1, 'T', 'B', 'published', now())"
        ),
        {"o": b},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.customer_consents (organization_id, customer_id, version_id, decision, source, recorded_by) VALUES (:o, :c, :v, 'granted', 'portal', :p)"
        ),
        {"o": a, "c": p4.customer_login, "v": published, "p": world.customer_a.profile_id},
    )
    mine = _id(
        admin,
        "INSERT INTO salonos.privacy_requests (organization_id, customer_id, kind) VALUES (:o, :c, 'access') RETURNING id",
        o=a,
        c=p4.customer_login,
    )
    theirs = _id(
        admin,
        "INSERT INTO salonos.privacy_requests (organization_id, customer_id, kind) VALUES (:o, :c, 'access') RETURNING id",
        o=a,
        c=p4.other_customer_record,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.privacy_request_events (organization_id, request_id, to_status, actor) VALUES (:o, :r, 'submitted', :p)"
        ),
        {"o": a, "r": mine, "p": world.customer_a.profile_id},
    )
    b_customer = _id(
        admin,
        "INSERT INTO salonos.customers (organization_id, full_name) VALUES (:o, 'B Customer') RETURNING id",
        o=b,
    )
    admin.commit()
    return S5(link, draft, published, mine, theirs, b_customer)


def test_every_new_table_is_protected(admin: Connection) -> None:
    for table in NEW_TABLES:
        flags = admin.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = CAST(:t AS regclass)"
            ),
            {"t": f"salonos.{table}"},
        ).one()
        assert tuple(flags) == (True, True), table
        assert (
            admin.execute(
                text(
                    "SELECT count(*) FROM pg_policies WHERE schemaname = 'salonos' AND tablename = :t"
                ),
                {"t": table},
            ).scalar_one()
            >= 1
        )


@pytest.mark.parametrize(
    "table",
    [
        "customer_link_requests",
        "consent_versions",
        "customer_consents",
        "privacy_requests",
        "privacy_request_events",
        "organization_portal_settings",
    ],
)
def test_other_tenants_and_anonymous_callers_see_nothing(
    database: Database, world: World, s5: S5, table: str
) -> None:
    assert (
        rows(
            database,
            world.owner_b,
            f"SELECT id FROM salonos.{table} WHERE organization_id = :o"
            if table != "organization_portal_settings"
            else "SELECT organization_id FROM salonos.organization_portal_settings WHERE organization_id = :o",
            o=world.org_a,
        )
        == []
    )
    assert rows(database, None, f"SELECT 1 FROM salonos.{table}") == []
    assert rows(database, world.no_access, f"SELECT 1 FROM salonos.{table}") == []


def test_link_requests_and_candidates_are_visible_only_to_the_requester_and_reviewers(
    database: Database, world: World, p4: P4, p5: P5, s5: S5
) -> None:
    assert visible(database, p5.newcomer, "customer_link_requests") == {
        s5.link_request
    }  # the requester sees only their own
    assert visible(database, p4.reception, "customer_link_requests") == {s5.link_request}
    assert visible(database, world.owner_a, "customer_link_requests") == {s5.link_request}
    assert visible(database, world.manager_a1, "customer_link_requests") == {s5.link_request}
    for person in (
        world.customer_a,
        world.staff_a1,
        world.accountant_a_all,
        p4.other_customer_login,
    ):
        assert visible(database, person, "customer_link_requests") == set(), person.email
        assert rows(database, person, "SELECT 1 FROM salonos.customer_link_candidates") == [], (
            person.email
        )  # candidates never leak
    assert len(rows(database, p4.reception, "SELECT 1 FROM salonos.customer_link_candidates")) == 1


def test_link_tables_cannot_be_written_directly(
    database: Database, world: World, p4: P4, p5: P5, s5: S5
) -> None:
    for person in (world.customer_a, p4.reception, world.owner_a):
        assert _denied(
            database,
            person,
            "INSERT INTO salonos.customer_link_requests (organization_id, profile_id) VALUES (:o, :p)",
            o=world.org_a,
            p=person.profile_id,
        ), person.email
        assert _denied(
            database, person, "UPDATE salonos.customer_link_requests SET status = 'rejected'"
        ), person.email
        # nobody can attach a login to a customer record with a plain UPDATE, not even the owner
        assert _denied(
            database,
            person,
            "UPDATE salonos.customers SET user_profile_id = :p WHERE id = :c",
            p=person.profile_id,
            c=p4.customer,
        ), person.email


def test_link_decisions_only_through_the_checked_function(
    database: Database, world: World, p4: P4, p5: P5, s5: S5, admin: Connection
) -> None:
    decide = "SELECT salonos_private.portal_decide_link(:r, true, :c, NULL)"
    for person in (
        world.customer_a,
        world.staff_a1,
        world.accountant_a_all,
        world.owner_b,
        p5.newcomer,
    ):
        assert _denied(database, person, decide, r=s5.link_request, c=p4.customer), person.email
    assert not _denied(database, p4.reception, decide, r=s5.link_request, c=p4.customer)
    assert (
        admin.execute(
            text("SELECT user_profile_id FROM salonos.customers WHERE id = :c"), {"c": p4.customer}
        ).scalar_one()
        == p5.newcomer.profile_id
    )
    assert _denied(
        database, p4.reception, decide, r=s5.link_request, c=p4.customer
    )  # already decided
    with pytest.raises(
        IntegrityError
    ):  # a decider can never be the requester (CHECK), whatever path is used
        admin.execute(
            text(
                "UPDATE salonos.customer_link_requests SET status = 'rejected', decided_by = profile_id, decided_at = now() WHERE id = :r"
            ),
            {"r": s5.link_request},
        )
    admin.rollback()


def test_enrol_and_link_functions_do_not_help_outsiders(
    database: Database, world: World, p4: P4, p5: P5, s5: S5, admin: Connection
) -> None:
    assert (
        rows(database, None, "SELECT salonos_private.portal_enroll('anything')")[0][0] is None
    )  # anonymous
    assert (
        rows(database, p5.newcomer, "SELECT salonos_private.portal_enroll(:s)", s=p5.slug)[0][0]
        is None
    )  # registration flag is off
    admin.rollback()
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.memberships WHERE user_id = :p"),
            {"p": p5.newcomer.profile_id},
        ).scalar_one()
        == 0
    )  # registration is off
    assert (
        rows(
            database,
            p4.reception,
            "SELECT * FROM salonos_private.portal_open_link_request(:o)",
            o=world.org_a,
        )
        == []
    )  # needs appointment.request
    assert (
        rows(
            database,
            world.staff_a1,
            "SELECT * FROM salonos_private.portal_open_link_request(:o)",
            o=world.org_a,
        )
        == []
    )


def test_customers_can_change_only_their_own_record_through_the_profile_function(
    database: Database, world: World, p4: P4, s5: S5, admin: Connection
) -> None:
    rows(
        database,
        p4.other_customer_login,
        "SELECT salonos_private.portal_update_profile(:o, 'Renamed Self', '+91 90000 22222')",
        o=world.org_a,
    )
    names: dict[Any, Any] = dict(
        admin.execute(
            text("SELECT id, full_name FROM salonos.customers WHERE organization_id = :o"),
            {"o": world.org_a},
        ).all()
    )
    assert (
        names[p4.other_customer_record] == "Renamed Self"
        and names[p4.customer_login] == "Customer Login"
    )
    assert (
        rows(
            database,
            world.staff_a1,
            "SELECT salonos_private.portal_update_profile(:o, 'Nope', NULL)",
            o=world.org_a,
        )[0][0]
        is None
    )  # not a customer
    assert _denied(
        database,
        world.customer_a,
        "UPDATE salonos.customers SET full_name = 'Direct Edit' WHERE id = :c",
        c=p4.customer_login,
    )  # no direct writes


def test_consent_versions_drafts_are_private_and_published_text_is_frozen(
    database: Database, world: World, p4: P4, s5: S5, admin: Connection
) -> None:
    assert visible(database, world.customer_a, "consent_versions") == {s5.published_version}
    assert visible(database, world.owner_a, "consent_versions") == {
        s5.published_version,
        s5.draft_version,
    }
    assert visible(database, p4.reception, "consent_versions") == {s5.published_version}
    insert = "INSERT INTO salonos.consent_versions (organization_id, purpose, version, title, body, created_by) VALUES (:o, 'p_x', 1, 'T', 'B', :u)"
    assert not _denied(database, world.owner_a, insert, o=world.org_a, u=world.owner_a.profile_id)
    for person in (world.customer_a, p4.reception, world.manager_a1, world.owner_b):
        assert _denied(database, person, insert, o=world.org_a, u=person.profile_id), person.email
    assert _denied(
        database,
        world.owner_a,
        "UPDATE salonos.consent_versions SET body = 'edited' WHERE id = :v",
        v=s5.published_version,
    )  # no privilege to edit text
    with pytest.raises(DBAPIError):  # status can only move draft -> published -> retired
        admin.execute(
            text("UPDATE salonos.consent_versions SET status = 'draft' WHERE id = :v"),
            {"v": s5.published_version},
        )
    admin.rollback()


def test_consent_records_cannot_be_forged_or_rewritten(
    database: Database, world: World, p4: P4, s5: S5
) -> None:
    insert = "INSERT INTO salonos.customer_consents (organization_id, customer_id, version_id, decision, source, recorded_by) VALUES (:o, :c, :v, :d, :s, :p)"
    mine = dict(
        o=world.org_a,
        c=p4.customer_login,
        v=s5.published_version,
        d="granted",
        s="portal",
        p=world.customer_a.profile_id,
    )
    assert not _denied(database, world.customer_a, insert, **mine)
    assert _denied(
        database, world.customer_a, insert, **{**mine, "c": p4.other_customer_record}
    )  # on someone else's behalf
    assert _denied(
        database, world.customer_a, insert, **{**mine, "v": s5.draft_version}
    )  # unpublished text
    assert _denied(
        database, world.customer_a, insert, **{**mine, "p": world.owner_a.profile_id}
    )  # forged author
    assert _denied(
        database, world.customer_a, insert, **{**mine, "s": "staff"}
    )  # a customer cannot claim staff recorded it
    assert _denied(
        database, p4.reception, insert, **{**mine, "p": p4.reception.profile_id, "s": "staff"}
    )  # staff need privacy.manage
    assert not _denied(
        database, world.owner_a, insert, **{**mine, "p": world.owner_a.profile_id, "s": "staff"}
    )
    for sql in (
        "UPDATE salonos.customer_consents SET decision = 'withdrawn'",
        "DELETE FROM salonos.customer_consents",
    ):
        assert _denied(database, world.owner_a, sql) and _denied(database, world.customer_a, sql), (
            sql
        )  # append-only
    assert len(rows(database, world.customer_a, "SELECT 1 FROM salonos.customer_consents")) >= 1
    assert rows(database, p4.other_customer_login, "SELECT 1 FROM salonos.customer_consents") == []
    assert (
        rows(database, p4.reception, "SELECT 1 FROM salonos.customer_consents") == []
    )  # front desk has no privacy.read


def test_privacy_requests_follow_ownership_and_the_reviewer_role(
    database: Database, world: World, p4: P4, s5: S5, admin: Connection
) -> None:
    assert visible(database, world.customer_a, "privacy_requests") == {s5.privacy_request}
    assert visible(database, p4.other_customer_login, "privacy_requests") == {
        s5.other_privacy_request
    }
    assert visible(database, world.owner_a, "privacy_requests") == {
        s5.privacy_request,
        s5.other_privacy_request,
    }
    for person in (p4.reception, world.manager_a1, world.staff_a1, world.accountant_a_all):
        assert visible(database, person, "privacy_requests") == set(), person.email
    insert = "INSERT INTO salonos.privacy_requests (organization_id, customer_id, kind{x}) VALUES (:o, :c, 'deletion'{v})"
    ok = dict(o=world.org_a, c=p4.customer_login)
    assert not _denied(database, world.customer_a, insert.format(x="", v=""), **ok)
    assert _denied(
        database,
        world.customer_a,
        insert.format(x="", v=""),
        o=world.org_a,
        c=p4.other_customer_record,
    )
    assert _denied(database, world.customer_a, insert.format(x=", status", v=", 'approved'"), **ok)
    assert _denied(database, p4.reception, insert.format(x="", v=""), **ok)
    # the customer may only withdraw, and only while submitted; decisions are reviewers' alone
    withdraw = "UPDATE salonos.privacy_requests SET status = 'cancelled' WHERE id = :i"
    assert _denied(database, p4.other_customer_login, withdraw, i=s5.privacy_request)
    assert _denied(
        database,
        world.customer_a,
        "UPDATE salonos.privacy_requests SET status = 'approved' WHERE id = :i",
        i=s5.privacy_request,
    )
    assert _denied(
        database,
        world.customer_a,
        "UPDATE salonos.privacy_requests SET decision_note = 'ok' WHERE id = :i",
        i=s5.privacy_request,
    )
    assert not _denied(database, world.customer_a, withdraw, i=s5.privacy_request)
    for sql in ("UPDATE salonos.privacy_requests SET status = 'in_review' WHERE id = :i",):
        assert _denied(database, p4.reception, sql, i=s5.other_privacy_request)
        assert not _denied(database, world.owner_a, sql, i=s5.other_privacy_request)
    with pytest.raises(DBAPIError):  # final states cannot reopen, even for the owner connection
        admin.execute(
            text("UPDATE salonos.privacy_requests SET status = 'submitted' WHERE id = :i"),
            {"i": s5.privacy_request},
        )
    admin.rollback()


def test_only_one_open_request_per_kind_and_events_are_append_only(
    database: Database, world: World, p4: P4, s5: S5, admin: Connection
) -> None:
    with pytest.raises(IntegrityError):
        admin.execute(
            text(
                "INSERT INTO salonos.privacy_requests (organization_id, customer_id, kind) VALUES (:o, :c, 'access')"
            ),
            {"o": world.org_a, "c": p4.other_customer_record},
        )
    admin.rollback()
    event = "INSERT INTO salonos.privacy_request_events (organization_id, request_id, to_status, actor) VALUES (:o, :r, :s, :a)"
    admin.execute(
        text("UPDATE salonos.privacy_requests SET status = 'in_review' WHERE id = :i"),
        {"i": s5.privacy_request},
    )
    admin.commit()
    ok = {"o": world.org_a, "r": s5.privacy_request}
    cust, owner = world.customer_a.profile_id, world.owner_a.profile_id
    # a customer cannot forge a trail entry (reviewer-only statuses) or claim someone else's identity
    assert _denied(database, world.customer_a, event, **ok, s="in_review", a=cust)
    assert _denied(database, world.customer_a, event, **ok, s="approved", a=cust)
    assert _denied(database, world.owner_a, event, **ok, s="in_review", a=cust)  # forged actor
    assert _denied(
        database, world.owner_a, event, **ok, s="approved", a=owner
    )  # not the real status
    assert _denied(database, p4.reception, event, **ok, s="in_review", a=p4.reception.profile_id)
    assert not _denied(database, world.owner_a, event, **ok, s="in_review", a=owner)
    assert _denied(database, world.owner_a, event, **ok, s="in_review", a=owner)  # once per status
    for sql in (
        "UPDATE salonos.privacy_request_events SET note = 'x'",
        "DELETE FROM salonos.privacy_request_events",
    ):
        assert _denied(database, world.owner_a, sql), sql


def test_portal_settings_are_owner_controlled(
    database: Database, world: World, p4: P4, s5: S5
) -> None:
    assert (
        len(rows(database, world.customer_a, "SELECT 1 FROM salonos.organization_portal_settings"))
        == 1
    )  # members may read the slot length
    update = "UPDATE salonos.organization_portal_settings SET self_registration_enabled = true WHERE organization_id = :o"
    assert not _denied(database, world.owner_a, update, o=world.org_a)
    for person in (world.customer_a, p4.reception, world.manager_a1, world.owner_b):
        assert _denied(database, person, update, o=world.org_a), person.email
    with pytest.raises(DBAPIError):
        rows(
            database,
            world.owner_a,
            "UPDATE salonos.organization_portal_settings SET slot_minutes = 1 WHERE organization_id = :o",
            o=world.org_a,
        )


def test_new_permissions_and_roles_are_data(admin: Connection) -> None:
    def bundle(role: str) -> set[str]:
        return {
            r[0]
            for r in admin.execute(
                text(
                    "SELECT p.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = :r"
                ),
                {"r": role},
            )
        }

    assert {"privacy.read", "privacy.manage", "customer.link"} <= bundle("owner")
    assert "privacy.request" in bundle("customer") and not bundle("customer") & {
        "privacy.read",
        "privacy.manage",
        "customer.link",
    }
    assert "customer.link" in bundle("receptionist") and not bundle("receptionist") & {
        "privacy.read",
        "privacy.manage",
    }
    assert not bundle("staff") & {
        "privacy.read",
        "privacy.manage",
        "customer.link",
        "privacy.request",
    }
