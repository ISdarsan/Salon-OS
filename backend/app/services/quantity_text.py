"""Turn quantity wording from source documents ("15-20 gms", "DEPENDS", "KIT") into structured values.

The parser NEVER guesses. Anything it cannot read with confidence comes back with ``needs_review=True`` and
the original text, so a person decides. In particular it does not invent a default for ranges or for
"depends" (open owner question P3-07): a range stays a range, "depends" becomes mode ``actual`` (the staff
member records the real amount).

Recognised (case-insensitive): a number or range followed by a unit
    g / gm / gms / gram(s)      -> g
    kg                          -> g   (x1000)
    ml                          -> ml
    l / ltr / litre(s)          -> ml  (x1000)
    pc / pcs / piece(s)         -> piece
plus the words KIT (one kit), and DEPENDS / VARIES / NIL / blank (actual entry).
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

_NUMBER = r"(\d+(?:\.\d+)?)"
_UNIT = r"(kg|gms?|grams?|g|ml|ltrs?|litres?|liters?|l|pcs?|pieces?)"
_RANGE = re.compile(
    rf"^\s*{_NUMBER}\s*(?:-|–|—|to)\s*{_NUMBER}\s*{_UNIT}\b(?P<rest>.*)$", re.IGNORECASE
)
_SINGLE = re.compile(rf"^\s*{_NUMBER}\s*{_UNIT}\b(?P<rest>.*)$", re.IGNORECASE)
_ACTUAL_WORDS = {"depends", "depend", "varies", "vary", "nil", "n/a", "na", "-", ""}

_UNIT_MAP = {
    "g": ("g", Decimal(1)),
    "gm": ("g", Decimal(1)),
    "gms": ("g", Decimal(1)),
    "gram": ("g", Decimal(1)),
    "grams": ("g", Decimal(1)),
    "kg": ("g", Decimal(1000)),
    "ml": ("ml", Decimal(1)),
    "l": ("ml", Decimal(1000)),
    "ltr": ("ml", Decimal(1000)),
    "ltrs": ("ml", Decimal(1000)),
    "litre": ("ml", Decimal(1000)),
    "litres": ("ml", Decimal(1000)),
    "liter": ("ml", Decimal(1000)),
    "liters": ("ml", Decimal(1000)),
    "pc": ("piece", Decimal(1)),
    "pcs": ("piece", Decimal(1)),
    "piece": ("piece", Decimal(1)),
    "pieces": ("piece", Decimal(1)),
}


@dataclass(frozen=True)
class ParsedQuantity:
    mode: str | None  # fixed | range | actual | None (unreadable -> a person decides)
    quantity: Decimal | None = None
    quantity_min: Decimal | None = None
    quantity_max: Decimal | None = None
    unit: str | None = None
    needs_review: bool = False
    reason: str | None = None
    source_text: str = ""


def _dec(value: str, factor: Decimal) -> Decimal:
    return (Decimal(value) * factor).quantize(Decimal("0.001"))


def parse_quantity_text(text: str | None) -> ParsedQuantity:
    original = (text or "").strip()
    lowered = re.sub(r"\s+", " ", original.lower())

    if lowered in _ACTUAL_WORDS:
        return ParsedQuantity(
            mode="actual", source_text=original, reason="amount is entered by staff at service time"
        )
    if lowered == "kit":
        return ParsedQuantity(mode="fixed", quantity=Decimal(1), unit="kit", source_text=original)

    # Several length-specific amounts in one cell ("SHORT HAIR - 30gms MEDIUM HAIR - 35-40gms ...") cannot be
    # attributed to variants automatically.
    if len(re.findall(r"\d+\s*(?:-|–|to)?\s*\d*\s*(?:kg|gms?|grams?|g|ml)\b", lowered)) > 1:
        return ParsedQuantity(
            mode=None,
            needs_review=True,
            source_text=original,
            reason="several amounts in one cell; split them per variant by hand",
        )

    match = _RANGE.match(lowered)
    if match:
        unit, factor = _UNIT_MAP[match.group(3).lower()]
        low, high = _dec(match.group(1), factor), _dec(match.group(2), factor)
        if high < low:
            return ParsedQuantity(
                None, needs_review=True, source_text=original, reason="range is back to front"
            )
        rest = match.group("rest").strip()
        return ParsedQuantity(
            mode="range",
            quantity_min=low,
            quantity_max=high,
            unit=unit,
            needs_review=bool(rest),
            reason=f"extra text after the amount: {rest!r}" if rest else None,
            source_text=original,
        )

    match = _SINGLE.match(lowered)
    if match:
        unit, factor = _UNIT_MAP[match.group(2).lower()]
        try:
            amount = _dec(match.group(1), factor)
        except InvalidOperation:  # pragma: no cover - regex guarantees a number
            return ParsedQuantity(
                None, needs_review=True, source_text=original, reason="unreadable number"
            )
        if amount <= 0:
            return ParsedQuantity(
                None, needs_review=True, source_text=original, reason="amount must be positive"
            )
        rest = match.group("rest").strip()
        # "100 gms max" and similar qualifiers change the meaning: keep as fixed but demand a person's review.
        return ParsedQuantity(
            mode="fixed",
            quantity=amount,
            unit=unit,
            needs_review=bool(rest),
            reason=f"qualifier after the amount: {rest!r}" if rest else None,
            source_text=original,
        )

    if lowered in {"tube", "tubes"}:
        return ParsedQuantity(
            mode=None,
            needs_review=True,
            source_text=original,
            reason="'TUBE' does not say how much of a tube; confirm the quantity",
        )
    return ParsedQuantity(
        None, needs_review=True, source_text=original, reason="not a recognised quantity"
    )
