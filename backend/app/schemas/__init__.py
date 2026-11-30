"""Pydantic v2 request/response models for the HTTP API (docs/contracts.md section 5)."""

from app.schemas.auth import DeviceAuthRequest, DeviceAuthResponse
from app.schemas.basket import (
    BasketItemIn,
    BasketLine,
    BasketRequest,
    BasketResponse,
    BasketStore,
    ListBasketRequest,
)
from app.schemas.catalog import Chain, City, Store
from app.schemas.common import (
    ALL_CHANNELS,
    APIModel,
    Channel,
    ErrorResponse,
    Money,
    NonNegativeMoney,
    PositiveQuantity,
    Quantity,
    RequestModel,
    UnitPrice,
    money_str,
    quantity_str,
    to_money,
    unit_price_str,
)
from app.schemas.favorites import Favorite, FavoritePut
from app.schemas.health import HealthResponse
from app.schemas.ingest import IngestResponse
from app.schemas.lists import (
    ListCreate,
    ListDetail,
    ListItem,
    ListItemPut,
    ListSummary,
    ListUpdate,
)
from app.schemas.location import LocationBody, normalize_channels
from app.schemas.me import Me, MeUpdate
from app.schemas.products import (
    HistoryPoint,
    HistoryResponse,
    HistorySeries,
    ProductDetail,
    ProductInfo,
    Promo,
    StorePrice,
    YearlyMin,
)
from app.schemas.search import ProductBase, SearchItem, SearchResponse

__all__ = [
    "ALL_CHANNELS",
    "APIModel",
    "BasketItemIn",
    "BasketLine",
    "BasketRequest",
    "BasketResponse",
    "BasketStore",
    "Chain",
    "Channel",
    "City",
    "DeviceAuthRequest",
    "DeviceAuthResponse",
    "ErrorResponse",
    "Favorite",
    "FavoritePut",
    "HealthResponse",
    "HistoryPoint",
    "HistoryResponse",
    "HistorySeries",
    "IngestResponse",
    "ListBasketRequest",
    "ListCreate",
    "ListDetail",
    "ListItem",
    "ListItemPut",
    "ListSummary",
    "ListUpdate",
    "LocationBody",
    "Me",
    "MeUpdate",
    "Money",
    "NonNegativeMoney",
    "PositiveQuantity",
    "ProductBase",
    "ProductDetail",
    "ProductInfo",
    "Promo",
    "Quantity",
    "RequestModel",
    "SearchItem",
    "SearchResponse",
    "Store",
    "StorePrice",
    "UnitPrice",
    "YearlyMin",
    "money_str",
    "normalize_channels",
    "quantity_str",
    "to_money",
    "unit_price_str",
]
