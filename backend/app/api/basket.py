"""POST /v1/basket -- cheapest single store for a list of barcodes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter
from app.core.db import get_session
from app.schemas.basket import BasketRequest, BasketResponse
from app.services.basket import compute_basket

router = APIRouter()


@router.post("/basket", response_model=BasketResponse)
def basket(
    body: BasketRequest, session: Annotated[Session, Depends(get_session)]
) -> BasketResponse:
    """Price ``items`` at every store in the location filter; best 20 by score."""
    loc = LocationFilter.from_body(body)
    return compute_basket(
        session,
        [(item.barcode, item.qty) for item in body.items],
        loc,
        body.club_chains,
    )
