"""Email from Clawback to its own users. Optional: without SMTP_URL nothing is ever sent.

Letters to suppliers don't go this way. They leave from the restaurant's own mailbox, where suppliers know the sender.
"""

from __future__ import annotations

import smtplib
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from urllib.parse import unquote, urlsplit

Send = Callable[[str, str, str], None]  # to, subject, text
PATIENCE = 10  # seconds
AT_HOME = ("localhost", "127.0.0.1", "::1")


@dataclass(frozen=True, slots=True)
class Smtp:
    host: str
    port: int
    sender: str
    user: str | None = None
    password: str | None = None
    tls_first: bool = False  # smtps://, usually port 465. Otherwise the connection is upgraded with STARTTLS.

    @staticmethod
    def parse(url: str, sender: str) -> Smtp:
        """smtp://user:password@host:587 or smtps://user:password@host:465"""
        parts = urlsplit(url)
        if parts.scheme not in ("smtp", "smtps") or not parts.hostname:
            raise ValueError("SMTP_URL has to look like smtp://user:password@host:587")
        if "@" not in sender:
            raise ValueError("MAIL_FROM has to be an email address")
        tls_first = parts.scheme == "smtps"
        return Smtp(
            host=parts.hostname,
            port=parts.port or (465 if tls_first else 587),
            sender=sender,
            user=unquote(parts.username) if parts.username else None,
            password=unquote(parts.password) if parts.password else None,
            tls_first=tls_first,
        )

    def send(self, to: str, subject: str, text: str) -> None:
        message = EmailMessage()
        message["From"], message["To"] = self.sender, to
        message["Subject"] = " ".join(subject.split())  # names of suppliers come from invoices and may have line breaks
        message["Date"], message["Message-ID"] = formatdate(), make_msgid(domain=self.sender.rpartition("@")[2])
        message["Auto-Submitted"] = "auto-generated"  # so that nobody's out-of-office replies to it
        message.set_content(text)
        secure = ssl.create_default_context()
        if self.tls_first:
            connection: smtplib.SMTP = smtplib.SMTP_SSL(self.host, self.port, timeout=PATIENCE, context=secure)
        else:
            connection = smtplib.SMTP(self.host, self.port, timeout=PATIENCE)
        with connection as server:
            if not self.tls_first and self.host not in AT_HOME:
                server.starttls(context=secure)  # fails if the server can't, and then nothing is sent in the open
            if self.user:
                server.login(self.user, self.password or "")
            server.send_message(message)
