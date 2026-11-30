"""SQLAlchemy models mirroring alembic/versions/0001_initial.py (+ 0002 city_aliases).

Importing this package registers every table on ``Base.metadata`` (used by Alembic) and the
materialized views on ``ViewBase.metadata``.
"""

from app.models.base import Base, ViewBase
from app.models.catalog import Chain, City, CityAlias, Product, Store
from app.models.ingest import INGEST_KINDS, INGEST_STATUSES, IngestedFile
from app.models.pricing import (
    MATERIALIZED_VIEWS,
    CurrentPrice,
    Price,
    Promotion,
    PromotionItem,
    YearlyMin,
)
from app.models.user import Favorite, ListItem, Receipt, ShoppingList, User

__all__ = [
    "INGEST_KINDS",
    "INGEST_STATUSES",
    "MATERIALIZED_VIEWS",
    "Base",
    "Chain",
    "City",
    "CityAlias",
    "CurrentPrice",
    "Favorite",
    "IngestedFile",
    "ListItem",
    "Price",
    "Product",
    "Promotion",
    "PromotionItem",
    "Receipt",
    "ShoppingList",
    "Store",
    "User",
    "ViewBase",
    "YearlyMin",
]
