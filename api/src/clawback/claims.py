"""Asking for the money, and noticing when it comes back."""

from __future__ import annotations

import secrets
from datetime import timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from psycopg.rows import DictRow

from . import events, letters
from .db import Db, Pool, one
from .errors import Conflict, Invalid, NotFound
from .locking import day_of, lock
from .matching import fold_number

LINK = timedelta(days=120)
NOTHING = Decimal(0)

Letter = tuple[str, str]
Answer = Literal["accepted", "disputed"]


def is_fixed(db: Db, invoice: UUID) -> bool:
    """Once a claim has been sent, what it says can't change any more."""
    row = db.execute(
        "SELECT sent_at IS NOT NULL OR status = 'closed' AS fixed FROM claims WHERE invoice_id = %s", [invoice]
    ).fetchone()
    return bool(row and row["fixed"])


def _claim(db: Db, claim: UUID) -> DictRow:
    """The claim with its invoice, both locked."""
    found = db.execute("SELECT invoice_id FROM claims WHERE id = %s", [claim]).fetchone()
    if not found:
        raise NotFound("This claim doesn't exist.")
    invoice = lock(db, found["invoice_id"])
    row = db.execute(
        """SELECT c.*, s.name AS supplier, s.email AS supplier_email, b.name AS business, b.currency,
                  c.amount - coalesce((SELECT sum(amount) FROM credits WHERE claim_id = c.id), 0) AS remaining
           FROM claims c JOIN suppliers s ON s.id = c.supplier_id JOIN businesses b ON b.id = c.business_id
           WHERE c.id = %s""",
        [claim],
    ).fetchone()
    if not row:
        raise NotFound("This claim doesn't exist.")
    return {**row, "number": invoice["number"] or "without a number", "day": day_of(invoice)}


def letter(db: Db, claim: UUID, origin: str, sender: str) -> Letter:
    """What the claim says. Before it's sent, this is a draft without the supplier's link."""
    row = _claim(db, claim)
    link = db.execute("SELECT token FROM claim_links WHERE claim_id = %s", [claim]).fetchone()
    return _compose(db, row, f"{origin}/c/{link['token']}" if link else None, sender)


def _compose(db: Db, row: DictRow, link: str | None, sender: str) -> Letter:
    problems = db.execute(
        """SELECT p.kind, p.amount, p.detail, l.description, l.unit
           FROM problems p LEFT JOIN lines l ON l.id = p.line_id
           WHERE p.invoice_id = %s AND p.state = 'claimed' ORDER BY l.position NULLS LAST, p.kind""",
        [row["invoice_id"]],
    ).fetchall()
    if twice := [problem for problem in problems if problem["kind"] == "twice"]:
        problems = twice
    explained = [(p["description"], letters.explain(p["kind"], p["detail"], p["unit"]), p["amount"]) for p in problems]
    short = [problem for problem in problems if problem["kind"] == "short"]
    basis = "the delivery" if short == problems else "our agreed prices" if not short else "our prices and the delivery"
    return letters.claim(
        row["business"], row["currency"], row["number"], row["day"], explained, row["amount"],
        row["amount"] - row["remaining"], link, sender, basis,
    )  # fmt: skip


def send(db: Db, claim: UUID, origin: str, actor: str) -> Letter:
    """Fixes the claim as it is and gives the supplier a page of its own.

    The letter itself leaves from the person's own mailbox. If it didn't after all, ``take_back`` undoes this.
    """
    row = _claim(db, claim)
    if row["status"] != "open":
        settled = row["status"] == "settled"
        raise Conflict("This money has already come back." if settled else "This claim has already been sent.")
    token = secrets.token_urlsafe(18)
    db.execute("INSERT INTO claim_links VALUES (%s, %s, %s, now() + %s)", [token, row["business_id"], claim, LINK])
    subject, text = _compose(db, row, f"{origin}/c/{token}", actor)
    db.execute("UPDATE claims SET status = 'sent', sent_at = business_now(), message = %s WHERE id = %s", [text, claim])
    events.note(db, actor, "sent", row["invoice_id"], amount=str(row["remaining"]))
    return subject, text


