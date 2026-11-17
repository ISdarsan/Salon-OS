"""Pure money, tax and price-selection rules: exact decimal arithmetic, no guessed prices."""

from decimal import Decimal

import pytest

from app.services.billing_math import (
    DiscountTooLargeError,
    decide_price,
    line_amounts,
    looks_like_card_number,
    money,
    percent_of,
    split_inclusive,
)

D = Decimal


def test_money_rounds_half_up_and_never_uses_floats() -> None:
    assert money("0.005") == D("0.01")
    assert money("2.675") == D("2.68")  # a float would give 2.67
    assert money(D("10")) == D("10.00")
    assert isinstance(money("1"), Decimal)


@pytest.mark.parametrize("net", ["1500.00", "1300.00", "0.01", "99.99", "12345.67", "0.00"])
@pytest.mark.parametrize("rate", ["0", "5", "12", "18", "28", "12.5"])
def test_inclusive_split_always_adds_back_to_the_amount(net: str, rate: str) -> None:
    taxable, tax = split_inclusive(D(net), D(rate))
    assert taxable + tax == D(net)
    assert tax >= 0 and taxable >= 0


def test_known_inclusive_split() -> None:
    assert split_inclusive(D("1500.00"), D("12")) == (D("1339.29"), D("160.71"))
    assert split_inclusive(D("118.00"), D("18")) == (D("100.00"), D("18.00"))
    assert split_inclusive(D("100.00"), D("0")) == (D("100.00"), D("0.00"))


def test_line_amounts_with_quantity_and_discount() -> None:
    a = line_amounts(D("100.00"), 3, D("30.00"), D("12"))
    assert (a.gross, a.discount, a.net) == (D("300.00"), D("30.00"), D("270.00"))
    assert a.taxable + a.tax == a.net


def test_a_discount_cannot_exceed_the_line() -> None:
    with pytest.raises(DiscountTooLargeError):
        line_amounts(D("100.00"), 1, D("100.01"), D("12"))
    assert line_amounts(D("100.00"), 1, D("100.00"), D("12")).net == D("0.00")


def test_percent_discount_rounds_to_paise() -> None:
    assert percent_of(D("333.33"), D("10")) == D("33.33")
    assert percent_of(D("1500.00"), D("12.5")) == D("187.50")


def _price(**kw: object) -> object:
    base: dict[str, object] = {
        "regular": D("1500.00"),
        "member": D("1300.00"),
        "member_available": True,
        "is_starting_price": False,
        "is_member": False,
        "available_at_branch": True,
    }
    base.update(kw)
    return decide_price(**base)  # type: ignore[arg-type]


def test_regular_and_member_price_selection() -> None:
    regular = _price()
    assert (regular.status, regular.basis, regular.unit_price) == ("ok", "regular", D("1500.00"))  # type: ignore[attr-defined]
    member = _price(is_member=True)
    assert (member.status, member.basis, member.unit_price) == ("ok", "member", D("1300.00"))  # type: ignore[attr-defined]


def test_member_price_na_is_never_decided_silently() -> None:
    d = _price(is_member=True, member=None, member_available=False)
    assert d.status == "needs_choice" and d.unit_price is None  # type: ignore[attr-defined]
    chosen = _price(is_member=True, member=None, member_available=False, accept_regular=True)
    assert (chosen.status, chosen.basis, chosen.unit_price) == ("ok", "regular", D("1500.00"))  # type: ignore[attr-defined]
    assert chosen.note  # type: ignore[attr-defined]
    # an unknown member price (available but empty) is treated the same way
    assert _price(is_member=True, member=None).status == "needs_choice"  # type: ignore[attr-defined]


def test_unknown_prices_are_not_zero() -> None:
    d = _price(regular=None, member=None)
    assert d.status == "needs_amount" and d.unit_price is None  # type: ignore[attr-defined]
    typed = _price(regular=None, member=None, manual_price=D("750.00"))
    assert (typed.status, typed.basis, typed.unit_price) == ("ok", "manual", D("750.00"))  # type: ignore[attr-defined]
    # a free (0.00) typed price is a deliberate value, not the absence of one
    assert _price(regular=None, manual_price=D("0.00")).unit_price == D("0.00")  # type: ignore[attr-defined]


def test_onwards_price_needs_an_entered_amount() -> None:
    d = _price(is_starting_price=True)
    assert d.status == "needs_amount" and d.code == "starting_price_needs_amount"  # type: ignore[attr-defined]
    assert _price(is_starting_price=True, manual_price=D("640.00")).unit_price == D("640.00")  # type: ignore[attr-defined]


def test_unavailable_at_branch() -> None:
    assert _price(available_at_branch=False).status == "unavailable"  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("4111 1111 1111 1111", True),  # a well-known test card number (Luhn valid)
        ("4111-1111-1111-1111", True),
        ("5500005555555559", True),
        ("424242424242", False),  # 12 digits: looks like a UPI reference
        ("402345678901", False),
        ("APPR-48213", False),
        ("1234567890123", False),  # 13 digits but not Luhn valid
        ("", False),
    ],
)
def test_card_number_detection(text: str, expected: bool) -> None:
    assert looks_like_card_number(text) is expected
