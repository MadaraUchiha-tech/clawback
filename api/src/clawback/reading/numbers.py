"""Reads numbers and dates the way they are printed on invoices."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

TOO_LARGE = Decimal(10**8)  # that isn't an amount but a barcode, an account or a tax number
_LOOKALIKES = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "|": "1", "S": "5", "B": "8"})
_NUMBER = re.compile(r"^[-(]?[£€$₹]?-?(\d{1,3}(?:[,. ]\d{3})+|\d+)?([.,]\d{1,4})?\)?-?(?:CR)?$")
_MEASURES = r"(?:kg|g|ml|cl|ltr|l|ct|cm)"
_MONTHS = {name: n for n, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}  # fmt: skip


def number(text: str) -> Decimal | None:
    """1,234.50 and 1.234,50 and £12.00 and (4.50). Text that isn't clearly a number gives None."""
    text = text.strip().rstrip(";:")
    text = re.sub(r"^(GBP|EUR|USD|INR|Rs\.?)", "", text, flags=re.I)
    digits = sum(c.isdigit() for c in text)
    if digits and re.search(r"[.,]", text) and digits >= len(text) / 2:
        text = text.translate(_LOOKALIKES)
    if not digits or not _NUMBER.match(text):
        return None
    negative = text.startswith(("-", "(")) or text.endswith(("-", "CR"))
    body = re.sub(r"[^\d.,]", "", text)
    last = max(body.rfind("."), body.rfind(","))
    if last >= 0:
        after = len(body) - last - 1
        separators = len(re.findall(r"[.,]", body))
        whole = re.sub(r"[.,]", "", body[:last])
        # "1,250" is a thousand, "1.250" is a weight in kilos, "1,250.00" has both
        thousands = after == 3 and separators == 1 and body[last] == "," and whole not in ("", "0")
        repeated = separators > 1 and after == 3 and len(set(re.findall(r"[.,]", body))) == 1
        body = whole + body[last + 1 :] if thousands or repeated else f"{whole or '0'}.{body[last + 1 :]}"
    value = Decimal(body)
    if value >= TOO_LARGE:
        return None
    return -value if negative else value


def money(text: str) -> Decimal | None:
    """Like ``number``, but also accepts a currency sign that was read as a letter, as in "C692.73"."""
    if (value := number(text)) is not None:
        return value
    return number(text[1:]) if re.fullmatch(r"[A-Za-z][\dOo][\dOo,]*\.[\dOo]{2}", text) else None


def guess(text: str) -> Decimal | None:
    """What a damaged number might have been, such as "3-352" or "6CS". Only use it if a sum confirms it."""
    if match := re.fullmatch(r"(\d+(?:\.\d+)?)[A-Za-z]{1,6}", text):
        return Decimal(match[1])
    if match := re.fullmatch(r"[£€$₹]?(\d{1,3}(?:,\d{3})+|\d+)[-:;'~_](\d{2,3})", text):
        return Decimal(f"{match[1].replace(',', '')}.{match[2]}")
    return None


def mend(text: str) -> str:
    """Repairs numbers inside a product name: "24x33oml" is 24x330ml and "ikg" is 1kg. "2oz" stays as it is."""
    text = re.sub(rf"(?<=\d)[oO](?=\d|{_MEASURES}\b|x\d|$|\s)", "0", text)
    return re.sub(rf"(?<![A-Za-z\d])[il](?={_MEASURES}\b)", "1", text)


def percent(text: str) -> Decimal | None:
    return number(text[:-1]) if text.endswith("%") else None


def day(text: str) -> date | None:
    """Day before month, as in most of the world. Year first and named months can't be confused."""
    text = text.strip().lower()
    year = month = date_ = 0
    if match := re.search(r"\b(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})\b", text):
        year, month, date_ = map(int, match.groups())
    elif match := re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?[-/. ]*([a-z]{3})[a-z]*[-/., ]*(20\d\d|\d\d)\b", text):
        date_, month, year = int(match[1]), _MONTHS.get(match[2], 0), int(match[3])
    elif match := re.search(r"\b([a-z]{3})[a-z]*\.? *(\d{1,2})(?:st|nd|rd|th)?,? *(20\d\d)\b", text):
        month, date_, year = _MONTHS.get(match[1], 0), int(match[2]), int(match[3])
    elif match := re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](20\d\d|\d\d)\b", text):
        date_, month, year = map(int, match.groups())
        if month > 12 >= date_:
            date_, month = month, date_
    try:
        return date(year + 2000 if year < 100 else year, month, date_) if year else None
    except ValueError:
        return None
