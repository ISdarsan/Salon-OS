"""Pure unit-conversion rules (no database): explicit, validated, never silent."""

from decimal import Decimal

import pytest

from app.services.inventory_units import STEP, UnitError, compatible, to_base

D = Decimal


@pytest.mark.parametrize(
    ("qty", "unit", "base", "expected"),
    [
        ("5", "g", "g", "5.000"),
        ("2", "kg", "g", "2000.000"),
        ("0.25", "kg", "g", "250.000"),
        ("100", "ml", "ml", "100.000"),
        ("1.5", "l", "ml", "1500.000"),
        ("3", "piece", "piece", "3.000"),
        ("2", "kit", "kit", "2.000"),
        ("0.001", "g", "g", "0.001"),
        ("0.0004", "kg", "g", "0.400"),
    ],
)
def test_valid_conversions_are_exact(qty: str, unit: str, base: str, expected: str) -> None:
    assert str(to_base(D(qty), unit, base)) == expected


@pytest.mark.parametrize(
    ("qty", "unit", "base"),
    [
        ("1", "ml", "g"),  # volume is not mass
        ("1", "g", "ml"),
        ("1", "kg", "ml"),
        ("1", "l", "g"),
        ("1", "piece", "kit"),  # a piece is not a kit
        ("1", "kit", "piece"),
        ("1", "g", "piece"),
        ("1", "mg", "g"),  # unknown unit
        ("0", "g", "g"),
        ("-1", "g", "g"),
        ("0.0005", "g", "g"),  # silent rounding is refused
        ("1.5", "piece", "piece"),
        ("1.5", "kit", "kit"),  # a kit is whole unless the owner says otherwise
        ("999999999999", "g", "g"),
    ],
)
def test_invalid_conversions_are_refused(qty: str, unit: str, base: str) -> None:
    with pytest.raises(UnitError):
        to_base(D(qty), unit, base)


def test_partial_kits_need_the_owner_decision() -> None:
    with pytest.raises(UnitError):
        to_base(D("0.5"), "kit", "kit")
    with pytest.raises(UnitError):
        to_base(D("0.5"), "kit", "kit", kits_may_be_partial=False)
    assert to_base(D("0.5"), "kit", "kit", kits_may_be_partial=True) == D("0.500")


def test_compatibility_groups() -> None:
    assert compatible("g", "kg") and compatible("ml", "l") and compatible("piece", "piece")
    assert (
        not compatible("g", "ml")
        and not compatible("kit", "piece")
        and not compatible("g", "unknown")
    )


def test_step_is_three_decimals() -> None:
    assert D("0.001") == STEP
