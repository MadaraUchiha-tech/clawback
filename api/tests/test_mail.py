"""Email, sent for real to a small mail server that runs here."""

import secrets
import smtplib
import socketserver
import threading
from collections.abc import Callable, Iterator
from email import message_from_bytes, policy
from email.message import EmailMessage

import pytest
from conftest import Restaurant
from fastapi.testclient import TestClient

from clawback import chores
from clawback.config import Settings
from clawback.db import Pool
from clawback.mail import Smtp
from clawback.web.app import create_app

ORIGIN = "https://clawback.test"
PASSWORD = "correct horse"


class Conversation(socketserver.StreamRequestHandler):
    """As much SMTP as one email needs."""

    def handle(self) -> None:
        post = self.server
        assert isinstance(post, PostOffice)
        self.wfile.write(b"220 here\r\n")
        while line := self.rfile.readline():
            match line.split()[0].upper():
                case b"DATA":
                    self.wfile.write(b"354 go on\r\n")
                    body = b""
                    while (part := self.rfile.readline()) != b".\r\n":
                        body += part
                    mail = message_from_bytes(body, _class=EmailMessage, policy=policy.default)  # type: ignore[arg-type]
                    post.received.append(mail)
                    self.wfile.write(b"250 thanks\r\n")
                case b"QUIT":
                    self.wfile.write(b"221 bye\r\n")
                    return
                case b"RCPT" if post.is_down:
                    self.wfile.write(b"451 try later\r\n")
                case _:
                    self.wfile.write(b"250 fine\r\n")


class PostOffice(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Conversation)
        self.received: list[EmailMessage] = []
        self.is_down = False

    @property
    def smtp(self) -> Smtp:
        return Smtp.parse(f"smtp://127.0.0.1:{self.server_address[1]}", "clawback@example.com")


@pytest.fixture
def post() -> Iterator[PostOffice]:
    with PostOffice() as server:
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        yield server
        server.shutdown()


@pytest.fixture
def new_client(pool: Pool, post: PostOffice) -> Callable[[], TestClient]:
    app = create_app(Settings("", origin=ORIGIN, mail=post.smtp), pool)
    return lambda: TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN})


def register(client: TestClient, email: str) -> None:
    data = {"email": email, "password": PASSWORD, "name": "Asha", "business": "The Copper Pan"}
    assert client.post("/api/register", json=data).status_code == 204


def test_the_address_of_the_mail_server() -> None:
    smtp = Smtp.parse("smtps://me%40x.test:p%2Fw@mail.x.test", "a@x.test")
    assert (smtp.host, smtp.port, smtp.user, smtp.password, smtp.tls_first) == (
        "mail.x.test", 465, "me@x.test", "p/w", True,
    )  # fmt: skip
    assert Smtp.parse("smtp://mail.x.test", "a@x.test").port == 587
    for url, sender in (("https://mail.x.test", "a@x.test"), ("smtp://mail.x.test", "nobody")):
        with pytest.raises(ValueError, match=r"SMTP_URL|MAIL_FROM"):
            Smtp.parse(url, sender)


def test_a_forgotten_password(new_client: Callable[[], TestClient], post: PostOffice) -> None:
    old, fresh = new_client(), new_client()
    register(old, "Asha@example.com")
    assert fresh.post("/api/password", json={"email": "nobody@example.com"}).status_code == 202
    assert fresh.post("/api/password", json={"email": "asha@example.com"}).status_code == 202
    [mail] = post.received
    assert mail["To"] == "Asha@example.com"
    token = mail.get_content().split("/reset/")[1].split()[0]

    assert fresh.post(f"/api/password/{token}x", json={"password": "a new password"}).status_code == 404
    assert fresh.post(f"/api/password/{token}", json={"password": "short"}).status_code == 422
    assert fresh.post(f"/api/password/{token}", json={"password": "a new password"}).status_code == 204
    assert fresh.get("/api/me").json()["email"] == "Asha@example.com"
    assert old.get("/api/me").status_code == 401, "whoever knew the old password is out"
    assert old.post("/api/session", json={"email": "asha@example.com", "password": PASSWORD}).status_code == 401
    assert new_client().post(f"/api/password/{token}", json={"password": "a third one"}).status_code == 404, "used"


