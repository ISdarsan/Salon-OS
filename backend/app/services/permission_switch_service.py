"""The Admin's permission switches (Stage 3, master prompt 2.1): per organization, one permission on or off for a role.

Only the Admin may switch (the route requires organization-wide `user.manage`; the row-level policy requires the same).
The owner role cannot be switched, and never-delegable permissions cannot be switched on: checked here for a clear
message and again by a database trigger. Every change is audited with its reason."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import UnprocessableError
from app.models import Permission, Role, RolePermissionSwitch
from app.schemas.access import SwitchRead, SwitchWrite
from app.services.audit_service import record_audit_event

SWITCHABLE_ROLES = ("hr", "accountant", "branch_manager", "staff")
NEVER_DELEGABLE = (
    "user.manage",
    "user.manage_staff",
    "organization.manage",
    "branch.manage",
    "catalogue.manage",
    "billing.configure",
    "invoice.price_override",
)


def list_switches(session: Session, org: uuid.UUID) -> list[SwitchRead]:
    rows = session.execute(
        select(RolePermissionSwitch, Role.key, Permission.key)
        .join(Role, Role.id == RolePermissionSwitch.role_id)
        .join(Permission, Permission.id == RolePermissionSwitch.permission_id)
        .where(RolePermissionSwitch.organization_id == org)
        .order_by(Role.key, Permission.key)
    ).all()
    return [
        SwitchRead(
            role_key=role_key,
            permission_key=permission_key,
            enabled=row.enabled,
            reason=row.reason,
            changed_by=row.changed_by,
            changed_at=row.changed_at,
        )
        for row, role_key, permission_key in rows
    ]


def set_switch(session: Session, ctx: AuthContext, org: uuid.UUID, data: SwitchWrite) -> SwitchRead:
    if data.role_key not in SWITCHABLE_ROLES:
        raise UnprocessableError(f"The permissions of '{data.role_key}' cannot be switched.")
    if data.enabled and data.permission_key in NEVER_DELEGABLE:
        raise UnprocessableError(
            f"'{data.permission_key}' is never delegable and cannot be switched on."
        )
    role = session.scalars(select(Role).where(Role.key == data.role_key)).first()
    permission = session.scalars(
        select(Permission).where(Permission.key == data.permission_key)
    ).first()
    if role is None or permission is None:
        raise UnprocessableError("Unknown role or permission.")
    existing = session.get(RolePermissionSwitch, (org, role.id, permission.id))
    previous = existing.enabled if existing is not None else None
    reason = data.reason.strip()
    if existing is None:
        session.add(
            RolePermissionSwitch(
                organization_id=org,
                role_id=role.id,
                permission_id=permission.id,
                enabled=data.enabled,
                reason=reason,
                changed_by=ctx.profile_id,
            )
        )
    else:
        existing.enabled = data.enabled
        existing.reason = reason
        existing.changed_by = ctx.profile_id
        existing.changed_at = datetime.now(UTC)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="permission.switched",
        resource_type="role",
        resource_id=role.id,
        organization_id=org,
        metadata={
            "role": data.role_key,
            "permission": data.permission_key,
            "enabled": data.enabled,
            "previous": previous,
            "reason": reason,
        },
    )
    return SwitchRead(
        role_key=data.role_key,
        permission_key=data.permission_key,
        enabled=data.enabled,
        reason=reason,
        changed_by=ctx.profile_id,
        changed_at=datetime.now(UTC),
    )
