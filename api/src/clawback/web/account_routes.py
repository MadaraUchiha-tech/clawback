from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Request, Response

from .. import accounts, demo, events
from ..errors import NotFound
from . import schemas as s
from .context import AppState, Owner, SignedIn, cookie_name, set_cookie, visitor

router = APIRouter(tags=["account"])


@router.post("/register", status_code=204)
def register(data: s.Registration, request: Request, response: Response, app: AppState) -> None:
    accounts.limit(app.pool, f"register:{visitor(request, app)}", 10, timedelta(hours=1))
    token = accounts.register(app.pool, data.email, data.password, data.name, data.business, data.currency)
    set_cookie(response, app, token)


@router.post("/session", status_code=204)
def sign_in(data: s.SignIn, request: Request, response: Response, app: AppState) -> None:
    accounts.limit(app.pool, f"visitor:{visitor(request, app)}", 50, timedelta(minutes=15))
    set_cookie(response, app, accounts.sign_in(app.pool, data.email, data.password))


@router.post("/demo", status_code=204, tags=["demo"])
def try_demo(request: Request, response: Response, app: AppState) -> None:
    """Signs a visitor in to a sample restaurant that disappears after a few hours."""
    if not app.settings.demo:
        raise NotFound("The demo is switched off here.")
    accounts.limit(app.pool, f"demo:{visitor(request, app)}", 10, timedelta(hours=1))
    set_cookie(response, app, demo.start(app.pool, app.settings.origin), demo.LASTS)


@router.delete("/session", status_code=204)
def sign_out(request: Request, response: Response, app: AppState) -> None:
    if token := request.cookies.get(cookie_name(app.settings)):
        accounts.sign_out(app.pool, token)
    response.delete_cookie(cookie_name(app.settings), path="/", secure=app.settings.secure, httponly=True)


@router.get("/me")
def me(caller: SignedIn) -> s.Me:
    one = caller.session
    with caller.db() as db:
        now = db.execute("SELECT business_now() AS now").fetchone()
    return s.Me(
        name=one.name,
        email=one.email,
        role=one.role,
        business=one.business_name,
        currency=one.currency,
        is_demo=one.is_demo,
        now=now["now"] if now else datetime.now(UTC),
    )


@router.get("/team")
def team(caller: SignedIn) -> list[s.Member]:
    with caller.db() as db:
        rows = accounts.members(db, caller.session.business)
    return [s.Member(**row, is_you=row["id"] == caller.session.user) for row in rows]


@router.delete("/team/{user}", status_code=204)
def remove_member(user: UUID, caller: Owner) -> None:
    """Ends somebody's access at once."""
    with caller.db() as db:
        name = accounts.remove_member(db, caller.session.business, user, caller.session.user)
        events.note(db, caller.name, "removed", None, name=name)


@router.post("/invites")
def invite(data: s.NewInvite, caller: Owner) -> s.InviteLink:
    app = caller.app
    accounts.limit(app.pool, f"invite:{caller.session.business}", 30, timedelta(days=1))
    token = accounts.invite(app.pool, caller.session.business, data.role)
    return s.InviteLink(link=f"{app.settings.origin}/join/{token}")


@router.get("/invites/{token}")
def invited_to(token: str, app: AppState) -> s.InvitedTo:
    return s.InvitedTo(business=accounts.invited_to(app.pool, token))


@router.post("/invites/{token}", status_code=204)
def accept_invite(token: str, data: s.InviteAcceptance, request: Request, response: Response, app: AppState) -> None:
    accounts.limit(app.pool, f"register:{visitor(request, app)}", 10, timedelta(hours=1))
    set_cookie(response, app, accounts.accept_invite(app.pool, token, data.email, data.password, data.name))
