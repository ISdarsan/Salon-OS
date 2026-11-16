import uuid
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.models import AuditLog


class AuditRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(
        self,
        *,
        actor_user_id: uuid.UUID | None,
        organization_id: uuid.UUID | None,
        branch_id: uuid.UUID | None,
        action: str,
        resource_type: str,
        resource_id: str | None,
        metadata: dict[str, Any],
    ) -> None:
        # The id is generated here so the INSERT needs no RETURNING clause: the writer may be allowed
        # to append events it is not allowed to read back (insert and select policies differ on
        # purpose), and RETURNING would be checked against the SELECT policy.
        self._session.execute(
            insert(AuditLog).values(
                id=uuid.uuid4(),
                actor_user_id=actor_user_id,
                organization_id=organization_id,
                branch_id=branch_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                event_metadata=metadata,
            )
        )

    def list_page(
        self, organization_id: uuid.UUID, *, branch_id: uuid.UUID | None, limit: int, offset: int
    ) -> tuple[list[AuditLog], int]:
        base = select(AuditLog).where(AuditLog.organization_id == organization_id)
        if branch_id is not None:
            base = base.where(AuditLog.branch_id == branch_id)
        total = self._session.scalar(select(func.count()).select_from(base.subquery())) or 0
        items = self._session.scalars(
            base.order_by(AuditLog.occurred_at.desc(), AuditLog.id).limit(limit).offset(offset)
        )
        return list(items), total
