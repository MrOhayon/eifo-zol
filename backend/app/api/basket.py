"""POST /v1/basket -- cheapest single store for a list of barcodes and/or free-text items."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter
from app.core.db import get_session
from app.schemas.basket import BasketRequest, BasketResponse
from app.services.basket import BarcodeItem, BasketInput, QueryItem, compute_basket

router = APIRouter()


@router.post("/basket", response_model=BasketResponse)
def basket(
    body: BasketRequest, session: Annotated[Session, Depends(get_session)]
) -> BasketResponse:
    """Price ``items`` at every store in the location filter; best 20 by coverage, then
    score."""
    loc = LocationFilter.from_body(body)
    items: list[BasketInput] = [
        BarcodeItem(item.barcode, item.qty, item.unit)
        if item.barcode is not None
        else QueryItem(q=str(item.q), qty=item.qty, unit=item.unit)
        for item in body.items
    ]
    return compute_basket(session, items, loc, body.club_chains)
