"""The API as a browser uses it, and as someone who shouldn't."""

import re
import secrets
from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal as D
from typing import Any
from uuid import UUID, uuid4

import pytest
from conftest import Restaurant
from fastapi.testclient import TestClient

from clawback import intake
from clawback.config import Settings
from clawback.db import Pool, open_pool
from clawback.demo import FOLDER
from clawback.intake import Picture
from clawback.reading.invoice import Line, Reading
from clawback.web.app import create_app

ORIGIN = "https://clawback.test"
JPEG = b"\xff\xd8\xff"


@pytest.fixture(scope="module")
def app(pool: Pool) -> Any:
    return create_app(Settings("", origin=ORIGIN, trust_proxy=True, max_upload=100_000), pool)


@pytest.fixture
def new_client(app: Any) -> Iterator[Callable[[], TestClient]]:
    def make() -> TestClient:
        headers = {"origin": ORIGIN, "x-real-ip": secrets.token_hex(8)}
        return TestClient(app, base_url=ORIGIN, headers=headers)

    return make


Person = tuple[TestClient, Restaurant]


@pytest.fixture
def new_owner(new_client: Callable[[], TestClient], pool: Pool) -> Callable[[], Person]:
    def make() -> Person:
        client = new_client()
        email = f"{secrets.token_hex(6)}@example.com"
        data = {"email": email, "password": "correct horse", "name": "Asha", "business": "The Copper Pan"}
        assert client.post("/api/register", json=data).status_code == 204
        supplier = client.post("/api/suppliers", json={"name": "Harbour & Vale"}).json()["id"]
        with pool.connection() as db:
            row = db.execute(
                "SELECT m.business_id FROM members m JOIN users u ON u.id = m.user_id WHERE u.email = %s", [email]
            ).fetchone()
        assert row
        return client, Restaurant(pool, row["business_id"], UUID(supplier))

    return make


@pytest.fixture
def owner(new_owner: Callable[[], Person]) -> Person:
    return new_owner()


def overcharge(place: Restaurant) -> UUID:
    place.add("HV-1000")
    place.agree("TOM025", "10.40")
    return place.add("HV-1001", ("TOM025", "PLUM TOMATOES 6KG", "2", "11.40"))


def test_registering_signing_out_and_in(new_client: Callable[[], TestClient]) -> None:
    client, email = new_client(), f"{secrets.token_hex(6)}@example.com"
    data = {"email": email, "password": "correct horse", "name": "Asha", "business": "The Copper Pan"}
    response = client.post("/api/register", json=data)
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-clawback=")
    assert {"HttpOnly", "Secure", "SameSite=lax", "Path=/"} <= set(cookie.split("; "))
    assert client.get("/api/me").json()["business"] == "The Copper Pan"
    assert client.post("/api/register", json=data).status_code == 409
    token = client.cookies["__Host-clawback"]
    client.delete("/api/session")
    assert client.get("/api/me").status_code == 401
    client.cookies.set("__Host-clawback", token, domain="clawback.test")
    assert client.get("/api/me").status_code == 401, "an old cookie is worthless after signing out"
    wrong = client.post("/api/session", json={"email": email, "password": "wrong"})
    unknown = client.post("/api/session", json={"email": "nobody@example.com", "password": "wrong"})
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())
    assert client.post("/api/session", json={"email": email.upper(), "password": "correct horse"}).status_code == 204


def test_guessing_passwords_is_slowed_down(new_client: Callable[[], TestClient]) -> None:
    email = f"{secrets.token_hex(6)}@example.com"
    codes = [new_client().post("/api/session", json={"email": email, "password": "x"}).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429], "even from different addresses"


def test_nothing_works_without_signing_in(app: Any, new_client: Callable[[], TestClient]) -> None:
    """Goes through every address the API has, so a new one can't be forgotten."""
    public = {"/api/register", "/api/session", "/api/health", "/api/site", "/api/demo", "/api/password"}
    client, checked = new_client(), 0
    for path, methods in app.openapi()["paths"].items():
        if path in public or path.startswith(("/api/shared/", "/api/invites/{", "/api/password/{")):
            continue
        for method in methods:
            address = re.sub(r"\{\w+\}", str(uuid4()), path.replace("{number}", "0"))
            assert client.request(method, address).status_code == 401, (method, path)
            checked += 1
    assert checked > 20


