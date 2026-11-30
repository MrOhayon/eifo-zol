from __future__ import annotations

from app.schemas.common import APIModel, Money, NonNegativeMoney, RequestModel


class Favorite(APIModel):
    barcode: str
    name_he: str | None = None
    target_price: Money | None = None
    current_min_price: Money | None = None
    below_target: bool = False


class FavoritePut(RequestModel):
    target_price: NonNegativeMoney | None = None
