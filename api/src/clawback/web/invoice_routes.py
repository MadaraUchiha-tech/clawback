from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, File, Query, Response, UploadFile

from .. import accounts, claims, demo, intake, invoices, queries
from ..errors import Invalid
from ..invoices import Arrived, InvoiceInput, LineInput
from ..reading.words import UnreadableFile, open_image, to_jpeg
from . import schemas as s
from .context import Owner, SignedIn

router = APIRouter()
PICTURE_HEADERS = {"Cache-Control": "private, max-age=31536000, immutable", "Content-Security-Policy": "sandbox"}
PROOF_HEADERS = {**PICTURE_HEADERS, "Cache-Control": "private, no-cache"}  # it can be replaced


def _content(file: UploadFile, caller: SignedIn) -> bytes:
    most = caller.app.settings.max_upload
    data = file.file.read(most + 1)
    if len(data) > most:
        raise Invalid(f"This file is larger than {most // 1_000_000} MB.")
    return data


@router.get("/inbox", response_model=s.Inbox, tags=["home"])
def inbox(caller: SignedIn) -> Any:
    with caller.db() as db:
        return queries.inbox(db)


@router.post("/documents", status_code=202, response_model=s.Uploaded, tags=["documents"])
def upload(file: Annotated[UploadFile, File()], caller: SignedIn) -> Any:
    """Takes a photo or a PDF. Reading it happens later. The same file twice gives the same document."""
    accounts.limit(caller.app.pool, f"upload:{caller.session.business}", 300, timedelta(days=1))
    data = _content(file, caller)
    with caller.db() as db:
        document, new = intake.upload(db, data, caller.session.user)
        return {"document": queries.document(db, document), "new": new}


@router.get("/documents/{document}", response_model=s.Document, tags=["documents"])
def document(document: UUID, caller: SignedIn) -> Any:
    with caller.db() as db:
        return queries.document(db, document)


@router.post("/documents/{document}/read", response_model=s.Document, tags=["documents"])
def read_now(document: UUID, caller: SignedIn) -> Any:
    """Reads a waiting document within this request, on hosts that have no worker. Elsewhere it only looks."""
    with caller.db() as db:
        found = queries.document(db, document)
    if caller.app.settings.inline_reading and found["status"] in ("waiting", "running"):
        intake.work(caller.app.pool, document)
        with caller.db() as db:
            found = queries.document(db, document)
    return found


@router.post("/documents/{document}/retry", response_model=s.Document, tags=["documents"])
def retry(document: UUID, caller: SignedIn) -> Any:
    with caller.db() as db:
        intake.retry(db, document)
        return queries.document(db, document)


@router.delete("/documents/{document}", status_code=204, tags=["documents"])
def discard(document: UUID, caller: SignedIn) -> None:
    """Throws away a file that couldn't be read."""
    with caller.db() as db:
        intake.discard(db, document, caller.name)


@router.get("/samples", response_model=list[s.Sample], tags=["demo"])
def samples(caller: SignedIn) -> Any:
    """Papers that a visitor of the demo can add."""
    return demo.TO_TRY if caller.session.is_demo else []


@router.get("/samples/{name}", response_class=Response, tags=["demo"])
def sample(name: str, caller: SignedIn) -> Response:
    return Response(demo.photo(name), media_type="image/jpeg", headers=PICTURE_HEADERS)


@router.get("/documents/{document}/pages/{number}", response_class=Response, tags=["documents"])
def picture(document: UUID, number: int, caller: SignedIn) -> Response:
    with caller.db() as db:
        content = queries.picture(db, document, number)
    return Response(content, media_type="image/jpeg", headers=PICTURE_HEADERS)


@router.get("/invoices", response_model=list[s.Card], tags=["invoices"])
def list_invoices(
    caller: SignedIn,
    search: Annotated[str, Query(max_length=100)] = "",
    supplier: UUID | None = None,
    status: Literal["review", "checked", "copy", "claimed", "credit"] | None = None,
    before: UUID | None = None,
    size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Any:
    with caller.db() as db:
        return queries.invoices(db, search.strip(), supplier, status, before, size)


@router.get("/invoices/{invoice}", response_model=s.Invoice, tags=["invoices"])
def get_invoice(invoice: UUID, caller: SignedIn) -> Any:
    with caller.db() as db:
        return queries.invoice(db, invoice)


@router.put("/invoices/{invoice}", response_model=s.Invoice, tags=["invoices"])
def correct(invoice: UUID, data: s.Correction, caller: SignedIn) -> Any:
    """Confirms or corrects what was read. Refused if someone else saved a change since ``version``."""
    lines = [
        LineInput(
            id=line.id, product=line.product_id, code=line.code or None, description=line.description,
            unit=line.unit or None, quantity=line.quantity, price=line.price, discount=line.discount, total=line.total,
        )
        for line in data.lines
    ]  # fmt: skip
    values = data.model_dump(include={"number", "day", "is_credit", "goods", "tax", "total", "supplier_name"})
    with caller.db() as db:
        invoices.correct(
            db, invoice, data.version, InvoiceInput(supplier=data.supplier_id, lines=lines, **values), caller.name
        )
        return queries.invoice(db, invoice)


@router.post("/invoices/{invoice}/count", response_model=s.Invoice, tags=["invoices"])
def count(invoice: UUID, data: s.Counts, caller: SignedIn) -> Any:
    """What arrived in good condition. ``received: null`` means all of it."""
    with caller.db() as db:
        arrived = {one.line_id: Arrived(one.received, one.shortage) for one in data.counts}
        invoices.set_received(db, invoice, arrived, caller.name)
        return queries.invoice(db, invoice)


@router.post("/invoices/{invoice}/lines/{line}/photo", response_model=s.Invoice, tags=["invoices"])
def add_proof(invoice: UUID, line: UUID, file: Annotated[UploadFile, File()], caller: SignedIn) -> Any:
    """Shows the supplier what was damaged or missing. A new photo replaces the last one."""
    accounts.limit(caller.app.pool, f"upload:{caller.session.business}", 300, timedelta(days=1))
    data = _content(file, caller)
    try:
        jpeg = to_jpeg(open_image(data, most=1600))
    except UnreadableFile as error:
        raise Invalid(str(error)) from None
    with caller.db() as db:
        invoices.add_proof(db, invoice, line, jpeg, caller.name)
        return queries.invoice(db, invoice)


@router.get("/invoices/{invoice}/lines/{line}/photo", response_class=Response, tags=["invoices"])
def proof(invoice: UUID, line: UUID, caller: SignedIn) -> Response:
    with caller.db() as db:
        return Response(queries.proof(db, invoice, line), media_type="image/jpeg", headers=PROOF_HEADERS)


@router.delete("/invoices/{invoice}", status_code=204, tags=["invoices"])
def delete(invoice: UUID, caller: Owner) -> None:
    with caller.db() as db:
        invoices.delete(db, invoice, caller.name)


@router.post("/problems/{problem}", status_code=204, tags=["invoices"])
def decide(problem: UUID, data: s.Decision, caller: SignedIn) -> None:
    """Claims a problem, or lets it go."""
    with caller.db() as db:
        invoices.decide(db, problem, data.state, caller.name)


@router.post("/invoices/{note}/credit", response_model=s.Invoice, tags=["claims"])
def assign(note: UUID, data: s.Assignment, caller: SignedIn) -> Any:
    """Says which claim a credit note is for, when that couldn't be worked out."""
    with caller.db() as db:
        claims.assign(db, note, data.claim_id, caller.name)
        return queries.invoice(db, note)
