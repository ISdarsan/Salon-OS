"""Product master and product groups. Stock and movements are Phase 7; nothing here tracks quantities on hand."""

import uuid

from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.models import Product, ProductGroup, ProductGroupMember
from app.repositories.products import ProductRepository
from app.schemas.product import (
    GroupCreate,
    GroupMembersWrite,
    GroupRead,
    GroupUpdate,
    ProductCreate,
    ProductUpdate,
)
from app.services.audit_service import record_audit_event
from app.services.db_helpers import run_or_conflict


def create_product(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    data: ProductCreate,
    *,
    source: str = "manual",
) -> Product:
    product = Product(
        organization_id=org,
        name=data.name,
        brand=data.brand,
        product_line=data.product_line,
        kind=data.kind,
        base_unit=data.base_unit,
        pack_size=data.pack_size,
        sku=data.sku,
        barcode=data.barcode,
        shade_code=data.shade_code,
        status=data.status,
        source=source,
        source_reference=data.source_reference,
    )
    run_or_conflict(
        session,
        lambda: session.add(product),
        "A product with the same identity or barcode already exists.",
    )
    record_audit_event(
        session,
        actor_user_id=actor,
        action="product.created",
        resource_type="product",
        resource_id=product.id,
        organization_id=org,
        metadata={"name": product.name, "kind": product.kind, "source": source},
    )
    return product


def update_product(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    product_id: uuid.UUID,
    data: ProductUpdate,
) -> Product:
    repo = ProductRepository(session)
    product = repo.get_product(org, product_id)
    if product is None:
        raise NotFoundError()
    changes = data.model_dump(exclude_unset=True)
    # Quantities in mapping lines are expressed in the product's unit, so the unit may not change underneath them.
    if (
        "base_unit" in changes
        and changes["base_unit"] != product.base_unit
        and repo.product_is_referenced(product.id)
    ):
        raise ConflictError(
            "The unit cannot change while the product is used by mapping lines or groups."
        )
    for key, value in changes.items():
        setattr(product, key, value)
    run_or_conflict(
        session, lambda: None, "A product with the same identity or barcode already exists."
    )
    record_audit_event(
        session,
        actor_user_id=actor,
        action="product.updated",
        resource_type="product",
        resource_id=product.id,
        organization_id=org,
        metadata={"fields": sorted(changes)},
    )
    return product


def _validate_members(
    session: Session, org: uuid.UUID, group: ProductGroup, product_ids: list[uuid.UUID]
) -> None:
    products = ProductRepository(session).products_by_ids(org, product_ids)
    if {p.id for p in products} != set(product_ids):
        raise UnprocessableError("One or more products do not exist in this organization.")
    mismatched = [p for p in products if p.base_unit != group.base_unit]
    if mismatched:
        raise UnprocessableError(f"Every member must use the group's unit ({group.base_unit}).")
    if any(p.status == "archived" for p in products):
        raise UnprocessableError("Archived products cannot be added to a group.")


def _apply_members(
    session: Session, org: uuid.UUID, group_id: uuid.UUID, product_ids: list[uuid.UUID]
) -> None:
    existing = {m.product_id: m for m in ProductRepository(session).all_members(group_id)}
    wanted = set(product_ids)
    for product_id in wanted:
        row = existing.get(product_id)
        if row is None:
            session.add(
                ProductGroupMember(organization_id=org, group_id=group_id, product_id=product_id)
            )
        else:
            row.is_active = True
    for product_id, row in existing.items():
        if product_id not in wanted:
            row.is_active = False
    session.flush()


def to_group_read(session: Session, groups: list[ProductGroup]) -> list[GroupRead]:
    members = ProductRepository(session).members([g.id for g in groups])
    result = []
    for group in groups:
        read = GroupRead.model_validate(group)
        read.product_ids = sorted(members.get(group.id, []))
        result.append(read)
    return result


def create_group(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    data: GroupCreate,
    *,
    source: str = "manual",
) -> ProductGroup:
    group = ProductGroup(
        organization_id=org,
        name=data.name,
        description=data.description,
        base_unit=data.base_unit,
        status=data.status,
        source=source,
    )
    run_or_conflict(
        session, lambda: session.add(group), "A product group with this name already exists."
    )
    _validate_members(session, org, group, data.product_ids)
    _apply_members(session, org, group.id, data.product_ids)
    record_audit_event(
        session,
        actor_user_id=actor,
        action="product.group_created",
        resource_type="product_group",
        resource_id=group.id,
        organization_id=org,
        metadata={"name": group.name, "members": len(data.product_ids)},
    )
    return group


def update_group(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    group_id: uuid.UUID,
    data: GroupUpdate,
) -> ProductGroup:
    group = ProductRepository(session).get_group(org, group_id)
    if group is None:
        raise NotFoundError()
    changes = data.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(group, key, value)
    run_or_conflict(session, lambda: None, "A product group with this name already exists.")
    record_audit_event(
        session,
        actor_user_id=actor,
        action="product.group_updated",
        resource_type="product_group",
        resource_id=group.id,
        organization_id=org,
        metadata={"fields": sorted(changes)},
    )
    return group


def set_group_members(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    group_id: uuid.UUID,
    data: GroupMembersWrite,
) -> ProductGroup:
    group = ProductRepository(session).get_group(org, group_id)
    if group is None:
        raise NotFoundError()
    _validate_members(session, org, group, data.product_ids)
    _apply_members(session, org, group.id, data.product_ids)
    record_audit_event(
        session,
        actor_user_id=actor,
        action="product.group_members_set",
        resource_type="product_group",
        resource_id=group.id,
        organization_id=org,
        metadata={"members": len(data.product_ids)},
    )
    return group
