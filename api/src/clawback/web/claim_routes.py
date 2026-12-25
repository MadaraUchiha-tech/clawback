from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response

from .. import accounts, claims, invoices, queries
from ..claims import Letter
from ..db import Db, tenant
from ..errors import NotAllowed
from . import schemas as s
from .context import AppState, Owner, SignedIn, visitor_session
from .invoice_routes import PICTURE_HEADERS, PROOF_HEADERS

router = APIRouter(tags=["claims"])
shared = APIRouter(tags=["for suppliers"])


def _letter(db: Db, claim: UUID, letter: Letter) -> s.Letter:
    row = db.execute(
        "SELECT s.email FROM claims c JOIN suppliers s ON s.id = c.supplier_id WHERE c.id = %s", [claim]
    ).fetchone()
    return s.Letter(to=row["email"] if row else None, subject=letter[0], text=letter[1])


@router.get("/claims", response_model=list[s.Claim])
def list_claims(caller: SignedIn, status: s.ClaimStatus | None = None) -> Any:
    with caller.db() as db:
        return queries.claims(db, status)


@router.get("/claims/{claim}/letter")
def letter(claim: UUID, caller: SignedIn) -> s.Letter:
    """The letter as it would be sent now."""
    with caller.db() as db:
        return _letter(db, claim, claims.letter(db, claim, caller.app.settings.origin, caller.name))


@router.post("/claims/{claim}/send")
def send(claim: UUID, caller: Owner) -> s.Letter:
    """Fixes the claim, opens a page for the supplier, and gives the letter to send."""
    with caller.db() as db:
        return _letter(db, claim, claims.send(db, claim, caller.app.settings.origin, caller.name))


@router.post("/claims/{claim}/take-back", status_code=204)
def take_back(claim: UUID, caller: Owner) -> None:
    """For a letter that never left. Not possible once the supplier has seen the claim."""
    with caller.db() as db:
        invoices.recheck(db, claims.take_back(db, claim, caller.name))


@router.post("/claims/{claim}/chase")
def chase(claim: UUID, caller: Owner) -> s.Letter:
    with caller.db() as db:
        return _letter(db, claim, claims.chase(db, claim, caller.app.settings.origin, caller.name))


@router.post("/claims/{claim}/close", status_code=204)
def close(claim: UUID, data: s.Closing, caller: Owner) -> None:
    with caller.db() as db:
        claims.close(db, claim, data.reason, caller.name)


@shared.get("/shared/{token}", response_model=s.SharedClaim)
def shared_claim(token: str, request: Request, app: AppState) -> Any:
    business, claim = claims.open_link(app.pool, token)
    viewer = visitor_session(request, app)
    # Visitors of the demo play both sides. Otherwise a look at one's own claim isn't the supplier's.
    is_yours = viewer is not None and viewer.business == business and not viewer.is_demo
    with tenant(app.pool, business) as db:
        if not is_yours:
            claims.opened(db, claim)
        return {**queries.shared_claim(db, claim), "is_yours": is_yours}


@shared.get("/shared/{token}/pages/{number}", response_class=Response)
def shared_picture(token: str, number: int, app: AppState) -> Response:
    business, claim = claims.open_link(app.pool, token)
    with tenant(app.pool, business) as db:
        content = queries.picture(db, queries.shared_claim(db, claim)["document_id"], number)
    return Response(content, media_type="image/jpeg", headers=PICTURE_HEADERS)


@shared.get("/shared/{token}/photos/{line}", response_class=Response)
def shared_proof(token: str, line: UUID, app: AppState) -> Response:
    business, claim = claims.open_link(app.pool, token)
    with tenant(app.pool, business) as db:
        content = queries.proof(db, queries.shared_claim(db, claim)["invoice_id"], line)
    return Response(content, media_type="image/jpeg", headers=PROOF_HEADERS)


@shared.post("/shared/{token}/answer", response_model=s.SharedClaim)
def answer(token: str, data: s.SupplierAnswer, request: Request, app: AppState) -> Any:
    business, claim = claims.open_link(app.pool, token)
    viewer = visitor_session(request, app)
    if viewer and viewer.business == business and not viewer.is_demo:
        raise NotAllowed("Only the supplier can answer. You're signed in as the restaurant.")
    accounts.limit(app.pool, f"answer:{claim}", 20, timedelta(days=1))
    with tenant(app.pool, business) as db:
        claims.answer(db, claim, data.answer, data.text.strip())
        return {**queries.shared_claim(db, claim), "is_yours": False}
