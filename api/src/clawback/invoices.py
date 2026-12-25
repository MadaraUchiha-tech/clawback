"""What happens to an invoice between being read and being paid.

Every change ends in ``recheck``, which works out again what is wrong and keeps the claim in step. Everything
about one supplier happens one at a time, because a second copy of an invoice may arrive at the same moment.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from . import claims, events
from .checking import NEEDS_AN_ANSWER, BilledLine, Problem, check, subject
from .db import Db, one
from .errors import Conflict, Invalid, NotFound
from .locking import day_of, lock, lock_supplier
from .matching import closest, fold_number, is_charge, key_of, same_name
from .reading.invoice import Reading

NEW_SUPPLIER = "this supplier is new"
State = Literal["claimed", "asking", "dropped"]
Shortage = Literal["missing", "damaged", "wrong", "poor"]


@dataclass(slots=True)
class LineInput:
    description: str
    quantity: Decimal | None
    price: Decimal | None
    total: Decimal | None
    id: UUID | None = None
    code: str | None = None
    unit: str | None = None
    discount: Decimal | None = None
    product: UUID | None = None


@dataclass(slots=True)
class InvoiceInput:
    supplier: UUID | None
    supplier_name: str | None  # to add a new one
    number: str
    day: date
    is_credit: bool
    goods: Decimal | None
    tax: Decimal | None
    total: Decimal | None
    lines: list[LineInput] = field(default_factory=list)


def record(db: Db, document: UUID, reading: Reading, pages: Sequence[int], actor: str) -> UUID:
    """Saves what was read. If there is no doubt about anything, no person has to look at it."""
    supplier = _find_supplier(db, reading.supplier)
    if supplier:
        lock_supplier(db, supplier)
    doubts = [*reading.doubts] if supplier else [*reading.doubts, NEW_SUPPLIER]
    row = one(
        db,
        """INSERT INTO invoices (business_id, document_id, supplier_id, supplier_text, number, number_key, day,
                                 is_credit, goods, tax, total, status, doubts, text)
           VALUES (current_setting('app.business')::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'review', %s, %s)
           RETURNING id""",
        [document, supplier, reading.supplier, reading.number, fold_number(reading.number or "") or None,
         reading.day, reading.is_credit, reading.goods, reading.tax, reading.total, Jsonb(doubts), reading.text],
    )  # fmt: skip
    invoice: UUID = row["id"]
    known = _products(db, supplier) if supplier else {}
    sure = not doubts
    for position, (line, page) in enumerate(zip(reading.lines, pages, strict=True)):
        product, question = _match(db, supplier, line.code, line.description, known) if supplier else (None, None)
        line_doubts = [*line.doubts, question] if question else line.doubts
        sure = sure and not line_doubts
        db.execute(
            """INSERT INTO lines (business_id, invoice_id, position, product_id, code, description, unit, quantity,
                                  price, discount, total, page, box, doubts)
               VALUES (current_setting('app.business')::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [invoice, position, product, line.code, line.description, line.unit, line.quantity, line.price,
             line.discount, line.total, page, Jsonb(line.box), Jsonb(line_doubts)],
        )  # fmt: skip
    events.note(db, actor, "added", invoice, sure=sure)
    if sure:
        _accept(db, invoice)
    return invoice


