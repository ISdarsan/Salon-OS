import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.catalogue import WriteModel

MembershipKind = Literal["business", "delegation", "legacy"]
MembershipStatus = Literal["active", "suspended", "revoked"]


class RoleOption(BaseModel):
    key: str
    label: str
    description: str | None
    scope: Literal["organization", "branch"]
    assignable: bool  # false = retired (Receptionist, Accountant): shown for information only
    can_assign: bool  # whether THIS caller may assign it
    kind: MembershipKind


class MembershipRead(BaseModel):
    id: uuid.UUID
    role_key: str
    role_label: str
    kind: MembershipKind
    branch_id: uuid.UUID | None
    branch_name: str | None
    status: MembershipStatus


class AccessUserRead(BaseModel):
    profile_id: uuid.UUID
    full_name: str | None
    email: str | None
    staff_member_id: uuid.UUID | None
    memberships: list[MembershipRead]
    summary_status: Literal["active", "suspended", "revoked", "mixed"]
    is_self: bool


class AccessUserPage(BaseModel):
    items: list[AccessUserRead]
    total: int


class ProfileLookupRequest(WriteModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class ProfileLookupResult(BaseModel):
    found: bool
    profile_id: uuid.UUID | None = None
    full_name: str | None = None
    already_has_access: bool = False
    note: str


class AssignRequest(WriteModel):
    user_id: uuid.UUID
    role_key: str = Field(min_length=2, max_length=60)
    branch_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)


class DelegationRequest(WriteModel):
    user_id: uuid.UUID
    branch_id: uuid.UUID


class ChangeResult(BaseModel):
    changed: list[uuid.UUID]
    unchanged: list[uuid.UUID]
    skipped: list[uuid.UUID]
    message: str


class HistoryItem(BaseModel):
    occurred_at: datetime
    action: str
    actor_profile_id: uuid.UUID | None
    actor_name: str | None
    role_before: str | None
    role_after: str | None
    branch_before: uuid.UUID | None
    branch_after: uuid.UUID | None
    status_before: str | None
    status_after: str | None
    via: str | None


# ------------------------------------------------------------------ legacy membership migration (D-02)
class LegacyMapping(WriteModel):
    membership_id: uuid.UUID
    branch_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    confirm: bool = (
        False  # the owner's explicit confirmation for THIS person; nothing is applied without it
    )


class LegacyApplyRequest(WriteModel):
    mappings: list[LegacyMapping] = Field(min_length=1, max_length=500)


class LegacyRow(BaseModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    full_name: str | None
    email: str | None
    role_key: str
    role_label: str
    organization_wide: bool
    branch_id: uuid.UUID | None
    branch_name: str | None
    status: MembershipStatus
    suggested_role_key: str | None
    suggestion_note: str
    needs_branch_choice: bool


class LegacyReport(BaseModel):
    dry_run: bool
    rows: list[LegacyRow]
    applied: list[uuid.UUID] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    created_memberships: int = 0
    revoked_memberships: int = 0


# ------------------------------------------------------------------ customers (D-07)
class CustomerLookupRequest(WriteModel):
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=320)


class CustomerLookupMatch(BaseModel):
    customer_id: uuid.UUID
    display_name: str
    phone_tail: str | None
    in_my_branches: bool


class CustomerLookupResult(BaseModel):
    matches: list[CustomerLookupMatch]
    note: str


class CustomerAssociateRequest(WriteModel):
    branch_id: uuid.UUID
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=320)
