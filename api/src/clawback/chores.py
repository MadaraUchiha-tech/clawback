"""What the worker does every few minutes besides reading: it tidies up, and warns when a claim is about to run out."""

from __future__ import annotations

import logging
import smtplib
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from psycopg.rows import DictRow

from .checking import plain
from .db import Pool, tenant
from .mail import Send

log = logging.getLogger("clawback.chores")
SOON = timedelta(hours=14)  # covers a night, even with suppliers that only give a day


class NobodyReached(Exception):
    """The mail server is probably down. Then the claims have to stay as they were."""


def tidy(pool: Pool) -> None:
    """Removes what has run out: demos with everything in them, sessions, links and counters."""
    with pool.connection() as db, db.transaction():
        gone = db.execute("DELETE FROM businesses WHERE expires_at < now() RETURNING id").fetchall()
        if gone:
            db.execute(
                """DELETE FROM users u WHERE u.email LIKE 'demo-%%@example.invalid'
                   AND NOT EXISTS (SELECT 1 FROM members m WHERE m.user_id = u.id)"""
            )
        db.execute("DELETE FROM sessions WHERE expires_at < now()")
        db.execute("DELETE FROM invites WHERE expires_at < now()")
        db.execute("DELETE FROM resets WHERE expires_at < now()")
        db.execute("DELETE FROM claim_links WHERE expires_at < now()")
        db.execute("DELETE FROM attempts WHERE at < now() - interval '2 days'")


def remind(pool: Pool, send: Send, origin: str) -> int:
    """One email for claims that are about to run out, because afterwards the money is usually gone. Gives how many
    businesses were reminded. Any number of workers can run this at once."""
    with pool.connection() as db:
        # A business that nobody has opened for a month isn't using Clawback any more.
        active = db.execute(
            """SELECT DISTINCT s.business_id FROM sessions s JOIN businesses b ON b.id = s.business_id
               WHERE b.expires_at IS NULL AND s.expires_at > now()"""
        ).fetchall()
    reminded = 0
    for row in active:
        try:
            reminded += _remind_one(pool, send, origin, row["business_id"])
        except NobodyReached:
            continue
        except Exception:  # whatever is wrong with one business, the others still hear about their claims
            log.exception("reminder failed", extra={"business": str(row["business_id"])})
    return reminded


def _remind_one(pool: Pool, send: Send, origin: str, business: UUID) -> bool:
    # The rows stay locked until the email is out. If it reaches nobody, the next round tries again. If this process
    # dies right after sending, the email comes twice, which is better than not at all.
    with tenant(pool, business) as db:
        claims = db.execute(
            """SELECT c.id, i.number,
                      c.amount - coalesce((SELECT sum(amount) FROM credits WHERE claim_id = c.id), 0) AS amount,
                      s.name AS supplier, b.currency,
                      extract(epoch FROM c.deadline - now()) / 3600 AS hours
               FROM claims c JOIN invoices i ON i.id = c.invoice_id JOIN suppliers s ON s.id = c.supplier_id
               JOIN businesses b ON b.id = c.business_id
               WHERE c.status = 'open' AND c.reminded_at IS NULL AND c.deadline BETWEEN now() AND now() + %s
               ORDER BY c.deadline FOR UPDATE OF c SKIP LOCKED""",
            [SOON],
        ).fetchall()
        if not claims:
            return False
        db.execute("UPDATE claims SET reminded_at = now() WHERE id = ANY(%s)", [[claim["id"] for claim in claims]])
        people = db.execute(
            """SELECT u.email, u.name FROM members m JOIN users u ON u.id = m.user_id
               WHERE m.business_id = %s AND m.role = 'owner' AND m.reminders""",
            [business],
        ).fetchall()
        reached = 0
        for person in people:
            try:
                send(person["email"], *_letter(claims, person["name"], origin))
                reached += 1
            except (OSError, smtplib.SMTPException) as error:  # without its text, because that contains the address
                log.error("reminder not sent", extra={"business": str(business), "error": type(error).__name__})
        if people and not reached:
            raise NobodyReached
        return bool(people)


def _letter(claims: list[DictRow], name: str, origin: str) -> tuple[str, str]:
    first = claims[0]
    total = f"{first['currency']} {plain(sum((claim['amount'] for claim in claims), Decimal(0)))}"
    listed = "\n".join(
        f"- {claim['currency']} {plain(claim['amount'])} from {claim['supplier']}, invoice {claim['number']}: "
        f"{_left(float(claim['hours']))} left"
        for claim in claims
    )
    subject = f"{_left(float(first['hours'])).capitalize()} left to claim {total}"
    return subject, (
        f"Hello {name},\n\n{'This claim is' if len(claims) == 1 else 'These claims are'} ready, but not sent yet:\n\n"
        f"{listed}\n\nYou can send {'it' if len(claims) == 1 else 'them'} here:\n{origin}\n\n"
        "You get this email once for every claim. You can switch it off under Team.\n"
    )


def _left(hours: float) -> str:
    if hours < 1:
        return "less than an hour"
    return "1 hour" if int(hours) == 1 else f"{int(hours)} hours"
