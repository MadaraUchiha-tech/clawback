"""Who is asking, and what they may touch."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request, Response

from .. import accounts
from ..accounts import Session
from ..config import Settings
from ..db import Db, Pool, tenant
from ..errors import NotAllowed, NotSignedIn


@dataclass(frozen=True, slots=True)
class App:
    pool: Pool
    settings: Settings


def get_app(request: Request) -> App:
    state: App = request.app.state.clawback
    return state


AppState = Annotated[App, Depends(get_app)]


@dataclass(frozen=True, slots=True)
class Caller:
    """A signed-in person. ``db()`` only ever reaches the data of their own business."""

    app: App
    session: Session

    @contextmanager
    def db(self) -> Iterator[Db]:
        with tenant(self.app.pool, self.session.business) as db:
            yield db

    @property
    def name(self) -> str:
        return self.session.name


def cookie_name(settings: Settings) -> str:
    # Browsers only accept the __Host- prefix with HTTPS, for this exact host and for all paths.
    return "__Host-clawback" if settings.secure else "clawback"


def signed_in(request: Request, app: AppState) -> Caller:
    return Caller(app, accounts.session(app.pool, request.cookies.get(cookie_name(app.settings))))


def visitor_session(request: Request, app: App) -> Session | None:
    """For pages that anyone may open: who is looking, if they happen to be signed in."""
    try:
        return accounts.session(app.pool, request.cookies.get(cookie_name(app.settings)))
    except NotSignedIn:
        return None


def owner(caller: Annotated[Caller, Depends(signed_in)]) -> Caller:
    if caller.session.role != "owner":
        raise NotAllowed("Only an owner can do this.")
    return caller


SignedIn = Annotated[Caller, Depends(signed_in)]
Owner = Annotated[Caller, Depends(owner)]


def set_cookie(response: Response, app: App, token: str, lasts: timedelta = accounts.SESSION) -> None:
    response.set_cookie(
        cookie_name(app.settings),
        token,
        max_age=int(lasts.total_seconds()),
        httponly=True,
        secure=app.settings.secure,
        samesite="lax",
        path="/",
    )


def visitor(request: Request, app: App) -> str:
    """The address to count tries by. A header is only believed if a proxy that we trust sets it."""
    if app.settings.trust_proxy and (address := request.headers.get("x-real-ip")):
        return address
    return request.client.host if request.client else "unknown"
