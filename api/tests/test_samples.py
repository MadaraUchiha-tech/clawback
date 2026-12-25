"""The sample restaurant: its papers are really read, and everything it shows is really worked out."""

import json
from dataclasses import replace
from datetime import datetime
from decimal import Decimal as D
from typing import Any

import pytest
from fastapi.testclient import TestClient

from clawback import chores, demo, intake
from clawback.config import Settings
from clawback.db import Pool
from clawback.reading import invoice, words
from clawback.web.app import create_app

ORIGIN = "https://clawback.test"
NAMES = sorted(path.stem for path in demo.FOLDER.glob("*.jpg"))


@pytest.fixture
def visitor(pool: Pool) -> TestClient:
    app = create_app(Settings("", origin=ORIGIN, demo=True, inline_reading=True), pool)
    client = TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN})
    assert client.post("/api/demo").status_code == 204
    return client


@pytest.mark.slow
@pytest.mark.parametrize("name", NAMES)
def test_the_saved_reading_is_what_the_reader_reads(name: str) -> None:
    """Other processors round differently, so only the words and numbers have to be the same."""

    def without_places(data: dict[str, Any]) -> dict[str, Any]:
        lines = [{key: value for key, value in line.items() if key != "box"} for line in data["lines"]]
        return {**{key: value for key, value in data.items() if key != "text"}, "lines": lines}

    reading, places, _ = intake.read_file((demo.FOLDER / f"{name}.jpg").read_bytes(), "image/jpeg")
    saved = json.loads((demo.FOLDER / f"{name}.json").read_text())
    assert without_places(demo.dump(reading, places)) == without_places(saved)


@pytest.mark.slow
def test_a_lonely_digit_is_found_on_the_second_look() -> None:
    """Which digits are missed on the whole page depends on the processor, so this takes them all away."""
    photo = words.open_image((demo.FOLDER / "hv-208515.jpg").read_bytes())
    whole = words.read_image(photo)
    page = replace(whole, words=tuple(word for word in whole.words if len(word.text) > 1))
    assert not invoice.read([page])[0].sure
    assert invoice.read_all([(page, photo)])[0].sure
    assert words.read_image(photo) == whole, "a second look doesn't change how the next page is read"


def test_a_demo_starts_with_something_to_do(visitor: TestClient) -> None:
    inbox = visitor.get("/api/inbox").json()
    assert [(claim["number"], claim["amount"]) for claim in inbox["to_send"]] == [("HV-208841", "16.15")]
    assert [(claim["number"], claim["amount"], claim["needs_push"]) for claim in inbox["waiting"]] == [
        ("HV-208515", "31.20", True)
    ]
    assert [(question["kind"], question["number"]) for question in inbox["asking"]] == [("rise", "7714")]
    assert [card["number"] for card in inbox["review"]] == ["33198"]
    assert D(inbox["totals"]["recovered"]) == D("9.80")
    now = datetime.fromisoformat(visitor.get("/api/me").json()["now"])
    left = datetime.fromisoformat(inbox["to_send"][0]["deadline"]) - now
    assert left.total_seconds() // 3600 == 7, "the landing page says so, and it has to stay true every day"


def test_demos_are_separate_and_disappear(visitor: TestClient, pool: Pool) -> None:
    assert visitor.get("/api/me").json()["is_demo"]
    with pool.connection() as db:
        db.execute("UPDATE businesses SET expires_at = now() - interval '1 second' WHERE expires_at IS NOT NULL")
    assert visitor.get("/api/me").status_code == 401
    chores.tidy(pool)
    with pool.connection() as db:
        assert db.execute("SELECT 1 FROM users WHERE email LIKE 'demo-%'").fetchall() == []


@pytest.mark.slow
def test_a_picture_does_not_say_where_it_was_taken() -> None:
    """Phones write that into their photos, and suppliers see the picture."""
    photo = (demo.FOLDER / "gp-33254.jpg").read_bytes()
    place = b"Exif\0\0 51.5072N 0.1276W"
    tagged = photo[:2] + b"\xff\xe1" + (len(place) + 2).to_bytes(2, "big") + place + photo[2:]
    _, _, [picture] = intake.read_file(tagged, "image/jpeg")
    assert picture.jpeg[:3] == photo[:3]
    assert b"51.5072N" not in picture.jpeg


def test_no_demo_unless_it_is_switched_on(pool: Pool) -> None:
    client = TestClient(create_app(Settings("", origin=ORIGIN), pool), base_url=ORIGIN, headers={"origin": ORIGIN})
    assert client.post("/api/demo").status_code == 404


@pytest.mark.slow
def test_adding_the_papers_that_visitors_can_try(visitor: TestClient) -> None:
    """The whole product with real photos: upload, read, find, ask, credit."""
    found = {}
    for sample in visitor.get("/api/samples").json():
        photo = visitor.get(f"/api/samples/{sample['name']}").content
        document = visitor.post("/api/documents", files={"file": ("photo.jpg", photo)}).json()["document"]
        done = visitor.post(f"/api/documents/{document['id']}/read").json()
        assert done["status"] == "done"
        found[sample["name"]] = visitor.get(f"/api/invoices/{done['invoice_id']}").json()

    wrong_sum = found["gp-33254"]
    assert (wrong_sum["status"], [len(line["doubts"]) for line in wrong_sum["lines"]]) == ("review", [0, 1, 0, 0])
    assert [(p["kind"], p["state"]) for p in found["bs-7741"]["problems"]] == [("twice", "asking"), ("rise", "asking")]
    assert found["cn-4502"]["credits"][0]["invoice_number"] == "HV-208515"
    inbox = visitor.get("/api/inbox").json()
    assert (inbox["waiting"], D(inbox["totals"]["recovered"])) == ([], D("41.00"))
