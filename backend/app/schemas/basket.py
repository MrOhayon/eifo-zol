from __future__ import annotations

from pydantic import Field

from app.schemas.catalog import Store
from app.schemas.common import APIModel, Money, PositiveQuantity, Quantity, RequestModel
from app.schemas.location import LocationBody
from app.schemas.products import Promo

MAX_BASKET_ITEMS = 200


class BasketItemIn(RequestModel):
    barcode: str = Field(min_length=1, max_length=64)
    qty: PositiveQuantity


class BasketRequest(LocationBody):
    items: list[BasketItemIn] = Field(min_length=1, max_length=MAX_BASKET_ITEMS)


class ListBasketRequest(LocationBody):
    """Body of ``POST /v1/lists/{id}/basket``: the location part of a basket request."""


class BasketLine(APIModel):
    barcode: str
    name_he: str | None = None
    qty: Quantity
    unit_price: Money
    line_total: Money
    promo_applied: Promo | None = None


class BasketStore(APIModel):
    store: Store
    total: Money
    available_count: int
    missing: list[str]
    penalty: Money
    score: Money
    lines: list[BasketLine]


class BasketResponse(APIModel):
    stores: list[BasketStore]
    items_count: int