def correct(db: Db, invoice: UUID, version: int, data: InvoiceInput, actor: str) -> None:
    """A person has compared the numbers with the paper. From now on, mistakes in them are the supplier's."""
    if not data.lines:
        raise Invalid("An invoice needs at least one line.")
    supplier = data.supplier or add_supplier(db, data.supplier_name or "")
    row = lock(db, invoice, supplier)
    if row["version"] != version:
        raise Conflict("Someone else changed this invoice in the meantime. Reload the page to see it.")
    _must_be_open(db, invoice)

    updated = db.execute(
        """UPDATE invoices SET supplier_id = (SELECT id FROM suppliers WHERE id = %s), number = %s, number_key = %s,
                  day = %s, is_credit = %s, goods = %s, tax = %s, total = %s, doubts = '[]', status = 'review',
                  copy_of = NULL
           WHERE id = %s RETURNING supplier_id""",
        [supplier, data.number, fold_number(data.number), data.day, data.is_credit, data.goods, data.tax, data.total,
         invoice],
    ).fetchone()  # fmt: skip
    if not updated or not updated["supplier_id"]:
        raise NotFound("This supplier doesn't exist.")
    copies, questioned = _release_copies(db, invoice), _questioned_because_of(db, invoice)
    _replace_lines(db, invoice, supplier, data.lines)
    events.note(db, actor, "corrected" if row["status"] == "checked" else "confirmed", invoice)
    _accept(db, invoice)
    _replace(db, invoice, copies, questioned)


def _replace_lines(db: Db, invoice: UUID, supplier: UUID, lines: list[LineInput]) -> None:
    kept = [line.id for line in lines if line.id]
    db.execute("DELETE FROM lines WHERE invoice_id = %s AND NOT id = ANY(%s)", [invoice, kept])
    db.execute("UPDATE lines SET position = -1 - position WHERE invoice_id = %s", [invoice])  # makes room
    known = _products(db, supplier)
    for position, line in enumerate(lines):
        product = line.product or _match(db, supplier, line.code, line.description, known)[0]
        values = {
            "id": line.id, "invoice": invoice, "position": position, "product": product, "code": line.code,
            "description": line.description, "unit": line.unit, "quantity": line.quantity, "price": line.price,
            "discount": line.discount, "total": line.total, "supplier": supplier,
        }  # fmt: skip
        if line.id is None:
            db.execute(
                """INSERT INTO lines (business_id, invoice_id, position, product_id, code, description, unit,
                                      quantity, price, discount, total)
                   VALUES (current_setting('app.business')::uuid, %(invoice)s, %(position)s,
                           (SELECT id FROM products WHERE id = %(product)s AND supplier_id = %(supplier)s), %(code)s,
                           %(description)s, %(unit)s, %(quantity)s, %(price)s, %(discount)s, %(total)s)""",
                values,
            )
            continue
        changed = db.execute(
            """UPDATE lines SET position = %(position)s, code = %(code)s, description = %(description)s,
                      product_id = (SELECT id FROM products WHERE id = %(product)s AND supplier_id = %(supplier)s),
                      unit = %(unit)s, quantity = %(quantity)s, price = %(price)s, discount = %(discount)s,
                      total = %(total)s, received = CASE WHEN received < %(quantity)s THEN received END,
                      shortage = CASE WHEN received < %(quantity)s THEN shortage END, doubts = '[]'
               WHERE id = %(id)s AND invoice_id = %(invoice)s""",
            values,
        )
        if changed.rowcount != 1:
            raise NotFound("One of these lines isn't part of this invoice.")
    _drop_proofs(db, invoice)


def _drop_proofs(db: Db, invoice: UUID) -> None:
    db.execute(
        "DELETE FROM proofs USING lines l WHERE l.id = proofs.line_id AND l.invoice_id = %s AND l.received IS NULL",
        [invoice],
    )


@dataclass(frozen=True, slots=True)
class Arrived:
    count: Decimal | None  # None means all of it
    shortage: Shortage | None = None


def set_received(db: Db, invoice: UUID, counts: dict[UUID, Arrived], actor: str) -> None:
    """What really arrived, counted at the door."""
    lock(db, invoice)
    _must_be_open(db, invoice)
    for line, arrived in counts.items():
        changed = db.execute(
            """UPDATE lines SET received = CASE WHEN %(count)s::numeric < quantity THEN %(count)s END,
                      shortage = CASE WHEN %(count)s::numeric < quantity THEN %(why)s END
               WHERE id = %(line)s AND invoice_id = %(invoice)s""",
            {"count": arrived.count, "why": arrived.shortage, "line": line, "invoice": invoice},
        )
        if changed.rowcount != 1:
            raise NotFound("One of these lines isn't part of this invoice.")
    _drop_proofs(db, invoice)
    events.note(db, actor, "counted", invoice)
    recheck(db, invoice)


