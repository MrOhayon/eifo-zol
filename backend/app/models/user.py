"""Users (anonymous per device in the MVP), favorites, shopping lists, receipts."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import WKBElement
from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, point
from app.models.catalog import Product, Store


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("radius_km > 0 AND radius_km <= 50", name="radius_km"),
        CheckConstraint(
            "channels <@ ARRAY['store', 'online']::text[]", name="channels"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    device_id: Mapped[str | None] = mapped_column(Text, unique=True)
    # Reserved for Sign in with Apple (not in the MVP).
    apple_sub: Mapped[str | None] = mapped_column(Text, unique=True)
    home_city: Mapped[str | None] = mapped_column(Text)
    home_geom: Mapped[WKBElement | None] = mapped_column(point())
    radius_km: Mapped[int] = mapped_column(Integer, server_default=text("10"))
    plan: Mapped[str] = mapped_column(Text, server_default=text("'free'"))
    apns_token: Mapped[str | None] = mapped_column(Text)
    club_chains: Mapped[list[int]] = mapped_column(
        ARRAY(Integer),
        server_default=text("'{}'"),
        comment="chains.id values where the user is a club member",
    )
    channels: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        server_default=text("'{store,online}'"),
        comment="Channels included in comparisons: store, online",
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    favorites: Mapped[list[Favorite]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    lists: Mapped[list[ShoppingList]] = relationship(
        back_populates="owner", cascade="all, delete-orphan", passive_deletes=True
    )


class Favorite(Base):
    __tablename__ = "favorites"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    barcode: Mapped[str] = mapped_column(
        ForeignKey("products.barcode"), primary_key=True
    )
    target_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    user: Mapped[User] = relationship(back_populates="favorites")
    product: Mapped[Product] = relationship()


class ShoppingList(Base):
    __tablename__ = "lists"
    __table_args__ = (Index("ix_lists_owner_id", "owner_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(Text)
    shared_with: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(Uuid), server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    owner: Mapped[User] = relationship(back_populates="lists")
    items: Mapped[list[ListItem]] = relationship(
        back_populates="shopping_list",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ListItem.created_at",
    )


class ListItem(Base):
    __tablename__ = "list_items"
    __table_args__ = (CheckConstraint("qty > 0", name="qty"),)

    list_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("lists.id", ondelete="CASCADE"), primary_key=True
    )
    barcode: Mapped[str] = mapped_column(
        ForeignKey("products.barcode"), primary_key=True
    )
    qty: Mapped[Decimal] = mapped_column(server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    shopping_list: Mapped[ShoppingList] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()


class Receipt(Base):
    __tablename__ = "receipts"
    __table_args__ = (Index("ix_receipts_user_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    store_id: Mapped[int | None] = mapped_column(ForeignKey("stores.id"))
    total: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    purchased_at: Mapped[datetime | None]
    items: Mapped[Any | None] = mapped_column(JSONB)

    store: Mapped[Store | None] = relationship()