def test_another_business_gets_nothing(new_owner: Callable[[], Person]) -> None:
    (mine, place), (stranger, _) = new_owner(), new_owner()
    invoice = overcharge(place)
    full = mine.get(f"/api/invoices/{invoice}").json()
    claim, product, document = full["claim"]["id"], full["lines"][0]["product_id"], full["document_id"]
    line = full["lines"][0]["id"]
    tries: list[tuple[str, str, Any]] = [
        ("GET", f"/api/invoices/{invoice}", None),
        ("DELETE", f"/api/invoices/{invoice}", None),
        ("POST", f"/api/invoices/{invoice}/count", {"counts": [{"line_id": line, "received": "0"}]}),
        ("GET", f"/api/documents/{document}", None),
        ("GET", f"/api/documents/{document}/pages/0", None),
        ("GET", f"/api/claims/{claim}/letter", None),
        ("POST", f"/api/claims/{claim}/send", None),
        ("POST", f"/api/claims/{claim}/close", {"reason": "x"}),
        ("GET", f"/api/suppliers/{place.supplier}", None),
        ("POST", f"/api/suppliers/{place.supplier}/prices", {"text": "a,b,c,1", "starts": "2026-01-01"}),
        ("GET", f"/api/products/{product}", None),
        ("POST", f"/api/products/{product}/price", {"price": "1", "starts": "2026-01-01"}),
        ("POST", f"/api/problems/{full['problems'][0]['id']}", {"state": "dropped"}),
    ]
    for method, address, body in tries:
        assert stranger.request(method, address, json=body).status_code == 404, address
    assert stranger.get("/api/invoices").json() == []
    assert mine.get(f"/api/invoices/{invoice}").json() == full, "and nothing changed"


def test_staff_can_check_deliveries_but_not_handle_money(owner: Person, new_client: Callable[[], TestClient]) -> None:
    boss, place = owner
    invoice = overcharge(place)
    link = boss.post("/api/invites", json={"role": "staff"}).json()["link"]
    token = link.removeprefix(f"{ORIGIN}/join/")
    staff = new_client()
    assert staff.get(f"/api/invites/{token}").json() == {"business": "The Copper Pan"}
    person = {"email": f"{secrets.token_hex(6)}@example.com", "password": "correct horse", "name": "Ben"}
    assert staff.post(f"/api/invites/{token}", json=person).status_code == 204
    again = {**person, "email": f"{secrets.token_hex(6)}@example.com"}
    assert new_client().post(f"/api/invites/{token}", json=again).status_code == 404, "an invitation works once"
    full = staff.get(f"/api/invoices/{invoice}").json()
    line, product = full["lines"][0]["id"], full["lines"][0]["product_id"]
    counted = staff.post(f"/api/invoices/{invoice}/count", json={"counts": [{"line_id": line, "received": "1"}]})
    assert counted.json()["claim"]["amount"] == "12.40"
    assert staff.post(f"/api/claims/{full['claim']['id']}/send").status_code == 403
    assert staff.post(f"/api/products/{product}/price", json={"price": "99", "starts": "2026-01-01"}).status_code == 403
    assert staff.delete(f"/api/invoices/{invoice}").status_code == 403
    assert staff.post("/api/invites", json={"role": "owner"}).status_code == 403


