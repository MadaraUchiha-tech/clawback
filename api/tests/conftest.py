"""Tests run against a real PostgreSQL: one from TEST_DATABASE_URL, or a private one that is started here."""

import os
import secrets
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from clawback import invoices
from clawback.db import Db, Pool, migrate, open_pool, tenant
from clawback.reading.invoice import Line, Reading


@pytest.fixture(scope="session")
def server(tmp_path_factory: pytest.TempPathFactory) -> str:
    if url := os.environ.get("TEST_DATABASE_URL"):
        return url
    import pixeltable_pgserver

    folder = tmp_path_factory.getbasetemp().parent / "clawback-pg"  # shared by all test processes
    return str(pixeltable_pgserver.get_server(Path(folder), cleanup_mode="stop").get_uri())


@pytest.fixture(scope="session")
def pool(server: str) -> Iterator[Pool]:
    """A new database, used as an ordinary user, because superusers ignore row-level security."""
    name, password = f"clawback_{secrets.token_hex(4)}", secrets.token_hex(8)
    with psycopg.connect(server, autocommit=True) as admin:
        admin.execute(f"CREATE ROLE {name} LOGIN PASSWORD '{password}'")
        admin.execute(f"CREATE DATABASE {name} OWNER {name}")
    url = make_conninfo(server, dbname=name, user=name, password=password)
    pool = open_pool(url, size=16)
    migrate(pool)
    yield pool
    pool.close()
    with psycopg.connect(server, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
        admin.execute(f"DROP ROLE {name}")


@dataclass
class Restaurant:
    """A business of its own for every test, so tests can't disturb each other."""

    pool: Pool
    id: UUID
    supplier: UUID
    files: int = field(default=0)

    def tenant(self):  # type: ignore[no-untyped-def]
        return tenant(self.pool, self.id)

    def add(self, number: str = "HV-1001", *lines: tuple[str, str, str, str], **more: object) -> UUID:
        """An invoice with (code, name, quantity, price) lines, as if it had just been read."""
        with self.tenant() as db:
            return self.add_in(db, number, *lines, **more)

    def add_in(self, db: Db, number: str, *lines: tuple[str, str, str, str], **more: object) -> UUID:
        self.files += 1
        document = db.execute(
            """INSERT INTO documents (business_id, sha256, media_type, content) VALUES (%s, %s, 'image/jpeg', 'x')
               RETURNING id""",
            [self.id, secrets.token_bytes(32)],
        ).fetchone()
        assert document
        made = []
        for code, name, quantity, price in lines or [("TOM025", "PLUM TOMATOES 6KG", "4", "11.40")]:
            total = round(D(quantity) * D(price), 2)
            made.append(Line(name, code, D(quantity), "BX", D(price), None, total, (0, 0, 9, 0, 9, 9, 0, 9)))
        goods = sum((line.total for line in made if line.total), D(0))
        values = {
            "supplier": "Harbour & Vale",
            "number": number,
            "day": date(2026, 12, 14),
            "goods": goods,
            "tax": D(0),
            "total": goods,
        }
        reading = Reading(**{**values, "lines": made, **more})  # type: ignore[arg-type]
        return invoices.record(db, document["id"], reading, [0] * len(made), "Clawback")

    def agree(self, code: str, price: str, day: str = "2026-01-01") -> None:
        with self.tenant() as db:
            db.execute(
                """INSERT INTO prices (business_id, product_id, starts, amount, agreed)
                   SELECT business_id, product_id, %s, %s, true FROM product_keys WHERE key = %s
                   ON CONFLICT (product_id, starts) DO UPDATE SET amount = excluded.amount, agreed = true""",
                [day, price, invoices.key_of(code, "")],
            )

    def one(self, query: str, *values: object) -> dict[str, object]:
        with self.tenant() as db:
            row = db.execute(query, values).fetchone()  # type: ignore[arg-type]
        assert row is not None
        return row

    def all(self, query: str, *values: object) -> list[dict[str, object]]:
        with self.tenant() as db:
            return db.execute(query, values).fetchall()  # type: ignore[arg-type]

    def claim(self, invoice: UUID) -> dict[str, object] | None:
        rows = self.all("SELECT * FROM claims WHERE invoice_id = %s", invoice)
        return rows[0] if rows else None


@pytest.fixture
def new_restaurant(pool: Pool) -> Callable[[], Restaurant]:
    def make() -> Restaurant:
        with pool.connection() as db:
            business = db.execute("INSERT INTO businesses (name) VALUES ('The Copper Pan') RETURNING id").fetchone()
        assert business
        with tenant(pool, business["id"]) as db:
            supplier = invoices.add_supplier(db, "Harbour & Vale Provisions")
            db.execute("UPDATE suppliers SET name = 'Harbour & Vale' WHERE id = %s", [supplier])
        return Restaurant(pool, business["id"], supplier)

    return make


@pytest.fixture
def restaurant(new_restaurant: Callable[[], Restaurant]) -> Restaurant:
    return new_restaurant()
