import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Grant
from app.models import (
    Membership,
    Organization,
    Permission,
    Role,
    RolePermission,
    RolePermissionSwitch,
)


class MembershipRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_grants(self, profile_id: uuid.UUID) -> list[Grant]:
        """Active memberships of a profile with permissions resolved from the role bundles.

        Runs under RLS: organizations that are not active are invisible and drop out of the join.
        """
        statement = (
            select(Membership.organization_id, Membership.branch_id, Role.key, Permission.key)
            .join(Organization, Organization.id == Membership.organization_id)
            .join(Role, Role.id == Membership.role_id)
            .outerjoin(RolePermission, RolePermission.role_id == Role.id)
            .outerjoin(Permission, Permission.id == RolePermission.permission_id)
            .where(
                Membership.user_id == profile_id,
                Membership.status == "active",
                Organization.status == "active",
            )
        )
        permissions: dict[tuple[uuid.UUID, uuid.UUID | None, str], set[str]] = defaultdict(set)
        for organization_id, branch_id, role_key, permission_key in self._session.execute(
            statement
        ):
            bucket = permissions[(organization_id, branch_id, role_key)]
            if permission_key is not None:
                bucket.add(permission_key)
        # The Admin's permission switches (migration 0023): a switched-off permission is removed, a switched-on one added.
        # The database functions read the same switches, so both enforcement layers agree.
        orgs = {key[0] for key in permissions}
        if orgs:
            switches = self._session.execute(
                select(
                    RolePermissionSwitch.organization_id,
                    Role.key,
                    Permission.key,
                    RolePermissionSwitch.enabled,
                )
                .join(Role, Role.id == RolePermissionSwitch.role_id)
                .join(Permission, Permission.id == RolePermissionSwitch.permission_id)
                .where(RolePermissionSwitch.organization_id.in_(orgs))
            ).all()
            for switch_org, switch_role, switch_permission, enabled in switches:
                for (grant_org, _branch, grant_role), bucket in permissions.items():
                    if grant_org == switch_org and grant_role == switch_role:
                        if enabled:
                            bucket.add(switch_permission)
                        else:
                            bucket.discard(switch_permission)
        return [
            Grant(
                organization_id=org, branch_id=branch, role_key=role, permissions=frozenset(perms)
            )
            for (org, branch, role), perms in sorted(
                permissions.items(), key=lambda item: str(item[0])
            )
        ]