def add_proof(db: Db, invoice: UUID, line: UUID, jpeg: bytes, actor: str) -> None:
    """A photo of the damage. The supplier sees it next to the claim."""
    lock(db, invoice)
    _must_be_open(db, invoice)
    added = db.execute(
        """INSERT INTO proofs (line_id, business_id, jpeg)
           SELECT id, business_id, %s FROM lines WHERE id = %s AND invoice_id = %s AND received IS NOT NULL
           ON CONFLICT (line_id) DO UPDATE SET jpeg = excluded.jpeg""",
        [jpeg, line, invoice],
    )
    if added.rowcount != 1:
        raise Invalid("First say how much of this arrived.")
    events.note(db, actor, "photographed", invoice)


def decide(db: Db, problem: UUID, state: State, actor: str) -> None:
    """Claim it, or let it go. Letting a price rise go makes it the usual price from that day on."""
    found = db.execute("SELECT invoice_id FROM problems WHERE id = %s", [problem]).fetchone()
    if not found:
        raise NotFound("This is no longer a problem.")
    invoice = lock(db, found["invoice_id"])
    _must_be_open(db, invoice["id"])
    row = db.execute(
        "UPDATE problems SET state = %s WHERE id = %s RETURNING kind, line_id, amount", [state, problem]
    ).fetchone()
    if not row:
        raise NotFound("This is no longer a problem.")
    if row["kind"] == "rise" and state == "dropped":
        db.execute(
            """INSERT INTO prices (business_id, product_id, starts, amount, agreed)
               SELECT business_id, product_id, %s, round(price * (1 - coalesce(discount, 0) / 100), 4), false
               FROM lines WHERE id = %s
               ON CONFLICT (product_id, starts) DO UPDATE SET amount = excluded.amount WHERE NOT prices.agreed""",
            [day_of(invoice), row["line_id"]],
        )
    events.note(db, actor, state, invoice["id"], kind=row["kind"], amount=str(row["amount"]))
    recheck(db, invoice["id"])


def delete(db: Db, invoice: UUID, actor: str) -> None:
    """Removes a wrong upload. An invoice whose claim was sent has to stay."""
    row = lock(db, invoice)
    _must_be_open(db, invoice)
    if db.execute("SELECT 1 FROM credits WHERE note_id = %s", [invoice]).fetchone():
        raise Conflict("This credit note has already been counted towards a claim.")
    if db.execute(
        """SELECT 1 FROM problems p JOIN claims c ON c.invoice_id = p.invoice_id
           WHERE p.kind = 'twice' AND p.state = 'claimed' AND p.detail->>'id' = %s::text
             AND c.sent_at IS NOT NULL AND c.status <> 'closed'""",
        [invoice],
    ).fetchone():
        raise Conflict("You sent a claim that says these goods were already billed on this invoice. So it has to stay.")
    copies, questioned = _release_copies(db, invoice), _questioned_because_of(db, invoice)
    db.execute("DELETE FROM documents WHERE id = %s", [row["document_id"]])
    events.note(db, actor, "deleted", None, number=row["number"])
    _replace(db, invoice, copies, questioned)


def _replace(db: Db, invoice: UUID, copies: list[UUID], questioned: list[UUID]) -> None:
    """An invoice is gone or says something else now. Its first copy takes its place, also in questions about others."""
    if copies:
        db.execute(
            """UPDATE problems SET detail = detail || jsonb_build_object('id', %s::text)
               WHERE kind = 'twice' AND detail->>'id' = %s::text""",
            [copies[0], invoice],
        )
    for copy in copies:
        _accept(db, copy)
    for other in questioned:
        recheck(db, other)


