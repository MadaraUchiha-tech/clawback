"""The reader without the camera: words with positions go in, an invoice comes out."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal as D

import numpy as np
import pytest

from clawback.reading import invoice
from clawback.reading.invoice import ALONE, HARD, SUMS, UNCLEAR, Reading
from clawback.reading.invoice import read as read_pages
from clawback.reading.numbers import day, guess, mend, money, number
from clawback.reading.words import Gap, Image, Page, Word


def read(pages: list[Page]) -> Reading:
    return read_pages(pages)[0]


COLUMNS = (40, 160, 480, 560, 660, 780)


def page(*rows: list[str], tilt: float = 0.0, score: float = 0.99) -> Page:
    words = []
    for n, row in enumerate(rows):
        for x, text in zip(COLUMNS, row, strict=False):
            if text:
                y, right = 40 + 30 * n + x * tilt, x + 9 * len(text)
                words.append(
                    Word(
                        text,
                        score,
                        (
                            (x, y),
                            (right, y + 9 * len(text) * tilt),
                            (right, y + 18 + 9 * len(text) * tilt),
                            (x, y + 18),
                        ),
                    )
                )
    return Page(900, 1200, tuple(words))


HEAD = [
    ["Harbour & Vale Provisions"],
    ["Invoice no: HV-2088"],
    ["Date: 14/12/2026"],
    ["Code", "Description", "Qty", "UOM", "Price", "Total"],
]


def totals(goods: str, total: str) -> list[list[str]]:
    return [["", "", "", "", "Goods", goods], ["", "", "", "", "TOTAL", total]]


def test_reads_an_invoice() -> None:
    reading = read(
        [
            page(
                *HEAD,
                ["TOM025", "PLUM TOMATOES 6KG", "4", "BX", "11.40", "45.60"],
                ["SALMFS", "SALMON SIDE", "7.385", "KG", "17.90", "132.19"],
                *totals("177.79", "177.79"),
            )
        ]
    )
    assert (reading.supplier, reading.number, reading.day) == (
        "Harbour & Vale Provisions",
        "HV-2088",
        date(2026, 12, 14),
    )
    assert [(x.code, x.description, x.quantity, x.unit, x.price, x.total) for x in reading.lines] == [
        ("TOM025", "PLUM TOMATOES 6KG", D(4), "BX", D("11.40"), D("45.60")),
        ("SALMFS", "SALMON SIDE", D("7.385"), "KG", D("17.90"), D("132.19")),
    ]
    assert reading.sure


@pytest.mark.parametrize("tilt", [-0.06, 0.06])
def test_a_tilted_page(tilt: float) -> None:
    rows = [["A10" + str(n), f"PRODUCT NUMBER {n}", str(n), "EA", "2.50", f"{2.5 * n:.2f}"] for n in range(1, 9)]
    assert read([page(*HEAD, *rows, *totals("90.00", "90.00"), tilt=tilt)]).sure


def test_a_misread_number_is_noticed() -> None:
    reading = read([page(*HEAD, ["TOM025", "PLUM TOMATOES", "4", "BX", "11.90", "45.60"], *totals("45.60", "45.60"))])
    assert reading.lines[0].doubts == [SUMS]
    assert not reading.sure


def test_a_missing_line_is_noticed() -> None:
    reading = read([page(*HEAD, ["TOM025", "PLUM TOMATOES", "4", "BX", "11.40", "45.60"], *totals("95.60", "95.60"))])
    assert "the lines add up to 45.60" in reading.doubts[0]


def test_blurry_numbers_are_fine_only_if_every_sum_works() -> None:
    line = ["TOM025", "PLUM TOMATOES", "4", "BX", "11.40", "45.60"]
    assert read([page(*HEAD, line, *totals("45.60", "45.60"), score=0.6)]).sure
    assert HARD in read([page(*HEAD, line, *totals("49.60", "49.60"), score=0.6)]).lines[0].doubts


def test_a_unit_glued_to_the_quantity() -> None:
    [line] = read(
        [page(*HEAD, ["TOM025", "PLUM TOMATOES", "4BX", "", "11.40", "45.60"], *totals("45.60", "45.60"))]
    ).lines
    assert (line.quantity, line.unit, line.description, line.doubts) == (D(4), "BX", "PLUM TOMATOES", [])


def test_what_was_ordered_is_not_part_of_the_name() -> None:
    head = [*HEAD[:3], ["Description", "", "Ordered", "Shipped", "Price", "Total"]]
    lines = read(
        [
            page(
                *head,
                ["EGGS TRAY 30", "", "6", "5", "2.00", "10.00"],
                ["LEMONS", "", "4", "4", "3.00", "12.00"],
                *totals("22.00", "22.00"),
            )
        ]
    ).lines
    assert [(line.description, line.quantity) for line in lines] == [("EGGS TRAY 30", D(5)), ("LEMONS", D(4))]


def test_a_name_that_ends_like_a_unit() -> None:
    line = ["", "CORIANDER BUNCH", "4", "BX", "11.40", "45.60"]
    [with_unit] = read([page(*HEAD, line, *totals("45.60", "45.60"))]).lines
    assert (with_unit.description, with_unit.unit) == ("CORIANDER BUNCH", "BX")
    line[3] = ""
    [without] = read([page(*HEAD, line, *totals("45.60", "45.60"))]).lines
    assert (without.description, without.unit) == ("CORIANDER BUNCH", None)
    head = [*HEAD[:3], ["Description", "", "UOM", "Qty", "Price", "Total"]]
    [before] = read([page(*head, ["CORIANDER", "", "BUNCH", "4", "11.40", "45.60"], *totals("45.60", "45.60"))]).lines
    assert (before.description, before.unit) == ("CORIANDER", "BUNCH")


def test_a_product_glued_to_the_quantity() -> None:
    [line] = read([page(*HEAD, ["", "", "11.25Beef", "", "8.20", "92.25"], *totals("92.25", "92.25"))]).lines
    assert (line.quantity, line.unit, line.description) == (D("11.25"), None, "Beef")


def test_the_second_look_follows_a_tilted_row() -> None:
    """A strip that is too tall would show the digits of the rows above and below."""
    gaps: list[tuple[int, Gap]] = []
    rows = [["TOM025", "PLUM TOMATOES 6KG", "", "BX", "11.40", "45.60"]]
    read_pages([page(*HEAD, *rows, *totals("45.60", "45.60"), tilt=0.05)], gaps)
    [(_, (_, top, _, bottom))] = gaps
    assert 17 <= bottom - top <= 19
    assert abs(top - (40 + 30 * 4 + 0.05 * 493)) < 2


def test_a_currency_sign_read_as_a_five() -> None:
    reading = read([page(*HEAD, ["TOM025", "PLUM TOMATOES", "4", "BX", "11.40", "45.60"], *totals("545.60", "C45.60"))])
    assert (reading.goods, reading.total, reading.doubts) == (D("45.60"), D("45.60"), [])


def test_a_product_called_net_is_not_a_net_total() -> None:
    reading = read(
        [
            page(
                *HEAD,
                ["40221", "Red onions net 10kg", "2", "BAG", "6.35", "12.70"],
                *totals("12.70", "12.70"),
            )
        ]
    )
    assert reading.lines[0].description == "Red onions net 10kg"
    assert reading.sure


def test_an_invoice_without_unit_prices() -> None:
    head = [*HEAD[:3], ["Code", "Description", "Qty", "", "", "Amount"]]
    line = ["TOM025", "PLUM TOMATOES", "4", "", "", "45.60"]
    assert read([page(*head, line, *totals("45.60", "45.60"))]).lines[0].price == D("11.4")
    assert ALONE in read([page(*head, line, *totals("49.60", "49.60"))]).lines[0].doubts


def test_a_decimal_point_that_was_read_as_a_hyphen() -> None:
    """Old-style figures do that: 165.35 becomes 165-35."""
    head = [*HEAD[:3], ["Code", "Description", "Qty", "", "", "Amount"]]
    whole, weighed = ["TOM025", "PLUM TOMATOES", "4", "", "", "45-60"], ["SALMFS", "SALMON", "5-405", "", "", "54.40"]
    reading = read([page(*head, whole, *totals("45-60", "$45-60"))])
    assert (reading.lines[0].total, reading.total, reading.sure) == (D("45.60"), D("45.60"), True)
    assert not read([page(*head, whole, *totals("49.60", "49.60"))]).sure
    [line] = read([page(*head, weighed, *totals("54.40", "54.40"))]).lines
    assert (line.quantity, line.doubts) == (D("5.405"), [UNCLEAR]), "no sum can prove this quantity"


def test_numbers_inside_names() -> None:
    names = {"Sparkling water 24x33oml": "Sparkling water 24x330ml", "Red onions 1okg": "Red onions 10kg",
             "Mozzarella ikg": "Mozzarella 1kg", "Steak 8oz": "Steak 8oz", "Oil 5ltr": "Oil 5ltr"}  # fmt: skip
    assert [mend(name) for name in names] == list(names.values())


def test_a_tax_number_is_not_an_amount_of_tax() -> None:
    line = ["TOM025", "PLUM TOMATOES", "4", "BX", "11.40", "45.60"]
    for label, number_ in (("VAT No", "12345678901"), ("VAT Reg. No.", "12345678"), ("Tax invoice", "40117")):
        reading = read([page(*HEAD, line, *totals("45.60", "45.60"), ["", "", "", "", label, number_])])
        assert (reading.tax, reading.total, reading.sure) == (None, D("45.60"), True), label


def test_a_page_full_of_unclear_tax_lines_does_not_take_for_ever() -> None:
    line = ["TOM025", "PLUM TOMATOES", "4", "BX", "11.40", "45.60"]
    taxes = [["", "", "", "", "VAT", "$51.00"[1:]] for _ in range(40)]
    assert not read([page(*HEAD, line, *totals("45.60", "45.60"), *taxes)]).sure


@pytest.mark.parametrize(
    ("second", "score", "quantity", "sure"),
    [
        ("4", 0.9, "4", True),
        ("7", 0.9, "7", False),
        ("4", 0.6, None, False),
        ("。", 0.9, None, False),
        (None, 0, None, False),
    ],
)
def test_a_missing_number_gets_a_second_look(
    monkeypatch: pytest.MonkeyPatch, second: str | None, score: float, quantity: str | None, sure: bool
) -> None:
    """What the second look finds still has to agree with the price and the total."""
    looked: list[Gap] = []

    def look(_: Image, gaps: Sequence[Gap]) -> list[Word]:
        looked.extend(gaps)
        found = [((x0, y0), (x1, y0), (x1, y1), (x0, y1)) for x0, y0, x1, y1 in gaps]
        return [Word(second, score, box) for box in found] if second else []

    monkeypatch.setattr(invoice, "look_again", look)
    rows = [
        ["TOM025", "PLUM TOMATOES 6KG", "", "BX", "11.40", "45.60"],
        ["SALMFS", "SALMON SIDE", "7.385", "KG", "17.90", "132.19"],
    ]
    one = page(*HEAD, *rows, *totals("177.79", "177.79"))
    reading, _ = invoice.read_all([(one, np.zeros((1200, 900, 3), np.uint8))])
    [(left, top, right, bottom)] = looked
    assert left < 480 < right < 560, "only the empty place below Qty"
    assert (top, bottom) == (160, 178)
    assert reading.lines[0].quantity == (D(quantity) if quantity else None)
    assert reading.sure == sure


def test_a_credit_note() -> None:
    assert read([page(["Fresco Imports"], ["CREDIT NOTE"], ["Credit note no: CN-778"])]).is_credit


def test_nothing_on_the_page() -> None:
    assert read([page()]).doubts[0] == "no lines were found"


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1,234.50", "1234.50"),
        ("1.234,50", "1234.50"),
        ("1,250", "1250"),
        ("1.250", "1.250"),
        ("£12.00", "12.00"),
        ("(4.50)", "-4.50"),
        ("1l.40", "11.40"),
        ("12.5O", "12.50"),
        ("12345678901", None),
        ("6KG", None),
        ("80/20", None),
        ("TOM025", None),
        ("", None),
        ("-", None),
    ],
)
def test_numbers(text: str, value: str | None) -> None:
    assert number(text) == (D(value) if value else None)


def test_damaged_numbers() -> None:
    assert (guess("3-352"), guess("6CS"), guess("TOM")) == (D("3.352"), D(6), None)
    assert (money("C692.73"), money("Co.00"), money("B12")) == (D("692.73"), D("0.00"), None)


@pytest.mark.parametrize(
    "text",
    [
        "14/12/2026",
        "2026-12-14",
        "14 Dec 2026",
        "14th December 2026",
        "Dec 14, 2026",
        "14.12.26",
        "12/14/2026",
    ],
)
def test_dates(text: str) -> None:
    assert day(f"Date: {text}") == date(2026, 12, 14)


def test_a_table_that_goes_on_over_the_page() -> None:
    first = page(*HEAD, ["TOM025", "PLUM TOMATOES", "4", "BX", "11.40", "45.60"])
    second = page(["LEM113", "LEMONS", "2", "BX", "18.20", "36.40"], *totals("82.00", "82.00"))
    reading, places = read_pages([first, second])
    assert (len(reading.lines), places, reading.sure) == (2, [0, 1], True)
