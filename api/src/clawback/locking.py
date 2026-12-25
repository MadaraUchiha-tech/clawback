"""Everything that changes an invoice or its claim starts here.

The locks are FOR NO KEY UPDATE on purpose. Adding an invoice already locks its supplier a little (FOR KEY SHARE,
for the foreign key). Two workers that both had that lock and then asked for FOR UPDATE would wait for each other.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from psycopg.rows import DictRow

from .db import Db
from .errors import Conflict, NotFound


def lock(db: Db, invoice: UUID, also_supplier: UUID | None = None) -> DictRow:
    """Locks the supplier first, then the invoice. Always in this order, so that nobody waits in a circle."""
    locked = db.execute(
        """SELECT id FROM suppliers WHERE id IN ((SELECT supplier_id FROM invoices WHERE id = %s), %s)
           ORDER BY id FOR NO KEY UPDATE""",
        [invoice, also_supplier],
    ).fetchall()
    row = db.execute("SELECT * FROM invoices WHERE id = %s FOR NO KEY UPDATE", [invoice]).fetchone()
    if not row:
        raise NotFound("This invoice doesn't exist.")
    if row["supplier_id"] and row["supplier_id"] not in {supplier["id"] for supplier in locked}:
        raise Conflict("Someone else changed this invoice in the meantime. Please try again.")
    return row


def lock_supplier(db: Db, supplier: UUID) -> None:
    db.execute("SELECT 1 FROM suppliers WHERE id = %s FOR NO KEY UPDATE", [supplier])


def day_of(invoice: DictRow) -> date:
    day: date = invoice["day"] or invoice["created_at"].date()
    return day
