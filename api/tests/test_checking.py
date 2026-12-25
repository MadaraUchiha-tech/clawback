from decimal import Decimal as D
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from clawback import letters
from clawback.checking import BilledLine, check, money, plain


def line(quantity: str, price: str, total: str | None = None, **more: Any) -> BilledLine:
    q, p = D(quantity), D(price)
    more = {k: D(v) if k in ("received", "agreed", "discount", "usual") else v for k, v in more.items()}
    return BilledLine(uuid4(), q, p, D(total) if total else money(q * p), **more)


def found(*lines: BilledLine, goods: str | None = None) -> dict[str, D]:
    return {problem.kind: problem.amount for problem in check(lines, D(goods) if goods else None)}


def test_a_correct_line_has_no_problems() -> None:
    assert found(line("4", "11.40", agreed="11.40"), goods="45.60") == {}


def test_a_higher_price_than_agreed() -> None:
    assert found(line("4", "12.90", agreed="11.40")) == {"price": D("6.00")}


def test_a_higher_price_than_last_time_is_a_question_not_a_claim() -> None:
    assert found(line("4", "12.90", usual="11.40")) == {"rise": D("6.00")}


def test_an_agreed_price_beats_the_usual_one() -> None:
    assert found(line("4", "12.90", agreed="12.90", usual="11.40")) == {}


def test_a_lower_price_is_not_a_problem() -> None:
    assert found(line("4", "10.00", agreed="11.40")) == {}


def test_missing_goods_are_claimed_once_not_twice() -> None:
    # 6 billed at 12, 5 came, 10 was agreed: one case in full (12) and 2 too much on each of the other five
    assert found(line("6", "12", agreed="10", received="5")) == {"short": D("12.00"), "price": D("10.00")}


@pytest.mark.parametrize("received", ["0", "-1"])
def test_nothing_arrived(received: str) -> None:
    assert found(line("6", "12", agreed="10", received=received)) == {"short": D("72.00")}


@pytest.mark.parametrize(("received", "claimed"), [("0", "15.00"), ("5", "7.50"), ("10", None)])
def test_nobody_claims_more_than_was_billed(received: str, claimed: str | None) -> None:
    """The line says 10 at 2.00, but only 15.00 was charged for it."""
    expected = {"short": D(claimed)} if claimed else {}
    assert found(line("10", "2.00", "15.00", agreed="2.00", received=received)) == expected


def test_more_arrived_than_billed() -> None:
    assert found(line("6", "12", agreed="12", received="7")) == {}


def test_the_discount_counts() -> None:
    assert found(line("10", "10", "90.00", discount="10", agreed="9")) == {}
    assert found(line("10", "10", "100.00", discount="10", agreed="9")) == {"sum": D("10.00")}


def test_weights_are_rounded_like_money() -> None:
    assert found(line("7.385", "17.90", agreed="17.90"), goods="132.19") == {}
    assert found(line("7.385", "18.40", agreed="17.90")) == {"price": D("3.69")}


def test_prices_for_different_units_are_not_compared() -> None:
    assert found(line("2", "31.20", unit="CS", agreed="6.40", known_unit="KG")) == {}
    assert found(line("2", "31.20", unit="CASE", agreed="30.20", known_unit="cs")) == {"price": D("2.00")}


def test_a_charge_that_was_never_agreed() -> None:
    assert found(line("1", "4.50", is_charge=True)) == {"charge": D("4.50")}
    assert found(line("1", "4.50", is_charge=True, agreed="4.50")) == {}


def test_the_bill_is_more_than_its_lines() -> None:
    assert found(line("4", "11.40", agreed="11.40"), goods="55.60") == {"footing": D("10.00")}


def test_unreadable_lines_are_never_claimed() -> None:
    assert check([BilledLine(uuid4(), None, D("5"), D("50"), agreed=D("1"))], None) == []


def test_plain_numbers() -> None:
    assert [plain(D(x)) for x in ("12.5000", "7.3850", "4", "4.0000", "0.8")] == [
        "12.50",
        "7.385",
        "4",
        "4.00",
        "0.80",
    ]


prices = st.decimals("0.01", "500", places=2)
amounts = st.decimals("0.001", "200", places=3)


@settings(max_examples=2000)
@given(amounts, prices, prices, amounts, st.sampled_from([0, 5, 10]), st.decimals("-20", "20", places=2))
def test_claims_leave_exactly_what_should_have_been_paid(
    quantity: D, price: D, agreed: D, received: D, discount: int, difference: D
) -> None:
    """Whatever goes wrong at the same time, the claims take off all of the excess, and not a cent more."""
    after = price * (1 - D(discount) / 100)
    # Suppliers round prices with more than two decimals in their own way. A cent of that isn't claimed.
    let_go = D(0) if after == money(after) else D("0.01") + quantity * D("0.00005")
    total = max(money(quantity * after) + difference, D("0.01"))
    if total < money(quantity * after):  # the supplier charged less than the line says
        after = total / quantity
    one = BilledLine(uuid4(), quantity, price, total, discount=D(discount), received=received, agreed=agreed)
    left = total - sum(problem.amount for problem in check([one], None))
    owed = money(min(received, quantity) * min(after, agreed))
    assert owed - D("0.01") <= left <= owed + D("0.01") + let_go
    assert left >= 0


@pytest.mark.parametrize(
    ("billed", "received", "unit", "text"),
    [
        ("6.00", "5.00", "CS", "billed for 6 cases, but only 5 arrived in good condition"),
        ("1.00", "0.00", "BX", "billed for 1 box, but nothing arrived in good condition"),
        ("7.385", "7.00", "KG", "billed for 7.385 kg, but only 7 arrived in good condition"),
        ("10.00", "9.00", "EA", "billed for 10, but only 9 arrived in good condition"),
        ("20.00", "8.50", None, "billed for 20, but only 8.5 arrived in good condition"),
    ],
)
def test_quantities_are_written_like_a_person_would(billed: str, received: str, unit: str | None, text: str) -> None:
    assert letters.explain("short", {"billed": billed, "received": received}, unit) == text
