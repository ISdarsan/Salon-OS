import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_session,
    require_any_org_permission,
    require_branch_permission,
    require_org_permission,
)
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.repositories.catalogue import CatalogueRepository
from app.schemas.catalogue import (
    Audience,
    BranchServiceView,
    CategoryCreate,
    CategoryRead,
    CategoryUpdate,
    OverrideRead,
    OverrideWrite,
    ServiceCreate,
    ServiceRead,
    ServiceStatus,
    ServiceUpdate,
    VariantInput,
    VariantRead,
    VariantUpdate,
)
from app.schemas.common import Page, PageParams, page_params
from app.services import catalogue_service as svc

router = APIRouter(prefix="/organizations/{organization_id}", tags=["catalogue"])

Reader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.CATALOGUE_READ))]
Manager = Annotated[AuthContext, Depends(require_org_permission(Perm.CATALOGUE_MANAGE))]
DbSession = Annotated[Session, Depends(get_session)]


@router.get(
    "/service-categories", response_model=list[CategoryRead], summary="List service categories"
)
def list_categories(
    organization_id: uuid.UUID, _: Reader, session: DbSession
) -> list[CategoryRead]:
    return [
        CategoryRead.model_validate(c)
        for c in CatalogueRepository(session).list_categories(organization_id)
    ]


@router.post(
    "/service-categories", response_model=CategoryRead, status_code=status.HTTP_201_CREATED
)
def create_category(
    organization_id: uuid.UUID, body: CategoryCreate, ctx: Manager, session: DbSession
) -> CategoryRead:
    return CategoryRead.model_validate(
        svc.create_category(session, ctx.profile_id, organization_id, body)
    )


@router.patch("/service-categories/{category_id}", response_model=CategoryRead)
def update_category(
    organization_id: uuid.UUID,
    category_id: uuid.UUID,
    body: CategoryUpdate,
    ctx: Manager,
    session: DbSession,
) -> CategoryRead:
    return CategoryRead.model_validate(
        svc.update_category(session, ctx.profile_id, organization_id, category_id, body)
    )


@router.get(
    "/services",
    response_model=Page[ServiceRead],
    summary="List services (managers also see drafts)",
)
def list_services(
    organization_id: uuid.UUID,
    _: Reader,
    session: DbSession,
    page: Annotated[PageParams, Depends(page_params)],
    category_id: uuid.UUID | None = None,
    status_filter: Annotated[ServiceStatus | None, Query(alias="status")] = None,
    audience: Audience | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[ServiceRead]:
    items, total = CatalogueRepository(session).list_services(
        organization_id,
        category_id=category_id,
        status=status_filter,
        audience=audience,
        query=q,
        limit=page.limit,
        offset=page.offset,
    )
    return Page[ServiceRead](
        items=[svc.to_read(s) for s in items], total=total, limit=page.limit, offset=page.offset
    )


@router.post("/services", response_model=ServiceRead, status_code=status.HTTP_201_CREATED)
def create_service(
    organization_id: uuid.UUID, body: ServiceCreate, ctx: Manager, session: DbSession
) -> ServiceRead:
    return svc.to_read(svc.create_service(session, ctx.profile_id, organization_id, body))


@router.get("/services/{service_id}", response_model=ServiceRead)
def get_service(
    organization_id: uuid.UUID, service_id: uuid.UUID, _: Reader, session: DbSession
) -> ServiceRead:
    return svc.to_read(svc.get_service(session, organization_id, service_id))


@router.patch("/services/{service_id}", response_model=ServiceRead)
def update_service(
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    body: ServiceUpdate,
    ctx: Manager,
    session: DbSession,
) -> ServiceRead:
    return svc.to_read(
        svc.update_service(session, ctx.profile_id, organization_id, service_id, body)
    )


@router.post(
    "/services/{service_id}/variants",
    response_model=VariantRead,
    status_code=status.HTTP_201_CREATED,
)
def add_variant(
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    body: VariantInput,
    ctx: Manager,
    session: DbSession,
) -> VariantRead:
    return VariantRead.model_validate(
        svc.add_variant(session, ctx.profile_id, organization_id, service_id, body)
    )


@router.patch("/services/{service_id}/variants/{variant_id}", response_model=VariantRead)
def update_variant(
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    variant_id: uuid.UUID,
    body: VariantUpdate,
    ctx: Manager,
    session: DbSession,
) -> VariantRead:
    return VariantRead.model_validate(
        svc.update_variant(session, ctx.profile_id, organization_id, service_id, variant_id, body)
    )


@router.get(
    "/branches/{branch_id}/catalogue",
    response_model=list[BranchServiceView],
    summary="Active services as offered at one branch (organization prices unless overridden)",
)
def branch_catalogue(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    _: Annotated[AuthContext, Depends(require_branch_permission(Perm.CATALOGUE_READ))],
    session: DbSession,
) -> list[BranchServiceView]:
    return svc.branch_catalogue(session, organization_id, branch_id)


@router.put(
    "/branches/{branch_id}/variants/{variant_id}/override",
    response_model=OverrideRead,
    summary="Set (or archive) a branch availability/price override",
)
def set_override(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    variant_id: uuid.UUID,
    body: OverrideWrite,
    ctx: Annotated[AuthContext, Depends(require_branch_permission(Perm.CATALOGUE_MANAGE))],
    session: DbSession,
) -> OverrideRead:
    return OverrideRead.model_validate(
        svc.set_override(session, ctx.profile_id, organization_id, branch_id, variant_id, body)
    )
