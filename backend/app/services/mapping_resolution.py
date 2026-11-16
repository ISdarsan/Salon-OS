"""Resolve which consumption lines apply to a service for a branch/variant on a date.

Pure functions (no database): the API loads candidate lines and this module decides.

Rules (team decision T-19, see docs/requirements/OWNER_DECISIONS.md):
  1. Only ACTIVE (approved) lines whose effective period contains the date are considered.
  2. Each *component* (a product or a product group) is resolved independently.
  3. For one component the most specific line wins, in this order:
       branch + this variant  >  branch + all variants  >  organization + this variant  >  organization + all variants
  4. A line with quantity_mode ``excluded`` removes the component (e.g. a branch that does not use a default
     component). The component is then simply absent from the result.
  5. Lines for other variants/branches are ignored.
Nothing here invents a quantity: ``range`` and ``actual`` lines are returned as they are, flagged
``needs_entry`` so the usage-entry workflow (Phase 7) knows a person must supply the amount.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol


class MappingLine(Protocol):
    id: uuid.UUID
    branch_id: uuid.UUID | None
    variant_id: uuid.UUID | None
    product_id: uuid.UUID | None
    product_group_id: uuid.UUID | None
    quantity_mode: str
    quantity: Decimal | None
    quantity_min: Decimal | None
    quantity_max: Decimal | None
    unit: str | None
    effective_from: date
    effective_to: date | None
    status: str


@dataclass(frozen=True)
class ResolvedComponent:
    line_id: uuid.UUID
    product_id: uuid.UUID | None
    product_group_id: uuid.UUID | None
    quantity_mode: str
    quantity: Decimal | None
    quantity_min: Decimal | None
    quantity_max: Decimal | None
    unit: str | None
    scope: str  # "branch" | "organization"
    variant_specific: bool
    needs_entry: bool  # a person must supply the amount (range or actual)


def _component(line: MappingLine) -> tuple[str, uuid.UUID]:
    if line.product_id is not None:
        return ("product", line.product_id)
    if line.product_group_id is None:  # the database CHECK makes this impossible
        raise ValueError("a mapping line must reference a product or a group")
    return ("group", line.product_group_id)


def _specificity(line: MappingLine, branch_id: uuid.UUID | None) -> int:
    branch_specific = line.branch_id is not None and line.branch_id == branch_id
    return (2 if branch_specific else 0) + (1 if line.variant_id is not None else 0)


def is_applicable(
    line: MappingLine, *, branch_id: uuid.UUID | None, variant_id: uuid.UUID | None, on: date
) -> bool:
    if line.status != "active":
        return False
    if line.effective_from > on or (line.effective_to is not None and line.effective_to < on):
        return False
    if line.branch_id is not None and line.branch_id != branch_id:
        return False
    return line.variant_id is None or line.variant_id == variant_id


def resolve_mapping(
    lines: Iterable[MappingLine],
    *,
    branch_id: uuid.UUID | None,
    variant_id: uuid.UUID | None,
    on: date,
) -> list[ResolvedComponent]:
    best: dict[tuple[str, uuid.UUID], MappingLine] = {}
    for line in lines:
        if not is_applicable(line, branch_id=branch_id, variant_id=variant_id, on=on):
            continue
        key = _component(line)
        current = best.get(key)
        if current is None or _specificity(line, branch_id) > _specificity(current, branch_id):
            best[key] = line
    resolved = []
    for line in best.values():
        if line.quantity_mode == "excluded":
            continue
        resolved.append(
            ResolvedComponent(
                line_id=line.id,
                product_id=line.product_id,
                product_group_id=line.product_group_id,
                quantity_mode=line.quantity_mode,
                quantity=line.quantity,
                quantity_min=line.quantity_min,
                quantity_max=line.quantity_max,
                unit=line.unit,
                scope="branch" if line.branch_id is not None else "organization",
                variant_specific=line.variant_id is not None,
                needs_entry=line.quantity_mode in ("range", "actual"),
            )
        )
    return sorted(
        resolved,
        key=lambda item: (item.product_id or item.product_group_id or uuid.UUID(int=0)).hex,
    )
