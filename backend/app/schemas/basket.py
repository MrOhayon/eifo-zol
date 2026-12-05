from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.catalog import Store
from app.schemas.common import APIModel, Money, PositiveQuantity, Quantity, RequestModel
from app.schemas.location import LocationBody
from app.schemas.products import Promo

MAX_BASKET_ITEMS = 200
QUERY_MIN_LEN = 2
QUERY_MAX_LEN = 80

MatchKind = Literal["exact", "similar"]
QtyUnit = Literal["unit", "g", "kg", "ml", "l"]


def _is_none(value: object) -> bool:
    return value is None


class BasketItemIn(RequestModel):
    """One basket item: exactly one of ``barcode`` or free text ``q``."""

    barcode: str | None = Field(default=None, min_length=1, max_length=64)
    q: str | None = None
    qty: PositiveQuantity
    unit: QtyUnit | None = None
    """What ``qty`` counts: an amount in g / kg / ml / l, or pieces ("unit"). Omitted:
    packs (a barcode) or the list's own count (``q``), as before."""

    @field_validator("q")
    @classmethod
    def _normalize_q(cls, value: str | None) -> str | None:
        if value is None:
            return None
        q = " ".join(value.split())
        if not QUERY_MIN_LEN <= len(q) <= QUERY_MAX_LEN:
            raise ValueError(
                f"q must be {QUERY_MIN_LEN}-{QUERY_MAX_LEN} characters after "
                "whitespace normalization"
            )
        return q

    @model_validator(mode="after")
    def _one_key(self) -> BasketItemIn:
        if (self.barcode is None) == (self.q is None):
            raise ValueError("each item needs exactly one of barcode or q")
        return self


class BasketRequest(LocationBody):
    items: list[BasketItemIn] = Field(min_length=1, max_length=MAX_BASKET_ITEMS)


class ListBasketRequest(LocationBody):
    """Body of ``POST /v1/lists/{id}/basket``: the location part of a basket request."""


class BasketLine(APIModel):
    """One priced item. ``query``/``match`` are set (and serialized) only for ``q`` items."""

    barcode: str
    name_he: str | None = None
    qty: Quantity
    unit_price: Money
    line_total: Money
    promo_applied: Promo | None = None
    # Left out of the JSON for barcode items, so their lines stay exactly as before.
    query: str | None = Field(default=None, exclude_if=_is_none)
    match: MatchKind | None = Field(default=None, exclude_if=_is_none)
    # True for a weighed product (``qty`` is kg, ``unit_price`` per kg); left out otherwise.
    is_weighted: bool | None = Field(default=None, exclude_if=_is_none)
    # Pack size of the priced product, as search reports it ("12" "יחידות" for a carton
    # stored as 1 unit); left out when unknown.
    unit_qty: Quantity | None = Field(default=None, exclude_if=_is_none)
    unit_type: str | None = Field(default=None, exclude_if=_is_none)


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
    stores_in_range: int | None = Field(default=None, exclude_if=_is_none)
    """Stores inside the location filter that have current prices: 0 means there is no
    branch to shop at in the area (not that the products were not found)."""
    city_found: bool | None = Field(default=None, exclude_if=_is_none)
    """Only for a ``city`` request: False when no city or store goes by that name (a typo;
    only online stores are left). Left out otherwise."""
