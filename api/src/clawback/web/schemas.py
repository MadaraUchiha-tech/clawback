"""What goes in and out. The browser's types are generated from these. Money travels as text, never as a float."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Password = Annotated[str, Field(min_length=10, max_length=200)]
Money = Annotated[Decimal, Field(ge=-9_999_999, le=9_999_999, max_digits=12, decimal_places=2)]
Price = Annotated[Decimal, Field(ge=0, le=9_999_999, max_digits=12, decimal_places=4)]
Quantity = Annotated[Decimal, Field(ge=0, le=9_999_999, max_digits=12, decimal_places=3)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Role = Literal["owner", "staff"]
# x and y of four corners, clockwise from the top left, in pixels of the page
Corners = Annotated[list[float], Field(min_length=8, max_length=8)]  # x and y, clockwise from the top left


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Registration(In):
    email: EmailStr
    password: Password
    name: Text
    business: Text
    currency: Currency = "GBP"


class SignIn(In):
    email: EmailStr
    password: Annotated[str, Field(max_length=200)]


class Forgotten(In):
    email: EmailStr


class NewPassword(In):
    password: Password


class Reminders(In):
    on: bool


class Site(BaseModel):
    demo: bool
    mail: bool  # whether this server can send links for forgotten passwords


class InviteAcceptance(In):
    email: EmailStr
    password: Password
    name: Text


class NewInvite(In):
    role: Role = "staff"


class InviteLink(BaseModel):
    link: str


class Invitation(BaseModel):
    id: UUID
    role: Role
    created_by: str
    expires_at: datetime


class InvitedTo(BaseModel):
    business: str


class Me(BaseModel):
    name: str
    email: str
    role: Role
    business: str
    currency: str
    is_demo: bool
    now: datetime  # the sample restaurant stays on one day
    reminders: bool | None  # an email before claims run out. Null if this person or server doesn't get any.


class Member(BaseModel):
    id: UUID
    name: str
    email: str
    role: Role
    is_you: bool


class Document(BaseModel):
    id: UUID
    status: Literal["waiting", "running", "done", "failed"]
    error: str | None
    created_at: datetime
    invoice_id: UUID | None = None
    invoice_status: str | None = None


class Uploaded(BaseModel):
    document: Document
    new: bool


class Card(BaseModel):
    id: UUID
    document_id: UUID
    supplier: str | None
    number: str | None
    day: date | None
    goods: Decimal | None
    total: Decimal | None
    status: Literal["review", "checked", "copy"]
    is_credit: bool
    created_at: datetime
    problems: int
    claim_id: UUID | None
    claim_amount: Decimal | None
    claim_status: str | None


ClaimStatus = Literal["open", "sent", "settled", "closed"]


class Claim(BaseModel):
    id: UUID
    invoice_id: UUID
    supplier: str
    number: str | None
    day: date | None
    amount: Decimal
    credited: Decimal
    status: ClaimStatus
    deadline: datetime
    sent_at: datetime | None
    opened_at: datetime | None
    chased_at: datetime | None
    answer: Literal["accepted", "disputed"] | None
    answer_text: str | None
    closed_reason: str | None
    needs_push: bool


Shortage = Literal["missing", "damaged", "wrong", "poor"]
Kind = Literal["price", "short", "sum", "charge", "footing", "rise", "twice"]


class Question(BaseModel):
    id: UUID
    invoice_id: UUID
    kind: Kind
    amount: Decimal
    supplier: str
    number: str | None
    day: date | None
    description: str | None
    text: str
    detail: dict[str, Any]


class Totals(BaseModel):
    recovered: Decimal
    waiting: Decimal
    to_send: Decimal
    checked: int
    billed: Decimal


class Inbox(BaseModel):
    reading: list[Document]
    review: list[Card]
    asking: list[Question]
    to_send: list[Claim]
    waiting: list[Claim]
    unmatched: list[Card]
    totals: Totals


class Line(BaseModel):
    id: UUID
    product_id: UUID | None
    code: str | None
    description: str
    unit: str | None
    quantity: Decimal | None
    price: Decimal | None
    discount: Decimal | None
    total: Decimal | None
    received: Decimal | None
    shortage: Shortage | None
    has_photo: bool
    is_charge: bool | None
    page: int
    box: Corners | None
    doubts: list[str]
    known_price: Decimal | None
    agreed: bool | None


class Problem(BaseModel):
    id: UUID
    line_id: UUID | None
    kind: Kind
    amount: Decimal
    state: Literal["claimed", "asking", "dropped"]
    text: str
    detail: dict[str, Any]


class PageSize(BaseModel):
    number: int
    width: int
    height: int


class Credit(BaseModel):
    claim_id: UUID
    note_id: UUID
    note_number: str | None
    invoice_id: UUID
    invoice_number: str | None
    amount: Decimal
    created_at: datetime


class Event(BaseModel):
    at: datetime
    actor: str
    kind: str
    data: dict[str, Any]


class Invoice(BaseModel):
    id: UUID
    document_id: UUID
    media_type: str
    supplier_id: UUID | None
    supplier: str | None
    supplier_email: str | None
    number: str | None
    day: date | None
    is_credit: bool
    goods: Decimal | None
    tax: Decimal | None
    total: Decimal | None
    status: Literal["review", "checked", "copy"]
    copy_of: UUID | None
    copy_number: str | None
    doubts: list[str]
    version: int
    created_at: datetime
    pages: list[PageSize]
    lines: list[Line]
    problems: list[Problem]
    claim: Claim | None
    credits: list[Credit]
    events: list[Event]


class LineCorrection(In):
    id: UUID | None = None
    product_id: UUID | None = None
    code: Annotated[str, Field(max_length=60)] | None = None
    description: Text
    unit: Annotated[str, Field(max_length=20)] | None = None
    quantity: Quantity
    price: Price | None = None
    discount: Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)] | None = None
    total: Money


class Correction(In):
    version: int
    supplier_id: UUID | None = None
    supplier_name: Annotated[str, Field(max_length=200)] | None = None
    number: Text
    day: date
    is_credit: bool = False
    goods: Money | None = None
    tax: Money | None = None
    total: Money
    lines: Annotated[list[LineCorrection], Field(min_length=1, max_length=400)]


class Count(In):
    line_id: UUID
    received: Quantity | None
    shortage: Shortage | None = None


class Counts(In):
    counts: Annotated[list[Count], Field(min_length=1, max_length=400)]


class Decision(In):
    state: Literal["claimed", "dropped"]


class Letter(BaseModel):
    to: str | None
    subject: str
    text: str


class Closing(In):
    reason: Text


class Assignment(In):
    claim_id: UUID


class Supplier(BaseModel):
    id: UUID
    name: str
    email: str | None
    claim_hours: int
    invoices: int
    billed: Decimal
    with_claims: int
    to_send: Decimal
    claimed: Decimal
    credited: Decimal


class ProductRow(BaseModel):
    id: UUID
    name: str
    unit: str | None
    is_charge: bool
    known_price: Decimal | None
    agreed: bool | None
    starts: date | None
    last_price: Decimal | None
    last_day: date | None
    times: int


class SupplierDetail(Supplier):
    products: list[ProductRow]


class SupplierChange(In):
    name: Text
    email: EmailStr | None = None
    claim_hours: Annotated[int, Field(ge=1, le=2160)]


class NewSupplier(In):
    name: Text


class PriceList(In):
    text: Annotated[str, Field(max_length=300_000)]
    starts: date


class PriceListResult(BaseModel):
    prices: int
    rechecked: int


class AgreedPrice(In):
    price: Price
    starts: date


class Rechecked(BaseModel):
    rechecked: int


class ChargedPrice(BaseModel):
    day: date
    invoice_id: UUID
    number: str | None
    quantity: Decimal | None
    price: Decimal


class PriceFrom(BaseModel):
    starts: date
    amount: Decimal


class Product(BaseModel):
    id: UUID
    name: str
    unit: str | None
    supplier_id: UUID
    supplier: str
    charged: list[ChargedPrice]
    agreed: list[PriceFrom]


class SharedProblem(BaseModel):
    kind: Kind
    amount: Decimal
    description: str | None
    text: str
    page: int | None
    box: Corners | None
    photo: UUID | None


class SharedClaim(BaseModel):
    is_yours: bool  # somebody of the restaurant is looking, not the supplier
    is_demo: bool
    business: str
    supplier: str
    currency: str
    number: str | None
    day: date | None
    amount: Decimal
    credited: Decimal
    status: ClaimStatus
    sent_at: datetime
    answer: Literal["accepted", "disputed"] | None
    answer_text: str | None
    pages: list[PageSize]
    problems: list[SharedProblem]


class SupplierAnswer(In):
    answer: Literal["accepted", "disputed"]
    text: Annotated[str, Field(max_length=2000)] = ""


class Sample(BaseModel):
    name: str
    title: str
    hint: str


class Failure(BaseModel):
    message: str


class Health(BaseModel):
    ok: bool
    waiting: int
    oldest_seconds: float
    failed_today: int
