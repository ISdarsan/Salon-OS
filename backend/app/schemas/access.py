import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.catalogue import WriteModel

MembershipKind = Literal["business", "delegation", "legacy", "addon"]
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
    # The owner has read the permissions this person would GAIN (shown in the dry run) and accepts exactly those.
    accept_added_permissions: bool = False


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
    # Receptionist / front desk: Staff plus technical add-ons. Accountant: never converted (convertible = False).
    convertible: bool = True
    target_roles: list[str] = Field(default_factory=list)
    permissions_before: list[str] = Field(default_factory=list)
    permissions_after: list[str] = Field(default_factory=list)
    permissions_added: list[str] = Field(default_factory=list)
    permissions_lost: list[str] = Field(default_factory=list)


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


# ------------------------------------------------------------------ technical permission add-ons (migration 0014)
class AddonOption(BaseModel):
    key: str
    label: str
    description: str | None
    base_role_key: str  # the business role the same person must hold, active, at the same branch
    permissions: list[str]


class AddonRequest(WriteModel):
    user_id: uuid.UUID
    branch_id: uuid.UUID
    addon_key: str = Field(min_length=2, max_length=60)


class ManagerReportRow(BaseModel):
    user_id: uuid.UUID
    full_name: str | None
    email: str | None
    branch_id: uuid.UUID
    branch_name: str | None
    has_addon: bool
    would_lose: list[
        str
    ]  # the reporting permissions this Manager loses at this branch when the removal is applied


class ManagerReportRollout(BaseModel):
    """Dry run of the staged rollout: nothing is changed by reading it."""

    bundle_still_has_reports: bool  # false once the explicit apply step has been run
    permissions: list[str]
    rows: list[ManagerReportRow]
    ready: bool  # every active Manager branch membership holds the add-on
    missing: int


class RoleMappingRow(BaseModel):
    """One existing membership and where the section 2 role model would put it. Nothing here is applied."""

    membership_id: uuid.UUID
    user_id: uuid.UUID
    full_name: str | None
    email: str | None
    role_key: str
    branch_id: uuid.UUID | None
    branch_name: str | None
    status: MembershipStatus
    target_role: str | None  # admin | hr | accountant | manager | staff | None (retired)
    note: str
    conflicts: list[str] = Field(default_factory=list)
    permissions_added: list[str] = Field(default_factory=list)
    permissions_lost: list[str] = Field(default_factory=list)


class RoleMappingReport(BaseModel):
    dry_run: bool = True
    rows: list[RoleMappingRow]
    conflicts: list[str] = Field(
        default_factory=list, description="Organization-level problems the Admin must settle first"
    )
    staff_with_several_branches: list[uuid.UUID] = Field(default_factory=list)


class SwitchWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_key: str = Field(min_length=1, max_length=60)
    permission_key: str = Field(min_length=1, max_length=80)
    enabled: bool
    reason: str = Field(min_length=3, max_length=500)


class SwitchRead(BaseModel):
    role_key: str
    permission_key: str
    enabled: bool
    reason: str
    changed_by: uuid.UUID | None
    changed_at: datetime
