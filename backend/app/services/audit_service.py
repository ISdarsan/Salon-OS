import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.redaction import redact
from app.repositories.audit import AuditRepository


class AuditAction:
    PROFILE_CREATED = "user.profile_created"
    BRANCH_CREATED = "branch.created"


def record_audit_event(
    session: Session,
    *,
    actor_user_id: uuid.UUID | None,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | str | None = None,
    organization_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Append an audit event. Metadata is redacted so secrets/tokens can never be persisted."""
    AuditRepository(session).add(
        actor_user_id=actor_user_id,
        organization_id=organization_id,
        branch_id=branch_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        metadata=redact(metadata or {}),
    )
