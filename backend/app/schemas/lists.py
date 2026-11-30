from __future__ import annotations

from uuid import UUID

from pydantic import Field

from app.schemas.common import APIModel, PositiveQuantity, Quantity, RequestModel


class ListSummary(APIModel):
    id: UUID
    name: str
    items_count: int = 0


class ListCreate(RequestModel):
    name: str = Field(min_length=1, max_length=100)


class ListUpdate(RequestModel):
    name: str = Field(min_length=1, max_length=100)


class ListItem(APIModel):
    barcode: str
    name_he: str | None = None
    qty: Quantity


class ListDetail(APIModel):
    id: UUID
    name: str
    items: list[ListItem]


class ListItemPut(RequestModel):
    qty: PositiveQuantity
