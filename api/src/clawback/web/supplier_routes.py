from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter

from .. import invoices, queries, suppliers
from . import schemas as s
from .context import Owner, SignedIn

router = APIRouter(tags=["suppliers"])


@router.get("/suppliers", response_model=list[s.Supplier])
def list_suppliers(caller: SignedIn) -> Any:
    with caller.db() as db:
        return queries.suppliers(db)


@router.post("/suppliers", status_code=201, response_model=s.SupplierDetail)
def add(data: s.NewSupplier, caller: Owner) -> Any:
    with caller.db() as db:
        return queries.supplier(db, invoices.add_supplier(db, data.name))


@router.get("/suppliers/{supplier}", response_model=s.SupplierDetail)
def get(supplier: UUID, caller: SignedIn) -> Any:
    with caller.db() as db:
        return queries.supplier(db, supplier)


@router.put("/suppliers/{supplier}", response_model=s.SupplierDetail)
def change(supplier: UUID, data: s.SupplierChange, caller: Owner) -> Any:
    with caller.db() as db:
        suppliers.change(db, supplier, data.name, data.email, data.claim_hours, caller.name)
        return queries.supplier(db, supplier)


@router.post("/suppliers/{supplier}/prices")
def import_prices(supplier: UUID, data: s.PriceList, caller: Owner) -> s.PriceListResult:
    """Agrees to a price list, all of it or nothing. Invoices since ``starts`` are checked again."""
    rows = suppliers.parse_prices(data.text)
    with caller.db() as db:
        prices, rechecked = suppliers.import_prices(db, supplier, rows, data.starts, caller.name)
    return s.PriceListResult(prices=prices, rechecked=rechecked)


@router.get("/products/{product}", response_model=s.Product)
def product(product: UUID, caller: SignedIn) -> Any:
    with caller.db() as db:
        return queries.product(db, product)


@router.post("/products/{product}/price")
def agree(product: UUID, data: s.AgreedPrice, caller: Owner) -> s.Rechecked:
    with caller.db() as db:
        return s.Rechecked(rechecked=suppliers.agree(db, product, data.price, data.starts, caller.name))
