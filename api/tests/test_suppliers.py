from datetime import date
from decimal import Decimal as D

import pytest
from conftest import Restaurant

from clawback import claims, suppliers
from clawback.errors import Conflict, Invalid
from clawback.suppliers import PriceRow, parse_prices


def test_price_lists_from_spreadsheets_and_files() -> None:
    expected = [PriceRow("TOM025", "Plum tomatoes, 6kg", "BX", D("11.40")), PriceRow(None, "Lemons", None, D("1.20"))]
    assert (
        parse_prices("Code\tName\tUnit\tPrice\nTOM025\tPlum tomatoes, 6kg\tBX\t£11.40\n\tLemons\t\t1.20\n") == expected
    )
    assert parse_prices('TOM025,"Plum tomatoes, 6kg",BX,11.40\r\n,Lemons,,1.20') == expected
    assert parse_prices("Lemons;1,20") == [PriceRow(None, "Lemons", None, D("1.20"))]


@pytest.mark.parametrize("text", ["", "  \n", "TOM025,Tomatoes,BX,cheap", "a,b,c,d,e", "Name,Price"])
def test_a_list_with_a_mistake_is_refused_as_a_whole(text: str) -> None:
    with pytest.raises(Invalid):
        parse_prices(text)


def test_a_new_agreed_price_checks_past_invoices_again(restaurant: Restaurant) -> None:
    early = restaurant.add("HV-1", day=date(2026, 11, 1))
    late = restaurant.add("HV-2", day=date(2026, 12, 10))
    product = restaurant.one("SELECT id FROM products")["id"]
    with restaurant.tenant() as db:
        assert suppliers.agree(db, product, D("10.90"), date(2026, 12, 1), "Asha") == 1  # type: ignore[arg-type]
    claim = restaurant.claim(late)
    assert claim
    assert (claim["amount"], restaurant.claim(early)) == (D("2.00"), None)
    with restaurant.tenant() as db:  # a typing mistake, put right
        suppliers.agree(db, product, D("11.90"), date(2026, 12, 1), "Asha")  # type: ignore[arg-type]
    assert restaurant.claim(late) is None


def test_sent_claims_stay_as_they_were_sent(restaurant: Restaurant) -> None:
    invoice = restaurant.add("HV-1")
    product = restaurant.one("SELECT id FROM products")["id"]
    with restaurant.tenant() as db:
        suppliers.agree(db, product, D("10.40"), date(2026, 1, 1), "Asha")  # type: ignore[arg-type]
        claims.send(db, db.execute("SELECT id FROM claims").fetchone()["id"], "https://x.test", "Asha")  # type: ignore[index]
        assert suppliers.agree(db, product, D("9.40"), date(2026, 1, 1), "Asha") == 0  # type: ignore[arg-type]
    claim = restaurant.claim(invoice)
    assert claim
    assert claim["amount"] == D("4.00")


def test_a_price_list_finds_products_that_are_already_there(restaurant: Restaurant) -> None:
    restaurant.add("HV-1")
    rows = parse_prices("T0MO25,Tomatoes,BX,10.40\nLEM113,Lemons,BX,18")
    with restaurant.tenant() as db:
        assert suppliers.import_prices(db, restaurant.supplier, rows, date(2026, 1, 1), "Asha") == (2, 1)
    assert len(restaurant.all("SELECT * FROM products")) == 2
    assert restaurant.one("SELECT amount FROM claims")["amount"] == D("4.00")


def test_changing_the_claim_window_moves_open_deadlines(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    restaurant.agree("TOM025", "10.40")
    restaurant.add("HV-1", ("TOM025", "PLUM TOMATOES 6KG", "2", "11.40"))
    with restaurant.tenant() as db:
        suppliers.change(db, restaurant.supplier, "Harbour & Vale", "a@b.test", 24, "Asha")
    row = restaurant.one(
        "SELECT c.deadline - i.created_at AS window FROM claims c JOIN invoices i ON i.id = c.invoice_id"
    )
    assert row["window"].total_seconds() == 24 * 3600  # type: ignore[attr-defined]


def test_supplier_names_are_unique(restaurant: Restaurant) -> None:
    with restaurant.tenant() as db:
        db.execute("INSERT INTO suppliers (business_id, name) VALUES (%s, 'Fresco')", [restaurant.id])
    with restaurant.tenant() as db, pytest.raises(Conflict):
        suppliers.change(db, restaurant.supplier, "FRESCO", None, 48, "Asha")
