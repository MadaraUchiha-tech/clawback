"""Makes sense of the rows of an invoice, and checks its own work with the invoice's own sums."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise, permutations, product

from .numbers import day, guess, mend, money, number, percent
from .rows import Row, Token, rows_of
from .words import Gap, Image, Page, look_again

CENT = Decimal("0.01")
SURE = 0.80  # below this score, a line needs more proof than its own sum
MOST_GAPS = 60  # each takes a moment, and an invoice with more of them needs a person anyway
SUMS = "quantity × price doesn't give the line total"
HARD = "the numbers are hard to read"
ALONE = "no unit price is printed to check the total with"
UNCLEAR = "the quantity is hard to read, and no unit price is printed to check it with"

_HEADINGS = {
    "code": {"code", "sku", "ref", "item#", "product#", "stock", "art"},
    "description": {"description", "product", "item", "details", "particulars", "goods", "desc"},
    "quantity": {"qty", "quantity", "delivered", "shipped", "ship", "del", "supplied", "invoiced"},
    "ordered": {"ordered", "order", "ord"},
    "unit": {"uom", "u/m", "per", "um"},
    "price": {"price", "rate", "cost", "each", "@"},
    "discount": {"disc", "disc%", "discount"},
    "total": {"total", "amount", "net", "value", "extension", "ext", "amt"},
    "tax": {"vat", "tax", "gst", "v"},
}
_UNITS = frozenset(
    """
    kg g gm lb lbs oz ltr lt l ml ea each cs case cases bx box boxes pk pkt pack bag bags sk sack tin tins btl
    bottle doz dz tray trays crate ct pc pcs nos roll tub bunch un unit units
    """.split()
)
_GOODS = re.compile(r"(sub[- ]?total|goods|net|nett|total (net|goods|before|excl)|taxable)\b", re.I)
_TAX = re.compile(r"(total )?(vat|tax|gst|cgst|sgst|igst)\b(?![ .:]*(reg|no\b|num|id\b|invoice|date))", re.I)
_TOTAL = re.compile(r"(total|amount due|balance due|to pay|grand total|invoice total|credit total)\b", re.I)
_CREDIT = re.compile(r"\bcredit (note|memo)\b", re.I)
_NOT_A_NAME = re.compile(r"\b(?:tax invoice|invoice|credit|debit|memo|statement|delivery note|no[ .:])", re.I)
_INVOICE_NUMBER = re.compile(
    r"\b(?:invoice|inv|credit note|credit memo|document|doc)\b[ .:]*(?:no|num|number|#|ref)?[ .:#]*"
    r"([A-Z]{0,5}[-/]?[\dil][\w/-]{2,})"
    r"|\bno[ .:]+([A-Z]{0,5}[-/]?[\dil][\w/-]{2,})",
    re.I,
)


Corners = tuple[float, float, float, float, float, float, float, float]


@dataclass(slots=True)
class Line:
    description: str
    code: str | None
    quantity: Decimal | None
    unit: str | None
    price: Decimal | None
    discount: Decimal | None  # percent
    total: Decimal | None
    box: Corners  # on the picture
    doubts: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Sums:
    """The amounts below the table, each with everything it might say."""

    goods: list[Decimal] = field(default_factory=list)
    tax: list[list[Decimal]] = field(default_factory=list)
    total: list[Decimal] = field(default_factory=list)


@dataclass(slots=True)
class Reading:
    supplier: str | None = None
    number: str | None = None
    day: date | None = None
    is_credit: bool = False
    lines: list[Line] = field(default_factory=list)
    goods: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    doubts: list[str] = field(default_factory=list)
    text: str = ""

    @property
    def sure(self) -> bool:
        return not self.doubts and all(not line.doubts for line in self.lines)


def read_all(found: Sequence[tuple[Page, Image]]) -> tuple[Reading, list[int]]:
    """Reads the pages, and looks again at places where a line has no number although its column has one."""
    pages = [page for page, _ in found]
    gaps: list[tuple[int, Gap]] = []
    reading, places = read(pages, gaps)
    missed = []
    for at, (_, image) in enumerate(found):
        seen = look_again(image, [gap for on, gap in gaps[:MOST_GAPS] if on == at])
        # A guess is worth less than an empty box
        missed.append([word for word in seen if word.score >= SURE and number(word.text) is not None])
    if any(missed):
        pages = [replace(page, words=(*page.words, *more)) for page, more in zip(pages, missed, strict=True)]
        reading, places = read(pages)
    return reading, places


def read(pages: Sequence[Page], gaps: list[tuple[int, Gap]] | None = None) -> tuple[Reading, list[int]]:
    """The invoice, and the page that each of its lines is on. Fills ``gaps`` with places that deserve another look."""
    reading = Reading()
    places: list[int] = []
    columns: dict[str, float] = {}
    texts: list[str] = []
    pieces: list[str] = []
    sums = Sums()
    for at, page in enumerate(pages):
        rows = rows_of(page)
        texts += [_text(row) for row in rows]
        pieces += [word.text for word in page.words]
        page_gaps: list[Gap] = []
        columns = _read_page(rows, page, columns, reading, sums, page_gaps)
        if gaps is not None:
            gaps += [(at, gap) for gap in page_gaps]
        places += [at] * (len(reading.lines) - len(places))
    reading.text = "\n".join(texts)
    _read_details(texts, pieces, reading)
    reading.supplier = _supplier(pages[0]) if pages else None
    lines = sum((line.total for line in reading.lines if line.total is not None), Decimal(0))
    _settle(sums, lines, reading)
    _check(reading, lines)
    return reading, places


def _text(row: Row) -> str:
    return " ".join(token.text for token in row)


def _heading(row: Row) -> dict[str, float]:
    """Where each column is, if this row looks like the head of a table."""
    found: dict[str, float] = {}
    for token in row:
        word = token.text.lower().strip(".:()£€$₹")
        for name, words in _HEADINGS.items():
            if word in words and (name not in found or name in ("price", "total")):
                found[name] = token.x
                break
        else:
            if word == "unit":  # "Unit" alone can be the unit or the price of one
                found["price" if "unit" in found or "price" not in found else "unit"] = token.x
    enough = len(found) >= 3 and "total" in found and ("quantity" in found or "price" in found)
    return found if enough else {}


def _read_page(
    rows: list[Row], page: Page, columns: dict[str, float], reading: Reading, sums: Sums, gaps: list[Gap]
) -> dict[str, float]:
    in_table = bool(columns)
    last: Line | None = None
    last_row: Row = []
    for row in rows:
        if heading := _heading(row):
            columns, in_table, last = heading, True, None
            continue
        text = _text(row)
        if _read_sum(row, sums) or not in_table:
            last = None
            continue
        line = _read_line(row, columns, page.width)
        if line is None or line.quantity is None or line.price is None:
            gaps += _gaps(row, columns, page.width)
        if line:
            reading.lines.append(line)
            last, last_row = line, row
        elif last and _belongs_to(row, last_row):
            last.description = f"{last.description} {text}"
            last_row = row
    return columns


def _read_sum(row: Row, sums: Sums) -> bool:
    """Rows like "VAT @20% 6.62"."""
    amounts = [options for token in row if (options := _amounts(token.text))]
    words = [token.text for token in row if not _amounts(token.text) and percent(token.text) is None]
    label = " ".join(words).lstrip("£€$₹@:. ")
    if not amounts or len(amounts) > 2 or len(words) > 5:
        return False
    if _TAX.match(label):
        sums.tax.append(amounts[-1])
    elif _GOODS.match(label):
        sums.goods = sums.goods or amounts[-1]
    elif _TOTAL.match(label):
        sums.total = amounts[-1]
    else:
        return False
    return True


def _amounts(text: str) -> list[Decimal]:
    """What an amount says, and then what it may have said. "$204.91" is easily read as "5204.91"."""
    options = [money(text)]
    if re.fullmatch(r"[^\d.,-]?\d[\d,]*\.\d\d", text) and number(text) is not None and text[0] in "5S68C":
        options.append(number(text[1:]))
    if options[0] is None:
        options.append(guess(text) if "-" in text else None)
    return [abs(value).quantize(CENT) for value in options if value is not None]


def _settle(sums: Sums, lines: Decimal, reading: Reading) -> None:
    """Picks the reading of each sum that agrees with the others, or else the plain one."""
    goods: list[Decimal | None] = [*sums.goods] or [None]
    total: list[Decimal | None] = [*sums.total] or [None]
    # Each tax line can have two readings. With many of them there would be far too many combinations to try.
    tax_lines = sums.tax if len(sums.tax) <= 6 else [options[:1] for options in sums.tax]
    taxes = [sum(choice, Decimal(0)) for choice in product(*tax_lines)]

    def disagreements(choice: tuple[Decimal | None, Decimal, Decimal | None]) -> int:
        a, b, c = choice
        before_tax = lines if a is None else a
        return (before_tax != lines) + (c is not None and before_tax + b != c)

    reading.goods, tax, reading.total = min(product(goods, taxes, total), key=disagreements)
    reading.tax = tax if sums.tax else None


def _gaps(row: Row, columns: dict[str, float], width: int) -> list[Gap]:
    """Empty places below "Quantity" and "Price", in a row that has a total."""
    if "total" not in columns or not any(
        _amounts(token.text) and abs(token.x - columns["total"]) < width * 0.07 for token in row
    ):
        return []
    gaps = []
    for column in ("quantity", "price"):
        for left, right in pairwise(row):
            x = columns.get(column, -1)
            if left.x1 < x < right.x0:
                part = (x - left.x1) / (right.x0 - left.x1)  # the row may climb between its two neighbours
                top = left.box[1][1] + (right.box[0][1] - left.box[1][1]) * part
                bottom = left.box[2][1] + (right.box[3][1] - left.box[2][1]) * part
                x0, x1 = max(left.x1 + 1, x - width * 0.06), min(right.x0 - 1, x + width * 0.06)
                gaps.append((x0, top, x1, bottom))
    return gaps


def _belongs_to(row: Row, above: Row) -> bool:
    """A second line of text under a product name."""
    height = above[0].height
    near = row[0].y - above[0].y < 2.2 * height
    return near and len(row) <= 8 and not any(number(token.text) is not None for token in row)


def _read_line(row: Row, columns: dict[str, float], width: int) -> Line | None:
    numbers = [(n, value) for n, token in enumerate(row) if (value := number(token.text)) is not None]
    guesses = [(n, value) for n, token in enumerate(row) if (value := guess(token.text)) is not None]
    if len(numbers) + len(guesses) < 2 or not any(len(re.sub(r"[^A-Za-z]", "", t.text)) >= 3 for t in row):
        return None
    discounts = [value for token in row if (value := percent(token.text)) is not None and 0 <= value <= 100]
    choice = _by_sums(row, numbers, guesses, discounts, columns, width)
    values = dict(guesses) | dict(numbers)
    quantity: Decimal | None
    price: Decimal | None
    total: Decimal | None
    discount: Decimal | None = None
    doubts = []
    if choice:
        quantity_at, price_at, total_at, discount = choice
        quantity, price, total = values[quantity_at], values[price_at], values[total_at]
        used = {quantity_at, price_at, total_at}
    else:
        picked = _by_columns(row, numbers, guesses, columns, width)
        if picked is None:
            return None
        used = set(picked.values())
        quantity = values[picked["quantity"]] if "quantity" in picked else None
        price = values[picked["price"]] if "price" in picked else None
        total = values[picked["total"]] if "total" in picked else None
        quantity_at = picked.get("quantity", -1)
        if price is None and quantity and total is not None and "price" not in columns:
            price = (total / quantity).quantize(Decimal("0.0001")).normalize()
            doubts.append(UNCLEAR if quantity_at in dict(guesses) else ALONE)
        else:
            doubts.append(SUMS)
        if used & dict(guesses).keys():
            doubts.append(HARD)
    if any(row[at].score < SURE for at in used):
        doubts.append(HARD)

    money_starts = min((row[at].x0 for at in used if at != quantity_at), default=row[min(used)].x0)
    unit = None
    name: list[str] = []
    for n, token in enumerate(row):
        if n == quantity_at and (glued := re.fullmatch(r"[\d.]+([A-Za-z]+)", token.text)):
            if glued[1].lower() in _UNITS:
                unit = glued[1].upper()
            else:  # the first word of the product
                name.append(glued[1])
        if n in used or percent(token.text) is not None:
            continue
        if number(token.text) is not None and abs(token.x - columns.get("ordered", -width)) < width * 0.05:
            continue  # what was ordered isn't part of the name
        if token.text.lower().strip(".") in _UNITS and _is_unit(token, n - quantity_at, quantity_at, columns, width):
            unit = token.text.upper().strip(".")
        elif token.x < money_starts:
            name.append(token.text)
    code = None
    if len(name) > 1 and "code" in columns:
        looks_like_code = re.fullmatch(r"(?=.*\d)[A-Z0-9][A-Za-z0-9/.-]{2,}", name[0])
        if looks_like_code or abs(row[0].x - columns["code"]) < width * 0.05:
            code = name.pop(0)
    if not name:
        return None
    return Line(
        description=mend(" ".join(name)),
        code=code,
        quantity=quantity,
        unit=unit,
        price=price,
        discount=discount,
        total=total.quantize(CENT, ROUND_HALF_UP) if total is not None else None,
        box=_around(row),
        doubts=doubts,
    )


def _is_unit(token: Token, steps: int, quantity_at: int, columns: dict[str, float], width: int) -> bool:
    """Whether "bunch" is the unit, or the end of "Coriander bunch". It stands next to the quantity either way."""
    if quantity_at < 0 or abs(steps) != 1:
        return False
    return steps == 1 or ("unit" in columns and abs(token.x - columns["unit"]) < width * 0.05)


def _around(row: Row) -> Corners:
    """The four corners of the row, clockwise from the top left. They follow the tilt of the page."""
    first, last = row[0].box, row[-1].box
    return (*first[0], *last[1], *last[2], *first[3])


def multiplies(quantity: Decimal, price: Decimal, total: Decimal, discount: Decimal | None = None) -> bool:
    exact = quantity * price * (1 - (discount or Decimal(0)) / 100)
    return abs(exact - total) <= Decimal("0.0051") or exact.quantize(CENT, ROUND_HALF_UP) == total


def _by_sums(
    row: Row,
    numbers: list[tuple[int, Decimal]],
    guesses: list[tuple[int, Decimal]],
    discounts: list[Decimal],
    columns: dict[str, float],
    width: int,
) -> tuple[int, int, int, Decimal | None] | None:
    """Three numbers where the first times the second gives the third can hardly be a coincidence."""
    guessed = {at for at, _ in guesses}

    def cost(at: int, column: str) -> float:
        away = min(abs(row[at].x - columns[column]) / width, 0.5) if column in columns else 0.1
        return away + 0.05 * (at in guessed)

    best: tuple[float, tuple[int, int, int, Decimal | None]] | None = None
    for picked in permutations([*numbers, *guesses], 3):
        (quantity_at, quantity), (price_at, price), (total_at, total) = picked
        if not quantity or not total or len(guessed & {quantity_at, price_at, total_at}) > 1:
            continue
        for discount in (None, *discounts):
            if not multiplies(quantity, price, total, discount):
                continue
            price_sum = cost(total_at, "total") + cost(price_at, "price") + cost(quantity_at, "quantity")
            price_sum += 0.2 * (row[price_at].x > row[total_at].x)
            price_sum += 0.1 * ("." not in row[total_at].text and "," not in row[total_at].text)
            if best is None or price_sum < best[0]:
                best = (price_sum, (quantity_at, price_at, total_at, discount))
    return best[1] if best else None


def _by_columns(
    row: Row,
    numbers: list[tuple[int, Decimal]],
    guesses: list[tuple[int, Decimal]],
    columns: dict[str, float],
    width: int,
) -> dict[str, int] | None:
    """The numbers below their headings. A damaged one stays in doubt until the whole invoice adds up."""
    picked: dict[str, int] = {}
    for column in ("total", "price", "quantity"):
        free = (
            [(abs(row[at].x - columns[column]), at) for at, _ in (*numbers, *guesses) if at not in picked.values()]
            if column in columns
            else []
        )
        if free and min(free)[0] < width * 0.07:
            picked[column] = min(free)[1]
    return picked if len(picked) >= 2 else None


def _read_details(rows: list[str], pieces: list[str], reading: Reading) -> None:
    """Looks in single pieces of text first. A row can mix two blocks that happen to be side by side."""
    reading.is_credit = any(_CREDIT.search(text) for text in rows[:15])
    for text in [*pieces, *rows]:
        if match := _INVOICE_NUMBER.search(text):
            found = match[1] or match[2]
            reading.number = re.sub(r"(?<=[A-Z0-9])[il](?=\d)", "1", re.sub(r"(?<=\d)[oO](?=\d|$)", "0", found))
            break
    dated = [text for text in [*pieces, *rows] if re.search(r"\bdate\b", text, re.I)]
    reading.day = next((found for text in [*dated, *rows] if (found := day(text))), None)


def _supplier(page: Page) -> str | None:
    """The largest print near the top. Suppliers like to write their own name big."""
    best, best_height = None, 0.0
    for word in page.words:
        height = max(p[1] for p in word.box) - min(p[1] for p in word.box)
        width = max(p[0] for p in word.box) - min(p[0] for p in word.box)
        top = min(p[1] for p in word.box)
        height -= abs(word.box[1][1] - word.box[0][1]) * (width > 0)  # a tilted line isn't a tall one
        name = _NOT_A_NAME.split(word.text)[0].strip(" -:")
        if top < page.height * 0.35 and len(re.sub(r"[^A-Za-z]", "", name)) >= 4 and height > best_height * 1.15:
            best, best_height = name, height
    return best


def _check(reading: Reading, lines: Decimal) -> None:
    if not reading.lines:
        reading.doubts.append("no lines were found")
        return
    goods = reading.goods if reading.goods is not None else reading.total and reading.total - (reading.tax or 0)
    if goods is not None and lines == goods:
        for line in reading.lines:  # every number was used in two sums that work, so blurry print doesn't matter
            line.doubts = [doubt for doubt in line.doubts if doubt not in (HARD, ALONE)]
    elif goods is not None:
        reading.doubts.append(f"the lines add up to {lines}, but the invoice says {goods}")
    if reading.total is None:
        reading.doubts.append("no total was found")
    elif reading.goods is not None and reading.goods + (reading.tax or 0) != reading.total:
        reading.doubts.append(f"goods and tax don't add up to the total of {reading.total}")
    if reading.number is None:
        reading.doubts.append("no invoice number was found")
    if reading.day is None:
        reading.doubts.append("no date was found")


__all__ = ["CENT", "Line", "Reading", "Token", "multiplies", "read", "read_all"]
