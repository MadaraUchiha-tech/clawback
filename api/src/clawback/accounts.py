"""People, businesses, sessions and invitations."""

from __future__ import annotations

import hashlib
import logging
import secrets
import smtplib
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from psycopg.errors import UniqueViolation
from psycopg.rows import DictRow

from .db import Db, Pool, one
from .errors import Conflict, Invalid, NotAllowed, NotFound, NotSignedIn, TooMany
from .mail import Send

log = logging.getLogger("clawback.accounts")

SESSION = timedelta(days=30)
INVITE = timedelta(days=7)
RESET = timedelta(hours=1)
Role = Literal["owner", "staff"]

_hasher = PasswordHasher()
# Checked when an email is unknown, so that the answer takes as long as for a wrong password.
_nobody = _hasher.hash(secrets.token_hex(16))


@dataclass(frozen=True, slots=True)
class Session:
    user: UUID
    business: UUID
    role: Role
    name: str
    email: str
    business_name: str
    currency: str
    is_demo: bool


def limit(pool: Pool, key: str, most: int, window: timedelta) -> None:
    """Allows ``most`` uses of a key within the window. All servers share the count."""
    with pool.connection() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [key])
        db.execute("DELETE FROM attempts WHERE key = %s AND at < now() - %s", [key, window])
        row = db.execute("SELECT count(*) AS used FROM attempts WHERE key = %s", [key]).fetchone()
        if row and row["used"] >= most:
            raise TooMany("That's too many tries. Please wait a while and try again.")
        db.execute("INSERT INTO attempts (key) VALUES (%s)", [key])


def register(pool: Pool, email: str, password: str, name: str, business: str, currency: str) -> str:
    with pool.connection() as db, db.transaction():
        user = _add_user(db, email, password, name)
        row = one(db, "INSERT INTO businesses (name, currency) VALUES (%s, %s) RETURNING id", [business, currency])
        db.execute("INSERT INTO members (business_id, user_id, role) VALUES (%s, %s, 'owner')", [row["id"], user])
        return start_session(db, user, row["id"])


def _add_user(db: Db, email: str, password: str, name: str) -> UUID:
    try:
        with db.transaction():
            row = one(
                db,
                "INSERT INTO users (email, name, password_hash) VALUES (%s, %s, %s) RETURNING id",
                [email, name, _hasher.hash(password)],
            )
    except UniqueViolation:
        raise Conflict("There is already an account with this email address.") from None
    return UUID(str(row["id"]))


def sign_in(pool: Pool, email: str, password: str) -> str:
    limit(pool, f"sign-in:{email.lower()}", 10, timedelta(minutes=15))
    with pool.connection() as db, db.transaction():
        row = db.execute(
            """SELECT u.id, u.password_hash, m.business_id FROM users u JOIN members m ON m.user_id = u.id
               WHERE lower(u.email) = lower(%s) ORDER BY m.role LIMIT 1""",
            [email],
        ).fetchone()
        try:
            _hasher.verify(row["password_hash"] if row else _nobody, password)
        except (VerifyMismatchError, InvalidHashError):
            row = None
        if not row:
            raise NotSignedIn("The email address or password is wrong.")
        return start_session(db, row["id"], row["business_id"])


def start_session(db: Db, user: UUID, business: UUID, lasts: timedelta = SESSION) -> str:
    token = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES (%s, %s, %s, now() + %s)", [_digest(token), user, business, lasts])
    return token


def members(db: Db, business: UUID) -> list[DictRow]:
    return db.execute(
        """SELECT u.id, u.name, u.email, m.role FROM members m JOIN users u ON u.id = m.user_id
           WHERE m.business_id = %s ORDER BY m.role, lower(u.name)""",
        [business],
    ).fetchall()


def remove_member(db: Db, business: UUID, user: UUID, by: UUID) -> str:
    """Ends somebody's access at once, on all their devices. What they did stays in the history. Gives the name."""
    if user == by:
        raise Invalid("You can't remove yourself. Another owner can.")
    # One at a time, or two owners could remove each other at the same moment and leave nobody.
    db.execute("SELECT 1 FROM businesses WHERE id = %s FOR NO KEY UPDATE", [business])
    if not db.execute(
        "SELECT 1 FROM members WHERE business_id = %s AND user_id = %s AND role = 'owner'", [business, by]
    ).fetchone():
        raise NotAllowed("Only an owner can do this.")
    row = db.execute(
        """DELETE FROM members m USING users u WHERE m.business_id = %s AND m.user_id = %s AND u.id = m.user_id
           RETURNING u.name""",
        [business, user],
    ).fetchone()
    if not row:
        raise NotFound("This person isn't on your team.")
    db.execute("DELETE FROM sessions WHERE user_id = %s AND business_id = %s", [user, business])
    # Or they could come back with an invitation that they made for themselves.
    db.execute("DELETE FROM invites WHERE created_by = %s AND business_id = %s", [user, business])
    # Without this, they could never be invited again, because their address would be taken.
    db.execute(
        "DELETE FROM users WHERE id = %s AND NOT EXISTS (SELECT 1 FROM members WHERE user_id = %s)", [user, user]
    )
    return str(row["name"])


def session(pool: Pool, token: str | None) -> Session:
    if token:
        with pool.connection() as db:
            row = db.execute(
                """SELECT s.user_id, s.business_id, m.role, u.name, u.email, b.name AS business_name, b.currency,
                          b.expires_at IS NOT NULL AS is_demo
                   FROM sessions s JOIN users u ON u.id = s.user_id JOIN businesses b ON b.id = s.business_id
                   JOIN members m ON m.user_id = s.user_id AND m.business_id = s.business_id
                   WHERE s.token_hash = %s AND s.expires_at > now() AND coalesce(b.expires_at > now(), true)""",
                [_digest(token)],
            ).fetchone()
        if row:
            return Session(
                user=row["user_id"],
                business=row["business_id"],
                role=row["role"],
                name=row["name"],
                email=row["email"],
                business_name=row["business_name"],
                currency=row["currency"],
                is_demo=row["is_demo"],
            )
    raise NotSignedIn("Please sign in.")


