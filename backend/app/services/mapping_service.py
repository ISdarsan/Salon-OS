"""Service-to-product consumption mapping.

Lifecycle (supports the Phase 3 exit criterion "owner approves the mapping line by line"):
  draft  -- created manually or by an import; editable; never used for stock
  active -- approved by a person (approved_by / approved_at); immutable except end-dating and notes, so history
            stays traceable. To change a quantity, add a new line effective from a later date.
  archived
Quantities are in the target's base unit; no unit conversion is performed (enter grams, not kilograms).
Nothing here chooses a default for ranges or "depends" lines (open question P3-07).
"""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.models import ServiceProductMapping
from app.repositories.branches import BranchRepository
from app.repositories.catalogue import CatalogueRepository
from app.repositories.products import MappingRepository, ProductRepository
from app.schemas.product import (
    EffectiveMappingRead,
    MappingCreate,
    MappingUpdate,
    ResolvedComponentRead,
)
from app.services.audit_service import record_audit_event
from app.services.business_date import current_business_date
from app.services.db_helpers import run_or_conflict
from app.services.mapping_resolution import resolve_mapping


def _validate_shape(
    mode: str, quantity: object, low: object, high: object, unit: str | None
) -> None:
    if mode == "fixed" and (quantity is None or low is not None or high is not None):
        raise UnprocessableError("A fixed line needs a quantity only.")
    if mode == "range" and (quantity is not None or low is None or high is None or high < low):  # type: ignore[operator]
        raise UnprocessableError(
            "A range line needs quantity_min and quantity_max (max not below min)."
        )
    if mode in ("actual", "excluded") and any(v is not None for v in (quantity, low, high)):
        raise UnprocessableError(f"A {mode} line carries no quantity.")
    if mode != "excluded" and unit is None:
        raise UnprocessableError("A unit is required.")


def _target_unit(
    session: Session, org: uuid.UUID, product_id: uuid.UUID | None, group_id: uuid.UUID | None
) -> str:
    repo = ProductRepository(session)
    if product_id is not None:
        product = repo.get_product(org, product_id)
        if product is None:
            raise UnprocessableError("The product does not exist in this organization.")
        return product.base_unit
    group = repo.get_group(org, group_id) if group_id is not None else None
    if group is None:
        raise UnprocessableError("The product group does not exist in this organization.")
    return group.base_unit


def create_mapping(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    data: MappingCreate,
    *,
    source: str = "manual",
) -> ServiceProductMapping:
    catalogue = CatalogueRepository(session)
    service = catalogue.get_service(org, data.service_id)
    if service is None or service.status == "archived":
        raise UnprocessableError("The service does not exist or is archived.")
    if data.variant_id is not None and not any(v.id == data.variant_id for v in service.variants):
        raise UnprocessableError("The variant does not belong to that service.")
    if data.branch_id is not None and not BranchRepository(session).belongs_to_organization(
        org, data.branch_id
    ):
        raise UnprocessableError("The branch does not exist in this organization.")
    base_unit = _target_unit(session, org, data.product_id, data.product_group_id)
    unit: str | None = None
    if data.quantity_mode != "excluded":
        unit = data.unit or base_unit
        if unit != base_unit:
            raise UnprocessableError(f"Quantities must use the unit of the product ({base_unit}).")
    _validate_shape(data.quantity_mode, data.quantity, data.quantity_min, data.quantity_max, unit)

    line = ServiceProductMapping(
        organization_id=org,
        branch_id=data.branch_id,
        service_id=data.service_id,
        variant_id=data.variant_id,
        product_id=data.product_id,
        product_group_id=data.product_group_id,
        quantity_mode=data.quantity_mode,
        quantity=data.quantity,
        quantity_min=data.quantity_min,
        quantity_max=data.quantity_max,
        unit=unit,
        effective_from=data.effective_from or current_business_date(session, org, data.branch_id),
        effective_to=data.effective_to,
        status="draft",
        source=source,
        source_reference=data.source_reference,
        source_text=data.source_text,
        notes=data.notes,
    )
    run_or_conflict(
        session,
        lambda: session.add(line),
        "A line for this component and start date already exists.",
    )
    record_audit_event(
        session,
        actor_user_id=actor,
        action="mapping.created",
        resource_type="service_product_mapping",
        resource_id=line.id,
        organization_id=org,
        branch_id=line.branch_id,
        metadata={"service_id": str(line.service_id), "mode": line.quantity_mode, "source": source},
    )
    return line


def get_mapping(session: Session, org: uuid.UUID, mapping_id: uuid.UUID) -> ServiceProductMapping:
    line = MappingRepository(session).get(org, mapping_id)
    if line is None:
        raise NotFoundError()
    return line