def test_other_websites_cannot_act_for_a_person(owner: Person) -> None:
    client, _ = owner
    for headers in ({"origin": "https://evil.test"}, {"origin": "null"}):
        assert client.post("/api/suppliers", json={"name": "X"}, headers=headers).status_code == 403
    del client.headers["origin"]
    assert (
        client.post("/api/suppliers", json={"name": "X"}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    )


def test_from_overcharge_to_money_back(owner: Person, new_client: Callable[[], TestClient]) -> None:
    client, place = owner
    invoice = overcharge(place)
    inbox = client.get("/api/inbox").json()
    assert [claim["amount"] for claim in inbox["to_send"]] == ["2.00"]
    claim = inbox["to_send"][0]["id"]
    change = {"name": "Harbour & Vale", "email": "credit@hv.example.com", "claim_hours": 24}
    assert client.put(f"/api/suppliers/{place.supplier}", json=change).status_code == 200

    draft = client.get(f"/api/claims/{claim}/letter").json()
    assert "/c/" not in draft["text"]
    letter = client.post(f"/api/claims/{claim}/send").json()
    assert letter["to"] == "credit@hv.example.com"
    assert client.post(f"/api/claims/{claim}/send").status_code == 409

    token = letter["text"].split(f"{ORIGIN}/c/")[1].split()[0]
    assert client.get(f"/api/shared/{token}").json()["is_yours"]
    assert client.post(f"/api/shared/{token}/answer", json={"answer": "accepted"}).status_code == 403
    assert client.get("/api/claims").json()[0]["opened_at"] is None, "a look at one's own claim doesn't count"
    supplier = new_client()  # not signed in
    shown = supplier.get(f"/api/shared/{token}").json()
    assert (shown["business"], shown["amount"], len(shown["problems"])) == ("The Copper Pan", "2.00", 1)
    answered = supplier.post(
        f"/api/shared/{token}/answer", json={"answer": "accepted", "text": "Sorry! Credit on Friday."}
    )
    assert answered.json()["answer"] == "accepted"
    assert supplier.get(f"/api/shared/{token}x").status_code == 404

    waiting = client.get("/api/inbox").json()["waiting"][0]
    assert (waiting["answer_text"], waiting["needs_push"]) == ("Sorry! Credit on Friday.", False)
    place.add("CN-7", ("", "CREDIT", "1", "2.00"), is_credit=True, text="Credit for invoice HV-1001")
    inbox = client.get("/api/inbox").json()
    assert (inbox["waiting"], D(inbox["totals"]["recovered"]), D(inbox["totals"]["waiting"])) == ([], D(2), D(0))
    done = client.get(f"/api/invoices/{invoice}").json()
    assert (done["claim"]["status"], done["credits"][0]["note_number"]) == ("settled", "CN-7")
    assert [event["kind"] for event in done["events"]] == ["added", "sent", "opened", "accepted"]
    assert supplier.post(f"/api/shared/{token}/answer", json={"answer": "disputed"}).status_code == 409


def test_chasing_and_giving_up(owner: Person) -> None:
    client, place = owner
    overcharge(place)
    claim = client.get("/api/claims").json()[0]["id"]
    assert client.post(f"/api/claims/{claim}/chase").status_code == 409, "it was never sent"
    client.post(f"/api/claims/{claim}/send")
    with place.tenant() as db:
        db.execute("UPDATE claims SET sent_at = now() - interval '9 days' WHERE id = %s", [claim])
    assert client.get("/api/inbox").json()["waiting"][0]["needs_push"]
    assert "still waiting for GBP 2.00" in client.post(f"/api/claims/{claim}/chase").json()["text"]
    assert not client.get("/api/inbox").json()["waiting"][0]["needs_push"]
    assert client.post(f"/api/claims/{claim}/close", json={"reason": "Not worth it"}).status_code == 204
    assert client.get("/api/claims?status=closed").json()[0]["closed_reason"] == "Not worth it"


def test_uploading(owner: Person, pool: Pool) -> None:
    client, _ = owner

    def reader(data: bytes, kind: str) -> tuple[Reading, list[int], list[Picture]]:
        line = Line("TOMATOES", "TOM025", D(1), "BX", D(5), None, D(5), (0, 0, 9, 0, 9, 9, 0, 9), [])
        reading = Reading("Harbour & Vale", "HV-9", date(2026, 12, 14), lines=[line], goods=D(5), total=D(5))
        return reading, [0], [Picture(10, 20, JPEG)]

    first = client.post("/api/documents", files={"file": ("x.html", JPEG + b"photo", "text/html")})
    assert first.status_code == 202
    document = first.json()["document"]
    assert (document["status"], first.json()["new"]) == ("waiting", True)
    assert client.get("/api/inbox").json()["reading"][0]["id"] == document["id"]
    assert client.post(f"/api/documents/{document['id']}/read").json()["status"] == "waiting", "a worker does it"
    again = client.post("/api/documents", files={"file": ("y.jpg", JPEG + b"photo")}).json()
    assert (again["document"]["id"], again["new"]) == (document["id"], False)
    intake.work(pool, UUID(document["id"]), reader)
    done = client.get(f"/api/documents/{document['id']}").json()
    assert (done["status"], done["invoice_status"]) == ("done", "checked")
    picture = client.get(f"/api/documents/{document['id']}/pages/0")
    assert (picture.content, picture.headers["content-type"]) == (JPEG, "image/jpeg"), "never the uploaded file"
    assert picture.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/api/documents/{document['id']}/pages/1").status_code == 404
    assert client.post("/api/documents", files={"file": ("x.jpg", b"<script>")}).status_code == 422
    assert client.post("/api/documents", files={"file": ("x.jpg", JPEG + b"0" * 100_001)}).status_code == 422
    assert client.post("/api/documents", files={"file": ("x.jpg", JPEG + b"0" * 200_000)}).status_code == 413


def test_correcting_over_http(owner: Person) -> None:
    client, place = owner
    invoice = place.add("HV-1", doubts=["no date was found"], day=None)
    full = client.get(f"/api/invoices/{invoice}").json()
    line = {key: full["lines"][0][key] for key in ("id", "code", "description", "unit", "quantity", "price", "total")}
    body = {"version": 1, "supplier_id": full["supplier_id"], "number": "HV-1", "day": "2026-12-14", "goods": "45.60",
            "tax": "0", "total": "45.60", "lines": [line]}  # fmt: skip
    assert client.put(f"/api/invoices/{invoice}", json={**body, "lines": []}).status_code == 422
    assert client.put(f"/api/invoices/{invoice}", json={**body, "total": "NaN"}).status_code == 422
    assert client.put(f"/api/invoices/{invoice}", json={**body, "supplier_id": str(uuid4())}).status_code == 404
    assert client.put(f"/api/invoices/{invoice}", json=body).json()["status"] == "checked"
    assert client.put(f"/api/invoices/{invoice}", json=body).status_code == 409, "the version is old now"


def test_proof_for_the_supplier(owner: Person, new_client: Callable[[], TestClient]) -> None:
    client, place = owner
    invoice = place.add("HV-1")
    line = client.get(f"/api/invoices/{invoice}").json()["lines"][0]["id"]
    address = f"/api/invoices/{invoice}/lines/{line}/photo"
    picture = {"file": ("x.jpg", (FOLDER / "cn-4502.jpg").read_bytes())}
    assert client.post(address, files=picture).status_code == 422, "nothing is missing yet"
    short = {"counts": [{"line_id": line, "received": "3", "shortage": "damaged"}]}
    claim = client.post(f"/api/invoices/{invoice}/count", json=short).json()["claim"]["id"]
    assert client.post(address, files={"file": ("x.jpg", b"not a picture")}).status_code == 422
    assert client.post(address, files=picture).json()["lines"][0]["has_photo"]
    text = client.post(f"/api/claims/{claim}/send").json()["text"]
    assert "billed for 4 boxes, but 1 was damaged" in text
    assert client.post(address, files=picture).status_code == 409, "the claim has been sent"

    token = text.split("/c/")[1].split()[0]
    supplier = new_client()
    [problem] = supplier.get(f"/api/shared/{token}").json()["problems"]
    shown = supplier.get(f"/api/shared/{token}/photos/{problem['photo']}")
    assert shown.content[:3] == JPEG
    assert supplier.get(f"/api/shared/{token}/photos/{uuid4()}").status_code == 404
    assert supplier.get(address).status_code == 401


def invited(boss: TestClient, role: str = "staff") -> str:
    """The address where an invitation is accepted."""
    return str(boss.post("/api/invites", json={"role": role}).json()["link"]).replace("/join/", "/api/invites/")


def joining(name: str) -> dict[str, str]:
    return {"email": f"{secrets.token_hex(6)}@example.com", "password": "correct horse", "name": name}


def test_a_removed_owner_cannot_come_back(owner: Person, new_client: Callable[[], TestClient]) -> None:
    boss, _ = owner
    other = new_client()
    assert other.post(invited(boss, "owner"), json=joining("Mo")).status_code == 204
    spare, mine = invited(other, "owner"), invited(boss)
    [user] = [one["id"] for one in boss.get("/api/team").json() if one["name"] == "Mo"]
    assert boss.delete(f"/api/team/{user}").status_code == 204
    assert new_client().post(spare, json=joining("Mo again")).status_code == 404
    assert new_client().post(mine, json=joining("Ben")).status_code == 204, "the others' invitations still work"


def test_invitations_can_be_cancelled(new_owner: Callable[[], Person], new_client: Callable[[], TestClient]) -> None:
    (boss, _), (stranger, _) = new_owner(), new_owner()
    link = invited(boss)
    [invitation] = boss.get("/api/invites").json()
    assert (invitation["role"], invitation["created_by"]) == ("staff", "Asha")
    assert stranger.get("/api/invites").json() == []
    assert stranger.delete(f"/api/invites/{invitation['id']}").status_code == 404
    assert boss.delete(f"/api/invites/{invitation['id']}").status_code == 204
    assert (new_client().post(link, json=joining("Ben")).status_code, boss.get("/api/invites").json()) == (404, [])


def test_characters_that_cannot_be_saved(owner: Person) -> None:
    client, _ = owner
    assert client.post("/api/suppliers", json={"name": "Har\u0000bour"}).status_code == 422
    assert client.get("/api/invoices", params={"search": "\0"}).status_code == 422


def test_a_team_member_who_leaves(owner: Person, new_client: Callable[[], TestClient]) -> None:
    boss, _ = owner
    staff, person = new_client(), joining("Ben")
    staff.post(invited(boss), json=person)
    team = {one["name"]: one for one in boss.get("/api/team").json()}
    assert (team["Asha"]["is_you"], team["Ben"]["role"]) == (True, "staff")
    assert staff.delete(f"/api/team/{team['Asha']['id']}").status_code == 403
    assert boss.delete(f"/api/team/{team['Asha']['id']}").status_code == 422
    assert boss.delete(f"/api/team/{team['Ben']['id']}").status_code == 204
    assert staff.get("/api/inbox").status_code == 401
    assert staff.post("/api/session", json={"email": person["email"], "password": "correct horse"}).status_code == 401
    assert staff.post(invited(boss), json=person).status_code == 204, "and can come back when the season starts"


def test_searching_and_paging(owner: Person) -> None:
    client, place = owner
    for n in range(5):
        place.add(f"HV-{n}", (f"C{n}00", f"100% THING {n}", "1", str(n + 1)))
    seen: list[str] = []
    while page := client.get("/api/invoices", params={"size": 2, **({"before": seen[-1]} if seen else {})}).json():
        seen += [card["id"] for card in page]
    assert len(seen) == len(set(seen)) == 5
    assert [card["number"] for card in client.get("/api/invoices?search=thing 3").json()] == ["HV-3"]
    assert len(client.get("/api/invoices", params={"search": "100%"}).json()) == 5
    assert client.get("/api/invoices", params={"search": "100_"}).json() == [], "% and _ are ordinary characters"
    assert client.get("/api/invoices?size=1000").status_code == 422


def test_products_show_what_was_charged_over_time(owner: Person) -> None:
    client, place = owner
    overcharge(place)
    supplier = client.get(f"/api/suppliers/{place.supplier}").json()
    assert (supplier["invoices"], supplier["to_send"], D(supplier["claimed"])) == (2, "2.00", 0)
    [row] = supplier["products"]
    assert (row["known_price"], row["agreed"], row["times"]) == ("10.4000", True, 2)
    product = client.get(f"/api/products/{row['id']}").json()
    assert [point["price"] for point in product["charged"]] == ["11.4000", "11.4000"]
    agreed = client.post(f"/api/products/{row['id']}/price", json={"price": "11.40", "starts": "2026-01-01"})
    assert agreed.json() == {"rechecked": 2}
    assert client.get("/api/claims").json() == []


def test_when_the_database_is_away() -> None:
    dead = open_pool("postgresql://nobody@127.0.0.1:1/none", size=1)
    dead.timeout = 0.5
    client = TestClient(create_app(Settings("", origin=ORIGIN), dead), raise_server_exceptions=False)
    response = client.post("/api/session", json={"email": "a@example.com", "password": "x"})
    dead.close()
    assert response.status_code == 503
    assert "Nothing was changed" in response.json()["message"]


def test_health(new_client: Callable[[], TestClient]) -> None:
    assert new_client().get("/api/health").json()["ok"]
