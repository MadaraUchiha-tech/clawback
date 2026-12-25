"""Writes the messages to suppliers. Short, exact and polite, because a person has to act on them."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from .checking import plain


def day_text(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def explain(kind: str, detail: dict[str, Any], unit: str | None) -> str:
    each = f" per {unit.lower()}" if unit else ""
    match kind:
        case "price":
            return f"charged at {detail['charged']}{each}, but {detail['known']} was agreed"
        case "rise":
            return f"charged at {detail['charged']}{each}, up from {detail['known']} without notice"
        case "short":
            return f"billed for {detail['billed']}, but only {detail['received']} arrived in good condition"
        case "sum":
            return f"the line total is wrong: it should be {detail['should_be']}"
        case "charge":
            return "this charge was not agreed" if Decimal(detail["agreed"]) == 0 else f"{detail['agreed']} was agreed"
        case "footing":
            return f"the lines add up to {detail['lines']}, but {detail['charged']} was charged"
        case "twice":
            number = detail.get("number") or "an earlier invoice"
            return f"this delivery was already billed on {number} of {day_text(date.fromisoformat(detail['day']))}"
    raise ValueError(kind)


def claim(
    business: str,
    currency: str,
    number: str,
    day: date,
    problems: Sequence[tuple[str | None, str, Decimal]],
    amount: Decimal,
    link: str | None,
) -> tuple[str, str]:
    """The subject and the text. ``problems`` are (product, explanation, amount)."""
    listed = "\n".join(
        f"{n}. {f'{product}: ' if product else ''}{text} ({currency} {plain(money)})"
        for n, (product, text, money) in enumerate(problems, 1)
    )
    evidence = f"\n\nYou can see the marked invoice and answer here:\n{link}" if link else ""
    return (
        f"Credit needed on invoice {number}: {currency} {plain(amount)}",
        f"Hello,\n\nWe checked invoice {number} of {day_text(day)} against the delivery and found "
        f"{'a problem' if len(problems) == 1 else f'{len(problems)} problems'}:\n\n{listed}\n\n"
        f"Please send us a credit note for {currency} {plain(amount)} before tax.{evidence}\n\nThank you,\n{business}",
    )


def reminder(business: str, currency: str, number: str, sent: date, open_amount: Decimal, link: str) -> tuple[str, str]:
    return (
        f"Reminder: credit for invoice {number}, {currency} {plain(open_amount)}",
        f"Hello,\n\nOn {day_text(sent)} we asked for a credit on invoice {number}. We are still waiting for "
        f"{currency} {plain(open_amount)} before tax.\n\nThe details are here:\n{link}\n\n"
        f"Could you tell us when to expect the credit note?\n\nThank you,\n{business}",
    )
