from dataclasses import dataclass
from uuid import UUID

from app.core.permissions import Grant


@dataclass(frozen=True)
class AuthContext:
    """Who is calling, resolved from a verified token plus verified database memberships."""

    profile_id: UUID
    auth_user_id: UUID
    email: str | None
    full_name: str | None
    grants: tuple[Grant, ...]

    @property
    def organization_ids(self) -> frozenset[UUID]:
        return frozenset(grant.organization_id for grant in self.grants)

    def is_member_of(self, organization_id: UUID) -> bool:
        return organization_id in self.organization_ids

    def has_permission(
        self, permission: str, organization_id: UUID, branch_id: UUID | None = None
    ) -> bool:
        return any(grant.allows(permission, organization_id, branch_id) for grant in self.grants)

    def has_permission_anywhere_in(self, permission: str, organization_id: UUID) -> bool:
        """True if any grant in the organization (org-wide or branch-scoped) carries the permission."""
        return any(
            grant.organization_id == organization_id and permission in grant.permissions
            for grant in self.grants
        )


@dataclass(frozen=True)
class Scope:
    """The organization/branch the client asked to work in, after server-side validation."""

    organization_id: UUID | None
    branch_id: UUID | None