def update_mapping(
    session: Session,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    mapping_id: uuid.UUID,
    data: MappingUpdate,
) -> ServiceProductMapping:
    line = get_mapping(session, org, mapping_id)
    changes = data.model_dump(exclude_unset=True)
    if line.status == "archived":
        raise ConflictError("An archived line cannot be changed.")
    if line.status == "active":
        forbidden = set(changes) - {"effective_to", "notes"}
        if forbidden:
            raise UnprocessableError(
                "An approved line cannot be edited. End-date it and add a new line effective from a later date."
            )
    if "variant_id" in changes and changes["variant_id"] is not None:
        service = CatalogueRepository(session).get_service(org, line.service_id)
        if service is None or not any(v.id == changes["variant_id"] for v in service.variants):
            raise UnprocessableError("The variant does not belong to that service.")
    for key, value in changes.items():
        setattr(line, key, value)
    if line.quantity_mode == "excluded":
        line.unit = None
    elif "unit" not in changes and line.unit is None:
        line.unit = _target_unit(session, org, line.product_id, line.product_group_id)
    if line.quantity_mode != "excluded" and line.unit != _target_unit(
        session, org, line.product_id, line.product_group_id
    ):
        raise UnprocessableError("Quantities must use the unit of the product.")
    _validate_shape(
        line.quantity_mode, line.quantity, line.quantity_min, line.quantity_max, line.unit
    )
    if line.effective_to is not None and line.effective_to < line.effective_from:
        raise UnprocessableError("effective_to must not be before effective_from.")
    if line.status == "active" and MappingRepository(session).overlapping_active(line):
        raise ConflictError(
            "The new end date overlaps another approved line for the same component."
        )
    run_or_conflict(
        session, lambda: None, "A line for this component and start date already exists."
    )
    record_audit_event(
        session,
        actor_user_id=actor,
        action="mapping.updated",
        resource_type="service_product_mapping",
        resource_id=line.id,
        organization_id=org,
        branch_id=line.branch_id,
        metadata={"fields": sorted(changes)},
    )
    return line


def approve_mapping(
    session: Session, actor_profile_id: uuid.UUID, org: uuid.UUID, mapping_id: uuid.UUID
) -> ServiceProductMapping:
    """A person confirms the line. Requires the service and the component to be active, and no overlap."""
    line = get_mapping(session, org, mapping_id)
    if line.status != "draft":
        raise ConflictError("Only draft lines can be approved.")
    service = CatalogueRepository(session).get_service(org, line.service_id)
    if service is None or service.status == "archived":
        raise UnprocessableError("The service is archived.")
    repo = ProductRepository(session)
    if line.product_id is not None:
        target = repo.get_product(org, line.product_id)
        target_status = target.status if target else None
    else:
        group = (
            repo.get_group(org, line.product_group_id)
            if line.product_group_id is not None
            else None
        )
        target_status = group.status if group else None
    if target_status != "active":
        raise UnprocessableError("Approve the product (or group) first: it is not active yet.")
    if MappingRepository(session).overlapping_active(line):
        raise ConflictError(
            "An approved line for this component already covers part of that period."
        )
    line.status = "active"
    line.approved_by = actor_profile_id
    line.approved_at = datetime.now(UTC)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=actor_profile_id,
        action="mapping.approved",
        resource_type="service_product_mapping",
        resource_id=line.id,
        organization_id=org,
        branch_id=line.branch_id,
        metadata={"service_id": str(line.service_id), "mode": line.quantity_mode},
    )
    return line


def archive_mapping(
    session: Session, actor: uuid.UUID | None, org: uuid.UUID, mapping_id: uuid.UUID
) -> ServiceProductMapping:
    line = get_mapping(session, org, mapping_id)
    if line.status == "archived":
        return line
    previous = line.status
    line.status = "archived"
    session.flush()
    record_audit_event(
        session,
        actor_user_id=actor,
        action="mapping.archived",
        resource_type="service_product_mapping",
        resource_id=line.id,
        organization_id=org,
        branch_id=line.branch_id,
        metadata={"from": previous},
    )
    return line


def effective_mapping(
    session: Session,
    org: uuid.UUID,
    service_id: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    variant_id: uuid.UUID | None,
    on: date | None,
) -> EffectiveMappingRead:
    service = CatalogueRepository(session).get_service(org, service_id)
    if service is None:
        raise NotFoundError()
    if variant_id is not None and not any(v.id == variant_id for v in service.variants):
        raise UnprocessableError("The variant does not belong to that service.")
    day = on or current_business_date(session, org, branch_id)
    lines = MappingRepository(session).for_service(org, service_id)
    components = resolve_mapping(lines, branch_id=branch_id, variant_id=variant_id, on=day)
    return EffectiveMappingRead(
        service_id=service_id,
        branch_id=branch_id,
        variant_id=variant_id,
        on=day,
        components=[
            ResolvedComponentRead.model_validate(c, from_attributes=True) for c in components
        ],
    )
