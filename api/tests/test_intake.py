"""The reading queue: nothing gets lost, nothing gets counted twice."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal as D
from uuid import UUID

import pytest
from conftest import Restaurant

from clawback import intake
from clawback.db import ChangedMigration, Pool, check_role, migrate, tenant
from clawback.errors import Conflict, Invalid
from clawback.intake import Picture
from clawback.reading.invoice import Line, Reading
from clawback.reading.words import UnreadableFile, open_image, read_pdf


def reader(data: bytes, kind: str) -> tuple[Reading, list[int], list[Picture]]:
    line = Line("TOMATOES", "TOM025", D(1), "BX", D(5), None, D(5), (0, 0, 9, 0, 9, 9, 0, 9))
    return (
        Reading("Harbour & Vale", data[3:].decode(), date(2026, 12, 14), lines=[line], goods=D(5), total=D(5)),
        [0],
        [Picture(10, 10, b"jpeg")],
    )


def broken(data: bytes, kind: str) -> tuple[Reading, list[int], list[Picture]]:
    raise RuntimeError("out of memory")


def unreadable(data: bytes, kind: str) -> tuple[Reading, list[int], list[Picture]]:
    raise UnreadableFile("This PDF is damaged or has a password.")


def add(restaurant: Restaurant, name: str = "HV-1") -> UUID:
    with restaurant.tenant() as db:
        return intake.upload(db, b"\xff\xd8\xff" + name.encode(), None)[0]


def job(pool: Pool, document: UUID) -> dict[str, object]:
    with pool.connection() as db:
        row = db.execute("SELECT * FROM jobs WHERE document_id = %s", [document]).fetchone()
    assert row
    return row


def expire(pool: Pool, document: UUID) -> None:
    with pool.connection() as db:
        db.execute(
            "UPDATE jobs SET lease_until = now() - interval '1 second', run_after = now() WHERE document_id = %s",
            [document],
        )


def test_the_same_file_twice_is_one_document(restaurant: Restaurant) -> None:
    with restaurant.tenant() as db:
        first, new = intake.upload(db, b"\xff\xd8\xffx", None)
        assert (intake.upload(db, b"\xff\xd8\xffx", None), new) == ((first, False), True)


def test_other_files_are_refused() -> None:
    for data in (b"", b"<html>", b"GIF89a", b"PK\x03\x04"):
        with pytest.raises(Invalid):
            intake.media_type(data)


def test_reading_a_document(pool: Pool, restaurant: Restaurant) -> None:
    document = add(restaurant)
    assert intake.work(pool, document, reader)
    assert job(pool, document)["status"] == "done"
    assert restaurant.one("SELECT number, status FROM invoices") == {"number": "HV-1", "status": "checked"}
    assert not intake.work(pool, document, reader)


def test_many_workers_read_each_document_once(pool: Pool, restaurant: Restaurant) -> None:
    documents = [add(restaurant, f"HV-{n}") for n in range(12)]
    with ThreadPoolExecutor(6) as threads:
        list(threads.map(lambda n: intake.work(pool, documents[n % 12], reader), range(36)))
    assert restaurant.one("SELECT count(*) AS n, count(DISTINCT document_id) AS d FROM invoices") == {"n": 12, "d": 12}


def test_a_crash_is_tried_again_and_then_given_up(pool: Pool, restaurant: Restaurant) -> None:
    document = add(restaurant)
    for attempt in (1, 2, 3):
        assert intake.work(pool, document, broken)
        assert job(pool, document)["status"] == ("failed" if attempt == 3 else "waiting")
        assert not intake.work(pool, document, reader), "it waits before the next try"
        expire(pool, document)
    with restaurant.tenant() as db:
        intake.retry(db, document)
    assert intake.work(pool, document, reader)
    assert job(pool, document)["status"] == "done"


def test_a_damaged_file_is_not_tried_again(pool: Pool, restaurant: Restaurant) -> None:
    document = add(restaurant)
    intake.work(pool, document, unreadable)
    assert (job(pool, document)["status"], job(pool, document)["error"]) == (
        "failed",
        "This PDF is damaged or has a password.",
    )


def test_a_worker_that_was_too_slow_changes_nothing(pool: Pool, restaurant: Restaurant) -> None:
    document = add(restaurant)

    def slow(data: bytes, kind: str) -> tuple[Reading, list[int], list[Picture]]:
        expire(pool, document)  # it takes so long that another worker takes over and finishes
        assert intake.work(pool, document, reader)
        return reader(data, kind)

    assert intake.work(pool, document, slow)
    assert restaurant.one("SELECT count(*) AS n FROM invoices")["n"] == 1


def test_a_long_read_is_not_taken_away(pool: Pool, restaurant: Restaurant, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ten scanned pages can take longer than the lease. The worker shows that it is still alive."""
    monkeypatch.setattr(intake, "LEASE", timedelta(seconds=0.6))
    document, reads, others = add(restaurant), [], []

    def slow(data: bytes, kind: str) -> tuple[Reading, list[int], list[Picture]]:
        reads.append(document)
        others.append(sum(intake.work(pool, document, reader) for _ in range(8) if not time.sleep(0.2)))
        return reader(data, kind)

    assert intake.work(pool, document, slow)
    assert (job(pool, document)["status"], len(reads), others) == ("done", 1, [0])


