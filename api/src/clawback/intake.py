"""Takes in photos and PDFs, and reads them one by one without losing or repeating any."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from psycopg import OperationalError
from psycopg.rows import DictRow
from psycopg_pool import PoolTimeout

from . import events, invoices
from .db import Db, Pool, one, tenant
from .errors import Conflict, Invalid, NotFound
from .reading.invoice import Reading, read
from .reading.words import Page, UnreadableFile, open_image, read_image, read_pdf, to_jpeg

log = logging.getLogger("clawback.intake")
LEASE = timedelta(minutes=2)
RENEWALS = 20  # so a file may take about a quarter of an hour. After that, something is wrong with it.
TRIES = 3
LINES = 400
_SIGNATURES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png", b"%PDF-": "application/pdf"}


@dataclass(frozen=True, slots=True)
class Picture:
    width: int
    height: int
    jpeg: bytes


Reader = Callable[[bytes, str], tuple[Reading, list[int], list[Picture]]]


def media_type(data: bytes) -> str:
    """Looks at the file itself. The name and the type that a browser sends can be anything."""
    for start, kind in _SIGNATURES.items():
        if data.startswith(start):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise Invalid("Please choose a photo (JPEG, PNG or WebP) or a PDF.")


def upload(db: Db, data: bytes, user: UUID | None) -> tuple[UUID, bool]:
    """Saves a file and queues it. The same file again gives the same document and False."""
    row = db.execute(
        """INSERT INTO documents (business_id, sha256, media_type, content, uploaded_by)
           VALUES (current_setting('app.business')::uuid, %s, %s, %s, %s)
           ON CONFLICT (business_id, sha256) DO NOTHING RETURNING id, business_id""",
        [hashlib.sha256(data).digest(), media_type(data), data, user],
    ).fetchone()
    if not row:
        same = one(db, "SELECT id FROM documents WHERE sha256 = %s", [hashlib.sha256(data).digest()])
        return same["id"], False
    db.execute("INSERT INTO jobs (document_id, business_id) VALUES (%s, %s)", [row["id"], row["business_id"]])
    return row["id"], True


def retry(db: Db, document: UUID) -> None:
    if not db.execute("SELECT 1 FROM documents WHERE id = %s", [document]).fetchone():
        raise NotFound("This file doesn't exist.")
    changed = db.execute(
        "UPDATE jobs SET status = 'waiting', attempts = 0, run_after = now(), error = NULL "
        "WHERE document_id = %s AND status = 'failed'",
        [document],
    )
    if changed.rowcount != 1:
        raise Conflict("This file isn't waiting for another try.")


def discard(db: Db, document: UUID, actor: str) -> None:
    changed = db.execute(
        """DELETE FROM documents d USING jobs j
           WHERE d.id = %s AND j.document_id = d.id AND j.status = 'failed'""",
        [document],
    )
    if changed.rowcount != 1:
        raise Conflict("Only files that couldn't be read can be thrown away here.")
    events.note(db, actor, "discarded", None, document=str(document))


def read_file(data: bytes, kind: str) -> tuple[Reading, list[int], list[Picture]]:
    """The reading, the page that each line is on, and a picture of each page."""
    if kind == "application/pdf":
        found = read_pdf(data)
        pictures = [Picture(page.width, page.height, to_jpeg(image)) for page, image in found]
        pages: list[Page] = [page for page, _ in found]
    else:
        image = open_image(data)
        pages = [read_image(image)]
        pictures = [Picture(pages[0].width, pages[0].height, to_jpeg(image))]
    reading, places = read(pages)
    if len(reading.lines) > LINES:
        raise UnreadableFile(f"This invoice has more than {LINES} lines.")
    return reading, places, pictures


def work(pool: Pool, only: UUID | None = None, reader: Reader = read_file) -> bool:
    """Reads one waiting document. False if there was none.

    Any number of workers can run this at once. A worker that dies loses its lease, and another one takes
    over. If the first turns out to be alive after all, its result is thrown away.
    """
    job = _take(pool, only)
    if not job:
        return False
    document, business = job["document_id"], job["business_id"]
    started = time.monotonic()
    try:
        with tenant(pool, business) as db:
            file = one(db, "SELECT content, media_type FROM documents WHERE id = %s", [document])
        with _keeping_lease(pool, job):
            reading, places, pictures = reader(bytes(file["content"]), file["media_type"])
        with tenant(pool, business) as db:
            if not _finish(db, job, "done"):
                log.warning("lease lost", extra={"document": str(document)})
                return True
            for number, picture in enumerate(pictures):
                db.execute(
                    """INSERT INTO pages (business_id, document_id, number, width, height, jpeg)
                       VALUES (%s, %s, %s, %s, %s, %s)""",
                    [business, document, number, picture.width, picture.height, picture.jpeg],
                )
            invoice = invoices.record(db, document, reading, places, "Clawback")
    except UnreadableFile as error:
        _fail(pool, job, str(error), final=True)
    except Exception:  # whatever it is, the document must not get stuck
        log.exception("reading failed", extra={"document": str(document), "attempt": job["attempts"]})
        _fail(pool, job, "Something went wrong while reading this file.", final=job["attempts"] >= TRIES)
    else:
        log.info("read", extra={"document": str(document), "invoice": str(invoice), "lines": len(reading.lines),
                                "sure": reading.sure, "seconds": round(time.monotonic() - started, 2)})  # fmt: skip
    return True


@contextmanager
def _keeping_lease(pool: Pool, job: DictRow) -> Iterator[None]:
    """Shows the other workers that this one is alive, however long a file with many pages takes."""
    finished = threading.Event()

    def renew() -> None:
        for _ in range(RENEWALS):
            if finished.wait(LEASE.total_seconds() / 3):
                return
            try:
                with pool.connection() as db:
                    db.execute("UPDATE jobs SET lease_until = now() + %s WHERE lease = %s", [LEASE, job["lease"]])
            except (OperationalError, PoolTimeout):  # the next time may still be early enough
                log.warning("lease not renewed", extra={"document": str(job["document_id"])})

    thread = threading.Thread(target=renew, name="lease", daemon=True)
    thread.start()
    try:
        yield
    finally:
        finished.set()
        thread.join()


def _take(pool: Pool, only: UUID | None) -> DictRow | None:
    with pool.connection() as db, db.transaction():
        # A file that kills its worker three times would otherwise do so for ever.
        db.execute(
            """UPDATE jobs SET status = 'failed', error = 'This file could not be read.', lease = NULL
               WHERE status = 'running' AND lease_until < now() AND attempts >= %s""",
            [TRIES],
        )
        return db.execute(
            """UPDATE jobs SET status = 'running', attempts = attempts + 1, lease = gen_random_uuid(),
                      lease_until = now() + %(lease)s
               WHERE document_id = (
                 SELECT document_id FROM jobs
                 WHERE ((status = 'waiting' AND run_after <= now()) OR (status = 'running' AND lease_until < now()))
                   AND (%(only)s::uuid IS NULL OR document_id = %(only)s)
                 ORDER BY run_after LIMIT 1 FOR UPDATE SKIP LOCKED)
               RETURNING document_id, business_id, attempts, lease""",
            {"lease": LEASE, "only": only},
        ).fetchone()


def _finish(db: Db, job: DictRow, status: str) -> bool:
    changed = db.execute(
        "UPDATE jobs SET status = %s, lease = NULL, error = NULL WHERE document_id = %s AND lease = %s",
        [status, job["document_id"], job["lease"]],
    )
    return changed.rowcount == 1


def _fail(pool: Pool, job: DictRow, message: str, *, final: bool) -> None:
    with tenant(pool, job["business_id"]) as db:
        changed = db.execute(
            """UPDATE jobs SET status = %s, error = %s, lease = NULL, run_after = now() + %s
               WHERE document_id = %s AND lease = %s""",
            ["failed" if final else "waiting", message, timedelta(seconds=5 * 4 ** job["attempts"]),
             job["document_id"], job["lease"]],
        )  # fmt: skip
        if final and changed.rowcount == 1:
            events.note(db, "Clawback", "unreadable", None, document=str(job["document_id"]), reason=message)


def work_forever(
    pool: Pool,
    stopped: Callable[[], bool],
    pause: float = 1.0,
    chores: Sequence[Callable[[], object]] = (),
    every: float = 300,
) -> None:
    """Reads documents until it's told to stop, and does the chores in between, every ``every`` seconds."""
    due = 0.0
    while not stopped():
        if time.monotonic() >= due:
            due = time.monotonic() + every
            for chore in chores:
                try:
                    chore()
                except Exception:
                    log.exception("chore failed")
        try:
            busy = work(pool)
        except Exception:  # the database may be away for a moment
            log.exception("worker error")
            busy = False
            time.sleep(5)
        if not busy:
            time.sleep(pause)