def _questioned_because_of(db: Db, invoice: UUID) -> list[UUID]:
    """Invoices that seem to charge for the same delivery as this one. They depend on what this one says."""
    rows = db.execute("SELECT invoice_id FROM problems WHERE kind = 'twice' AND detail->>'id' = %s::text", [invoice])
    return [row["invoice_id"] for row in rows]


def _release_copies(db: Db, invoice: UUID) -> list[UUID]:
    rows = db.execute(
        "UPDATE invoices SET copy_of = NULL, status = 'review' WHERE copy_of = %s RETURNING id, created_at",
        [invoice],
    ).fetchall()
    return [row["id"] for row in sorted(rows, key=lambda row: row["created_at"])]


def _must_be_open(db: Db, invoice: UUID) -> None:
    if claims.is_fixed(db, invoice):
        raise Conflict("The claim for this invoice has been sent, so it can't change any more.")


def _accept(db: Db, invoice: UUID) -> None:
    """From here on the numbers count: they can become prices, problems and claims."""
    row = lock(db, invoice)
    copy_of = _same_paper(db, row)
    db.execute(
        "UPDATE invoices SET status = %s, copy_of = %s, version = version + 1 WHERE id = %s",
        ["copy" if copy_of else "checked", copy_of, invoice],
    )
    if copy_of is None and not row["is_credit"]:
        _learn(db, row)
    recheck(db, invoice)
    claims.apply_note(db, invoice)


def _same_paper(db: Db, invoice: DictRow) -> UUID | None:
    """Two photos of one invoice are a slip of ours, not an overcharge. Then the second one counts for nothing."""
    row = db.execute(
        """SELECT id FROM invoices
           WHERE supplier_id = %(supplier_id)s AND number_key = %(number_key)s AND status = 'checked'
             AND is_credit = %(is_credit)s AND total IS NOT DISTINCT FROM %(total)s AND id <> %(id)s""",
        invoice,
    ).fetchone()
    return row["id"] if row else None


def _learn(db: Db, invoice: DictRow) -> None:
    """Remembers new products, new spellings, and what things cost the first time."""
    lines = db.execute("SELECT * FROM lines WHERE invoice_id = %s ORDER BY position", [invoice["id"]]).fetchall()
    for line in lines:
        product = line["product_id"]
        key = key_of(line["code"], line["description"])
        if product is None:
            taken = db.execute(
                "SELECT product_id FROM product_keys WHERE supplier_id = %s AND key = %s",
                [invoice["supplier_id"], key],
            ).fetchone()  # the same new product can be on one invoice twice
            product = taken["product_id"] if taken else add_product(
                db, invoice["supplier_id"], line["description"], line["unit"]
            )  # fmt: skip
            db.execute("UPDATE lines SET product_id = %s WHERE id = %s", [product, line["id"]])
        remember_key(db, invoice["supplier_id"], key, product)
        if line["price"] is not None and not is_charge(line["description"]):
            db.execute(
                """INSERT INTO prices (business_id, product_id, starts, amount, agreed)
                   SELECT current_setting('app.business')::uuid, %(product)s, %(day)s, %(price)s, false
                   WHERE NOT EXISTS (SELECT 1 FROM prices WHERE product_id = %(product)s AND starts <= %(day)s)
                   ON CONFLICT DO NOTHING""",
                {"product": product, "day": day_of(invoice), "price": _after_discount(line)},
            )


def _after_discount(line: DictRow) -> Decimal:
    price: Decimal = line["price"]
    return (price * (1 - (line["discount"] or Decimal(0)) / 100)).quantize(Decimal("0.0001"))


def add_product(db: Db, supplier: UUID, name: str, unit: str | None) -> UUID:
    row = one(
        db,
        """INSERT INTO products (business_id, supplier_id, name, unit, is_charge)
           VALUES (current_setting('app.business')::uuid, %s, %s, %s, %s) RETURNING id""",
        [supplier, name, unit, is_charge(name)],
    )
    return UUID(str(row["id"]))


