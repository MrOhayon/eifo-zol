from __future__ import annotations

from app.schemas.common import APIModel, Money, Quantity


class ProductBase(APIModel):
    """Product fields shared by search results and product detail."""

    barcode: str
    name_he: str | None = None
    manufacturer: str | None = None
    item_type: int | None = None
    chain_id: int | None = None
    unit_qty: Quantity | None = None
    unit_type: str | None = None


class SearchItem(ProductBase):
    min_price: Money | None = None
    max_price: Money | None = None
    store_count: int = 0


class SearchResponse(APIModel):
    total: int
    items: list[SearchItem]
