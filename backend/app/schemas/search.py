from __future__ import annotations

from pydantic import Field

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
    # The last digits of the barcode, set only when another row of the same page reads
    # the same (name, size and manufacturer): two products the chains name alike (a
    # mehadrin and a regular milk). Left out of the JSON otherwise.
    barcode_hint: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class SearchResponse(APIModel):
    total: int
    items: list[SearchItem]
