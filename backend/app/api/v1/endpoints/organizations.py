import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_session,
    require_any_org_permission,
    require_org_member,
    require_org_permission,
)
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.repositories.audit import AuditRepository
from app.schemas.audit import AuditLogRead
from app.schemas.branch import (
    BranchCreate,
    BranchRead,
    BranchReadiness,
    BranchUpdate,
    BusinessHoursRead,
    BusinessHoursWrite,
    ClosureCreate,
    ClosureRead,
)
from app.schemas.common import Page, PageParams, page_params
from app.services import branch_service

router = APIRouter(prefix="/organizations/{organization_id}", tags=["organizations"])


@router.get(
    "/branches", response_model=Page[BranchRead], summary="List branches the caller may see"
)
def list_branches(
    organization_id: uuid.UUID,
    _: Annotated[AuthContext, Depends(require_any_org_permission(Perm.BRANCH_READ))],
    session: Annotated[Session, Depends(get_session)],
    page: Annotated[PageParams, Depends(page_params)],
) -> Page[BranchRead]:
    items, total = branch_service.list_branches(
        session, organization_id, limit=page.limit, offset=page.offset
    )
    return Page[BranchRead](
        items=[BranchRead.model_validate(item) for item in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "/branches",
    response_model=BranchRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a branch (organization-wide branch.manage)",
)
def create_branch(
    organization_id: uuid.UUID,
    body: BranchCreate,
    ctx: Annotated[AuthContext, Depends(require_org_permission(Perm.BRANCH_MANAGE))],
    session: Annotated[Session, Depends(get_session)],
) -> BranchRead:
    branch = branch_service.create_branch(session, ctx, organization_id, body)
    return BranchRead.model_validate(branch)


@router.patch(
    "/branches/{branch_id}",
    response_model=BranchRead,
    summary="Edit a branch (organization-wide branch.manage)",
)
def update_branch(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: BranchUpdate,
    ctx: Annotated[AuthContext, Depends(require_org_permission(Perm.BRANCH_MANAGE))],
    session: Annotated[Session, Depends(get_session)],
) -> BranchRead:
    branch = branch_service.update_branch(session, ctx, organization_id, branch_id, body)
    return BranchRead.model_validate(branch)


@router.get(
    "/audit-logs", response_model=Page[AuditLogRead], summary="List audit events the caller may see"
)
def list_audit_logs(
    organization_id: uuid.UUID,
    _: Annotated[AuthContext, Depends(require_any_org_permission(Perm.AUDIT_READ))],
    session: Annotated[Session, Depends(get_session)],
    page: Annotated[PageParams, Depends(page_params)],
    branch_id: uuid.UUID | None = None,
) -> Page[AuditLogRead]:
    items, total = AuditRepository(session).list_page(
        organization_id, branch_id=branch_id, limit=page.limit, offset=page.offset
    )
    return Page[AuditLogRead](
        items=[AuditLogRead.model_validate(item) for item in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/branches/{branch_id}/business-hours",
    response_model=BusinessHoursRead,
    summary="Branch business hours (branch.read at the branch)",
)
def get_business_hours(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    ctx: Annotated[AuthContext, Depends(require_org_member)],
    session: Annotated[Session, Depends(get_session)],
) -> BusinessHoursRead:
    return branch_service.get_business_hours(session, ctx, organization_id, branch_id)


@router.put(
    "/branches/{branch_id}/business-hours",
    response_model=BusinessHoursRead,
    summary="Set business hours for the listed weekdays (organization-wide branch.manage)",
)
def set_business_hours(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: BusinessHoursWrite,
    ctx: Annotated[AuthContext, Depends(require_org_member)],
    session: Annotated[Session, Depends(get_session)],
) -> BusinessHoursRead:
    return branch_service.set_business_hours(session, ctx, organization_id, branch_id, body)


@router.get(
    "/branches/{branch_id}/readiness",
    response_model=BranchReadiness,
    summary="Whether the branch may accept public bookings (staff.read at the branch)",
)
def get_readiness(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    ctx: Annotated[AuthContext, Depends(require_org_member)],
    session: Annotated[Session, Depends(get_session)],
) -> BranchReadiness:
    return branch_service.get_readiness(session, ctx, organization_id, branch_id)


@router.get(
    "/branches/{branch_id}/closures",
    response_model=list[ClosureRead],
    summary="Holidays and one-off closures (branch.read at the branch)",
)
def list_closures(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    ctx: Annotated[AuthContext, Depends(require_org_member)],
    session: Annotated[Session, Depends(get_session)],
    include_cancelled: bool = False,
) -> list[ClosureRead]:
    return branch_service.list_closures(
        session, ctx, organization_id, branch_id, include_cancelled=include_cancelled
    )


@router.post(
    "/branches/{branch_id}/closures",
    response_model=ClosureRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a holiday or one-off closure (organization-wide branch.manage)",
)
def create_closure(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: ClosureCreate,
    ctx: Annotated[AuthContext, Depends(require_org_member)],
    session: Annotated[Session, Depends(get_session)],
) -> ClosureRead:
    return branch_service.create_closure(session, ctx, organization_id, branch_id, body)


@router.post(
    "/branches/{branch_id}/closures/{closure_id}/cancel",
    response_model=ClosureRead,
    summary="Cancel a closure (organization-wide branch.manage)",
)
def cancel_closure(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    closure_id: uuid.UUID,
    ctx: Annotated[AuthContext, Depends(require_org_member)],
    session: Annotated[Session, Depends(get_session)],
) -> ClosureRead:
    return branch_service.cancel_closure(session, ctx, organization_id, branch_id, closure_id)