def remember_key(db: Db, supplier: UUID, key: str, product: UUID) -> None:
    db.execute(
        """INSERT INTO product_keys (business_id, supplier_id, key, product_id)
           VALUES (current_setting('app.business')::uuid, %s, %s, %s)
           ON CONFLICT (supplier_id, key) DO UPDATE SET product_id = excluded.product_id""",
        [supplier, key, product],
    )


def recheck(db: Db, invoice: UUID) -> None:
    """Works out what is wrong with an invoice, from the start. Doing it twice changes nothing."""
    row = lock(db, invoice)
    if claims.is_fixed(db, invoice):
        return
    problems = _find_problems(db, row) if row["status"] == "checked" and not row["is_credit"] else []

    earlier = db.execute("SELECT line_id, kind, amount, detail, state FROM problems WHERE invoice_id = %s", [invoice])
    answers = {
        (old["line_id"], old["kind"], *subject(old["kind"], old["amount"], old["detail"])): old["state"]
        for old in earlier
    }
    db.execute("DELETE FROM problems WHERE invoice_id = %s", [invoice])
    claimed: dict[str, Decimal] = {}
    for problem in problems:
        default = "asking" if problem.kind in NEEDS_AN_ANSWER else "claimed"
        about = subject(problem.kind, problem.amount, problem.detail)
        state = answers.get((problem.line, problem.kind, *about), default)
        db.execute(
            """INSERT INTO problems (business_id, invoice_id, line_id, kind, amount, detail, state)
               VALUES (current_setting('app.business')::uuid, %s, %s, %s, %s, %s, %s)""",
            [invoice, problem.line, problem.kind, problem.amount, Jsonb(problem.detail), state],
        )
        if state == "claimed":
            claimed[problem.kind] = claimed.get(problem.kind, Decimal(0)) + problem.amount

    # If the whole invoice was billed twice, all of it comes back, and the details no longer matter.
    amount = claimed.get("twice", sum(claimed.values(), Decimal(0)))
    if amount > 0:
        db.execute(
            """INSERT INTO claims (business_id, supplier_id, invoice_id, amount, deadline)
               SELECT i.business_id, i.supplier_id, i.id, %s, claim_deadline(i.created_at, i.day, s.claim_hours)
               FROM invoices i JOIN suppliers s ON s.id = i.supplier_id WHERE i.id = %s
               ON CONFLICT (invoice_id) DO UPDATE
               SET amount = excluded.amount, supplier_id = excluded.supplier_id, deadline = excluded.deadline""",
            [amount, invoice],
        )
        claims.recount(db, invoice)
    else:
        db.execute("DELETE FROM claims WHERE invoice_id = %s", [invoice])


def _find_problems(db: Db, invoice: DictRow) -> list[Problem]:
    lines = db.execute(
        """SELECT l.*, p.is_charge, p.unit AS known_unit, price.amount AS known, price.agreed, price.starts
           FROM lines l JOIN products p ON p.id = l.product_id
           LEFT JOIN LATERAL (SELECT amount, agreed, starts FROM prices
                              WHERE product_id = l.product_id AND starts <= %s
                              ORDER BY agreed DESC, starts DESC LIMIT 1) price ON true
           WHERE l.invoice_id = %s ORDER BY l.position""",
        [day_of(invoice), invoice["id"]],
    ).fetchall()  # what was agreed counts, however long ago, before what an invoice happened to say
    billed = [
        BilledLine(
            id=line["id"],
            quantity=line["quantity"],
            price=line["price"],
            total=line["total"],
            unit=line["unit"],
            discount=line["discount"],
            received=line["received"],
            shortage=line["shortage"],
            agreed_since=line["starts"] if line["agreed"] else None,
            agreed=line["known"] if line["agreed"] else None,
            usual=None if line["agreed"] else line["known"],
            known_unit=line["known_unit"],
            is_charge=line["is_charge"],
        )
        for line in lines
    ]
    problems = check(billed, invoice["goods"])
    if twin := _twin(db, invoice, lines):
        whole = invoice["goods"] or sum((line["total"] or Decimal(0) for line in lines), Decimal(0))
        detail = {"id": str(twin["id"]), "number": twin["number"], "day": str(day_of(twin))}
        if whole > 0:
            problems.append(Problem("twice", whole, None, detail))
    return problems


