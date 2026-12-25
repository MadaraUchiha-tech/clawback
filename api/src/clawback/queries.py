"""What the screens show. Nothing here changes anything."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import DictRow

from . import letters
from .db import Db, one
from .errors import NotFound

# A claim without an answer is chased after this many days.
PATIENCE = 5

_CARD = """
    SELECT i.id, i.document_id, i.number, i.day, i.goods, i.tax, i.total, i.status, i.is_credit, i.created_at,
           coalesce(s.name, i.supplier_text) AS supplier,
           c.id AS claim_id, c.status AS claim_status,
           c.amount - CASE WHEN c.status = 'open'  -- only what is still to claim
                           THEN (SELECT coalesce(sum(amount), 0) FROM credits WHERE claim_id = c.id)
                           ELSE 0 END AS claim_amount,
           (SELECT count(*) FROM problems p WHERE p.invoice_id = i.id AND p.state <> 'dropped') AS problems
    FROM invoices i LEFT JOIN suppliers s ON s.id = i.supplier_id LEFT JOIN claims c ON c.invoice_id = i.id
"""

_CLAIM = """
    SELECT c.id, c.invoice_id, c.amount, c.status, c.deadline, c.sent_at, c.chased_at, c.answer, c.answer_text,
           c.closed_reason, c.opened_at, s.name AS supplier, i.number, i.day, paid.amount AS credited,
           c.status = 'sent' AND (c.answer IS NOT DISTINCT FROM 'disputed'
               OR greatest(c.sent_at, c.chased_at) < business_now() - %(patience)s * interval '1 day') AS needs_push
    FROM claims c JOIN suppliers s ON s.id = c.supplier_id JOIN invoices i ON i.id = c.invoice_id
    CROSS JOIN LATERAL (SELECT coalesce(sum(amount), 0) AS amount FROM credits WHERE claim_id = c.id) paid
"""

_ASKING = """
    SELECT p.id, p.kind, p.amount, p.detail, p.invoice_id, s.name AS supplier, i.number, i.day,
           l.description, l.unit
    FROM problems p JOIN invoices i ON i.id = p.invoice_id JOIN suppliers s ON s.id = i.supplier_id
    LEFT JOIN lines l ON l.id = p.line_id
    WHERE p.state = 'asking' ORDER BY p.amount DESC LIMIT 100
