"""The quantity parser reads recognised wording and refuses to guess everything else (open question P3-07)."""

from decimal import Decimal

import pytest

from app.services.quantity_text import parse_quantity_text


@pytest.mark.parametrize(
    ("text", "unit", "quantity"),
    [
        ("20 gms", "g", "20"),
        ("20gms", "g", "20"),
        ("30 GM", "g", "30"),
        ("2gms", "g", "2"),
        ("0.5 kg", "g", "500"),
        ("500 ml", "ml", "500"),
        ("1.5 l", "ml", "1500"),
        ("2 pcs", "piece", "2"),
    ],
)
def test_fixed_amounts_with_units(text: str, unit: str, quantity: str) -> None:
    parsed = parse_quantity_text(text)
    assert (parsed.mode, parsed.unit, parsed.quantity) == ("fixed", unit, Decimal(quantity))
    assert not parsed.needs_review
    assert parsed.source_text == text


@pytest.mark.parametrize(
    ("text", "low", "high"),
    [
        ("15-20 gms", "15", "20"),
        ("15-20gms", "15", "20"),
        ("3 – 5 gms", "3", "5"),
        ("10 to 15 gms", "10", "15"),
    ],
)
def test_ranges_stay_ranges_without_inventing_a_default(text: str, low: str, high: str) -> None:
    parsed = parse_quantity_text(text)
    assert (parsed.mode, parsed.quantity_min, parsed.quantity_max, parsed.unit) == (
        "range",
        Decimal(low),
        Decimal(high),
        "g",
    )
    assert parsed.quantity is None  # no midpoint, no default: that decision belongs to the owner


@pytest.mark.parametrize("text", ["DEPENDS", "depends", "Varies", "NIL", "", "  ", None, "-"])
def test_depends_and_blank_mean_staff_enter_the_actual_amount(text: str | None) -> None:
    parsed = parse_quantity_text(text)
    assert parsed.mode == "actual"
    assert parsed.quantity is None and parsed.quantity_min is None


def test_kit_is_one_kit() -> None:
    parsed = parse_quantity_text("KIT")
    assert (parsed.mode, parsed.quantity, parsed.unit) == ("fixed", Decimal(1), "kit")


@pytest.mark.parametrize(
    "text",
    [
        "SHORT HAIR - 30gms MEDIUM HAIR - 35-40gms LONG HAIR - 40-45gms",  # several amounts in one cell
        "TUBE",  # how much of a tube?
        "a handful",
        "20-15 gms",  # back to front
        "0 gms",  # not positive
        "twenty grams",
    ],
)
def test_unreadable_or_ambiguous_wording_is_never_guessed(text: str) -> None:
    parsed = parse_quantity_text(text)
    assert parsed.mode is None
    assert parsed.needs_review
    assert parsed.reason
    assert parsed.source_text == text


@pytest.mark.parametrize("text", ["100 gms max", "20 gms shampoo", "15-20 gms approx"])
def test_qualifiers_are_kept_but_flagged_for_a_person(text: str) -> None:
    parsed = parse_quantity_text(text)
    assert parsed.mode in ("fixed", "range")
    assert parsed.needs_review
    assert "after the amount" in (parsed.reason or "")
