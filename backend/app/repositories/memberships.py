import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Grant
from app.models import Membership, Organization, Permission, Role, RolePermission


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
        return [
            Grant(
                organization_id=org, branch_id=branch, role_key=role, permissions=frozenset(perms)
            )
            for (org, branch, role), perms in sorted(
                permissions.items(), key=lambda item: str(item[0])
            )
        ]
