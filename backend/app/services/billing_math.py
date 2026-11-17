"""Pure money, tax and price-selection rules for billing (no database, no clock).

Every amount is a Decimal rounded half-up to two places. Prices on the menu are GST-inclusive, so tax is
*extracted* from the amount charged: taxable = net / (1 + rate), tax = net - taxable. A missing tax rate is never
replaced by a guess; the caller must refuse to issue the invoice.

Unresolved business rules are reported, never decided here:
  * the member-price column "NA" (P6-01) -> `needs_choice`
  * "onwards" prices (P6-02)             -> `needs_amount`
  * a price that is not published        -> `needs_amount`
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

CENT = Decimal("0.01")
HUNDRED = Decimal(100)
ZERO = Decimal("0.00")


def money(value: Decimal | int | str) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def split_inclusive(net: Decimal, rate_percent: Decimal) -> tuple[Decimal, Decimal]:
    """Split a GST-inclusive amount into (taxable value, tax). taxable + tax == net exactly."""
    taxable = money(net * HUNDRED / (HUNDRED + rate_percent))
    return taxable, money(net - taxable)


def percent_of(amount: Decimal, percent: Decimal) -> Decimal:
    return money(amount * percent / HUNDRED)


@dataclass(frozen=True)
class LineAmounts:
    gross: Decimal
    discount: Decimal
    net: Decimal
    taxable: Decimal
    tax: Decimal


class DiscountTooLargeError(ValueError):
    """The discount is more than the line is worth."""


def line_amounts(
    unit_price: Decimal, quantity: int, discount: Decimal, rate_percent: Decimal
) -> LineAmounts:
    gross = money(unit_price * quantity)
    discount = money(discount)
    if discount < ZERO or discount > gross:
        raise DiscountTooLargeError
    net = money(gross - discount)
    taxable, tax = split_inclusive(net, rate_percent)
    return LineAmounts(gross=gross, discount=discount, net=net, taxable=taxable, tax=tax)


PriceStatus = Literal["ok", "needs_choice", "needs_amount", "unavailable"]
PriceBasis = Literal["regular", "member", "manual"]


@dataclass(frozen=True)
class PriceDecision:
    status: PriceStatus
    basis: PriceBasis | None = None
    unit_price: Decimal | None = None
    code: str | None = None
    message: str | None = None
    note: str | None = None
    # the receptionist may continue by choosing the regular price (only for needs_choice)
    regular_price: Decimal | None = None


def decide_price(
    *,
    regular: Decimal | None,
    member: Decimal | None,
    member_available: bool,
    is_starting_price: bool,
    is_member: bool,
    available_at_branch: bool,
    accept_regular: bool = False,
    manual_price: Decimal | None = None,
) -> PriceDecision:
    """Choose the unit price for one line, or say exactly why it cannot be chosen yet."""
    if not available_at_branch:
        return PriceDecision(
            "unavailable",
            code="not_available_at_branch",
            message="This service is not offered at this branch.",
        )
    if is_starting_price and manual_price is None:
        return PriceDecision(
            "needs_amount",
            code="starting_price_needs_amount",
            message=(
                'This service is priced "onwards"; enter the final amount charged '
                "(how final prices are set is not yet decided)."
            ),
            regular_price=regular,
        )
    if is_member:
        if member_available and member is not None:
            if manual_price is not None:
                return PriceDecision("ok", "manual", manual_price)
            return PriceDecision("ok", "member", member)
        # "NA" or an unknown member price: the owner has not said what a member pays.
        if manual_price is not None:
            return PriceDecision("ok", "manual", manual_price)
        if regular is None:
            return PriceDecision(
                "needs_amount",
                code="price_not_published",
                message="No price is published for this service; enter the amount charged.",
            )
        if accept_regular:
            return PriceDecision(
                "ok",
                "regular",
                regular,
                note="Member price not defined for this service; regular price charged on staff choice.",
            )
        return PriceDecision(
            "needs_choice",
            code="member_price_unresolved",
            message=(
                "This service has no member price (the menu shows NA or no value). "
                "Confirm that the regular price is charged, or enter another amount."
            ),
            regular_price=regular,
        )
    if manual_price is not None:
        return PriceDecision("ok", "manual", manual_price)
    if regular is None:
        return PriceDecision(
            "needs_amount",
            code="price_not_published",
            message="No price is published for this service; enter the amount charged.",
        )
    return PriceDecision("ok", "regular", regular)


def looks_like_card_number(text: str) -> bool:
    """True if `text` contains a run of 13-19 digits that passes the Luhn check (a payment card number).

    Payment references must never hold a card number. A 12-digit UPI reference is not a card number.
    """
    import re

    for run in re.findall(r"(?:\d[ -]?){13,19}", text):
        digits = [int(c) for c in run if c.isdigit()]
        if not 13 <= len(digits) <= 19:
            continue
        total = 0
        for index, digit in enumerate(reversed(digits)):
            if index % 2 == 1:
                digit *= 2
                if digit > 9:
                    digit -= 9
            total += digit
        if total % 10 == 0:
            return True
    return False
