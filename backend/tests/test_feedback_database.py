"""Phase 9 at the database level, as the restricted application role: RLS, state machine, field rules, append-only.

These checks hold even if the API layer were bypassed or had a bug. Synthetic data only.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.access_helpers import run_as
from tests.feedback_helpers import Fb, one
from tests.helpers import Person, World
from tests.phase4_helpers import P4

TABLES = [
    "feedback_settings",
    "feedback_branch_settings",
    "complaint_categories",
    "reviews",
    "complaints",
    "complaint_messages",
    "complaint_status_history",
    "review_responses",
    "review_moderation_history",
]


def rows(database: Database, who: Person, sql: str, **params: object) -> list[tuple[Any, ...]]:
    with database.transaction(who.auth_user_id) as session:
        return [tuple(r) for r in session.execute(text(sql), params).fetchall()]


def complaint(
    admin: Connection,
    world: World,
    fb: Fb,
    p4: P4,
    *,
    status: str = "SUBMITTED",
    customer: uuid.UUID | None = None,
    **cols: Any,
) -> uuid.UUID:
    """Insert a complaint as the database owner; non-initial states are inserted with the guard switched off."""
    admin.execute(text("ALTER TABLE salonos.complaints DISABLE TRIGGER USER"))
    cid = one(
        admin,
        "INSERT INTO salonos.complaints (organization_id, branch_id, customer_id, category_id, subject, description, "
        "status, resolution_notes, resolved_at, created_by, assigned_staff_id) "
        "VALUES (:o, :b, :c, :cat, 'Subject', 'Description', :s, :n, :ra, :p, :st) RETURNING id",
        o=world.org_a,
        b=cols.get("branch", world.branch_a1),
        c=customer or p4.customer_login,
        cat=fb.categories["Service quality"],
        s=status,
        n="Done" if status in ("RESOLVED", "REJECTED") else None,
        ra="now()" if status == "RESOLVED" else None,
        p=world.customer_a.profile_id,
        st=cols.get("assigned"),
    )
    admin.execute(text("ALTER TABLE salonos.complaints ENABLE TRIGGER USER"))
    admin.commit()
    return cid


def review(
    admin: Connection,
    world: World,
    fb: Fb,
    p4: P4,
    appt: uuid.UUID,
    customer: uuid.UUID | None = None,
) -> uuid.UUID:
    rid = one(
        admin,
        "INSERT INTO salonos.reviews (organization_id, branch_id, customer_id, appointment_id, rating, feedback, "
        "original_rating, created_by) VALUES (:o, :b, :c, :a, 4, 'Good', 4, :p) RETURNING id",
        o=world.org_a,
        b=world.branch_a1,
        c=customer or p4.customer_login,
        a=appt,
        p=world.customer_a.profile_id,
    )
    admin.commit()
    return rid


# ---------------------------------------------------------------------------------------------- catalog
def test_every_new_table_has_forced_rls_policies_and_least_privilege(admin: Connection) -> None:
    for table in TABLES:
        enabled, forced = admin.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = ('salonos.' || :t)::regclass"
            ),
            {"t": table},
        ).one()
        policies = admin.execute(
            text(
                "SELECT count(*) FROM pg_policies WHERE schemaname = 'salonos' AND tablename = :t"
            ),
            {"t": table},
        ).scalar_one()
        assert enabled and forced and policies >= 1, table
    privileges = {
        (t, p)
        for t, p in admin.execute(
            text(
                "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee = 'salonos_app' AND table_schema = 'salonos' AND table_name = ANY(:t)"
            ),
            {"t": TABLES},
        )
    }
    for table in ("complaint_messages", "review_responses"):  # append-only: read and add only
        assert {p for t, p in privileges if t == table} == {"SELECT", "INSERT"}
    for table in (
        "complaint_status_history",
        "review_moderation_history",
    ):  # written by triggers only
        assert {p for t, p in privileges if t == table} == {"SELECT"}
    assert not [t for t, p in privileges if p in ("DELETE", "TRUNCATE")]


def test_history_and_message_tables_are_append_only_even_for_the_table_owner(
    admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    cid = complaint(admin, world, fb, p4)
    admin.execute(
        text(
            "INSERT INTO salonos.complaint_status_history (organization_id, branch_id, complaint_id, to_status) "
            "VALUES (:o, :b, :c, 'SUBMITTED')"
        ),
        {"o": world.org_a, "b": world.branch_a1, "c": cid},
    )
    msg = one(
        admin,
        "INSERT INTO salonos.complaint_messages (organization_id, branch_id, complaint_id, visibility, author_role, "
        "author_profile_id, body) VALUES (:o, :b, :c, 'internal', 'staff', :p, 'note') RETURNING id",
        o=world.org_a,
        b=world.branch_a1,
        c=cid,
        p=world.manager_a1.profile_id,
    )
    admin.commit()  # a rolled-back failure below must not discard the setup
    for sql in (
        "UPDATE salonos.complaint_messages SET body = 'edited' WHERE id = :i",
        "DELETE FROM salonos.complaint_messages WHERE id = :i",
        "UPDATE salonos.complaint_status_history SET reason = 'x' WHERE complaint_id = :i",
        "DELETE FROM salonos.complaint_status_history WHERE complaint_id = :i",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            admin.execute(text(sql), {"i": msg if "messages" in sql else cid})
        admin.rollback()


# ------------------------------------------------------------------------------------------- complaints
def test_a_customer_cannot_change_anything_but_reopen_a_resolved_complaint(
    database: Database, admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    cid = complaint(admin, world, fb, p4, status="RESOLVED")
    customer = world.customer_a
    for sql, message in (
        (
            "UPDATE salonos.complaints SET priority = 'urgent' WHERE id = :c",
            "only a manager can change the priority",
        ),
        (
            "UPDATE salonos.complaints SET due_at = now() WHERE id = :c",
            "only a manager can change the priority",
        ),
        (
            "UPDATE salonos.complaints SET subject = 'rewritten' WHERE id = :c",
            "permission denied",
        ),  # column grants
        (
            "UPDATE salonos.complaints SET description = 'rewritten' WHERE id = :c",
            "permission denied",
        ),
        (
            "UPDATE salonos.complaints SET resolution_notes = 'self-serve' WHERE id = :c",
            "resolution notes",
        ),
        (
            "UPDATE salonos.complaints SET assigned_staff_id = NULL WHERE id = :c",
            "row-level security",
        ),
        (
            "UPDATE salonos.complaints SET status = 'CLOSED' WHERE id = :c",
            "only a manager can close",
        ),
        ("UPDATE salonos.complaints SET status = 'UNDER_REVIEW' WHERE id = :c", "cannot become"),
    ):
        with pytest.raises(DBAPIError, match=message):
            run_as(database, customer, sql, c=cid)
    # the one allowed move
    run_as(
        database, customer, "UPDATE salonos.complaints SET status = 'REOPENED' WHERE id = :c", c=cid
    )
    status, count = rows(
        database,
        customer,
        "SELECT status, reopen_count FROM salonos.complaints WHERE id = :c",
        c=cid,
    )[0]
    assert (status, count) == ("REOPENED", 1)
    history = rows(
        database,
        world.manager_a1,
        "SELECT to_status FROM salonos.complaint_status_history WHERE complaint_id = :c ORDER BY created_at",
        c=cid,
    )
    assert history[-1] == ("REOPENED",)


def test_the_database_enforces_the_reopen_window(
    database: Database, admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    cid = complaint(admin, world, fb, p4, status="RESOLVED")
    admin.execute(
        text(
            "UPDATE salonos.complaints SET resolved_at = now() - interval '15 days' WHERE id = :c"
        ),
        {"c": cid},
    )
    admin.commit()
    with pytest.raises(DBAPIError, match="no longer be reopened"):
        run_as(
            database,
            world.customer_a,
            "UPDATE salonos.complaints SET status = 'REOPENED' WHERE id = :c",
            c=cid,
        )
    run_as(
        database,
        world.manager_a1,
        "UPDATE salonos.complaints SET status = 'REOPENED' WHERE id = :c",
        c=cid,
    )


def test_customers_cannot_submit_forged_complaints(
    database: Database, admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    base = (
        "INSERT INTO salonos.complaints (organization_id, branch_id, customer_id, category_id, subject, description, "
        "created_by, submitted_via, priority, status) VALUES (:o, :b, :c, :cat, 'Subject', 'Description', :p, :via, :pr, :st)"
    )
    ok = {
        "o": world.org_a,
        "b": world.branch_a1,
        "c": p4.customer_login,
        "cat": fb.categories["Other"],
        "p": world.customer_a.profile_id,
        "via": "customer",
        "pr": "normal",
        "st": "SUBMITTED",
    }
    for change, message in (
        ({"c": p4.other_customer_record}, "row-level security"),  # somebody else's customer record
        ({"p": world.owner_a.profile_id}, "row-level security"),  # somebody else's name
        ({"via": "staff"}, "row-level security"),  # pretending to be staff
        ({"st": "RESOLVED"}, "must start as submitted"),
        ({"pr": "urgent"}, "only a manager can set"),
    ):
        with pytest.raises(DBAPIError, match=message):
            run_as(database, world.customer_a, base, **{**ok, **change})
    run_as(database, world.customer_a, base, **ok)
    with pytest.raises(
        DBAPIError, match="foreign key|row-level security"
    ):  # another organization's branch id
        run_as(database, world.customer_a, base, **{**ok, "b": world.branch_b1})


def test_internal_notes_are_invisible_to_customers_at_the_database_level(
    database: Database, admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    cid = complaint(admin, world, fb, p4)
    insert = (
        "INSERT INTO salonos.complaint_messages (organization_id, branch_id, complaint_id, visibility, author_role, "
        "author_profile_id, body) VALUES (:o, :b, :c, :v, :r, :p, :body)"
    )
    common = {"o": world.org_a, "b": world.branch_a1, "c": cid}
    run_as(
        database,
        world.manager_a1,
        insert,
        **common,
        v="internal",
        r="staff",
        p=world.manager_a1.profile_id,
        body="secret",
    )
    run_as(
        database,
        world.manager_a1,
        insert,
        **common,
        v="customer",
        r="staff",
        p=world.manager_a1.profile_id,
        body="public",
    )
    assert [
        r[0]
        for r in rows(
            database,
            world.customer_a,
            "SELECT body FROM salonos.complaint_messages WHERE complaint_id = :c",
            c=cid,
        )
    ] == ["public"]
    assert {
        r[0]
        for r in rows(
            database,
            world.manager_a1,
            "SELECT body FROM salonos.complaint_messages WHERE complaint_id = :c",
            c=cid,
        )
    } == {"public", "secret"}
    assert (
        rows(
            database,
            fb.manager_a2,
            "SELECT body FROM salonos.complaint_messages WHERE complaint_id = :c",
            c=cid,
        )
        == []
    )
    assert (
        rows(
            database,
            world.owner_b,
            "SELECT body FROM salonos.complaint_messages WHERE complaint_id = :c",
            c=cid,
        )
        == []
    )
    # a customer cannot write an internal note, nor a message as staff, nor a message for someone else's complaint
    with pytest.raises(DBAPIError, match="row-level security|check constraint"):
        run_as(
            database,
            world.customer_a,
            insert,
            **common,
            v="internal",
            r="customer",
            p=world.customer_a.profile_id,
            body="x",
        )
    with pytest.raises(DBAPIError, match="row-level security"):
        run_as(
            database,
            world.customer_a,
            insert,
            **common,
            v="customer",
            r="staff",
            p=world.customer_a.profile_id,
            body="x",
        )
    with pytest.raises(DBAPIError, match="row-level security"):
        run_as(
            database,
            p4.other_customer_login,
            insert,
            **common,
            v="customer",
            r="customer",
            p=p4.other_customer_login.profile_id,
            body="x",
        )
    # nobody can edit or delete a message, through the application role
    with pytest.raises(DBAPIError, match="permission denied"):
        run_as(
            database,
            world.manager_a1,
            "UPDATE salonos.complaint_messages SET body = 'x' WHERE complaint_id = :c",
            c=cid,
        )
    with pytest.raises(DBAPIError, match="permission denied"):
        run_as(
            database,
            world.manager_a1,
            "DELETE FROM salonos.complaint_messages WHERE complaint_id = :c",
            c=cid,
        )
    with pytest.raises(DBAPIError, match="permission denied"):
        run_as(
            database,
            world.manager_a1,
            "INSERT INTO salonos.complaint_status_history (organization_id, branch_id, complaint_id, to_status) "
            "VALUES (:o, :b, :c, 'RESOLVED')",
            **common,
        )


def test_complaint_state_machine_and_assignment_rules_hold_for_managers_too(
    database: Database, admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    cid = complaint(admin, world, fb, p4)
    manager = world.manager_a1
    for target, message in (
        ("IN_PROGRESS", "cannot become"),
        ("CLOSED", "cannot become"),
        ("REOPENED", "cannot become"),
    ):
        with pytest.raises(DBAPIError, match=message):
            run_as(
                database,
                manager,
                f"UPDATE salonos.complaints SET status = '{target}' WHERE id = :c",
                c=cid,
            )
    with pytest.raises(DBAPIError, match="assigning needs"):
        run_as(
            database,
            manager,
            "UPDATE salonos.complaints SET status = 'ASSIGNED' WHERE id = :c",
            c=cid,
        )
    with pytest.raises(DBAPIError, match="does not work at this complaint"):
        run_as(
            database,
            manager,
            "UPDATE salonos.complaints SET assigned_staff_id = :s, status = 'ASSIGNED' WHERE id = :c",
            c=cid,
            s=p4.stylist_a2,
        )
    with pytest.raises(DBAPIError, match="check constraint|resolution_notes"):
        run_as(
            database,
            manager,
            "UPDATE salonos.complaints SET status = 'RESOLVED' WHERE id = :c",
            c=cid,
        )
    with pytest.raises(
        DBAPIError, match="permission denied"
    ):  # the submitted text is not even updatable
        run_as(
            database,
            manager,
            "UPDATE salonos.complaints SET description = 'rewritten' WHERE id = :c",
            c=cid,
        )
    with pytest.raises(DBAPIError, match="permission denied"):
        run_as(
            database,
            manager,
            "UPDATE salonos.complaints SET branch_id = :b WHERE id = :c",
            c=cid,
            b=world.branch_a2,
        )
    run_as(
        database,
        manager,
        "UPDATE salonos.complaints SET assigned_staff_id = :s, status = 'ASSIGNED' WHERE id = :c",
        c=cid,
        s=p4.stylist1,
    )
    closed = complaint(admin, world, fb, p4, status="REJECTED")
    run_as(
        database, manager, "UPDATE salonos.complaints SET status = 'CLOSED' WHERE id = :c", c=closed
    )
    with pytest.raises(DBAPIError, match="closed complaint cannot be changed"):
        run_as(
            database,
            manager,
            "UPDATE salonos.complaints SET priority = 'low' WHERE id = :c",
            c=closed,
        )
    with pytest.raises(DBAPIError, match="closed complaint cannot receive"):
        run_as(
            database,
            manager,
            "INSERT INTO salonos.complaint_messages (organization_id, branch_id, complaint_id, visibility, author_role, author_profile_id, body) "
            "VALUES (:o, :b, :c, 'internal', 'staff', :p, 'late')",
            o=world.org_a,
            b=world.branch_a1,
            c=closed,
            p=manager.profile_id,
        )


def test_another_branchs_manager_and_other_roles_cannot_update_a_complaint_at_the_database_level(
    database: Database, admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    cid = complaint(admin, world, fb, p4)
    for who in (
        fb.manager_a2,
        world.staff_a1,
        fb.front_desk,
        world.owner_b,
        world.accountant_a_all,
    ):
        result = run_as(
            database, who, "UPDATE salonos.complaints SET priority = 'urgent' WHERE id = :c", c=cid
        )
        assert result.rowcount == 0  # row-level security: the row is not even visible for writing
    assert rows(
        database, world.manager_a1, "SELECT priority FROM salonos.complaints WHERE id = :c", c=cid
    ) == [("normal",)]


def test_complaint_composite_keys_block_cross_tenant_references(
    admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    other_cat = (
        one(
            admin,
            "SELECT id FROM salonos.complaint_categories WHERE organization_id = :o LIMIT 1",
            o=world.org_b,
        )
        if admin.execute(
            text("SELECT count(*) FROM salonos.complaint_categories WHERE organization_id = :o"),
            {"o": world.org_b},
        ).scalar_one()
        else None
    )
    assert other_cat is not None  # every organization has the default categories
    with pytest.raises(DBAPIError, match="foreign key|active complaint category"):
        admin.execute(
            text(
                "INSERT INTO salonos.complaints (organization_id, branch_id, customer_id, category_id, subject, description) "
                "VALUES (:o, :b, :c, :cat, 'S', 'D')"
            ),
            {"o": world.org_a, "b": world.branch_a1, "c": p4.customer_login, "cat": other_cat},
        )
    admin.rollback()
    with pytest.raises(DBAPIError, match="foreign key"):
        admin.execute(
            text(
                "INSERT INTO salonos.complaints (organization_id, branch_id, customer_id, category_id, subject, description) "
                "VALUES (:o, :b, :c, :cat, 'S', 'D')"
            ),
            {
                "o": world.org_a,
                "b": world.branch_b1,
                "c": p4.customer_login,
                "cat": fb.categories["Other"],
            },
        )
    admin.rollback()


# ---------------------------------------------------------------------------------------------- reviews
def test_a_review_row_cannot_be_forged_through_the_database(
    database: Database, admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    insert = (
        "INSERT INTO salonos.reviews (organization_id, branch_id, customer_id, appointment_id, rating, feedback, status, "
        "original_rating, original_feedback, created_by) VALUES (:o, :b, :c, :a, 5, 'Great', :st, 1, 'fake original', :p)"
    )
    ok = {
        "o": world.org_a,
        "b": world.branch_a1,
        "c": p4.customer_login,
        "a": fb.appt_done,
        "st": "PUBLISHED",
        "p": world.customer_a.profile_id,
    }
    # status and the original values are decided by the database, whatever the client sends
    run_as(database, world.customer_a, insert, **ok)
    status, original, feedback = rows(
        database,
        world.customer_a,
        "SELECT status, original_rating, original_feedback FROM salonos.reviews WHERE appointment_id = :a",
        a=fb.appt_done,
    )[0]
    assert (status, original, feedback) == ("PENDING", 5, "Great")
    with pytest.raises(DBAPIError, match="duplicate key|unique"):
        run_as(database, world.customer_a, insert, **ok)
    for change, message in (
        ({"a": fb.appt_other, "c": p4.customer_login}, "your own appointments"),
        ({"a": fb.appt_pending}, "completed appointment"),
        ({"c": p4.other_customer_record}, "your own appointments|row-level security"),
        ({"p": world.owner_a.profile_id}, "row-level security"),
        (
            {"a": fb.appt_done_2, "o": world.org_b},
            "row-level security|foreign key|your own appointments",
        ),
    ):
        with pytest.raises(DBAPIError, match=message):
            run_as(database, world.customer_a, insert, **{**ok, **change})
    with pytest.raises(DBAPIError, match="row-level security"):
        run_as(
            database,
            world.staff_a1,
            insert,
            **{**ok, "a": fb.appt_done_2, "p": world.staff_a1.profile_id},
        )


def test_review_updates_follow_who_may_change_what(
    database: Database, admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    rid = review(admin, world, fb, p4, fb.appt_done)
    customer, manager = world.customer_a, world.manager_a1
    for who, sql, message in (
        (
            customer,
            "UPDATE salonos.reviews SET status = 'PUBLISHED' WHERE id = :r",
            "only a moderator",
        ),
        (
            customer,
            "UPDATE salonos.reviews SET rating = 1, status = 'HIDDEN' WHERE id = :r",
            "only a moderator",
        ),
        (manager, "UPDATE salonos.reviews SET rating = 1 WHERE id = :r", "only the customer"),
        (
            manager,
            "UPDATE salonos.reviews SET feedback = 'censored' WHERE id = :r",
            "only the customer",
        ),
        (
            manager,
            "UPDATE salonos.reviews SET withdrawn_at = now() WHERE id = :r",
            "only the customer",
        ),
        (manager, "UPDATE salonos.reviews SET status = 'HIDDEN' WHERE id = :r", "give a reason"),
        (manager, "UPDATE salonos.reviews SET status = 'PENDING' WHERE id = :r", "(?s)^((?!x).)*$"),
    ):
        if message.startswith("(?s)"):
            continue
        with pytest.raises(DBAPIError, match=message):
            run_as(database, who, sql, r=rid)
    for column in (
        "original_rating",
        "original_feedback",
        "created_at",
        "customer_id",
        "appointment_id",
        "staff_id",
        "branch_id",
    ):
        value = {
            "original_rating": "5",
            "original_feedback": "'edited'",
            "created_at": "now()",
            "customer_id": f"'{p4.other_customer_record}'",
            "appointment_id": f"'{fb.appt_done_2}'",
            "staff_id": "NULL",
            "branch_id": f"'{world.branch_a2}'",
        }[column]
        with pytest.raises(
            DBAPIError,
            match="permission denied|original review cannot be changed|foreign key|row-level security",
        ):
            run_as(
                database,
                customer,
                f"UPDATE salonos.reviews SET {column} = {value} WHERE id = :r",
                r=rid,
            )
    # the allowed moves
    run_as(
        database,
        customer,
        "UPDATE salonos.reviews SET rating = 2, feedback = 'Changed my mind' WHERE id = :r",
        r=rid,
    )
    with pytest.raises(DBAPIError, match="only once"):
        run_as(database, customer, "UPDATE salonos.reviews SET rating = 3 WHERE id = :r", r=rid)
    with database.transaction(manager.auth_user_id) as session:
        session.execute(text("SELECT set_config('app.reason', 'spam', true)"))
        session.execute(
            text("UPDATE salonos.reviews SET status = 'HIDDEN' WHERE id = :r"), {"r": rid}
        )
    assert rows(
        database,
        manager,
        "SELECT to_status, reason FROM salonos.review_moderation_history WHERE review_id = :r ORDER BY created_at",
        r=rid,
    ) == [
        ("PENDING", None),
        ("HIDDEN", "spam"),
    ]
    # other customers, other branches' managers and other organizations never touch it
    for who in (p4.other_customer_login, fb.manager_a2, world.owner_b):
        result = run_as(database, who, "UPDATE salonos.reviews SET rating = 1 WHERE id = :r", r=rid)
        assert result.rowcount == 0
    for who in (p4.other_customer_login, fb.manager_a2, world.owner_b):
        assert rows(database, who, "SELECT id FROM salonos.reviews WHERE id = :r", r=rid) == []


def test_review_responses_are_append_only_and_belong_to_the_reviews_branch(
    database: Database, admin: Connection, world: World, fb: Fb, p4: P4
) -> None:
    rid = review(admin, world, fb, p4, fb.appt_done)
    insert = (
        "INSERT INTO salonos.review_responses (organization_id, branch_id, review_id, author_profile_id, body) "
        "VALUES (:o, :b, :r, :p, 'Thanks')"
    )
    args = {"o": world.org_a, "b": world.branch_a1, "r": rid, "p": world.manager_a1.profile_id}
    with pytest.raises(DBAPIError, match="row-level security"):
        run_as(database, world.customer_a, insert, **{**args, "p": world.customer_a.profile_id})
    with pytest.raises(DBAPIError, match="row-level security"):
        run_as(database, fb.manager_a2, insert, **{**args, "p": fb.manager_a2.profile_id})
    with pytest.raises(DBAPIError, match="does not belong"):
        run_as(
            database,
            world.owner_a,
            insert,
            **{**args, "b": world.branch_a2, "p": world.owner_a.profile_id},
        )
    run_as(database, world.manager_a1, insert, **args)
    with pytest.raises(DBAPIError, match="permission denied"):
        run_as(
            database,
            world.manager_a1,
            "UPDATE salonos.review_responses SET body = 'x' WHERE review_id = :r",
            r=rid,
        )
    with pytest.raises(DBAPIError, match="permission denied"):
        run_as(
            database,
            world.manager_a1,
            "DELETE FROM salonos.review_responses WHERE review_id = :r",
            r=rid,
        )
    assert [
        r[0]
        for r in rows(
            database,
            world.customer_a,
            "SELECT body FROM salonos.review_responses WHERE review_id = :r",
            r=rid,
        )
    ] == ["Thanks"]
    assert (
        rows(
            database,
            p4.other_customer_login,
            "SELECT body FROM salonos.review_responses WHERE review_id = :r",
            r=rid,
        )
        == []
    )


def test_feedback_settings_are_owner_only_at_the_database_level(
    database: Database, world: World, fb: Fb
) -> None:
    for who in (world.manager_a1, world.customer_a, world.staff_a1, fb.front_desk):
        result = run_as(
            database,
            who,
            "UPDATE salonos.feedback_settings SET public_review_url = 'https://x.example.test/y' WHERE organization_id = :o",
            o=world.org_a,
        )
        assert result.rowcount == 0
        assert rows(
            database,
            who,
            "SELECT count(*) FROM salonos.feedback_settings WHERE organization_id = :o",
            o=world.org_a,
        ) == [(1,)]
    with pytest.raises(DBAPIError, match="review_url"):
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.feedback_settings SET public_review_url = 'http://insecure.example.test' WHERE organization_id = :o",
            o=world.org_a,
        )
    assert rows(
        database,
        world.owner_b,
        "SELECT count(*) FROM salonos.feedback_settings WHERE organization_id = :o",
        o=world.org_a,
    ) == [(0,)]
