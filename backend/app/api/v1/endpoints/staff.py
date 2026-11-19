import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_session,
    require_any_org_permission,
    require_any_org_permission_of,
    require_org_permission,
)
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.repositories.staff import StaffRepository
from app.schemas.catalogue import SimpleStatus
from app.schemas.common import Page, PageParams, page_params
from app.schemas.staff import (
    BranchAssignmentWrite,
    DesignationCreate,
    DesignationRead,
    DesignationUpdate,
    SkillsWrite,
    StaffCreate,
    StaffRead,
    StaffUpdate,
)
from app.services import staff_service as svc

router = APIRouter(prefix="/organizations/{organization_id}", tags=["staff"])

Reader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.STAFF_READ))]
Manager = Annotated[AuthContext, Depends(require_org_permission(Perm.STAFF_MANAGE))]
# Owner (organization-wide) or a Manager holding Staff administration for their branches (scoped in the service).
StaffAdmin = Annotated[
    AuthContext, Depends(require_any_org_permission_of(Perm.STAFF_MANAGE, Perm.USER_MANAGE_STAFF))
]
DbSession = Annotated[Session, Depends(get_session)]


def _contact_rule(
    ctx: AuthContext, organization_id: uuid.UUID
) -> Callable[[list[uuid.UUID]], bool]:
    """D-13: the Owner sees contact details of everyone; a Manager only of staff assigned to a branch where they hold
    `staff.contact.read`. Nobody else sees them."""
    if ctx.has_permission(Perm.STAFF_MANAGE, organization_id, None):
        return lambda _branches: True
    return lambda branches: any(
        ctx.has_permission(Perm.STAFF_CONTACT_READ, organization_id, b) for b in branches
    )


@router.get("/staff-designations", response_model=list[DesignationRead])
def list_designations(
    organization_id: uuid.UUID, _: Reader, session: DbSession
) -> list[DesignationRead]:
    return [
        DesignationRead.model_validate(d)
        for d in StaffRepository(session).list_designations(organization_id)
    ]


@router.post(
    "/staff-designations", response_model=DesignationRead, status_code=status.HTTP_201_CREATED
)
def create_designation(
    organization_id: uuid.UUID, body: DesignationCreate, ctx: Manager, session: DbSession
) -> DesignationRead:
    return DesignationRead.model_validate(
        svc.create_designation(session, ctx.profile_id, organization_id, body)
    )


@router.patch("/staff-designations/{designation_id}", response_model=DesignationRead)
def update_designation(
    organization_id: uuid.UUID,
    designation_id: uuid.UUID,
    body: DesignationUpdate,
    ctx: Manager,
    session: DbSession,
) -> DesignationRead:
    return DesignationRead.model_validate(
        svc.update_designation(session, ctx.profile_id, organization_id, designation_id, body)
    )


@router.get("/staff", response_model=Page[StaffRead], summary="List staff the caller may see")
def list_staff(
    organization_id: uuid.UUID,
    ctx: Reader,
    session: DbSession,
    page: Annotated[PageParams, Depends(page_params)],
    branch_id: uuid.UUID | None = None,
    status_filter: Annotated[SimpleStatus | None, Query(alias="status")] = None,
    designation_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[StaffRead]:
    members, total = StaffRepository(session).list_staff(
        organization_id,
        branch_id=branch_id,
        status=status_filter,
        designation_id=designation_id,
        query=q,
        limit=page.limit,
        offset=page.offset,
    )
    items = svc.to_read(session, members, include_contact=_contact_rule(ctx, organization_id))
    return Page[StaffRead](items=items, total=total, limit=page.limit, offset=page.offset)


def _one(
    session: Session, ctx: AuthContext, organization_id: uuid.UUID, staff_id: uuid.UUID
) -> StaffRead:
    member = svc.get_staff(session, organization_id, staff_id)
    return svc.to_read(session, [member], include_contact=_contact_rule(ctx, organization_id))[0]


@router.post("/staff", response_model=StaffRead, status_code=status.HTTP_201_CREATED)
def create_staff(
    organization_id: uuid.UUID, body: StaffCreate, ctx: StaffAdmin, session: DbSession
) -> StaffRead:
    member = svc.create_staff(session, ctx.profile_id, organization_id, body, ctx=ctx)
    return _one(session, ctx, organization_id, member.id)


@router.get("/staff/{staff_id}", response_model=StaffRead)
def get_staff(
    organization_id: uuid.UUID, staff_id: uuid.UUID, ctx: Reader, session: DbSession
) -> StaffRead:
    return _one(session, ctx, organization_id, staff_id)


@router.patch("/staff/{staff_id}", response_model=StaffRead)
def update_staff(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    body: StaffUpdate,
    ctx: StaffAdmin,
    session: DbSession,
) -> StaffRead:
    svc.update_staff(session, ctx.profile_id, organization_id, staff_id, body, ctx=ctx)
    return _one(session, ctx, organization_id, staff_id)


@router.put(
    "/staff/{staff_id}/branches", response_model=StaffRead, summary="Replace the branch assignments"
)
def set_branches(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    body: BranchAssignmentWrite,
    ctx: StaffAdmin,
    session: DbSession,
) -> StaffRead:
    svc.set_branches(session, ctx.profile_id, organization_id, staff_id, body, ctx=ctx)
    return _one(session, ctx, organization_id, staff_id)


@router.put(
    "/staff/{staff_id}/skills",
    response_model=StaffRead,
    summary="Replace the services a person can perform",
)
def set_skills(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    body: SkillsWrite,
    ctx: StaffAdmin,
    session: DbSession,
) -> StaffRead:
    svc.set_skills(session, ctx.profile_id, organization_id, staff_id, body, ctx=ctx)
    return _one(session, ctx, organization_id, staff_id)
