"""Service catalogue: categories, services with priced variants, and per-branch overrides.

Business rules enforced here (none of them invents an owner decision):
  * A service can only become ACTIVE when every live variant has a regular price. Incomplete data stays
    draft; nothing is defaulted to 0.
  * Durations may stay empty (open question P3-05); the API flags them as missing.
  * Activating, editing and archiving are audited.
"""

import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.models import BranchVariantOverride, Service, ServiceCategory, ServiceVariant
from app.repositories.catalogue import CatalogueRepository
from app.schemas.catalogue import (
    BranchServiceView,
    BranchVariantView,
    CategoryCreate,
    CategoryUpdate,
    OverrideWrite,
    ServiceCreate,
    ServiceRead,
    ServiceUpdate,
    VariantInput,
    VariantRead,
    VariantUpdate,
)
from app.services.audit_service import record_audit_event
from app.services.db_helpers import run_or_conflict

LIVE = ("draft", "active", "inactive")


def to_read(service: Service) -> ServiceRead:
    live_variants = [v for v in service.variants if v.status != "archived"]
    read = ServiceRead.model_validate(service)
    read.variants = [
        VariantRead.model_validate(v)
        for v in sorted(service.variants, key=lambda v: (v.sort_order, v.label or ""))
    ]
    read.missing_price = any(v.regular_price is None for v in live_variants)
    read.missing_duration = service.duration_minutes is None and all(
        v.duration_minutes is None for v in live_variants
    )
    return read


def _require_complete(service: Service) -> None:
    unpriced = [v for v in service.variants if v.status != "archived" and v.regular_price is None]
    if unpriced:
        raise UnprocessableError(
            "A service cannot be activated while a variant has no regular price."
        )
    if not [v for v in service.variants if v.status != "archived"]:
        raise UnprocessableError("A service needs at least one variant before it can be activated.")


# --------------------------------------------------------------------------- categories
def create_category(
    session: Session, actor: uuid.UUID | None, org: uuid.UUID, data: CategoryCreate
) -> ServiceCategory:
    category = ServiceCategory(
        organization_id=org, name=data.name, sort_order=data.sort_order, status=data.status
    )

    def add() -> ServiceCategory:
        session.add(category)
        return category

    run_or_conflict(session, add, "A category with this name already exists.")
    record_audit_event(
        session,
        actor_user_id=actor,
        action="catalogue.category_created",
        resource_type="service_category",
        resource_id=category.id,
        organization_id=org,
        metadata={"name": category.name},
    )
    return category


def update_category(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    category_id: uuid.UUID,
    data: CategoryUpdate,
) -> ServiceCategory:
    category = CatalogueRepository(session).get_category(org, category_id)
    if category is None:
        raise NotFoundError()
    changes = data.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(category, key, value)
    run_or_conflict(session, lambda: None, "A category with this name already exists.")
    record_audit_event(
        session,
        actor_user_id=actor,
        action="catalogue.category_updated",
        resource_type="service_category",
        resource_id=category.id,
        organization_id=org,
        metadata={"fields": sorted(changes)},
    )
    return category


# --------------------------------------------------------------------------- services
def _check_category(session: Session, org: uuid.UUID, category_id: uuid.UUID | None) -> None:
    if (
        category_id is not None
        and CatalogueRepository(session).get_category(org, category_id) is None
    ):
        raise UnprocessableError("The category does not exist in this organization.")


def _new_variant(
    org: uuid.UUID, service_id: uuid.UUID, data: VariantInput, status: str
) -> ServiceVariant:
    return ServiceVariant(
        organization_id=org,
        service_id=service_id,
        label=data.label,
        variant_type=data.variant_type,
        sort_order=data.sort_order,
        regular_price=data.regular_price,
        member_price=data.member_price,
        member_available=data.member_available,
        is_starting_price=data.is_starting_price,
        duration_minutes=data.duration_minutes,
        status=status,
    )


def create_service(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    data: ServiceCreate,
    *,
    source: str = "manual",
) -> Service:
    _check_category(session, org, data.category_id)
    service = Service(
        organization_id=org,
        category_id=data.category_id,
        name=data.name,
        audience=data.audience,
        description=data.description,
        duration_minutes=data.duration_minutes,
        buffer_minutes=data.buffer_minutes,
        is_best_seller=data.is_best_seller,
        status=data.status,
        source=source,
        source_reference=data.source_reference,
    )

    def add() -> None:
        session.add(service)
        session.flush()
        for variant in data.variants:
            session.add(
                _new_variant(
                    org, service.id, variant, "draft" if data.status == "draft" else "active"
                )
            )

    run_or_conflict(session, add, "A service with this name and audience already exists.")
    session.refresh(service, attribute_names=["variants"])
    if data.status == "active":
        _require_complete(service)  # raises -> the request transaction rolls back, nothing is saved
    record_audit_event(
        session,
        actor_user_id=actor,
        action="catalogue.service_created",
        resource_type="service",
        resource_id=service.id,
        organization_id=org,
        metadata={
            "name": service.name,
            "status": service.status,
            "variants": len(data.variants),
            "source": source,
        },
    )
    return service


def get_service(session: Session, org: uuid.UUID, service_id: uuid.UUID) -> Service:
    service = CatalogueRepository(session).get_service(org, service_id)
    if service is None:
        raise NotFoundError()
    return service


