from __future__ import annotations

from datetime import date as Date
from datetime import datetime

from pydantic import Field

from app.schemas.catalog import Store
from app.schemas.common import APIModel, Money, Quantity, UnitPrice
from app.schemas.search import ProductBase


class ProductInfo(ProductBase):
    brand: str | None = None
    category: str | None = None
    is_weighted: bool = False


class Promo(APIModel):
    id: int
    description: str | None = None
    min_qty: Quantity | None = None
    # Always normalised to a per-unit price.
    discounted_price: Money | None = None
    club_only: bool = False
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class StorePrice(APIModel):
    store: Store
    price: Money
    unit_price: UnitPrice | None = None
    observed_at: datetime
    promotions: list[Promo] = Field(default_factory=list)
    best_public_price: Money
    best_club_price: Money | None = None


class YearlyMin(APIModel):
    price: Money
    chain_name: str | None = None
    store_name: str | None = None
    observed_at: datetime


class ProductDetail(APIModel):
    product: ProductInfo
    prices: list[StorePrice]
    yearly_min: YearlyMin | None = None


class HistoryPoint(APIModel):
    date: Date
    min_price: Money


class HistorySeries(APIModel):
    chain_id: int
    chain_name: str | None = None
    points: list[HistoryPoint]


class HistoryResponse(APIModel):
    barcode: str
    series: list[HistorySeries]
    yearly_min: YearlyMin | None = None