"""


def inbox(db: Db) -> dict[str, Any]:
    values = {"patience": PATIENCE}
    totals = one(
        db,
        """WITH unpaid AS (
             SELECT c.status, sum(c.amount - coalesce(paid.amount, 0)) AS amount
             FROM claims c LEFT JOIN (SELECT claim_id, sum(amount) AS amount FROM credits GROUP BY claim_id) paid
               ON paid.claim_id = c.id
             WHERE c.status IN ('open', 'sent') GROUP BY c.status)
           SELECT (SELECT coalesce(sum(amount), 0) FROM credits) AS recovered,
                  coalesce((SELECT amount FROM unpaid WHERE status = 'sent'), 0) AS waiting,
                  coalesce((SELECT amount FROM unpaid WHERE status = 'open'), 0) AS to_send,
                  (SELECT count(*) FROM invoices WHERE status = 'checked' AND NOT is_credit) AS checked,
                  (SELECT coalesce(sum(goods), 0) FROM invoices
                   WHERE status = 'checked' AND NOT is_credit) AS billed""",
    )
    return {
        "reading": db.execute(
            """SELECT d.id, j.status, j.error, d.created_at FROM jobs j JOIN documents d ON d.id = j.document_id
               WHERE j.status <> 'done' AND d.created_at > business_now() - interval '30 days'
               ORDER BY d.created_at DESC"""
        ).fetchall(),
        "review": db.execute(_CARD + "WHERE i.status = 'review' ORDER BY i.created_at LIMIT 100").fetchall(),
        "asking": [_question(row) for row in db.execute(_ASKING)],
        "to_send": db.execute(_CLAIM + "WHERE c.status = 'open' ORDER BY c.deadline LIMIT 100", values).fetchall(),
        "waiting": db.execute(_CLAIM + "WHERE c.status = 'sent' ORDER BY c.sent_at LIMIT 100", values).fetchall(),
        "unmatched": db.execute(
            _CARD
            + """WHERE i.is_credit AND i.status = 'checked' AND NOT EXISTS
               (SELECT 1 FROM credits x WHERE x.note_id = i.id) ORDER BY i.created_at LIMIT 100"""
        ).fetchall(),
        "totals": totals,
    }


def _question(row: DictRow) -> dict[str, Any]:
    return {**row, "text": letters.explain(row["kind"], row["detail"], row["unit"])}


def invoices(
    db: Db, search: str, supplier: UUID | None, status: str | None, before: UUID | None, size: int
) -> list[DictRow]:
    """Newest first. ``before`` is the last invoice of the page before, so new uploads don't shift the pages."""
    return db.execute(
        _CARD
        + """WHERE (%(supplier)s::uuid IS NULL OR i.supplier_id = %(supplier)s)
               AND (%(status)s::text IS NULL OR i.status = %(status)s
                    OR (%(status)s = 'claimed' AND c.id IS NOT NULL) OR (%(status)s = 'credit' AND i.is_credit))
               AND (%(search)s = '' OR i.number ILIKE %(like)s OR s.name ILIKE %(like)s
                    OR EXISTS (SELECT 1 FROM lines l WHERE l.invoice_id = i.id AND l.description ILIKE %(like)s))
               AND (%(before)s::uuid IS NULL
                    OR (i.created_at, i.id) < (SELECT created_at, id FROM invoices WHERE id = %(before)s))
             ORDER BY i.created_at DESC, i.id DESC LIMIT %(size)s""",
        {"supplier": supplier, "status": status, "search": search, "before": before, "size": size,
         "like": "%" + search.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"},
    ).fetchall()  # fmt: skip


def invoice(db: Db, identity: UUID) -> dict[str, Any]:
    row = db.execute(
        """SELECT i.*, coalesce(s.name, i.supplier_text) AS supplier, s.email AS supplier_email, d.media_type,
                  o.number AS copy_number
           FROM invoices i JOIN documents d ON d.id = i.document_id LEFT JOIN suppliers s ON s.id = i.supplier_id
           LEFT JOIN invoices o ON o.id = i.copy_of WHERE i.id = %s""",
        [identity],
    ).fetchone()
    if not row:
        raise NotFound("This invoice doesn't exist.")
    lines = db.execute(
        """SELECT l.*, price.amount AS known_price, price.agreed, p.is_charge,
                  EXISTS (SELECT 1 FROM proofs WHERE line_id = l.id) AS has_photo
           FROM lines l LEFT JOIN products p ON p.id = l.product_id LEFT JOIN LATERAL (
             SELECT amount, agreed FROM prices WHERE product_id = l.product_id AND starts <= %s
             ORDER BY agreed DESC, starts DESC LIMIT 1) price ON true
           WHERE l.invoice_id = %s ORDER BY l.position""",
        [row["day"] or row["created_at"].date(), identity],
    ).fetchall()
    units = {line["id"]: line["unit"] for line in lines}
    problems = db.execute("SELECT * FROM problems WHERE invoice_id = %s ORDER BY amount DESC", [identity]).fetchall()
    claim = db.execute(_CLAIM + "WHERE c.invoice_id = %(id)s", {"id": identity, "patience": PATIENCE}).fetchone()
    return {
        **row,
        "lines": lines,
        "pages": db.execute(
            "SELECT number, width, height FROM pages WHERE document_id = %s ORDER BY number", [row["document_id"]]
        ).fetchall(),
        "problems": [{**p, "text": letters.explain(p["kind"], p["detail"], units.get(p["line_id"]))} for p in problems],
        "claim": claim,
        "credits": db.execute(
            """SELECT x.claim_id, x.note_id, x.amount, x.created_at, n.number AS note_number,
                      c.invoice_id, i.number AS invoice_number
               FROM credits x JOIN claims c ON c.id = x.claim_id JOIN invoices i ON i.id = c.invoice_id
               JOIN invoices n ON n.id = x.note_id WHERE x.note_id = %(id)s OR c.invoice_id = %(id)s
               ORDER BY x.created_at""",
            {"id": identity},
        ).fetchall(),
        "events": db.execute(
            "SELECT at, actor, kind, data FROM events WHERE invoice_id = %s ORDER BY id", [identity]
        ).fetchall(),
    }


def claims(db: Db, status: str | None) -> list[DictRow]:
    return db.execute(
        _CLAIM
        + """WHERE (%(status)s::text IS NULL OR c.status = %(status)s)
             ORDER BY array_position(ARRAY['open', 'sent'], c.status), c.created_at DESC LIMIT 500""",
        {"patience": PATIENCE, "status": status},
    ).fetchall()


def suppliers(db: Db) -> list[DictRow]:
    """How each supplier does. Shares count invoices with an overcharge that was claimed."""
    return db.execute(
        """SELECT s.id, s.name, s.email, s.claim_hours,
                  count(i.id) AS invoices, coalesce(sum(i.goods), 0) AS billed,
                  count(c.id) AS with_claims,
                  coalesce(sum(c.amount - coalesce(paid.amount, 0)) FILTER (WHERE c.status = 'open'), 0) AS to_send,
                  coalesce(sum(c.amount) FILTER (WHERE c.status <> 'open'), 0) AS claimed,
                  coalesce(sum(paid.amount), 0) AS credited
           FROM suppliers s
           LEFT JOIN invoices i ON i.supplier_id = s.id AND i.status = 'checked' AND NOT i.is_credit
           LEFT JOIN claims c ON c.invoice_id = i.id
           LEFT JOIN LATERAL (SELECT sum(amount) AS amount FROM credits WHERE claim_id = c.id) paid ON true
           GROUP BY s.id ORDER BY billed DESC, s.name"""
    ).fetchall()


def supplier(db: Db, identity: UUID) -> dict[str, Any]:
    found = next((row for row in suppliers(db) if row["id"] == identity), None)
    if not found:
        raise NotFound("This supplier doesn't exist.")
    products = db.execute(
        """SELECT p.id, p.name, p.unit, p.is_charge, price.amount AS known_price, price.agreed, price.starts,
                  last.price AS last_price, last.day AS last_day,
                  (SELECT count(*) FROM lines l JOIN invoices i ON i.id = l.invoice_id
                   WHERE l.product_id = p.id AND i.status = 'checked') AS times
           FROM products p
           LEFT JOIN LATERAL (SELECT amount, agreed, starts FROM prices
                              WHERE product_id = p.id AND starts <= business_now()::date
                              ORDER BY agreed DESC, starts DESC LIMIT 1) price ON true
           LEFT JOIN LATERAL (SELECT l.price * (1 - coalesce(l.discount, 0) / 100) AS price, i.day
                              FROM lines l JOIN invoices i ON i.id = l.invoice_id
                              WHERE l.product_id = p.id AND i.status = 'checked' AND NOT i.is_credit
                              ORDER BY i.day DESC NULLS LAST LIMIT 1) last ON true
           WHERE p.supplier_id = %s ORDER BY p.is_charge, lower(p.name)""",
        [identity],
    ).fetchall()
    return {**found, "products": products}


def product(db: Db, identity: UUID) -> dict[str, Any]:
    row = db.execute(
        """SELECT p.id, p.name, p.unit, p.supplier_id, s.name AS supplier FROM products p
           JOIN suppliers s ON s.id = p.supplier_id WHERE p.id = %s""",
        [identity],
    ).fetchone()
    if not row:
        raise NotFound("This product doesn't exist.")
    return {
        **row,
        "charged": db.execute(
            """SELECT coalesce(i.day, i.created_at::date) AS day, i.id AS invoice_id, i.number, l.quantity,
                      round(l.price * (1 - coalesce(l.discount, 0) / 100), 4) AS price
               FROM lines l JOIN invoices i ON i.id = l.invoice_id
               WHERE l.product_id = %s AND i.status = 'checked' AND NOT i.is_credit AND l.price IS NOT NULL
               ORDER BY 1, i.created_at LIMIT 500""",
            [identity],
        ).fetchall(),
        "agreed": db.execute(
            "SELECT starts, amount FROM prices WHERE product_id = %s AND agreed ORDER BY starts", [identity]
        ).fetchall(),
    }


def document(db: Db, identity: UUID) -> DictRow:
    row = db.execute(
        """SELECT d.id, j.status, j.error, d.created_at, i.id AS invoice_id, i.status AS invoice_status
           FROM documents d LEFT JOIN jobs j ON j.document_id = d.id LEFT JOIN invoices i ON i.document_id = d.id
           WHERE d.id = %s""",
        [identity],
    ).fetchone()
    if not row:
        raise NotFound("This file doesn't exist.")
    return row


def picture(db: Db, document_id: UUID, number: int) -> bytes:
    row = db.execute("SELECT jpeg FROM pages WHERE document_id = %s AND number = %s", [document_id, number]).fetchone()
    if not row:
        raise NotFound("This page doesn't exist.")
    return bytes(row["jpeg"])


def proof(db: Db, invoice_id: UUID, line: UUID) -> bytes:
    row = db.execute(
        "SELECT jpeg FROM proofs x JOIN lines l ON l.id = x.line_id WHERE l.id = %s AND l.invoice_id = %s",
        [line, invoice_id],
    ).fetchone()
    if not row:
        raise NotFound("There is no such photo.")
    return bytes(row["jpeg"])


def shared_claim(db: Db, claim_id: UUID) -> dict[str, Any]:
    """What a supplier may see: this one claim and this one invoice, which the supplier wrote."""
    row = one(
        db,
        """SELECT c.amount, c.status, c.sent_at, c.answer, c.answer_text, c.answered_at, i.id AS invoice_id, i.number,
                  i.day, i.document_id, b.name AS business, b.currency, b.expires_at IS NOT NULL AS is_demo,
                  s.name AS supplier,
                  (SELECT coalesce(sum(amount), 0) FROM credits WHERE claim_id = c.id) AS credited
           FROM claims c JOIN invoices i ON i.id = c.invoice_id JOIN businesses b ON b.id = c.business_id
           JOIN suppliers s ON s.id = c.supplier_id WHERE c.id = %s""",
        [claim_id],
    )
    problems = db.execute(
        """SELECT p.kind, p.amount, p.detail, l.description, l.unit, l.page, l.box,
                  (SELECT line_id FROM proofs WHERE line_id = p.line_id AND p.kind = 'short') AS photo
           FROM problems p
           LEFT JOIN lines l ON l.id = p.line_id WHERE p.invoice_id = %s AND p.state = 'claimed'
           ORDER BY l.position NULLS LAST, p.kind""",
        [row["invoice_id"]],
    ).fetchall()
    if any(p["kind"] == "twice" for p in problems):
        problems = [p for p in problems if p["kind"] == "twice"]
    pages = db.execute(
        "SELECT number, width, height FROM pages WHERE document_id = %s ORDER BY number", [row["document_id"]]
    ).fetchall()
    return {
        **row,
        "pages": pages,
        "problems": [{**p, "text": letters.explain(p["kind"], p["detail"], p["unit"])} for p in problems],
    }
