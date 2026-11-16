"""Mapping resolution rules (team decision T-19). Pure logic, no database."""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.services.mapping_resolution import ResolvedComponent, is_applicable, resolve_mapping

TODAY = date(2026, 6, 15)
BRANCH_A, BRANCH_B = uuid.uuid4(), uuid.uuid4()
SHORT, LONG = uuid.uuid4(), uuid.uuid4()
SHAMPOO, CREAM, COLOUR_GROUP = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


@dataclass
class Line:
    product_id: uuid.UUID | None = None
    product_group_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    variant_id: uuid.UUID | None = None
    quantity_mode: str = "fixed"
    quantity: Decimal | None = Decimal("20")
    quantity_min: Decimal | None = None
    quantity_max: Decimal | None = None
    unit: str | None = "g"
    effective_from: date = date(2026, 1, 1)
    effective_to: date | None = None
    status: str = "active"
    id: uuid.UUID = uuid.uuid4()  # noqa: RUF009 (distinct ids are assigned in line())


def line(**kwargs: object) -> Line:
    return Line(id=uuid.uuid4(), **kwargs)  # type: ignore[arg-type]


def resolve(
    lines: list[Line], branch: uuid.UUID | None = BRANCH_A, variant: uuid.UUID | None = SHORT
) -> list[ResolvedComponent]:
    return resolve_mapping(lines, branch_id=branch, variant_id=variant, on=TODAY)


def test_only_approved_lines_in_their_period_count() -> None:
    lines = [
        line(product_id=SHAMPOO, status="draft"),
        line(product_id=CREAM, status="archived"),
        line(
            product_id=COLOUR_GROUP,
            product_group_id=None,
            status="active",
            effective_from=TODAY + timedelta(days=1),
        ),
    ]
    assert resolve(lines) == []
    ended = line(product_id=SHAMPOO, effective_to=TODAY - timedelta(days=1))
    assert resolve([ended]) == []
    current = line(product_id=SHAMPOO, effective_from=TODAY, effective_to=TODAY)
    assert len(resolve([current])) == 1  # both ends are inclusive


def test_each_component_is_resolved_independently_and_additively() -> None:
    result = resolve([line(product_id=SHAMPOO), line(product_id=CREAM, quantity=Decimal("35"))])
    assert {r.product_id for r in result} == {SHAMPOO, CREAM}


def test_variant_specific_line_beats_the_all_variants_line_for_the_same_component() -> None:
    general = line(product_id=CREAM, quantity=Decimal("30"))
    for_long = line(product_id=CREAM, variant_id=LONG, quantity=Decimal("50"))
    assert resolve([general, for_long], variant=LONG)[0].quantity == Decimal("50")
    assert resolve([general, for_long], variant=SHORT)[0].quantity == Decimal("30")
    # ... while the shared shampoo line keeps applying to every variant
    shampoo = line(product_id=SHAMPOO)
    assert {r.product_id for r in resolve([shampoo, general, for_long], variant=LONG)} == {
        SHAMPOO,
        CREAM,
    }


def test_branch_override_beats_the_organization_default_only_for_that_branch() -> None:
    default = line(product_id=CREAM, quantity=Decimal("30"))
    override = line(product_id=CREAM, branch_id=BRANCH_A, quantity=Decimal("25"))
    assert resolve([default, override], branch=BRANCH_A)[0].quantity == Decimal("25")
    assert resolve([default, override], branch=BRANCH_B)[0].quantity == Decimal("30")
    assert resolve([default, override], branch=None)[0].quantity == Decimal("30")
    assert resolve([default, override], branch=BRANCH_A)[0].scope == "branch"


def test_precedence_order_branch_variant_over_branch_all_over_org_variant_over_org_all() -> None:
    org_all = line(product_id=CREAM, quantity=Decimal("1"))
    org_variant = line(product_id=CREAM, variant_id=SHORT, quantity=Decimal("2"))
    branch_all = line(product_id=CREAM, branch_id=BRANCH_A, quantity=Decimal("3"))
    branch_variant = line(
        product_id=CREAM, branch_id=BRANCH_A, variant_id=SHORT, quantity=Decimal("4")
    )
    assert resolve([org_all])[0].quantity == 1
    assert resolve([org_all, org_variant])[0].quantity == 2
    assert resolve([org_all, org_variant, branch_all])[0].quantity == 3
    assert resolve([org_all, org_variant, branch_all, branch_variant])[0].quantity == 4


def test_an_excluded_line_removes_an_inherited_component_for_that_branch() -> None:
    default = [line(product_id=SHAMPOO), line(product_id=CREAM)]
    drop_cream_at_a = line(
        product_id=CREAM, branch_id=BRANCH_A, quantity_mode="excluded", quantity=None, unit=None
    )
    assert {r.product_id for r in resolve([*default, drop_cream_at_a], branch=BRANCH_A)} == {
        SHAMPOO
    }
    assert {r.product_id for r in resolve([*default, drop_cream_at_a], branch=BRANCH_B)} == {
        SHAMPOO,
        CREAM,
    }


def test_groups_are_components_too_and_range_or_actual_are_flagged_for_entry() -> None:
    colour = line(
        product_group_id=COLOUR_GROUP,
        quantity_mode="range",
        quantity=None,
        quantity_min=Decimal("15"),
        quantity_max=Decimal("20"),
    )
    actual = line(product_id=CREAM, quantity_mode="actual", quantity=None)
    fixed = line(product_id=SHAMPOO)
    by_component = {(r.product_id, r.product_group_id): r for r in resolve([colour, actual, fixed])}
    assert (
        by_component[(None, COLOUR_GROUP)].needs_entry
        and by_component[(None, COLOUR_GROUP)].quantity is None
    )
    assert by_component[(CREAM, None)].needs_entry
    assert not by_component[(SHAMPOO, None)].needs_entry


def test_lines_for_other_branches_or_variants_are_ignored() -> None:
    other_branch = line(product_id=CREAM, branch_id=BRANCH_B)
    other_variant = line(product_id=SHAMPOO, variant_id=LONG)
    assert resolve([other_branch, other_variant], branch=BRANCH_A, variant=SHORT) == []
    assert not is_applicable(other_branch, branch_id=BRANCH_A, variant_id=SHORT, on=TODAY)
