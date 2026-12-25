"""A sample restaurant for visitors, with a few weeks of history. It disappears after three hours.

Its papers were photographed and read like any other (see samples/make.py). Nothing here writes a problem or a
claim: the same code that runs for everyone finds them again each time a demo starts.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import cv2
import numpy as np

from . import accounts, claims, invoices, suppliers
from .db import Db, Pool, one, tenant
from .errors import NotFound, TooMany
from .reading.invoice import Line, Reading

FOLDER = Path(__file__).parent / "samples"
LASTS = timedelta(hours=3)
MOST = 150  # demos at the same time, to stay within a small database

AGREED = """
TOM025, TOMS PLUM ITAL 6KG BX, BX, 10.95
OILEV5, OLIVE OIL EXT VIRGIN 5LTR, EA, 36.50
CHKBR5, CHICKEN BRST SKNLS 5KG, CS, 31.20
BUT250, BUTTER UNSLTD 40X250G, CS, 71.50
SALMFS, SALMON FILLET SIDE C/W, KG, 17.90
FLR16T, FLOUR 00 CAPUTO 15KG, SK, 21.75
NAPK2W, NAPKIN 2PLY WHT 40CM X2000, CS, 28.60
"""


@dataclass(frozen=True, slots=True)
class Sample:
    """A paper that hasn't been added yet. Visitors can, and then it's read before their eyes."""

    name: str
    title: str
    hint: str


TO_TRY = (
    Sample("gp-33254", "An invoice from Greenmarket", "One line doesn't add up. Was it the camera or the supplier?"),
    Sample("bs-7741", "An invoice from Bell & Sons", "Does it look familiar?"),
    Sample("cn-4502", "A credit note from Harbour & Vale", "The money for the missing chicken."),
)  # fmt: skip


def start(pool: Pool, origin: str) -> str:
    """Creates the restaurant and gives a session token."""
    clean_up(pool)
    with pool.connection() as db, db.transaction():
        if one(db, "SELECT count(*) AS n FROM businesses WHERE expires_at IS NOT NULL")["n"] >= MOST:
            raise TooMany("Too many people are trying the demo right now. Please come back in an hour.")
        name = secrets.token_hex(8)
        user = one(
            db,
            "INSERT INTO users (email, name, password_hash) VALUES (%s, 'Sam', '!') RETURNING id",
            [f"demo-{name}@example.invalid"],  # "!" isn't the hash of any password
        )["id"]
        business = one(
            db, "INSERT INTO businesses (name, expires_at) VALUES ('The Copper Pan', now() + %s) RETURNING id", [LASTS]
        )["id"]
        db.execute("INSERT INTO members VALUES (%s, %s, 'owner')", [business, user])
        token = accounts.start_session(db, user, business, LASTS)
    with tenant(pool, business) as db:
        _fill(db, origin)
    return token


def _fill(db: Db, origin: str) -> None:
    harbour = invoices.add_supplier(db, "Harbour & Vale Provisions")
    greenmarket = invoices.add_supplier(db, "Greenmarket Produce Co")
    bell = invoices.add_supplier(db, "Bell & Sons Butchers")
    suppliers.change(db, harbour, "Harbour & Vale Provisions", "accounts@harbourvale.example", 24, "Sam")
    suppliers.change(db, greenmarket, "Greenmarket Produce Co", "orders@greenmarket.example", 48, "Sam")
    suppliers.change(db, bell, "Bell & Sons Butchers", None, 72, "Sam")
    suppliers.import_prices(db, harbour, suppliers.parse_prices(AGREED), date(2026, 11, 1), "Sam")

    _add(db, "bs-7661", days=22)
    first = _add(db, "hv-208102", days=20)
    _send(db, first, origin, days=20)
    _add(db, "cn-4471", days=14)
    short = _add(db, "hv-208515", days=12)
    line = one(db, "SELECT id FROM lines WHERE invoice_id = %s AND code = 'CHKBR5'", [short])["id"]
    invoices.set_received(db, short, {line: Decimal(3)}, "Sam")
    claim = _send(db, short, origin, days=12)
    claims.answer(db, claim, "accepted", "Sorry about that. The driver confirmed it, a credit note will follow.")
    _add(db, "gp-33120", days=10)
    _add(db, "bs-7714", days=3)
    _add(db, "gp-33198", hours=7)
    _add(db, "hv-208841", hours=6)


def _add(db: Db, name: str, *, days: int = 0, hours: int = 0) -> UUID:
    """Puts one paper in, as if it had been photographed a while ago."""
    photo = (FOLDER / f"{name}.jpg").read_bytes()
    reading, places = load(json.loads((FOLDER / f"{name}.json").read_text()))
    ago = timedelta(days=days, hours=hours)
    document = one(
        db,
        """INSERT INTO documents (business_id, sha256, media_type, content, created_at)
           VALUES (current_setting('app.business')::uuid, %s, 'image/jpeg', %s, now() - %s)
           RETURNING id, business_id""",
        [hashlib.sha256(photo).digest(), photo, ago],
    )
    width, height = _size(photo)
    db.execute(
        "INSERT INTO pages (business_id, document_id, number, width, height) VALUES (%s, %s, 0, %s, %s)",
        [document["business_id"], document["id"], width, height],
    )
    db.execute(
        "INSERT INTO jobs (document_id, business_id, status) VALUES (%s, %s, 'done')",
        [document["id"], document["business_id"]],
    )
    invoice = invoices.record(db, document["id"], reading, places, "Clawback")
    db.execute("UPDATE invoices SET created_at = now() - %s WHERE id = %s", [ago, invoice])
    invoices.recheck(db, invoice)  # its deadline depends on when it came
    return invoice


def _send(db: Db, invoice: UUID, origin: str, *, days: int) -> UUID:
    claim: UUID = one(db, "SELECT id FROM claims WHERE invoice_id = %s", [invoice])["id"]
    claims.send(db, claim, origin, "Sam")
    db.execute("UPDATE claims SET sent_at = now() - %s WHERE id = %s", [timedelta(days=days), claim])
    return claim


def clean_up(pool: Pool) -> None:
    with pool.connection() as db, db.transaction():
        gone = db.execute("DELETE FROM businesses WHERE expires_at < now() RETURNING id").fetchall()
        if gone:
            db.execute(
                """DELETE FROM users u WHERE u.email LIKE 'demo-%%@example.invalid'
                   AND NOT EXISTS (SELECT 1 FROM members m WHERE m.user_id = u.id)"""
            )
        db.execute("DELETE FROM sessions WHERE expires_at < now()")
        db.execute("DELETE FROM attempts WHERE at < now() - interval '2 days'")


def photo(name: str) -> bytes:
    if name not in {sample.name for sample in TO_TRY}:
        raise NotFound("There is no such sample.")
    return (FOLDER / f"{name}.jpg").read_bytes()


def _size(data: bytes) -> tuple[int, int]:
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_REDUCED_GRAYSCALE_8)
    if image is None:
        raise LookupError("a sample is damaged")
    return image.shape[1] * 8, image.shape[0] * 8


def dump(reading: Reading, places: list[int]) -> dict[str, Any]:
    def text(value: Any) -> Any:
        return str(value) if isinstance(value, Decimal | date) else value

    fields = ("supplier", "number", "day", "is_credit", "goods", "tax", "total", "doubts", "text")
    line_fields = ("description", "code", "quantity", "unit", "price", "discount", "total", "doubts")
    lines = [
        {**{key: text(getattr(line, key)) for key in line_fields}, "box": [round(v, 1) for v in line.box], "page": page}
        for line, page in zip(reading.lines, places, strict=True)
    ]
    return {**{key: text(getattr(reading, key)) for key in fields}, "lines": lines}


def load(data: dict[str, Any]) -> tuple[Reading, list[int]]:
    def amount(value: str | None) -> Decimal | None:
        return None if value is None else Decimal(value)

    lines = [
        Line(
            description=line["description"], code=line["code"], quantity=amount(line["quantity"]), unit=line["unit"],
            price=amount(line["price"]), discount=amount(line["discount"]), total=amount(line["total"]),
            box=tuple(line["box"]), doubts=line["doubts"],
        )
        for line in data["lines"]
    ]  # fmt: skip
    reading = Reading(
        supplier=data["supplier"], number=data["number"], day=date.fromisoformat(data["day"]) if data["day"] else None,
        is_credit=data["is_credit"], lines=lines, goods=amount(data["goods"]), tax=amount(data["tax"]),
        total=amount(data["total"]), doubts=data["doubts"], text=data["text"],
    )  # fmt: skip
    return reading, [line["page"] for line in data["lines"]]
