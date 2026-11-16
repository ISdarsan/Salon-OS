import uuid

from pydantic import BaseModel, ConfigDict


class ProfileRead(BaseModel):
    id: uuid.UUID
    full_name: str | None
    email: str | None


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    status: str


class MembershipRead(BaseModel):
    """One grant. branch_id is null for organization-wide access."""

    organization_id: uuid.UUID
    branch_id: uuid.UUID | None
    role_key: str
    permissions: list[str]


class MeResponse(BaseModel):
    profile: ProfileRead
    organizations: list[OrganizationRead]
    memberships: list[MembershipRead]


class ScopeResponse(BaseModel):
    organization_id: uuid.UUID | None
    branch_id: uuid.UUID | None
