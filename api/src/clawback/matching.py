"""Decides whether two descriptions on two invoices are the same product."""

from __future__ import annotations

import re
from collections.abc import Mapping
from difflib import SequenceMatcher

# Letters and digits that a camera confuses. Both sides are folded, so it doesn't matter which was right.
_ALIKE = str.maketrans("OILSBZ", "011582")
_CHARGES = re.compile(
    r"\b(sur ?charge|delivery|carriage|fuel|handling|minimum order|small order|deposit|fee)\b", re.I
)


def key_of(code: str | None, description: str) -> str:
    """The supplier's own code is the best key. Without one, the words are."""
    if code and len(re.sub(r"\W", "", code)) >= 3:
        return "code:" + re.sub(r"[^A-Z0-9]", "", code.upper()).translate(_ALIKE)
    return "name:" + _fold(description)


def _fold(description: str) -> str:
    words = re.findall(
        r"[A-Z0-9.]+", re.sub(r"(?<=\d)\s+(?=(?:KG|G|L|LTR|ML|CL|LB|OZ|CT)\b)", "", description.upper())
    )
    return " ".join(word.translate(_ALIKE) for word in words)


def is_charge(description: str) -> bool:
    return bool(_CHARGES.search(description))


def closest(description: str, known: Mapping[str, str]) -> str | None:
    """The known product (id by name) that this most likely is, or None. A person confirms it.

    Sizes have to agree: "olive oil 5ltr" and "olive oil 1ltr" look alike and are different things.
    """
    folded = _fold(description)
    best, best_score = None, 0.78
    for name, identity in known.items():
        other = _fold(name)
        if _sizes(folded) != _sizes(other):
            continue
        score = SequenceMatcher(None, folded, other, autojunk=False).ratio()
        if score > best_score:
            best, best_score = identity, score
    return best


def _sizes(folded: str) -> list[str]:
    return sorted(
        word
        for word in folded.split()
        if any(c.isdigit() for c in word) and re.search(r"\d", word) and len(word) <= 9 and word[0].isdigit()
    )