def take_back(db: Db, claim: UUID, actor: str) -> UUID:
    """The letter was never sent. The claim is open again and its link stops working. Gives the invoice."""
    row = _claim(db, claim)
    if row["status"] != "sent":
        raise Conflict("This claim isn't waiting for an answer.")
    if row["opened_at"] or row["answer"]:
        raise Conflict("The supplier has already seen this claim. You can stop claiming it instead.")
    changed = db.execute(
        """UPDATE claims SET status = 'open', sent_at = NULL, chased_at = NULL, message = NULL
           WHERE id = %s AND opened_at IS NULL""",
        [claim],
    )
    if changed.rowcount != 1:  # opened at this very moment
        raise Conflict("The supplier has already seen this claim. You can stop claiming it instead.")
    db.execute("DELETE FROM claim_links WHERE claim_id = %s", [claim])
    events.note(db, actor, "taken_back", row["invoice_id"])
    invoice: UUID = row["invoice_id"]
    return invoice


def opened(db: Db, claim: UUID) -> None:
    """The supplier looks at the claim. Only the first time counts."""
    row = db.execute(
        """UPDATE claims c SET opened_at = business_now() FROM suppliers s
           WHERE c.id = %s AND s.id = c.supplier_id AND c.opened_at IS NULL AND c.status = 'sent'
           RETURNING c.invoice_id, s.name""",
        [claim],
    ).fetchone()
    if row:
        events.note(db, row["name"], "opened", row["invoice_id"])


def chase(db: Db, claim: UUID, origin: str, actor: str) -> Letter:
    row = _claim(db, claim)
    if row["status"] != "sent":
        raise Conflict("Only claims that are waiting for a credit can be chased.")
    link = one(  # the old link goes on working, or there is a new one if it ran out
        db,
        """INSERT INTO claim_links VALUES (%s, %s, %s, now() + %s)
           ON CONFLICT (claim_id) DO UPDATE SET expires_at = excluded.expires_at RETURNING token""",
        [secrets.token_urlsafe(18), row["business_id"], claim, LINK],
    )
    url = f"{origin}/c/{link['token']}"
    db.execute("UPDATE claims SET chased_at = business_now() WHERE id = %s", [claim])
    events.note(db, actor, "chased", row["invoice_id"])
    return letters.reminder(
        row["business"], row["currency"], row["number"], row["sent_at"].date(), row["remaining"], url, actor
    )  # fmt: skip


def close(db: Db, claim: UUID, reason: str, actor: str) -> None:
    """Gives up on what is still open. What was credited still counts."""
    row = _claim(db, claim)
    if row["status"] not in ("open", "sent"):
        raise Conflict("This claim is already finished.")
    db.execute("UPDATE claims SET status = 'closed', closed_reason = %s WHERE id = %s", [reason, claim])
    events.note(db, actor, "closed", row["invoice_id"], reason=reason, given_up=str(row["remaining"]))


def _refresh(db: Db, claim: UUID) -> None:
    db.execute(
        """UPDATE claims c SET status = CASE WHEN paid.amount >= c.amount THEN 'settled'
                                             WHEN c.sent_at IS NULL THEN 'open' ELSE 'sent' END
           FROM (SELECT coalesce(sum(amount), 0) AS amount FROM credits WHERE claim_id = %(claim)s) paid
           WHERE c.id = %(claim)s AND c.status <> 'closed'""",
        {"claim": claim},
    )


def note_amount(note: DictRow) -> Decimal:
    """What a credit note gives back, before tax, like the claims."""
    if note["goods"] is not None:
        return Decimal(note["goods"])
    return max(Decimal(note["total"] or 0) - Decimal(note["tax"] or 0), NOTHING)


def recount(db: Db, invoice: UUID) -> None:
    """The claim for an invoice is new or has another amount. Some of it may have come back before it was sent, because
    drivers write credit notes at the door."""
    claim = one(db, "SELECT id, supplier_id, amount FROM claims WHERE invoice_id = %s", [invoice])
    credited = one(db, "SELECT coalesce(sum(amount), 0) AS sum FROM credits WHERE claim_id = %s", [claim["id"]])["sum"]
    notes = db.execute(
        """SELECT n.id FROM invoices n
           WHERE n.supplier_id = %(supplier_id)s AND n.is_credit AND n.status = 'checked'
             AND (NOT EXISTS (SELECT 1 FROM credits WHERE note_id = n.id) OR (%(too_much)s
                  AND EXISTS (SELECT 1 FROM credits WHERE note_id = n.id AND claim_id = %(id)s)))
           ORDER BY n.created_at""",
        {**claim, "too_much": credited > claim["amount"]},
    ).fetchall()
    for note in notes:
        apply_note(db, note["id"], only_if_named=True)
    _refresh(db, claim["id"])


