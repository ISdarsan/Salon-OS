import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_any_org_permission, require_org_permission
from app.core.context import AuthContext
from app.core.errors import ForbiddenError
from app.core.permissions import Perm
from app.repositories.products import MappingRepository, ProductRepository
from app.schemas.catalogue import ServiceStatus
from app.schemas.common import Page, PageParams, page_params
from app.schemas.product import (
    EffectiveMappingRead,
    GroupCreate,
    GroupMembersWrite,
    GroupRead,
    GroupUpdate,
    Kind,
    MappingCreate,
    MappingRead,
    MappingUpdate,
    ProductCreate,
    ProductRead,
    ProductUpdate,
)
from app.services import mapping_service as maps
from app.services import product_service as svc

router = APIRouter(prefix="/organizations/{organization_id}", tags=["products and mapping"])

ProductReader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PRODUCT_READ))]
ProductManager = Annotated[AuthContext, Depends(require_org_permission(Perm.PRODUCT_MANAGE))]
MappingReader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.MAPPING_READ))]
MappingAnyManager = Annotated[AuthContext, Depends(require_any_org_permission(Perm.MAPPING_MANAGE))]
DbSession = Annotated[Session, Depends(get_session)]


# --------------------------------------------------------------------------- products
@router.get("/products", response_model=Page[ProductRead])
def list_products(
    organization_id: uuid.UUID,
    _: ProductReader,
    session: DbSession,
    page: Annotated[PageParams, Depends(page_params)],
    kind: Kind | None = None,
    status_filter: Annotated[ServiceStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[ProductRead]:
    items, total = ProductRepository(session).list_products(
        organization_id,
        kind=kind,
        status=status_filter,
        query=q,
        limit=page.limit,
        offset=page.offset,
    )
    return Page[ProductRead](
        items=[ProductRead.model_validate(i) for i in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post("/products", response_model=ProductRead, status_code=status.HTTP_201_CREATED)
def create_product(
    organization_id: uuid.UUID, body: ProductCreate, ctx: ProductManager, session: DbSession
) -> ProductRead:
    return ProductRead.model_validate(
        svc.create_product(session, ctx.profile_id, organization_id, body)
    )


@router.patch("/products/{product_id}", response_model=ProductRead)
def update_product(
    organization_id: uuid.UUID,
    product_id: uuid.UUID,
    body: ProductUpdate,
    ctx: ProductManager,
    session: DbSession,
) -> ProductRead:
    return ProductRead.model_validate(
        svc.update_product(session, ctx.profile_id, organization_id, product_id, body)
    )


# --------------------------------------------------------------------------- groups
@router.get("/product-groups", response_model=list[GroupRead])
def list_groups(
    organization_id: uuid.UUID, _: ProductReader, session: DbSession
) -> list[GroupRead]:
    return svc.to_group_read(session, ProductRepository(session).list_groups(organization_id))


@router.post("/product-groups", response_model=GroupRead, status_code=status.HTTP_201_CREATED)
def create_group(
    organization_id: uuid.UUID, body: GroupCreate, ctx: ProductManager, session: DbSession
) -> GroupRead:
    group = svc.create_group(session, ctx.profile_id, organization_id, body)
    return svc.to_group_read(session, [group])[0]


@router.patch("/product-groups/{group_id}", response_model=GroupRead)
def update_group(
    organization_id: uuid.UUID,
    group_id: uuid.UUID,
    body: GroupUpdate,
    ctx: ProductManager,
    session: DbSession,
) -> GroupRead:
    group = svc.update_group(session, ctx.profile_id, organization_id, group_id, body)
    return svc.to_group_read(session, [group])[0]


@router.put(
    "/product-groups/{group_id}/members",
    response_model=GroupRead,
    summary="Replace the group's members",
)
def set_group_members(
    organization_id: uuid.UUID,
    group_id: uuid.UUID,
    body: GroupMembersWrite,
    ctx: ProductManager,
    session: DbSession,
) -> GroupRead:
    group = svc.set_group_members(session, ctx.profile_id, organization_id, group_id, body)
    return svc.to_group_read(session, [group])[0]


# --------------------------------------------------------------------------- mapping lines
def _authorize_line(
    ctx: AuthContext, organization_id: uuid.UUID, branch_id: uuid.UUID | None
) -> None:
    """Organization defaults need an organization-wide grant; branch lines also accept that branch's grant."""
    if not ctx.has_permission(Perm.MAPPING_MANAGE, organization_id, branch_id):
        raise ForbiddenError()


@router.get("/service-mappings", response_model=Page[MappingRead])
def list_mappings(
    organization_id: uuid.UUID,
    _: MappingReader,
    session: DbSession,
    page: Annotated[PageParams, Depends(page_params)],
    service_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
    scope: Literal["all", "default", "branch"] = "all",
    status_filter: Annotated[
        Literal["draft", "active", "archived"] | None, Query(alias="status")
    ] = None,
    product_id: uuid.UUID | None = None,
    group_id: uuid.UUID | None = None,
) -> Page[MappingRead]:
    items, total = MappingRepository(session).search(
        organization_id,
        service_id=service_id,
        branch_id=branch_id,
        scope=scope,
        status=status_filter,
        product_id=product_id,
        group_id=group_id,
        limit=page.limit,
        offset=page.offset,
    )
    return Page[MappingRead](
        items=[MappingRead.model_validate(i) for i in items],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "/service-mappings",
    response_model=MappingRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a DRAFT mapping line (it must be approved before it is used)",
)
def create_mapping(
    organization_id: uuid.UUID, body: MappingCreate, ctx: MappingAnyManager, session: DbSession
) -> MappingRead:
    _authorize_line(ctx, organization_id, body.branch_id)
    return MappingRead.model_validate(
        maps.create_mapping(session, ctx.profile_id, organization_id, body)
    )


@router.patch("/service-mappings/{mapping_id}", response_model=MappingRead)
def update_mapping(
    organization_id: uuid.UUID,
    mapping_id: uuid.UUID,
    body: MappingUpdate,
    ctx: MappingAnyManager,
    session: DbSession,
) -> MappingRead:
    line = maps.get_mapping(session, organization_id, mapping_id)
    _authorize_line(ctx, organization_id, line.branch_id)
    return MappingRead.model_validate(
        maps.update_mapping(session, ctx.profile_id, organization_id, mapping_id, body)
    )


@router.post("/service-mappings/{mapping_id}/approve", response_model=MappingRead)
def approve_mapping(
    organization_id: uuid.UUID, mapping_id: uuid.UUID, ctx: MappingAnyManager, session: DbSession
) -> MappingRead:
    line = maps.get_mapping(session, organization_id, mapping_id)
    _authorize_line(ctx, organization_id, line.branch_id)
    return MappingRead.model_validate(
        maps.approve_mapping(session, ctx.profile_id, organization_id, mapping_id)
    )


@router.post("/service-mappings/{mapping_id}/archive", response_model=MappingRead)
def archive_mapping(
    organization_id: uuid.UUID, mapping_id: uuid.UUID, ctx: MappingAnyManager, session: DbSession
) -> MappingRead:
    line = maps.get_mapping(session, organization_id, mapping_id)
    _authorize_line(ctx, organization_id, line.branch_id)
    return MappingRead.model_validate(
        maps.archive_mapping(session, ctx.profile_id, organization_id, mapping_id)
    )


@router.get("/services/{service_id}/effective-mapping", response_model=EffectiveMappingRead)
def effective_mapping(
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    _: MappingReader,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    variant_id: uuid.UUID | None = None,
    on: date | None = None,
) -> EffectiveMappingRead:
    return maps.effective_mapping(
        session, organization_id, service_id, branch_id=branch_id, variant_id=variant_id, on=on
    )