def test_a_worker_that_hangs_loses_its_file(
    pool: Pool, restaurant: Restaurant, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(intake, "LEASE", timedelta(seconds=0.3))
    monkeypatch.setattr(intake, "RENEWALS", 1)
    document = add(restaurant)

    def hangs(data: bytes, kind: str) -> tuple[Reading, list[int], list[Picture]]:
        time.sleep(0.8)
        assert intake.work(pool, document, reader), "somebody else may take over"
        return reader(data, kind)

    assert intake.work(pool, document, hangs)
    assert len(restaurant.all("SELECT 1 FROM invoices")) == 1


def test_a_file_that_kills_its_worker_stops_after_three_times(pool: Pool, restaurant: Restaurant) -> None:
    document = add(restaurant)
    for _ in range(3):
        assert intake._take(pool, document)  # and then the process dies without a word
        expire(pool, document)
    assert intake._take(pool, document) is None
    assert job(pool, document)["status"] == "failed"


def test_only_failed_files_can_be_tried_again(restaurant: Restaurant) -> None:
    document = add(restaurant)
    with restaurant.tenant() as db, pytest.raises(Conflict):
        intake.retry(db, document)


def test_businesses_never_see_each_other(pool: Pool, new_restaurant: Callable[[], Restaurant]) -> None:
    mine, other = new_restaurant(), new_restaurant()
    invoice = other.add()
    tables = ("suppliers", "products", "product_keys", "prices", "documents", "invoices", "lines", "events")
    with mine.tenant() as db:
        for table in tables:
            assert db.execute(f"SELECT 1 FROM {table} WHERE business_id = %s", [other.id]).fetchall() == []  # type: ignore[arg-type]
        assert db.execute("UPDATE invoices SET number = 'x' WHERE id = %s", [invoice]).rowcount == 0
    with pool.connection() as db:
        for table in tables:
            assert db.execute(f"SELECT 1 FROM {table}").fetchall() == [], "without a business there is nothing to see"  # type: ignore[arg-type]
    with pytest.raises(Exception, match="row-level security"), tenant(pool, mine.id) as db:
        db.execute("INSERT INTO suppliers (business_id, name) VALUES (%s, 'x')", [other.id])


def test_an_edited_migration_is_noticed(pool: Pool) -> None:
    """Databases that already have it would never get the change."""
    assert migrate(pool) == []
    with pool.connection() as db:
        db.execute("UPDATE migrations SET sha256 = 'other' || sha256")
    with pytest.raises(ChangedMigration, match="001_init"):
        migrate(pool)
    with pool.connection() as db:
        db.execute("UPDATE migrations SET sha256 = substr(sha256, 6)")


def test_every_table_with_a_business_is_protected(pool: Pool) -> None:
    """Fails if someone adds a table and forgets the policy."""
    with pool.connection() as db:
        open_tables = {
            row["relname"]
            for row in db.execute(
                """SELECT c.relname FROM pg_class c
                   JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'business_id'
                   WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace
                     AND NOT (c.relrowsecurity AND c.relforcerowsecurity)"""
            )
        }
    # These are needed before the business is known. They hold no prices, invoices or claims.
    assert open_tables == {"members", "sessions", "jobs", "claim_links", "invites"}
    check_role(pool)


def test_pictures_that_cannot_be_opened() -> None:
    with pytest.raises(UnreadableFile):
        open_image(b"\xff\xd8\xff not really")
    with pytest.raises(UnreadableFile):
        read_pdf(b"%PDF-1.7 not really")
