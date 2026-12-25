"""Writes the messages to suppliers. Short, exact and polite, because a person has to act on them."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from .checking import plain


def day_text(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


_WORDS = {
    "bg": "bag", "bt": "bottle", "bx": "box", "cs": "case", "ct": "carton", "dz": "dozen", "lt": "litre", "pk": "pack",
    "pc": "piece", "sk": "sack", "tn": "tin",
}  # fmt: skip


def _word(unit: str | None) -> str:
    """The abbreviations on invoices, in words. Others stay as they are printed."""
    name = (unit or "").lower().rstrip(".")
    return "each" if name == "ea" else _WORDS.get(name, name)


def _per(unit: str | None) -> str:
    name = _word(unit)
    return f" {name}" if name == "each" else f" per {name}" if name else ""


def _count(quantity: str, unit: str | None) -> str:
    """6 cases, 1 box, 7.385 kg"""
    number = f"{Decimal(quantity).normalize():f}"
    name = _word(unit)
    if name in ("", "each"):
        return number
    if name in _WORDS.values() and name != "dozen" and number != "1":
        name += "es" if name.endswith("x") else "s"
    return f"{number} {name}"


def _shortage(detail: dict[str, Any]) -> str:
    billed, received = Decimal(detail["billed"]), Decimal(detail["received"])
    arrived = f"only {_count(detail['received'], None)}" if received else "nothing"
    less, all_of_it = _count(str(billed - received), None), received == 0
    was = "was" if less == "1" else "were"
    match detail.get("why"):
        case "missing":
            return f"{arrived} arrived"
        case "damaged":
            return "all of it was damaged" if all_of_it else f"{less} {was} damaged"
        case "wrong":
            return "it was the wrong product" if all_of_it else f"{less} {was} the wrong product"
        case "poor":
            return "none of it was good enough to use" if all_of_it else f"{less} {was} not good enough to use"
    return f"{arrived} arrived in good condition"


def explain(kind: str, detail: dict[str, Any], unit: str | None) -> str:
    each = _per(unit)
    match kind:
        case "price":
            since = f" since {day_text(date.fromisoformat(detail['since']))}" if detail.get("since") else ""
            return f"charged at {detail['charged']}{each}, agreed at {detail['known']}{since}"
        case "rise":
            return f"charged at {detail['charged']}{each}, up from {detail['known']} without notice"
        case "short":
            return f"billed for {_count(detail['billed'], unit)}, but {_shortage(detail)}"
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
    credited: Decimal,
    link: str | None,
    sender: str,
    basis: str,
) -> tuple[str, str]:
    """The subject and the text. ``problems`` are (product, explanation, amount)."""
    listed = "\n".join(
        f"{n}. {f'{product}: ' if product else ''}{text} ({currency} {plain(money)})"
        for n, (product, text, money) in enumerate(problems, 1)
    )
    rest = f"{currency} {plain(amount - credited)}"
    please = f"Please send us a credit note for {rest} before tax."
    if credited:
        please = f"You have already credited {currency} {plain(credited)}. {please.replace('for', 'for the other', 1)}"
    evidence = f"\n\nYou can see the marked invoice and answer here:\n{link}" if link else ""
    return (
        f"Credit needed on invoice {number}: {rest}",
        f"Hello,\n\nWe checked invoice {number} of {day_text(day)} against {basis} and found "
        f"{'a problem' if len(problems) == 1 else f'{len(problems)} problems'}:\n\n{listed}\n\n"
        f"{please}{evidence}\n\n"
        f"Thank you,\n{sender}, {business}",
    )


def reminder(
    business: str, currency: str, number: str, sent: date, open_amount: Decimal, link: str, sender: str
) -> tuple[str, str]:
    return (
        f"Reminder: credit for invoice {number}, {currency} {plain(open_amount)}",
        f"Hello,\n\nOn {day_text(sent)} we asked for a credit on invoice {number}. We are still waiting for "
        f"{currency} {plain(open_amount)} before tax.\n\nThe details are here:\n{link}\n\n"
        f"Could you tell us when to expect the credit note?\n\nThank you,\n{sender}, {business}",
    )