def _twin(db: Db, invoice: DictRow, lines: list[DictRow]) -> DictRow | None:
    """Another invoice that may charge for the same delivery: the same number, or the same goods within a week.

    Of two such invoices only one is questioned, or people would claim both and pay for neither.
    """
    others = db.execute(
        """SELECT i.id, i.number, i.number_key, i.day, i.created_at,
                  (SELECT array_agg(l.product_id::text || ' ' || trim_scale(l.quantity)
                                    ORDER BY l.product_id, l.quantity)
                   FROM lines l WHERE l.invoice_id = i.id) AS goods_list
           FROM invoices i
           WHERE i.supplier_id = %(supplier)s AND i.id <> %(id)s AND i.status = 'checked' AND NOT i.is_credit
             AND (i.number_key = %(key)s OR (i.total = %(total)s
                  AND abs(coalesce(i.day, i.created_at::date) - %(day)s::date) <= 7))
             AND NOT EXISTS (SELECT 1 FROM problems p WHERE p.invoice_id = i.id AND p.kind = 'twice'
                             AND p.detail->>'id' = %(id)s::text)
           ORDER BY i.created_at LIMIT 20""",
        {"supplier": invoice["supplier_id"], "id": invoice["id"], "key": invoice["number_key"],
         "total": invoice["total"], "day": day_of(invoice)},
    ).fetchall()  # fmt: skip
    mine = one(
        db,
        """SELECT array_agg(product_id::text || ' ' || trim_scale(quantity)
                            ORDER BY product_id, quantity) AS goods_list
           FROM lines WHERE invoice_id = %s""",
        [invoice["id"]],
    )["goods_list"]
    same = (
        other
        for other in others
        if (invoice["number_key"] and other["number_key"] == invoice["number_key"]) or other["goods_list"] == mine
    )
    return next(same, None)


def add_supplier(db: Db, name: str) -> UUID:
    name = name.strip()
    if not name:
        raise Invalid("Who is this invoice from?")
    # A supplier that exists is only looked up. Changing the row would lock it, maybe before one that has to be first.
    if known := db.execute("SELECT id FROM suppliers WHERE lower(name) = lower(%s)", [name]).fetchone():
        return UUID(str(known["id"]))
    row = one(
        db,
        """INSERT INTO suppliers (business_id, name) VALUES (current_setting('app.business')::uuid, %s)
           ON CONFLICT (business_id, lower(name)) DO UPDATE SET name = suppliers.name RETURNING id""",
        [name],
    )
    return UUID(str(row["id"]))


def _find_supplier(db: Db, name: str | None) -> UUID | None:
    if not name:
        return None
    known = {row["name"]: str(row["id"]) for row in db.execute("SELECT id, name FROM suppliers")}
    found = same_name(name, known)
    return UUID(found) if found else None


def _products(db: Db, supplier: UUID) -> dict[str, str]:
    rows: Any = db.execute("SELECT id, name FROM products WHERE supplier_id = %s", [supplier])
    return {row["name"]: str(row["id"]) for row in rows}


def _match(
    db: Db, supplier: UUID, code: str | None, description: str, known: dict[str, str]
) -> tuple[UUID | None, str | None]:
    """The product on this line, and a question if it's only a likely one."""
    row = db.execute(
        "SELECT product_id FROM product_keys WHERE supplier_id = %s AND key = %s",
        [supplier, key_of(code, description)],
    ).fetchone()
    if row:
        return row["product_id"], None
    if likely := closest(description, known):
        name = next(name for name, identity in known.items() if identity == likely)
        return UUID(likely), f"is this the same as “{name}”?"
    return None, None
