"""Prices (TimescaleDB hypertable), promotions, and the two materialized views."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, ViewBase
from app.models.catalog import Product, Store


class Price(Base):
    """One row per price change of a store+barcode (inserted only when the price differs).

    Hypertable on ``observed_at`` (7-day chunks), compressed after 30 days
    (segmentby store_id, barcode; orderby observed_at DESC), retained 13 months.
    """

    __tablename__ = "prices"

    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), primary_key=True)
    barcode: Mapped[str] = mapped_column(
        ForeignKey("products.barcode"), primary_key=True
    )
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unit_price: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 4), comment="Price per kg or liter; NULL when not derivable"
    )
    observed_at: Mapped[datetime] = mapped_column(primary_key=True)

    store: Mapped[Store] = relationship()
    product: Mapped[Product] = relationship()


# Created by create_hypertable() (create_default_indexes).
Index("prices_observed_at_idx", Price.observed_at.desc())
# Price history of one product across all stores.
Index("ix_prices_barcode_observed_at", Price.barcode, Price.observed_at.desc())


class Promotion(Base):
    __tablename__ = "promotions"
    __table_args__ = (
        UniqueConstraint("store_id", "promo_code"),
        Index("ix_promotions_ends_at", "ends_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"))
    promo_code: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    reward_type: Mapped[int | None] = mapped_column(SmallInteger)
    min_qty: Mapped[Decimal | None]
    # Per-unit promo price (bundle total / min_qty), 4 decimals since migration 0003.
    discounted_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    discount_rate: Mapped[Decimal | None]
    # Published MaxQty: the most units the promo price applies to.
    max_qty: Mapped[Decimal | None]
    club_only: Mapped[bool] = mapped_column(
        Boolean,
        server_default=false(),
        comment="Club price, shown separately from the public price",
    )
    is_gift: Mapped[bool] = mapped_column(Boolean, server_default=false())
    starts_at: Mapped[datetime | None]
    ends_at: Mapped[datetime | None]
    updated_at: Mapped[datetime | None]

    store: Mapped[Store] = relationship()
    items: Mapped[list[PromotionItem]] = relationship(
        back_populates="promotion", cascade="all, delete-orphan", passive_deletes=True
    )


class PromotionItem(Base):
    __tablename__ = "promotion_items"
    __table_args__ = (Index("ix_promotion_items_barcode", "barcode"),)

    promotion_id: Mapped[int] = mapped_column(
        ForeignKey("promotions.id", ondelete="CASCADE"), primary_key=True
    )
    barcode: Mapped[str] = mapped_column(
        ForeignKey("products.barcode"), primary_key=True
    )

    promotion: Mapped[Promotion] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()


class CurrentPrice(ViewBase):
    """Materialized view: latest ``prices`` row per store+barcode. Read-only."""

    __tablename__ = "current_prices"
    __table_args__ = (
        Index("current_prices_pk", "store_id", "barcode", unique=True),
        Index(
            "ix_current_prices_barcode_cover",
            "barcode",
            postgresql_include=["store_id", "price"],
        ),
    )

    store_id: Mapped[int] = mapped_column(primary_key=True)
    barcode: Mapped[str] = mapped_column(Text, primary_key=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    observed_at: Mapped[datetime]


class YearlyMin(ViewBase):
    """Materialized view: cheapest price per barcode over the last year (latest on ties)."""

    __tablename__ = "yearly_min"
    __table_args__ = (Index("yearly_min_pk", "barcode", unique=True),)

    barcode: Mapped[str] = mapped_column(Text, primary_key=True)
    min_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    store_id: Mapped[int]
    observed_at: Mapped[datetime]


MATERIALIZED_VIEWS = ("current_prices", "yearly_min")