def apply_note(db: Db, note: UUID, only_if_named: bool = False) -> None:
    """Matches a credit note with the claims it is for. If that isn't clear, a person decides.

    A claim that hasn't been sent yet only gets the credit if the note names its invoice. The right amount alone could
    be a coincidence, and nobody would send the claim any more.
    """
    row = lock(db, note)
    before = db.execute("DELETE FROM credits WHERE note_id = %s RETURNING claim_id", [note]).fetchall()
    for old in before:
        _refresh(db, old["claim_id"])
    if row["status"] != "checked" or not row["is_credit"]:
        return
    waiting = db.execute(
        """SELECT * FROM (
             SELECT c.id, c.status, i.number_key,
                    c.amount - coalesce((SELECT sum(amount) FROM credits WHERE claim_id = c.id), 0) AS remaining
             FROM claims c JOIN invoices i ON i.id = c.invoice_id
             WHERE c.supplier_id = %s AND c.status IN ('open', 'sent')) w
           WHERE remaining > 0""",
        [row["supplier_id"]],
    ).fetchall()
    amount = note_amount(row)
    text = fold_number(row["text"])
    named = [c for c in waiting if c["number_key"] and len(c["number_key"]) >= 4 and c["number_key"] in text]
    exact = [c for c in waiting if c["status"] == "sent" and c["remaining"] == amount and not only_if_named]
    if len(named) == 1 or (named and sum(c["remaining"] for c in named) == amount):
        chosen = named
    elif not named and len(exact) == 1:
        chosen = exact
    else:
        return
    for claim in chosen:
        part = min(claim["remaining"], amount)
        if part > 0:
            amount -= part
            _credit(db, claim["id"], note, part)
    events.note(db, "Clawback", "credited", note, claims=len(chosen))


def _credit(db: Db, claim: UUID, note: UUID, amount: Decimal) -> None:
    db.execute(
        """INSERT INTO credits (business_id, claim_id, note_id, amount)
           VALUES (current_setting('app.business')::uuid, %s, %s, %s)
           ON CONFLICT (claim_id, note_id) DO UPDATE SET amount = credits.amount + excluded.amount""",
        [claim, note, amount],
    )
    _refresh(db, claim)


def assign(db: Db, note: UUID, claim: UUID, actor: str) -> None:
    """A person says which claim a credit note is for."""
    row = lock(db, note)
    if not row["is_credit"] or row["status"] != "checked":
        raise Invalid("This isn't a credit note that has been checked.")
    target = _claim(db, claim)
    if target["supplier_id"] != row["supplier_id"]:
        raise Invalid("This claim is with another supplier.")
    if target["status"] != "sent" or target["remaining"] <= 0:
        raise Conflict("This claim isn't waiting for a credit.")
    used = one(db, "SELECT coalesce(sum(amount), 0) AS used FROM credits WHERE note_id = %s", [note])["used"]
    part = min(note_amount(row) - used, target["remaining"])
    if part <= 0:
        raise Conflict("All of this credit note has been used.")
    _credit(db, claim, note, part)
    events.note(db, actor, "credited", target["invoice_id"], amount=str(part))


def open_link(pool: Pool, token: str) -> tuple[UUID, UUID]:
    """The business and the claim behind a supplier's link."""
    with pool.connection() as db:
        row = db.execute(
            """SELECT l.business_id, l.claim_id FROM claim_links l JOIN businesses b ON b.id = l.business_id
               WHERE l.token = %s AND l.expires_at > now() AND coalesce(b.expires_at > now(), true)""",
            [token],
        ).fetchone()
    if not row:
        raise NotFound("This link doesn't work any more. Ask the sender for a new one.")
    return row["business_id"], row["claim_id"]


def answer(db: Db, claim: UUID, said: Answer, text: str) -> None:
    row = _claim(db, claim)
    if row["status"] != "sent":
        raise Conflict("This claim is finished, so there is nothing left to answer.")
    db.execute(
        "UPDATE claims SET answer = %s, answer_text = %s, answered_at = business_now() WHERE id = %s",
        [said, text or None, claim],
    )
    events.note(db, row["supplier"], said, row["invoice_id"], text=text)
