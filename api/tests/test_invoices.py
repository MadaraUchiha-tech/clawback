"""What people rely on: the right claim for every invoice, whatever happens and in whatever order."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from uuid import UUID, uuid4

import pytest
from conftest import Restaurant

from clawback import chores, claims, invoices, queries, suppliers
from clawback.errors import Conflict, Invalid, NotFound
from clawback.invoices import Arrived, InvoiceInput, LineInput

NOW = datetime(2026, 6, 10, 14, 30, tzinfo=UTC)
MIDNIGHT = datetime(2026, 6, 10, tzinfo=UTC)
TOMATOES = ("TOM025", "PLUM TOMATOES 6KG", "4", "11.40")


def status(restaurant: Restaurant, invoice: UUID) -> object:
    return restaurant.one("SELECT status FROM invoices WHERE id = %s", invoice)["status"]


def as_input(restaurant: Restaurant, invoice: UUID, **changes: object) -> InvoiceInput:
    row = restaurant.one("SELECT * FROM invoices WHERE id = %s", invoice)
    lines = restaurant.all("SELECT * FROM lines WHERE invoice_id = %s ORDER BY position", invoice)
    values = {
        "supplier": row["supplier_id"],
        "supplier_name": None,
        "lines": [
            LineInput(x["description"], x["quantity"], x["price"], x["total"], x["id"], x["code"], x["unit"])  # type: ignore[arg-type]
            for x in lines
        ],
        **{key: row[key] for key in ("number", "day", "is_credit", "goods", "tax", "total")},
    }
    return InvoiceInput(**{**values, **changes})  # type: ignore[arg-type]


def problem(restaurant: Restaurant, invoice: UUID, kind: str) -> dict[str, object]:
    return restaurant.one("SELECT * FROM problems WHERE invoice_id = %s AND kind = %s", invoice, kind)


def decide(restaurant: Restaurant, invoice: UUID, kind: str, state: invoices.State) -> None:
    with restaurant.tenant() as db:
        invoices.decide(db, problem(restaurant, invoice, kind)["id"], state, "Asha")  # type: ignore[arg-type]


def count(restaurant: Restaurant, invoice: UUID, received: str) -> None:
    line = restaurant.one("SELECT id FROM lines WHERE invoice_id = %s ORDER BY position LIMIT 1", invoice)["id"]
    with restaurant.tenant() as db:
        invoices.set_received(db, invoice, {line: Arrived(D(received), "missing")}, "Ben")  # type: ignore[dict-item]


def test_counting_boxes_does_not_undo_a_decision_about_the_price(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    rise = restaurant.add("HV-1", ("TOM025", "PLUM TOMATOES 6KG", "4", "12.40"))
    decide(restaurant, rise, "rise", "claimed")
    count(restaurant, rise, "3")
    assert problem(restaurant, rise, "rise")["state"] == "claimed"
    assert restaurant.claim(rise)["amount"] == D("15.40")  # type: ignore[index]

    restaurant.agree("TOM025", "10.40")
    price = restaurant.add("HV-2", ("TOM025", "PLUM TOMATOES 6KG", "5", "11.40"))
    decide(restaurant, price, "price", "dropped")
    count(restaurant, price, "4")
    assert restaurant.claim(price)["amount"] == D("11.40"), "only the missing box"  # type: ignore[index]
    restaurant.agree("TOM025", "10.00")
    with restaurant.tenant() as db:
        invoices.recheck(db, price)
    assert problem(restaurant, price, "price")["state"] == "claimed", "another agreed price is another question"


def test_a_good_invoice_needs_nobody(restaurant: Restaurant) -> None:
    invoice = restaurant.add()
    assert status(restaurant, invoice) == "checked"
    assert restaurant.claim(invoice) is None


def test_an_overcharge_becomes_a_claim_with_a_deadline(restaurant: Restaurant) -> None:
    restaurant.add("HV-1")
    restaurant.agree("TOM025", "11.40")
    invoice = restaurant.add("HV-2", ("TOM025", "PLUM TOMATOES 6KG", "4", "12.90"))
    claim = restaurant.claim(invoice)
    assert claim is not None
    assert claim["amount"] == D("6.00")


@pytest.mark.parametrize(
    ("printed", "ends"),
    [
        (NOW.date(), NOW + timedelta(hours=48)),  # photographed at the door
        (NOW.date() - timedelta(days=9), MIDNIGHT - timedelta(days=8) + timedelta(hours=48)),  # found in a drawer
        (NOW.date() + timedelta(days=30), NOW + timedelta(hours=48)),  # a date that was read or printed wrong
    ],
)
def test_the_time_to_claim_runs_from_the_delivery(restaurant: Restaurant, printed: date, ends: datetime) -> None:
    restaurant.add("HV-1", day=date(2026, 1, 2))
    restaurant.agree("TOM025", "10.40", "2026-01-01")
    invoice = restaurant.add("HV-2", day=printed)
    with restaurant.tenant() as db:
        db.execute("UPDATE invoices SET created_at = %s WHERE id = %s", [NOW, invoice])
        invoices.recheck(db, invoice)
    claim = restaurant.claim(invoice)
    assert claim
    assert claim["deadline"] == ends


def test_a_price_rise_is_only_claimed_if_a_person_says_so(restaurant: Restaurant) -> None:
    restaurant.add("HV-1")
    invoice = restaurant.add("HV-2", ("TOM025", "PLUM TOMATOES 6KG", "4", "12.90"))
    rise = problem(restaurant, invoice, "rise")
    assert (rise["state"], restaurant.claim(invoice)) == ("asking", None)
    with restaurant.tenant() as db:
        invoices.decide(db, rise["id"], "claimed", "Asha")  # type: ignore[arg-type]
    claim = restaurant.claim(invoice)
    assert claim
    assert claim["amount"] == D("6.00")


def test_accepting_a_price_rise_makes_it_the_usual_price(restaurant: Restaurant) -> None:
    restaurant.add("HV-1")
    second = restaurant.add("HV-2", ("TOM025", "PLUM TOMATOES 6KG", "4", "12.90"))
    with restaurant.tenant() as db:
        invoices.decide(db, problem(restaurant, second, "rise")["id"], "dropped", "Asha")  # type: ignore[arg-type]
    third = restaurant.add("HV-3", ("TOM025", "PLUM TOMATOES 6KG", "5", "12.90"), day=date(2026, 12, 20))
    assert restaurant.all("SELECT * FROM problems WHERE invoice_id = ANY(%s)", [second, third]) == []


def test_counting_a_short_delivery(restaurant: Restaurant) -> None:
    invoice = restaurant.add()
    line = restaurant.one("SELECT id FROM lines WHERE invoice_id = %s", invoice)["id"]
    with restaurant.tenant() as db:
        invoices.set_received(db, invoice, {line: Arrived(D(3), "damaged")}, "Asha")  # type: ignore[dict-item]
        invoices.add_proof(db, invoice, line, b"photo", "Asha")  # type: ignore[arg-type]
        assert queries.proof(db, invoice, line) == b"photo"  # type: ignore[arg-type]
    claim = restaurant.claim(invoice)
    assert claim
    assert claim["amount"] == D("11.40")
    with restaurant.tenant() as db:  # it was behind the door after all
        invoices.set_received(db, invoice, {line: Arrived(D(4))}, "Asha")  # type: ignore[dict-item]
        with pytest.raises(NotFound):
            queries.proof(db, invoice, line)  # type: ignore[arg-type]
        with pytest.raises(Invalid):
            invoices.add_proof(db, invoice, line, b"photo", "Asha")  # type: ignore[arg-type]
    assert restaurant.claim(invoice) is None


def test_the_same_paper_photographed_twice_is_not_an_overcharge(restaurant: Restaurant) -> None:
    first = restaurant.add("HV-208841")
    second = restaurant.add("HV-2O8841")  # the camera saw a letter O
    assert restaurant.one("SELECT status, copy_of FROM invoices WHERE id = %s", second) == {
        "status": "copy",
        "copy_of": first,
    }
    assert restaurant.all("SELECT * FROM problems") == []


def test_deleting_an_invoice_brings_its_copy_back(restaurant: Restaurant) -> None:
    first, second = restaurant.add("HV-1"), restaurant.add("HV-1")
    with restaurant.tenant() as db:
        invoices.delete(db, first, "Asha")
    assert status(restaurant, second) == "checked"


def test_without_the_first_invoice_the_second_was_not_billed_twice(restaurant: Restaurant) -> None:
    first, second = restaurant.add("HV-1"), restaurant.add("HV-2")
    decide(restaurant, second, "twice", "claimed")
    assert restaurant.claim(second)
    with restaurant.tenant() as db:
        invoices.delete(db, first, "Asha")
    assert restaurant.claim(second) is None


def test_after_a_correction_the_second_invoice_is_no_longer_the_same(restaurant: Restaurant) -> None:
    first, second = restaurant.add("HV-1"), restaurant.add("HV-2")
    decide(restaurant, second, "twice", "claimed")
    data = as_input(restaurant, first, goods=D("57.00"), total=D("57.00"))
    data.lines[0].quantity, data.lines[0].total = D(5), D("57.00")
    version = restaurant.one("SELECT version FROM invoices WHERE id = %s", first)["version"]
    with restaurant.tenant() as db:
        invoices.correct(db, first, version, data, "Asha")  # type: ignore[arg-type]
    assert restaurant.claim(second) is None


def change_price(restaurant: Restaurant, invoice: UUID, price: str) -> None:
    """A person corrects the price on the first line, and the sums with it."""
    data = as_input(restaurant, invoice)
    [line] = data.lines
    line.price, line.total = D(price), (line.quantity or D(0)) * D(price)
    data.goods = data.total = line.total
    version: int = restaurant.one("SELECT version FROM invoices WHERE id = %s", invoice)["version"]  # type: ignore[assignment]
    with restaurant.tenant() as db:
        invoices.correct(db, invoice, version, data, "Asha")


def test_a_copy_takes_the_place_of_its_original_in_questions(restaurant: Restaurant) -> None:
    first, copy, second = restaurant.add("HV-1"), restaurant.add("HV-1"), restaurant.add("HV-2")
    decide(restaurant, second, "twice", "claimed")
    with restaurant.tenant() as db:
        invoices.delete(db, first, "Asha")
    twice = restaurant.one("SELECT invoice_id, state, detail->>'id' AS other FROM problems WHERE kind = 'twice'")
    assert twice == {"invoice_id": second, "state": "claimed", "other": str(copy)}
    assert restaurant.claim(second)


@pytest.mark.parametrize("settled", [False, True])
def test_the_proof_for_a_sent_claim_cannot_be_deleted(restaurant: Restaurant, settled: bool) -> None:
    first, second = restaurant.add("HV-0001"), restaurant.add("HV-0002")
    decide(restaurant, second, "twice", "claimed")
    claim: UUID = restaurant.claim(second)["id"]  # type: ignore[index, assignment]
    with restaurant.tenant() as db:
        claims.send(db, claim, "https://x.test", "Asha")
        with pytest.raises(Conflict):
            invoices.delete(db, first, "Asha")
    if settled:
        credit(restaurant, "CN-1", "45.60", "for HV-0002")
        with restaurant.tenant() as db, pytest.raises(Conflict):
            invoices.delete(db, first, "Asha")
        return
    with restaurant.tenant() as db:
        claims.close(db, claim, "It was our mistake", "Asha")
        invoices.delete(db, first, "Asha")


def test_the_same_delivery_billed_under_two_numbers(restaurant: Restaurant) -> None:
    first = restaurant.add("HV-1")
    second = restaurant.add("HV-2")
    twice = problem(restaurant, second, "twice")
    assert (twice["state"], twice["amount"]) == ("asking", D("45.60"))
    assert twice["detail"]["id"] == str(first)  # type: ignore[index]
    with restaurant.tenant() as db:
        invoices.recheck(db, first)
    assert restaurant.all("SELECT * FROM problems WHERE invoice_id = %s", first) == [], (
        "only one of the two is questioned"
    )


def test_a_double_billing_is_claimed_as_a_whole_and_not_on_top_of_the_rest(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    restaurant.agree("TOM025", "10.40")
    restaurant.add("HV-1")
    second = restaurant.add("HV-2")
    with restaurant.tenant() as db:
        invoices.decide(db, problem(restaurant, second, "twice")["id"], "claimed", "Asha")  # type: ignore[arg-type]
    claim = restaurant.claim(second)
    assert claim
    assert claim["amount"] == D("45.60")


def test_different_goods_on_the_next_day_are_fine(restaurant: Restaurant) -> None:
    restaurant.add("HV-1")
    second = restaurant.add("HV-2", ("LEM113", "LEMONS", "4", "11.40"))
    assert restaurant.all("SELECT * FROM problems WHERE invoice_id = %s", second) == []


def test_doubts_wait_for_a_person(restaurant: Restaurant) -> None:
    invoice = restaurant.add("HV-1", doubts=["no date was found"], day=None)
    assert status(restaurant, invoice) == "review"
    assert restaurant.all("SELECT * FROM products") == [], "nothing is learned from numbers that nobody confirmed"
    with restaurant.tenant() as db:
        invoices.correct(db, invoice, 1, as_input(restaurant, invoice, day=date(2026, 12, 14)), "Asha")
    assert status(restaurant, invoice) == "checked"


def test_an_unknown_supplier_waits_for_a_person(restaurant: Restaurant) -> None:
    invoice = restaurant.add("F-1", supplier="Fresco Imports")
    assert restaurant.one("SELECT doubts FROM invoices WHERE id = %s", invoice)["doubts"] == [invoices.NEW_SUPPLIER]
    data = as_input(restaurant, invoice, supplier=None, supplier_name="Fresco Imports")
    with restaurant.tenant() as db:
        invoices.correct(db, invoice, 1, data, "Asha")
    assert (
        status(restaurant, restaurant.add("F-2", ("X100", "PESTO", "1", "4"), supplier="FRESC0 lMPORTS")) == "checked"
    )


def test_after_a_person_confirmed_them_wrong_sums_are_the_suppliers_mistake(restaurant: Restaurant) -> None:
    invoice = restaurant.add("HV-1", goods=D("55.60"), total=D("55.60"), doubts=["the lines add up to 45.60"])
    with restaurant.tenant() as db:
        invoices.correct(db, invoice, 1, as_input(restaurant, invoice), "Asha")
    claim = restaurant.claim(invoice)
    assert claim
    assert claim["amount"] == D("10.00")


def test_two_people_cannot_overwrite_each_other(restaurant: Restaurant) -> None:
    invoice = restaurant.add("HV-1", doubts=["?"])
    data = as_input(restaurant, invoice)
    with restaurant.tenant() as db:
        invoices.correct(db, invoice, 1, data, "Asha")
    with restaurant.tenant() as db, pytest.raises(Conflict):
        invoices.correct(db, invoice, 1, data, "Ben")


def test_a_correction_keeps_the_delivery_count_only_while_it_makes_sense(restaurant: Restaurant) -> None:
    invoice = restaurant.add("HV-1")
    line = restaurant.one("SELECT id FROM lines WHERE invoice_id = %s", invoice)["id"]
    data = as_input(restaurant, invoice)
    data.lines[0].quantity, data.lines[0].total = D(5), D("57.00")
    with restaurant.tenant() as db:
        invoices.correct(db, invoice, 2, data, "Asha")
    assert restaurant.one("SELECT received FROM lines WHERE id = %s", line)["received"] is None


def test_a_line_of_another_invoice_is_refused(restaurant: Restaurant) -> None:
    one, other = restaurant.add("HV-1"), restaurant.add("HV-2", ("LEM113", "LEMONS", "1", "2"))
    with restaurant.tenant() as db, pytest.raises(NotFound):
        invoices.correct(db, one, 2, as_input(restaurant, one, lines=as_input(restaurant, other).lines), "Asha")
    with restaurant.tenant() as db, pytest.raises(Invalid):
        invoices.correct(db, one, 2, as_input(restaurant, one, lines=[]), "Asha")


def test_similar_products_are_confirmed_once(restaurant: Restaurant) -> None:
    restaurant.add("HV-1", ("", "OLIVE OIL EXTRA VIRGIN 5LTR", "2", "38"))
    second = restaurant.add("HV-2", ("", "OLIVE OIL EXTR VIRGIN 5LTR", "1", "38"))
    assert (
        "OLIVE OIL EXTRA VIRGIN 5LTR"
        in restaurant.one("SELECT doubts FROM lines WHERE invoice_id = %s", second)["doubts"][0]
    )  # type: ignore[index]
    data = as_input(restaurant, second)
    with restaurant.tenant() as db:
        invoices.correct(db, second, 1, data, "Asha")
    assert status(restaurant, restaurant.add("HV-3", ("", "OLIVE OIL EXTR VIRGIN 5LTR", "3", "38"))) == "checked"
    assert len(restaurant.all("SELECT * FROM products")) == 1


def test_a_sent_claim_locks_its_invoice(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    restaurant.agree("TOM025", "10.40")
    invoice = restaurant.add("HV-1", ("TOM025", "PLUM TOMATOES 6KG", "2", "11.40"))
    claim = restaurant.claim(invoice)
    assert claim
    with restaurant.tenant() as db:
        subject, text = claims.send(db, claim["id"], "https://x.test", "Asha")  # type: ignore[arg-type]
    assert "GBP 2.00" in subject
    assert "charged at 11.40 per box, agreed at 10.40 since 1 January 2026 (GBP 2.00)" in text
    assert "https://x.test/c/" in text
    line = restaurant.one("SELECT id FROM lines WHERE invoice_id = %s", invoice)["id"]
    for change in (
        lambda db: invoices.set_received(db, invoice, {line: Arrived(D(0))}, "Ben"),  # type: ignore[dict-item]
        lambda db: invoices.delete(db, invoice, "Ben"),
        lambda db: invoices.correct(db, invoice, 2, as_input(restaurant, invoice), "Ben"),
        lambda db: claims.send(db, claim["id"], "https://x.test", "Ben"),  # type: ignore[arg-type]
    ):
        with restaurant.tenant() as db, pytest.raises(Conflict):
            change(db)
    assert restaurant.claim(invoice)["amount"] == D("2.00")  # type: ignore[index]


def sent_claims(restaurant: Restaurant, *amounts: str) -> list[tuple[UUID, UUID]]:
    """Claims for these amounts, on invoices HV-5001, HV-5002 and so on."""
    restaurant.add("HV-0")
    restaurant.agree("TOM025", "10.40")
    made = []
    for n, amount in enumerate(amounts, 1):
        price = str(D("10.40") + D(amount) / n)
        invoice = restaurant.add(f"HV-500{n}", ("TOM025", "PLUM TOMATOES 6KG", str(n), price))
        claim = restaurant.claim(invoice)
        assert claim
        assert claim["amount"] == D(amount)
        with restaurant.tenant() as db:
            claims.send(db, claim["id"], "https://x.test", "Asha")  # type: ignore[arg-type]
        made.append((claim["id"], invoice))
    return made  # type: ignore[return-value]


def credit(restaurant: Restaurant, number: str, amount: str, text: str) -> UUID:
    return restaurant.add(number, ("", "CREDIT", "1", amount), is_credit=True, text=text)


def claim_status(restaurant: Restaurant, claim: UUID) -> object:
    return restaurant.one("SELECT status FROM claims WHERE id = %s", claim)["status"]


def test_a_credit_note_settles_the_claim_it_names(restaurant: Restaurant) -> None:
    (first, _), (second, _) = sent_claims(restaurant, "3.00", "3.00")
    credit(restaurant, "CN-1", "3.00", "Credit against invoice HV-5002")
    assert (claim_status(restaurant, first), claim_status(restaurant, second)) == ("sent", "settled")


def test_one_credit_note_for_several_claims(restaurant: Restaurant) -> None:
    (first, _), (second, _) = sent_claims(restaurant, "3.00", "4.00")
    credit(restaurant, "CN-1", "7.00", "HV-5001 HV-5002")
    assert (claim_status(restaurant, first), claim_status(restaurant, second)) == ("settled", "settled")


def test_a_credit_for_too_little_leaves_the_rest_open(restaurant: Restaurant) -> None:
    [(claim, _)] = sent_claims(restaurant, "3.00")
    credit(restaurant, "CN-1", "2.00", "HV-5001")
    assert claim_status(restaurant, claim) == "sent"
    credit(restaurant, "CN-2", "1.00", "HV-5001")
    assert claim_status(restaurant, claim) == "settled"


def test_an_unclear_credit_waits_for_a_person(restaurant: Restaurant) -> None:
    (first, _), (second, _) = sent_claims(restaurant, "3.00", "3.00")
    note = credit(restaurant, "CN-1", "3.00", "thank you")
    assert restaurant.all("SELECT * FROM credits") == []
    with restaurant.tenant() as db:
        claims.assign(db, note, second, "Asha")
    assert (claim_status(restaurant, first), claim_status(restaurant, second)) == ("sent", "settled")
    with restaurant.tenant() as db, pytest.raises(Conflict):
        claims.assign(db, note, first, "Asha")


def test_a_credit_note_from_the_driver(restaurant: Restaurant) -> None:
    """It comes before the claim is sent, or even before anybody has counted the boxes."""
    restaurant.add("HV-0")
    restaurant.agree("TOM025", "10.40")
    invoice = restaurant.add("HV-5001", ("TOM025", "PLUM TOMATOES 6KG", "4", "11.40"))
    note = credit(restaurant, "CN-1", "11.40", "Short delivery, invoice HV-5001")
    claim: UUID = restaurant.claim(invoice)["id"]  # type: ignore[index, assignment]
    assert claim_status(restaurant, claim) == "settled", "4.00 for the price is less than what came back"

    count(restaurant, invoice, "3")  # 11.40 for the box and 3.00 for the price of the others
    assert (restaurant.claim(invoice)["amount"], claim_status(restaurant, claim)) == (D("14.40"), "open")  # type: ignore[index]
    assert restaurant.one("SELECT sum(amount) AS used FROM credits WHERE note_id = %s", note)["used"] == D("11.40")
    with restaurant.tenant() as db:
        assert queries.inbox(db)["totals"]["to_send"] == D("3.00")
    with restaurant.tenant() as db:
        subject, text = claims.send(db, claim, "https://x.test", "Asha")
    assert "GBP 3.00" in subject
    assert "You have already credited GBP 11.40. Please send us a credit note for the other GBP 3.00" in text


def test_an_agreed_price_also_counts_for_a_claim_that_was_settled_at_the_door(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    invoice = restaurant.add("HV-5001", ("TOM025", "PLUM TOMATOES 6KG", "4", "11.40"))
    credit(restaurant, "CN-1", "11.40", "Short delivery, invoice HV-5001")
    count(restaurant, invoice, "3")
    assert restaurant.claim(invoice)["status"] == "settled"  # type: ignore[index]
    product: UUID = restaurant.one("SELECT product_id FROM lines WHERE invoice_id = %s", invoice)["product_id"]  # type: ignore[assignment]
    with restaurant.tenant() as db:
        suppliers.agree(db, product, D("10.40"), date(2026, 1, 1), "Asha")
    claim = restaurant.claim(invoice)
    assert claim
    assert (claim["amount"], claim["status"]) == (D("14.40"), "open")


def test_one_credit_note_for_a_sent_claim_and_an_open_one(restaurant: Restaurant) -> None:
    """When the open claim changes, the credit of the other one stays where it is."""
    [(sent, _)] = sent_claims(restaurant, "3.00")
    other = restaurant.add("HV-6001", ("TOM025", "PLUM TOMATOES 6KG", "2", "12.40"))
    credit(restaurant, "CN-1", "7.00", "HV-5001 HV-6001")
    change_price(restaurant, other, "11.40")
    given = {row["claim_id"]: row["amount"] for row in restaurant.all("SELECT claim_id, amount FROM credits")}
    assert given == {sent: D("3.00"), restaurant.claim(other)["id"]: D("2.00")}  # type: ignore[index]
    assert claim_status(restaurant, sent) == "settled"
    change_price(restaurant, other, "12.40")
    assert restaurant.claim(other)["status"] == "settled", "the note still has enough for all of it"  # type: ignore[index]


def test_a_credit_note_for_an_invoice_that_comes_later(restaurant: Restaurant) -> None:
    [(sent, _)] = sent_claims(restaurant, "3.00")
    credit(restaurant, "CN-1", "5.00", "HV-5001 HV-6001")
    other = restaurant.add("HV-6001", ("TOM025", "PLUM TOMATOES 6KG", "4", "11.40"))
    assert (claim_status(restaurant, sent), restaurant.claim(other)["amount"]) == ("settled", D("4.00"))  # type: ignore[index]
    with restaurant.tenant() as db:
        assert queries.inbox(db)["totals"]["to_send"] == D("2.00"), "the note had 2.00 left"


def test_a_credit_note_that_was_there_first(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    credit(restaurant, "CN-1", "11.40", "Short delivery, invoice HV-5001")
    invoice = restaurant.add("HV-5001", ("TOM025", "PLUM TOMATOES 6KG", "4", "11.40"))
    assert restaurant.claim(invoice) is None
    count(restaurant, invoice, "3")
    assert restaurant.claim(invoice)["status"] == "settled"  # type: ignore[index]


def test_the_right_amount_alone_does_not_settle_a_claim_that_was_never_sent(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    restaurant.agree("TOM025", "10.40")
    credit(restaurant, "CN-1", "4.00", "thank you")
    invoice = restaurant.add("HV-5001", ("TOM025", "PLUM TOMATOES 6KG", "4", "11.40"))
    credit(restaurant, "CN-2", "4.00", "thank you")
    assert restaurant.claim(invoice)["status"] == "open"  # type: ignore[index]


def test_a_link_that_ran_out_is_replaced_by_the_next_reminder(restaurant: Restaurant) -> None:
    [(claim, _)] = sent_claims(restaurant, "3.00")
    with restaurant.tenant() as db:
        db.execute("UPDATE claim_links SET expires_at = now() - interval '1 day' WHERE claim_id = %s", [claim])
    chores.tidy(restaurant.pool)
    with restaurant.tenant() as db:
        _, text = claims.chase(db, claim, "https://x.test", "Asha")
    assert claims.open_link(restaurant.pool, text.split("/c/")[1].split()[0]) == (restaurant.id, claim)


def test_the_same_credit_note_twice_counts_once(restaurant: Restaurant) -> None:
    [(claim, _)] = sent_claims(restaurant, "6.00")
    credit(restaurant, "CN-1", "3.00", "HV-5001")
    credit(restaurant, "CN-1", "3.00", "HV-5001")
    assert restaurant.one("SELECT sum(amount) AS paid FROM credits")["paid"] == D("3.00")
    assert claim_status(restaurant, claim) == "sent"


def test_many_photos_of_one_invoice_at_the_same_moment(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    restaurant.agree("TOM025", "10.40")
    with ThreadPoolExecutor(8) as threads:
        list(threads.map(lambda _: restaurant.add("HV-7", ("TOM025", "PLUM TOMATOES 6KG", "7", "11.40")), range(8)))
    states = [row["status"] for row in restaurant.all("SELECT status FROM invoices WHERE number = 'HV-7'")]
    assert sorted(states) == ["checked"] + ["copy"] * 7  # type: ignore[type-var]
    assert len(restaurant.all("SELECT * FROM claims")) == 1


def test_new_products_on_simultaneous_invoices_are_created_once(restaurant: Restaurant) -> None:
    with ThreadPoolExecutor(6) as threads:
        list(threads.map(lambda n: restaurant.add(f"N-{n}", ("NEW777", "NEW THING", str(n + 1), "2")), range(6)))
    assert len(restaurant.all("SELECT * FROM products")) == 1


def test_a_claim_is_sent_once_even_if_two_people_press_the_button(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    restaurant.agree("TOM025", "10.40")
    claim = restaurant.claim(restaurant.add("HV-1", ("TOM025", "PLUM TOMATOES 6KG", "2", "11.40")))
    assert claim

    def send(_: int) -> bool:
        try:
            with restaurant.tenant() as db:
                claims.send(db, claim["id"], "https://x.test", "Asha")  # type: ignore[arg-type]
        except Conflict:
            return False
        return True

    with ThreadPoolExecutor(6) as threads:
        assert sorted(threads.map(send, range(6))) == [False] * 5 + [True]


def test_a_letter_that_never_left_can_be_taken_back(restaurant: Restaurant) -> None:
    restaurant.add("HV-0")
    restaurant.agree("TOM025", "10.40")
    claim = restaurant.claim(restaurant.add("HV-1"))
    assert claim
    identity: UUID = claim["id"]  # type: ignore[assignment]
    with restaurant.tenant() as db:
        _, text = claims.send(db, identity, "https://x.test", "Asha")
        claims.take_back(db, identity, "Asha")
    with pytest.raises(NotFound):
        claims.open_link(restaurant.pool, text.split("/c/")[1].split()[0])
    with restaurant.tenant() as db:
        claims.send(db, identity, "https://x.test", "Asha")
        claims.opened(db, identity)
        with pytest.raises(Conflict):
            claims.take_back(db, identity, "Asha")


def test_a_decision_about_something_that_is_gone(restaurant: Restaurant) -> None:
    with restaurant.tenant() as db, pytest.raises(NotFound):
        invoices.decide(db, uuid4(), "claimed", "Asha")
