"""Settings, all from environment variables. See .env.example."""

from __future__ import annotations

import os
from dataclasses import dataclass

from .mail import Smtp


@dataclass(frozen=True, slots=True)
class Settings:
    database_url: str
    origin: str = "http://localhost:5173"  # where people open the app. Changes from other sites are refused.
    demo: bool = False  # lets visitors try a sample restaurant
    inline_reading: bool = False  # read invoices inside web requests, for hosts without background workers
    trust_proxy: bool = False  # take the visitor's address from X-Real-IP
    max_upload: int = 4_000_000
    mail: Smtp | None = None  # for forgotten passwords and claims that are about to run out

    @property
    def secure(self) -> bool:
        return self.origin.startswith("https://")

    @staticmethod
    def from_env() -> Settings:
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise SystemExit("DATABASE_URL is not set. See .env.example.")
        smtp = os.environ.get("SMTP_URL")
        try:
            mail = Smtp.parse(smtp, os.environ.get("MAIL_FROM", "")) if smtp else None
        except ValueError as error:
            raise SystemExit(str(error)) from None
        return Settings(
            database_url=url,
            origin=os.environ.get("ORIGIN", "http://localhost:5173").rstrip("/"),
            demo=_flag("DEMO"),
            inline_reading=_flag("INLINE_READING"),
            trust_proxy=_flag("TRUST_PROXY"),
            max_upload=int(os.environ.get("MAX_UPLOAD", "4000000")),
            mail=mail,
        )


def _flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in ("1", "true", "yes")