def test_nobody_can_flood_a_mailbox(new_client: Callable[[], TestClient], post: PostOffice) -> None:
    register(new_client(), "ben@example.com")
    answers = [new_client().post("/api/password", json={"email": "ben@example.com"}).status_code for _ in range(5)]
    assert (answers, len(post.received)) == ([202, 202, 202, 429, 429], 3)


def test_without_a_mail_server_nothing_is_offered(pool: Pool) -> None:
    client = TestClient(create_app(Settings("", origin=ORIGIN), pool), base_url=ORIGIN, headers={"origin": ORIGIN})
    assert client.get("/api/site").json() == {"demo": False, "mail": False}
    assert client.post("/api/password", json={"email": "a@example.com"}).status_code == 404
    register(client, "no-mail@example.com")
    assert client.get("/api/me").json()["reminders"] is None


@pytest.fixture
def running_out(restaurant: Restaurant) -> Restaurant:
    """A claim with nine hours left, at a restaurant with one owner."""
    restaurant.add("HV-1")
    restaurant.agree("TOM025", "10.40")
    invoice = restaurant.add("HV-2")
    with restaurant.pool.connection() as db:
        user = db.execute(
            "INSERT INTO users (email, name, password_hash) VALUES (%s, 'Asha', '!') RETURNING id",
            [f"{restaurant.id}@example.com"],
        ).fetchone()
        assert user
        db.execute(
            "INSERT INTO members (business_id, user_id, role) VALUES (%s, %s, 'owner')", [restaurant.id, user["id"]]
        )
        db.execute(
            "INSERT INTO sessions VALUES (%s, %s, %s, now() + interval '1 day')",
            [restaurant.id.bytes, user["id"], restaurant.id],
        )
    with restaurant.tenant() as db:
        db.execute("UPDATE claims SET deadline = now() + interval '9 hours 5 minutes' WHERE invoice_id = %s", [invoice])
    return restaurant


def mine(post: PostOffice, restaurant: Restaurant) -> list[EmailMessage]:
    return [mail for mail in post.received if mail["To"] == f"{restaurant.id}@example.com"]


def test_one_email_before_a_claim_runs_out(running_out: Restaurant, post: PostOffice) -> None:
    for _ in range(2):
        chores.remind(running_out.pool, post.smtp.send, ORIGIN)
    [mail] = mine(post, running_out)
    assert mail["Subject"] == "9 hours left to claim GBP 4.00"
    assert "- GBP 4.00 from Harbour & Vale, invoice HV-2: 9 hours left" in mail.get_content()


def test_a_mail_server_that_is_down_for_a_while(running_out: Restaurant, post: PostOffice) -> None:
    post.is_down = True
    chores.remind(running_out.pool, post.smtp.send, ORIGIN)
    post.is_down = False
    assert mine(post, running_out) == []
    chores.remind(running_out.pool, post.smtp.send, ORIGIN)
    assert len(mine(post, running_out)) == 1


def test_a_bad_address_does_not_bother_the_others(running_out: Restaurant, caplog: pytest.LogCaptureFixture) -> None:
    """The others get one email, not one every few minutes, and the log doesn't say whose address it was."""
    with running_out.tenant() as db:
        bad = f"bad-{secrets.token_hex(4)}@example.com"
        db.execute(
            """WITH one AS (INSERT INTO users (email, name, password_hash) VALUES (%s, 'Bo', '!') RETURNING id)
               INSERT INTO members SELECT %s, id, 'owner' FROM one""",
            [bad, running_out.id],
        )
        rows = db.execute(
            "SELECT email FROM users JOIN members ON user_id = id WHERE business_id = %s", [running_out.id]
        )
        team = {row["email"] for row in rows}
    reached: list[str] = []

    def send(to: str, subject: str, text: str) -> None:
        if to == bad:
            raise smtplib.SMTPRecipientsRefused({to: (550, b"no such mailbox")})
        reached.append(to)

    for _ in range(3):
        chores.remind(running_out.pool, send, ORIGIN)
    assert [to for to in reached if to in team] == [*team - {bad}]
    assert bad not in caplog.text


def test_reminders_can_be_switched_off(running_out: Restaurant, post: PostOffice) -> None:
    with running_out.pool.connection() as db:
        db.execute("UPDATE members SET reminders = false WHERE business_id = %s", [running_out.id])
    chores.remind(running_out.pool, post.smtp.send, ORIGIN)
    assert mine(post, running_out) == []
