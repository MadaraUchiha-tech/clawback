"""Connections, and the one door through which a business's data is reached."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from importlib import resources
from typing import Any, LiteralString
from uuid import UUID

from psycopg import Connection
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import DictRow, dict_row
from psycopg.sql import SQL, Identifier
from psycopg_pool import ConnectionPool

Db = Connection[DictRow]
Pool = ConnectionPool[Db]


class ChangedMigration(Exception):
    """A migration that this database already has was edited afterwards."""


class NotSafe(Exception):
    """The database user can see through row-level security."""


def open_pool(url: str, size: int = 5, connect: bool = True) -> Pool:
    # prepare_threshold=None: connection poolers such as Neon's don't keep prepared statements
    options: dict[str, Any] = {"row_factory": dict_row, "prepare_threshold": None}
    return ConnectionPool(url, min_size=0, max_size=size, timeout=10, max_idle=60, kwargs=options, open=connect)


@contextmanager
def tenant(pool: Pool, business: UUID) -> Iterator[Db]:
    """A transaction that can only see and change the rows of one business."""
    with pool.connection() as db, db.transaction():
        db.execute(
            """SELECT set_config('app.business', %(id)s, true), set_config('app.clock', coalesce(
                      (SELECT clock::text FROM businesses WHERE id = %(id)s::uuid), '0'), true)""",
            {"id": str(business)},
        )
        yield db


def one(db: Db, query: LiteralString, values: Sequence[Any] = ()) -> DictRow:
    """For queries that always give a row."""
    row = db.execute(query, values).fetchone()
    if row is None:
        raise LookupError("The query gave no row.")
    return row


def migrate(pool: Pool) -> list[str]:
    folder = resources.files(__package__).joinpath("migrations")
    files = sorted((f for f in folder.iterdir() if f.name.endswith(".sql")), key=lambda f: f.name)
    with pool.connection() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(727001)")  # two servers starting together: one waits
        db.execute(
            """CREATE TABLE IF NOT EXISTS migrations (
                 name text PRIMARY KEY, sha256 text NOT NULL, at timestamptz NOT NULL DEFAULT now())"""
        )
        done = {row["name"]: row["sha256"] for row in db.execute("SELECT name, sha256 FROM migrations")}
        added = []
        for file in files:
            text = file.read_text()
            digest = hashlib.sha256(text.encode()).hexdigest()
            if done.get(file.name, digest) != digest:
                raise ChangedMigration(f"{file.name} was changed after it ran here. Put the change into a new file.")
            if file.name not in done:
                db.execute(text)
                db.execute("INSERT INTO migrations (name, sha256) VALUES (%s, %s)", [file.name, digest])
                added.append(file.name)
        return added


def grant(pool: Pool, app_url: str) -> None:
    """Lets the app's own role use the tables, but not change, drop or empty them."""
    name = conninfo_to_dict(app_url).get("user")
    with pool.connection() as db:
        me = one(db, "SELECT current_user AS name")["name"]
        if name and name != me:
            role = Identifier(str(name))
            db.execute(SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
            db.execute(SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(role))
            db.execute(SQL("REVOKE UPDATE, DELETE ON events FROM {}").format(role))


def check_role(pool: Pool) -> None:
    """Superusers and BYPASSRLS roles ignore the policies, so the app refuses to start with one."""
    with pool.connection() as db:
        role = db.execute(
            "SELECT rolsuper OR rolbypassrls AS unsafe FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
    if role and role["unsafe"]:
        raise NotSafe("This database user can bypass row-level security. Use an ordinary user.")