def update_service(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    service_id: uuid.UUID,
    data: ServiceUpdate,
) -> Service:
    service = get_service(session, org, service_id)
    changes = data.model_dump(exclude_unset=True)
    if "category_id" in changes:
        _check_category(session, org, changes["category_id"])
    previous = service.status
    for key, value in changes.items():
        setattr(service, key, value)
    if changes.get("status") == "active" and previous != "active":
        _require_complete(service)
        for variant in service.variants:
            if variant.status == "draft":
                variant.status = "active"
    run_or_conflict(session, lambda: None, "A service with this name and audience already exists.")
    session.refresh(service, attribute_names=["variants"])
    record_audit_event(
        session,
        actor_user_id=actor,
        action="catalogue.service_updated",
        resource_type="service",
        resource_id=service.id,
        organization_id=org,
        metadata={"fields": sorted(changes), "status_from": previous, "status_to": service.status},
    )
    return service


def add_variant(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    service_id: uuid.UUID,
    data: VariantInput,
) -> ServiceVariant:
    service = get_service(session, org, service_id)
    if service.status == "archived":
        raise ConflictError("An archived service cannot be changed.")
    variant = _new_variant(
        org, service.id, data, "active" if service.status == "active" else "draft"
    )
    live = [v for v in service.variants if v.status != "archived"]
    if live and (data.label is None or any(v.label is None for v in live)):
        raise UnprocessableError("Every variant needs a label when a service has more than one.")
    if service.status == "active" and variant.regular_price is None:
        raise UnprocessableError("A variant of an active service needs a regular price.")
    run_or_conflict(
        session, lambda: session.add(variant), "A variant with this label already exists."
    )
    record_audit_event(
        session,
        actor_user_id=actor,
        action="catalogue.variant_created",
        resource_type="service_variant",
        resource_id=variant.id,
        organization_id=org,
        metadata={"service_id": str(service.id), "label": variant.label},
    )
    return variant


def update_variant(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    service_id: uuid.UUID,
    variant_id: uuid.UUID,
    data: VariantUpdate,
) -> ServiceVariant:
    service = get_service(session, org, service_id)
    variant = next((v for v in service.variants if v.id == variant_id), None)
    if variant is None:
        raise NotFoundError()
    changes = data.model_dump(exclude_unset=True)
    if "member_available" in changes or "member_price" in changes:
        available = changes.get("member_available", variant.member_available)
        price = changes.get("member_price", variant.member_price)
        if not available and price is not None:
            raise UnprocessableError(
                "member_price must be empty when the service is not available to members."
            )
    for key, value in changes.items():
        setattr(variant, key, value)
    if (
        service.status == "active"
        and variant.status in ("active", "draft")
        and variant.regular_price is None
    ):
        raise UnprocessableError("A variant of an active service needs a regular price.")
    run_or_conflict(session, lambda: None, "A variant with this label already exists.")
    record_audit_event(
        session,
        actor_user_id=actor,
        action="catalogue.variant_updated",
        resource_type="service_variant",
        resource_id=variant.id,
        organization_id=org,
        metadata={"service_id": str(service.id), "fields": sorted(changes)},
    )
    return variant


# --------------------------------------------------------------------------- branch overrides and effective view
def set_override(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    variant_id: uuid.UUID,
    data: OverrideWrite,
) -> BranchVariantOverride:
    repo = CatalogueRepository(session)
    variant = repo.get_variant(org, variant_id)
    if variant is None:
        raise NotFoundError()
    if not data.is_available and (data.regular_price is not None or data.member_price is not None):
        raise UnprocessableError("An unavailable variant cannot carry an override price.")
    override = repo.get_override(branch_id, variant_id)
    if override is None:
        override = BranchVariantOverride(
            organization_id=org, branch_id=branch_id, variant_id=variant_id
        )
        session.add(override)
    override.is_available = data.is_available
    override.regular_price = data.regular_price
    override.member_price = data.member_price
    override.status = data.status
    run_or_conflict(session, lambda: None, "The override conflicts with an existing one.")
    record_audit_event(
        session,
        actor_user_id=actor,
        action="catalogue.branch_override_set",
        resource_type="branch_variant_override",
        resource_id=override.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "variant_id": str(variant_id),
            "available": data.is_available,
            "status": data.status,
        },
    )
    return override


def branch_catalogue(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID
) -> list[BranchServiceView]:
    """Active services as offered at one branch: organization prices unless the branch overrides them."""
    repo = CatalogueRepository(session)
    overrides = {o.variant_id: o for o in repo.overrides_for_branch(branch_id)}
    views: list[BranchServiceView] = []
    for service in repo.active_services_with_variants(org):
        variants: list[BranchVariantView] = []
        for variant in sorted(service.variants, key=lambda v: (v.sort_order, v.label or "")):
            if variant.status != "active":
                continue
            override = overrides.get(variant.id)
            regular: Decimal | None = variant.regular_price
            member: Decimal | None = variant.member_price
            overridden = False
            if override is not None:
                if override.regular_price is not None:
                    regular, overridden = override.regular_price, True
                if override.member_price is not None:
                    member, overridden = override.member_price, True
            variants.append(
                BranchVariantView(
                    variant_id=variant.id,
                    label=variant.label,
                    variant_type=variant.variant_type,
                    regular_price=regular,
                    member_price=member,
                    member_available=variant.member_available,
                    is_starting_price=variant.is_starting_price,
                    duration_minutes=variant.duration_minutes,
                    is_available=override.is_available if override is not None else True,
                    price_overridden=overridden,
                )
            )
        if variants and any(v.is_available for v in variants):
            views.append(
                BranchServiceView(
                    service_id=service.id,
                    name=service.name,
                    category_id=service.category_id,
                    audience=service.audience,
                    is_best_seller=service.is_best_seller,
                    duration_minutes=service.duration_minutes,
                    variants=variants,
                )
            )
    return views
