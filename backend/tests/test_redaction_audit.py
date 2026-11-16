"""Audit logging foundation and secret redaction."""

import uuid

from sqlalchemy import Connection, text

from app.core.redaction import REDACTED, redact
from app.db.session import Database
from app.repositories.audit import AuditRepository
from app.services.audit_service import AuditAction, record_audit_event
from tests.helpers import World


def test_redact_removes_sensitive_keys_recursively() -> None:
    cleaned = redact(
        {
            "name": "Test",
            "password": "p",
            "nested": {"access_token": "t", "Authorization": "Bearer abc.def.ghi", "ok": 1},
            "items": [{"apiKey": "k"}, "plain"],
            "SUPABASE_SECRET_KEY": "sb_secret_x",
        }
    )
    assert cleaned["name"] == "Test"
    assert cleaned["password"] == REDACTED
    assert cleaned["nested"]["access_token"] == REDACTED
    assert cleaned["nested"]["Authorization"] == REDACTED
    assert cleaned["nested"]["ok"] == 1
    assert cleaned["items"][0]["apiKey"] == REDACTED
    assert cleaned["items"][1] == "plain"
    assert cleaned["SUPABASE_SECRET_KEY"] == REDACTED


def test_redact_scrubs_token_like_values_inside_text() -> None:
    jwt_like = "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiIxMjMifQ.c2lnbmF0dXJlMTIzNDU2"
    cleaned = redact(
        {"note": f"login failed for token {jwt_like} please retry", "other": "sb_secret_abcdef123"}
    )
    assert jwt_like not in cleaned["note"]
    assert cleaned["other"] == REDACTED


def test_audit_event_is_persisted_with_context_and_redacted_metadata(
    database: Database, world: World
) -> None:
    resource = uuid.uuid4()
    with database.transaction(world.owner_a.auth_user_id) as session:
        record_audit_event(
            session,
            actor_user_id=world.owner_a.profile_id,
            action=AuditAction.BRANCH_CREATED,
            resource_type="branch",
            resource_id=resource,
            organization_id=world.org_a,
            branch_id=world.branch_a1,
            metadata={"note": "created", "password": "hunter2", "token": "abc"},
        )
    with database.transaction(world.owner_a.auth_user_id) as session:
        rows, _ = AuditRepository(session).list_page(
            world.org_a, branch_id=world.branch_a1, limit=10, offset=0
        )
    entry = next(row for row in rows if row.resource_id == str(resource))
    assert entry.actor_user_id == world.owner_a.profile_id
    assert entry.organization_id == world.org_a
    assert entry.branch_id == world.branch_a1
    assert entry.action == "branch.created"
    assert entry.event_metadata == {"note": "created", "password": REDACTED, "token": REDACTED}
    assert entry.occurred_at is not None


def test_writer_may_append_events_they_cannot_read_back(
    database: Database, admin: Connection, world: World
) -> None:
    """Staff may record an event in their organization but have no audit.read, so cannot list it."""
    with database.transaction(world.staff_a1.auth_user_id) as session:
        record_audit_event(
            session,
            actor_user_id=world.staff_a1.profile_id,
            action="test.staff_event",
            resource_type="test",
            organization_id=world.org_a,
        )
    stored = admin.execute(
        text("SELECT count(*) FROM salonos.audit_logs WHERE action = 'test.staff_event'")
    ).scalar_one()
    assert stored == 1
    with database.transaction(world.staff_a1.auth_user_id) as session:
        rows, total = AuditRepository(session).list_page(
            world.org_a, branch_id=None, limit=10, offset=0
        )
    assert rows == [] and total == 0
