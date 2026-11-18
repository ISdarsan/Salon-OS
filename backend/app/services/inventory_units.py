"""Explicit, validated unit conversion for stock quantities. No database; pure functions.

Quantities are stored in the product's *base unit* (g, ml, piece, kit). People may enter kg and l as a convenience;
those are the only conversions and they are physical definitions (1 kg = 1000 g, 1 l = 1000 ml), mirrored by the
`unit_conversions` table (a test keeps the two equal). Nothing converts between g and ml, between a piece and a
kit, or between a kit and anything else: that is an error, never a silent guess.
"""

from decimal import Decimal

from app.core.errors import UnprocessableError

BASE_UNITS = ("g", "ml", "piece", "kit")
# entered unit -> (base unit, factor)
ENTRY_UNITS: dict[str, tuple[str, Decimal]] = {
    "g": ("g", Decimal(1)),
    "kg": ("g", Decimal(1000)),
    "ml": ("ml", Decimal(1)),
    "l": ("ml", Decimal(1000)),
    "piece": ("piece", Decimal(1)),
    "kit": ("kit", Decimal(1)),
}
STEP = Decimal("0.001")
MAX_QUANTITY = Decimal("99999999999.999")


class UnitError(UnprocessableError):
    code = "invalid_unit_or_quantity"
    message = "The quantity or unit is not valid."


def to_base(
    quantity: Decimal,
    unit: str,
    product_base_unit: str,
    *,
    kits_may_be_partial: bool | None = None,
) -> Decimal:
    """Convert an entered quantity to the product's base unit, or raise UnitError. Never rounds silently."""
    if unit not in ENTRY_UNITS:
        raise UnitError(f"Unknown unit '{unit}'. Use g, kg, ml, l, piece or kit.")
    base, factor = ENTRY_UNITS[unit]
    if base != product_base_unit:
        raise UnitError(
            f"This product is counted in {product_base_unit}; '{unit}' cannot be converted to it."
        )
    if quantity <= 0:
        raise UnitError("The quantity must be greater than zero.")
    result = quantity * factor
    if result != result.quantize(STEP):
        raise UnitError("At most three decimal places are allowed in the product's base unit.")
    if result > MAX_QUANTITY:
        raise UnitError("The quantity is too large.")
    if base == "piece" and result != result.to_integral_value():
        raise UnitError("Pieces must be a whole number.")
    if base == "kit" and result != result.to_integral_value() and kits_may_be_partial is not True:
        raise UnitError(
            "A kit must be used whole unless the owner has confirmed that kits may be partly used "
            "(open question P7-06)."
        )
    return result.quantize(STEP)


def compatible(unit_a: str, unit_b: str) -> bool:
    """True if two entered units measure the same thing (g/kg, ml/l, piece, kit)."""
    a, b = ENTRY_UNITS.get(unit_a), ENTRY_UNITS.get(unit_b)
    return a is not None and b is not None and a[0] == b[0]
