"""Compares what a supplier charged with what was agreed and what arrived.

No database, no clock, no guesses: the same invoice always gives the same answer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal
from uuid import UUID

Kind = Literal["price", "short", "sum", "charge", "footing", "rise", "twice"]
CENT = Decimal("0.01")
NOTHING = Decimal(0)

# These are only suspicions. A price may go up if none was agreed, and two orders may really be the same.
NEEDS_AN_ANSWER: frozenset[Kind] = frozenset({"rise", "twice"})


@dataclass(frozen=True, slots=True)
class BilledLine:
    id: UUID
    quantity: Decimal | None
    price: Decimal | None
    total: Decimal | None
    unit: str | None = None
    discount: Decimal | None = None
    received: Decimal | None = None  # None: everything arrived
    shortage: str | None = None  # why less arrived
    agreed: Decimal | None = None
    agreed_since: date | None = None
    usual: Decimal | None = None  # what it cost last time, if no price was agreed
    known_unit: str | None = None  # what the agreed or usual price is for
    is_charge: bool = False


@dataclass(frozen=True, slots=True)
class Problem:
    kind: Kind
    amount: Decimal
    line: UUID | None = None
    detail: dict[str, Any] = field(default_factory=dict)


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def plain(value: Decimal) -> str:
    """12.5000 as "12.50" and 7.3850 as "7.385"."""
    text = f"{value:f}"
    if "." in text:
        text = text.rstrip("0")
        whole, _, part = text.partition(".")
        return f"{whole}.{part.ljust(2, '0')}"
    return text


def subject(kind: str, amount: Decimal, detail: dict[str, Any]) -> tuple[object, ...]:
    """What a decision was about. If this is still the same after a change, so is the decision."""
    match kind:
        case "price" | "rise":  # whether a price is right doesn't depend on how many boxes came
            return detail["known"], detail["charged"]
        case "twice":
            return detail["number"], detail["day"]
    return (amount,)


def check(lines: Sequence[BilledLine], goods: Decimal | None) -> list[Problem]:
    problems = [problem for line in lines for problem in _check_line(line)]
    billed = sum((line.total for line in lines if line.total is not None), NOTHING)
    if goods is not None and goods - billed >= CENT:
        problems.append(Problem("footing", goods - billed, None, {"lines": plain(billed), "charged": plain(goods)}))
    return problems


def _check_line(line: BilledLine) -> list[Problem]:
    if line.quantity is None or line.price is None or line.total is None or line.total <= 0 or line.quantity <= 0:
        return []
    if line.is_charge:
        allowed = line.agreed if line.agreed is not None else NOTHING
        extra = money(line.total - allowed * line.quantity)
        return [Problem("charge", extra, line.id, {"agreed": plain(allowed)})] if extra > 0 else []

    problems = []
    price = line.price * (1 - (line.discount or NOTHING) / 100)
    should_be = money(line.quantity * price)
    # A price that was worked out from the total has been rounded, and that isn't the supplier's mistake.
    slack = line.quantity * Decimal("0.00005") if price != money(price) else NOTHING
    if line.total - should_be >= CENT + slack:
        problems.append(Problem("sum", line.total - should_be, line.id, {"should_be": plain(should_be)}))

    received = line.quantity if line.received is None else min(max(line.received, NOTHING), line.quantity)
    # Nobody can get back more than was billed, even if the total is lower than the printed price would make it.
    billed_each = price if line.total >= should_be else line.total / line.quantity
    missing = money((line.quantity - received) * billed_each)
    if missing > 0:
        detail = {"billed": plain(line.quantity), "received": plain(received), "why": line.shortage}
        problems.append(Problem("short", missing, line.id, detail))

    # Only what arrived counts from here on. What didn't is already claimed in full.
    known = line.agreed if line.agreed is not None else line.usual
    if known is not None and price > known and same_unit(line.unit, line.known_unit):
        # Counting down from the line's own total keeps every cent in exactly one problem.
        extra = min(should_be, line.total) - missing - money(received * known)
        if extra > 0:
            kind: Kind = "price" if line.agreed is not None else "rise"
            since = str(line.agreed_since) if line.agreed_since else None
            detail = {"known": plain(known), "charged": plain(price), "since": since}
            problems.append(Problem(kind, extra, line.id, detail))
    return problems


_SAME = {
    "EACH": "EA", "CASE": "CS", "CASES": "CS", "BOX": "BX", "BOXES": "BX", "BAGS": "BAG", "SACK": "SK",
    "SACKS": "SK", "KGS": "KG", "KILO": "KG", "TINS": "TIN", "BOTTLE": "BTL", "BOTTLES": "BTL",
    "TRAYS": "TRAY", "PACK": "PK", "PACKS": "PK", "PKT": "PK", "DOZ": "DZ", "DOZEN": "DZ", "UNITS": "UNIT",
}  # fmt: skip


def same_unit(one: str | None, other: str | None) -> bool:
    """A price per case can't be compared with a price per kilo. An unprinted unit counts as unchanged."""
    if not one or not other:
        return True
    a, b = one.upper(), other.upper()
    return _SAME.get(a, a) == _SAME.get(b, b)
