"""User and access management API (Owner, and Managers holding Staff administration for their branches)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_any_org_permission_of, require_org_permission
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.access import (
    AccessUserPage,
    AccessUserRead,
    AddonOption,
    AddonRequest,
    AssignRequest,
    ChangeResult,
    DelegationRequest,
    HistoryItem,
    LegacyApplyRequest,
    LegacyReport,
    ManagerReportRollout,
    ProfileLookupRequest,
    ProfileLookupResult,
    RoleMappingReport,
    RoleOption,
    SwitchRead,
    SwitchWrite,
)
from app.services import access_service as svc
from app.services import legacy_access_service as legacy
from app.services import manager_report_rollout as rollout
from app.services import permission_switch_service, role_mapping_service

router = APIRouter(prefix="/organizations/{organization_id}/access", tags=["access management"])

Admin = Annotated[
    AuthContext, Depends(require_any_org_permission_of(Perm.USER_MANAGE, Perm.USER_MANAGE_STAFF))
]
OwnerOnly = Annotated[AuthContext, Depends(require_org_permission(Perm.USER_MANAGE))]
DbSession = Annotated[Session, Depends(get_session)]


@router.get("/roles", response_model=list[RoleOption], summary="Roles shown in user management")
def list_roles(organization_id: uuid.UUID, ctx: Admin, session: DbSession) -> list[RoleOption]:
    return svc.list_roles(session, ctx, organization_id)


@router.get(
    "/users",
    response_model=AccessUserPage,
    summary="People and their access within the caller's scope",
)
def list_users(
    organization_id: uuid.UUID,
    ctx: Admin,
    session: DbSession,
    q: Annotated[str | None, Query(max_length=100)] = None,
    role: Annotated[str | None, Query(max_length=60)] = None,
    branch_id: uuid.UUID | None = None,
    status: Annotated[str | None, Query(pattern="^(active|suspended|revoked)$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AccessUserPage:
    return svc.list_users(
        session,
        ctx,
        organization_id,
        q=q,
        role=role,
        branch_id=branch_id,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.get("/users/{user_id}", response_model=AccessUserRead)
def get_user(
    organization_id: uuid.UUID, user_id: uuid.UUID, ctx: Admin, session: DbSession
) -> AccessUserRead:
    return svc.get_user(session, ctx, organization_id, user_id)


@router.post(
    "/lookup",
    response_model=ProfileLookupResult,
    summary="Find an account that has already signed in",
)
def lookup(
    organization_id: uuid.UUID, body: ProfileLookupRequest, ctx: Admin, session: DbSession
) -> ProfileLookupResult:
    return svc.lookup_profile(session, ctx, organization_id, body.email)


@router.post(
    "/memberships",
    response_model=ChangeResult,
    status_code=201,
    summary="Assign a role at one or more branches",
)
def assign(
    organization_id: uuid.UUID, body: AssignRequest, ctx: Admin, session: DbSession
) -> ChangeResult:
    return svc.assign(session, ctx, organization_id, body)


@router.post("/users/{user_id}/suspend", response_model=ChangeResult)
def suspend_user(
    organization_id: uuid.UUID, user_id: uuid.UUID, ctx: Admin, session: DbSession
) -> ChangeResult:
    return svc.change_status(session, ctx, organization_id, "suspend", user_id=user_id)


@router.post("/users/{user_id}/reactivate", response_model=ChangeResult)
def reactivate_user(
    organization_id: uuid.UUID, user_id: uuid.UUID, ctx: Admin, session: DbSession
) -> ChangeResult:
    return svc.change_status(session, ctx, organization_id, "reactivate", user_id=user_id)


@router.post("/users/{user_id}/revoke", response_model=ChangeResult)
def revoke_user(
    organization_id: uuid.UUID, user_id: uuid.UUID, ctx: Admin, session: DbSession
) -> ChangeResult:
    return svc.change_status(session, ctx, organization_id, "revoke", user_id=user_id)


@router.post("/memberships/{membership_id}/suspend", response_model=ChangeResult)
def suspend_membership(
    organization_id: uuid.UUID, membership_id: uuid.UUID, ctx: Admin, session: DbSession
) -> ChangeResult:
    return svc.change_status(session, ctx, organization_id, "suspend", membership_id=membership_id)


@router.post("/memberships/{membership_id}/reactivate", response_model=ChangeResult)
def reactivate_membership(
    organization_id: uuid.UUID, membership_id: uuid.UUID, ctx: Admin, session: DbSession
) -> ChangeResult:
    return svc.change_status(
        session, ctx, organization_id, "reactivate", membership_id=membership_id
    )


@router.post("/memberships/{membership_id}/revoke", response_model=ChangeResult)
def revoke_membership(
    organization_id: uuid.UUID, membership_id: uuid.UUID, ctx: Admin, session: DbSession
) -> ChangeResult:
    return svc.change_status(session, ctx, organization_id, "revoke", membership_id=membership_id)


@router.post(
    "/delegations",
    response_model=ChangeResult,
    status_code=201,
    summary="Grant Staff administration (Owner only)",
)
def grant_delegation(
    organization_id: uuid.UUID, body: DelegationRequest, ctx: OwnerOnly, session: DbSession
) -> ChangeResult:
    return svc.grant_delegation(session, ctx, organization_id, body.user_id, body.branch_id)


@router.post(
    "/delegations/revoke",
    response_model=ChangeResult,
    summary="Revoke Staff administration (Owner only)",
)
def revoke_delegation(
    organization_id: uuid.UUID, body: DelegationRequest, ctx: OwnerOnly, session: DbSession
) -> ChangeResult:
    return svc.revoke_delegation(session, ctx, organization_id, body.user_id, body.branch_id)


@router.get(
    "/users/{user_id}/history",
    response_model=list[HistoryItem],
    summary="Access history (Owner only)",
)
def history(
    organization_id: uuid.UUID, user_id: uuid.UUID, ctx: OwnerOnly, session: DbSession
) -> list[HistoryItem]:
    return svc.history(session, ctx, organization_id, user_id)


@router.get(
    "/legacy",
    response_model=LegacyReport,
    summary="Dry run: legacy Receptionist/Accountant memberships",
)
def legacy_report(organization_id: uuid.UUID, ctx: OwnerOnly, session: DbSession) -> LegacyReport:
    return legacy.report(session, organization_id)


@router.post(
    "/legacy/apply", response_model=LegacyReport, summary="Apply owner-confirmed legacy mappings"
)
def legacy_apply(
    organization_id: uuid.UUID, body: LegacyApplyRequest, ctx: OwnerOnly, session: DbSession
) -> LegacyReport:
    return legacy.apply(session, organization_id, body.mappings, ctx_owner=True)


@router.get(
    "/addons",
    response_model=list[AddonOption],
    summary="Technical permission add-ons an owner can grant (Owner only)",
)
def list_addons(
    organization_id: uuid.UUID, ctx: OwnerOnly, session: DbSession
) -> list[AddonOption]:
    return svc.list_addons(session, ctx, organization_id)


@router.post(
    "/addons",
    response_model=ChangeResult,
    status_code=201,
    summary="Grant a permission add-on for one branch (Owner only)",
)
def grant_addon(
    organization_id: uuid.UUID, body: AddonRequest, ctx: OwnerOnly, session: DbSession
) -> ChangeResult:
    return svc.grant_addon(
        session, ctx, organization_id, body.user_id, body.branch_id, body.addon_key
    )


@router.post(
    "/addons/revoke",
    response_model=ChangeResult,
    summary="Revoke a permission add-on for one branch (Owner only)",
)
def revoke_addon(
    organization_id: uuid.UUID, body: AddonRequest, ctx: OwnerOnly, session: DbSession
) -> ChangeResult:
    return svc.revoke_addon(
        session, ctx, organization_id, body.user_id, body.branch_id, body.addon_key
    )


@router.get(
    "/addons/manager-reports",
    response_model=ManagerReportRollout,
    summary="Dry run: who holds the financial reports add-on before the Manager bundle changes (Owner only)",
)
def manager_reports_dry_run(
    organization_id: uuid.UUID, ctx: OwnerOnly, session: DbSession
) -> ManagerReportRollout:
    return rollout.dry_run(session, organization_id)


@router.get(
    "/role-mapping",
    response_model=RoleMappingReport,
    summary="Dry run: where the section 2 role model would put every membership (changes nothing)",
)
def role_mapping(
    organization_id: uuid.UUID, ctx: OwnerOnly, session: DbSession
) -> RoleMappingReport:
    return role_mapping_service.report(session, organization_id)


@router.get(
    "/permission-switches",
    response_model=list[SwitchRead],
    summary="The Admin's permission switches for this organization",
)
def list_permission_switches(
    organization_id: uuid.UUID, ctx: OwnerOnly, session: DbSession
) -> list[SwitchRead]:
    return permission_switch_service.list_switches(session, organization_id)


@router.put(
    "/permission-switches",
    response_model=SwitchRead,
    summary="Switch one permission on or off for a role (Admin only, with a reason)",
)
def put_permission_switch(
    organization_id: uuid.UUID, body: SwitchWrite, ctx: OwnerOnly, session: DbSession
) -> SwitchRead:
    return permission_switch_service.set_switch(session, ctx, organization_id, body)
