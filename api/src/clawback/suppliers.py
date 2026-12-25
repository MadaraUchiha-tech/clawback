"""Suppliers, what they sell, and what it should cost."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from psycopg.errors import UniqueViolation

from . import claims, events, invoices
from .checking import plain
from .db import Db
from .errors import Conflict, Invalid, NotFound
from .locking import lock_supplier
from .matching import closest, key_of
from .reading.numbers import number

ROWS = 2000


@dataclass(frozen=True, slots=True)
class PriceRow:
    code: str | None
    name: str
    unit: str | None
    price: Decimal


def change(db: Db, supplier: UUID, name: str, email: str | None, claim_hours: int, actor: str) -> None:
    try:
        changed = db.execute(
            "UPDATE suppliers SET name = %s, email = %s, claim_hours = %s WHERE id = %s",
            [name, email, claim_hours, supplier],
        )
    except UniqueViolation:
        raise Conflict("You already have a supplier with this name.") from None
    if changed.rowcount != 1:
        raise NotFound("This supplier doesn't exist.")
    db.execute(
        """UPDATE claims c SET deadline = claim_deadline(i.created_at, i.day, %s) FROM invoices i
           WHERE i.id = c.invoice_id AND c.supplier_id = %s AND NOT """
        + claims.FIXED,
        [claim_hours, supplier],
    )
    events.note(db, actor, "supplier", None, name=name)


def agree(db: Db, product: UUID, price: Decimal, starts: date, actor: str) -> int:
    """Sets the price that was agreed from a day on, and checks the invoices since then again. Gives their number."""
    row = db.execute("SELECT supplier_id, name FROM products WHERE id = %s", [product]).fetchone()
    if not row:
        raise NotFound("This product doesn't exist.")
    lock_supplier(db, row["supplier_id"])
    _set_price(db, product, price, starts)
    events.note(db, actor, "agreed", None, product=row["name"], price=plain(price), starts=str(starts))
    return _recheck_since(db, [product], starts)


def _set_price(db: Db, product: UUID, price: Decimal, starts: date) -> None:
    db.execute(
        """INSERT INTO prices (business_id, product_id, starts, amount, agreed)
           VALUES (current_setting('app.business')::uuid, %s, %s, %s, true)
           ON CONFLICT (product_id, starts) DO UPDATE SET amount = excluded.amount, agreed = true""",
        [product, starts, price],
    )


def _recheck_since(db: Db, products: list[UUID], starts: date) -> int:
    affected = db.execute(
        """SELECT i.id FROM invoices i
           WHERE i.status = 'checked' AND coalesce(i.day, i.created_at::date) >= %s
             AND EXISTS (SELECT 1 FROM lines l WHERE l.invoice_id = i.id AND l.product_id = ANY(%s))
             AND NOT EXISTS (SELECT 1 FROM claims c WHERE c.invoice_id = i.id AND """
        + claims.FIXED
        + """)
           ORDER BY i.created_at""",
        [starts, products],
    ).fetchall()
    for invoice in affected:
        invoices.recheck(db, invoice["id"])
    return len(affected)


def parse_prices(text: str) -> list[PriceRow]:
    """Rows of code, name, unit and price, pasted from a spreadsheet or a CSV file. Code and unit can be empty."""
    lines = [line for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if line.strip()]
    if not lines:
        raise Invalid("There are no rows here.")
    separator = max("\t;,", key=lambda sign: lines[-1].count(sign))
    rows, wrong = [], []
    for n, cells in enumerate(csv.reader(io.StringIO("\n".join(lines)), delimiter=separator), 1):
        values = [cell.strip() for cell in cells]
        if len(values) == 3:  # code, name, price
            values.insert(2, "")
        elif len(values) == 2:  # name, price
            values = ["", values[0], "", values[1]]
        price = number(values[3]) if len(values) == 4 else None
        if n == 1 and price is None and "price" in lines[0].lower():
            continue  # the headings
        if price is None or price < 0 or not values[1] or len(values[1]) > 200:
            wrong.append(n)
            continue
        rows.append(PriceRow(values[0] or None, values[1], values[2] or None, price))
    if wrong:
        shown = ", ".join(map(str, wrong[:8])) + (" and more" if len(wrong) > 8 else "")
        raise Invalid(
            f"Nothing was saved. Each row needs a code, a name, a unit and a price. Please check row {shown}."
        )
    if len(rows) > ROWS:
        raise Invalid(f"That's more than {ROWS} rows. Please split the list.")
    if not rows:
        raise Invalid("There are no prices here.")
    return rows


def import_prices(db: Db, supplier: UUID, rows: list[PriceRow], starts: date, actor: str) -> tuple[int, int]:
    """Agrees to a whole price list. Gives the number of prices and of invoices that were checked again."""
    if not db.execute("SELECT 1 FROM suppliers WHERE id = %s", [supplier]).fetchone():
        raise NotFound("This supplier doesn't exist.")
    lock_supplier(db, supplier)
    keys = {
        row["key"]: row["product_id"]
        for row in db.execute("SELECT key, product_id FROM product_keys WHERE supplier_id = %s", [supplier])
    }
    known = {
        row["name"]: str(row["id"])
        for row in db.execute("SELECT id, name FROM products WHERE supplier_id = %s", [supplier])
    }
    touched = []
    for row in rows:
        key = key_of(row.code, row.name)
        product = keys.get(key)
        if product is None and row.code is None and (likely := closest(row.name, known)):
            product = UUID(likely)
        if product is None:
            product = invoices.add_product(db, supplier, row.name, row.unit)
            known[row.name] = str(product)
        invoices.remember_key(db, supplier, key, product)
        keys[key] = product
        _set_price(db, product, row.price, starts)
        touched.append(product)
    events.note(db, actor, "price list", None, prices=len(rows), starts=str(starts))
    return len(rows), _recheck_since(db, touched, starts)