def sign_out(pool: Pool, token: str) -> None:
    with pool.connection() as db:
        db.execute("DELETE FROM sessions WHERE token_hash = %s", [_digest(token)])


def invite(db: Db, business: UUID, role: Role, by: UUID) -> str:
    token = secrets.token_urlsafe(24)
    # The lock makes this wait for somebody who is removing this owner right now.
    made = db.execute(
        """INSERT INTO invites (token_hash, business_id, created_by, role, expires_at)
           SELECT %s, business_id, user_id, %s, now() + %s FROM members
           WHERE business_id = %s AND user_id = %s AND role = 'owner' FOR KEY SHARE""",
        [_digest(token), role, INVITE, business, by],
    )
    if made.rowcount != 1:
        raise NotAllowed("Only an owner can do this.")
    return token


def invites(db: Db, business: UUID) -> list[DictRow]:
    """The ones that still work, without their links, because we only know a hash of them."""
    return db.execute(
        """SELECT i.id, i.role, i.expires_at, u.name AS created_by FROM invites i JOIN users u ON u.id = i.created_by
           WHERE i.business_id = %s AND i.expires_at > now() ORDER BY i.expires_at DESC""",
        [business],
    ).fetchall()


def cancel_invite(db: Db, business: UUID, identity: UUID) -> None:
    if db.execute("DELETE FROM invites WHERE id = %s AND business_id = %s", [identity, business]).rowcount != 1:
        raise NotFound("This invitation has been used or is too old.")


def invited_to(pool: Pool, token: str) -> str:
    with pool.connection() as db:
        row = db.execute(
            """SELECT b.name FROM invites i JOIN businesses b ON b.id = i.business_id
               WHERE i.token_hash = %s AND i.expires_at > now()""",
            [_digest(token)],
        ).fetchone()
    if not row:
        raise NotFound("This invitation has been used or is too old. Ask for a new one.")
    return str(row["name"])


def accept_invite(pool: Pool, token: str, email: str, password: str, name: str) -> str:
    with pool.connection() as db, db.transaction():
        # Deleting it is what makes it work only once, even for two people at the same moment.
        row = db.execute(
            "DELETE FROM invites WHERE token_hash = %s AND expires_at > now() RETURNING business_id, role",
            [_digest(token)],
        ).fetchone()
        if not row:
            raise NotFound("This invitation has been used or is too old. Ask for a new one.")
        user = _add_user(db, email, password, name)
        db.execute(
            "INSERT INTO members (business_id, user_id, role) VALUES (%s, %s, %s)",
            [row["business_id"], user, row["role"]],
        )
        return start_session(db, user, row["business_id"])


def forgot_password(pool: Pool, send: Send, origin: str, email: str) -> None:
    """Sends a link to the address if somebody has an account with it. Run it after the answer has gone out: whether it
    did anything must not show, not even in how long it took."""
    token = secrets.token_urlsafe(32)
    with pool.connection() as db, db.transaction():
        user = db.execute(
            """INSERT INTO resets SELECT %s, u.id, now() + %s FROM users u
               WHERE lower(u.email) = lower(%s) AND EXISTS (SELECT 1 FROM members WHERE user_id = u.id)
               RETURNING (SELECT email FROM users WHERE id = user_id) AS email""",
            [_digest(token), RESET, email],
        ).fetchone()
    if not user:
        log.info("password link for nobody")
        return
    text = (
        f"Hello,\n\nYou can choose a new password for Clawback here. The link works once, for one hour:\n"
        f"{origin}/reset/{token}\n\nIf you didn't ask for this, you don't have to do anything.\n"
    )
    try:
        send(user["email"], "Choose a new password", text)
    except (OSError, smtplib.SMTPException) as error:  # without its text, because that contains the address
        log.error("password link not sent", extra={"error": type(error).__name__})


def choose_password(pool: Pool, token: str, password: str) -> str:
    """Uses up the link, signs the person out everywhere else and in here."""
    with pool.connection() as db, db.transaction():
        row = db.execute(
            "DELETE FROM resets WHERE token_hash = %s AND expires_at > now() RETURNING user_id", [_digest(token)]
        ).fetchone()
        if not row:
            raise NotFound("This link has been used or is too old. Ask for a new one.")
        user = row["user_id"]
        db.execute("DELETE FROM resets WHERE user_id = %s", [user])
        db.execute("DELETE FROM sessions WHERE user_id = %s", [user])
        db.execute("UPDATE users SET password_hash = %s WHERE id = %s", [_hasher.hash(password), user])
        member = db.execute(
            "SELECT business_id FROM members WHERE user_id = %s ORDER BY role LIMIT 1", [user]
        ).fetchone()
        if not member:  # removed from their team at this very moment
            raise NotFound("This link has been used or is too old. Ask for a new one.")
        return start_session(db, user, member["business_id"])


def reset_password(pool: Pool, email: str, password: str) -> None:
    """For the command line. It also signs the person out everywhere."""
    with pool.connection() as db, db.transaction():
        row = db.execute(
            "UPDATE users SET password_hash = %s WHERE lower(email) = lower(%s) RETURNING id",
            [_hasher.hash(password), email],
        ).fetchone()
        if not row:
            raise NotFound("There is no account with this email address.")
        db.execute("DELETE FROM sessions WHERE user_id = %s", [row["id"]])


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()
