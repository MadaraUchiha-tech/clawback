"""The record of who did what. Rows are only ever added."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from .db import Db


def note(db: Db, actor: str, what: str, invoice: UUID | None = None, **data: Any) -> None:
    db.execute(
        """INSERT INTO events (business_id, actor, kind, invoice_id, data)
           VALUES (current_setting('app.business')::uuid, %s, %s, %s, %s)""",
        [actor, what, invoice, Jsonb(data)],
    )
