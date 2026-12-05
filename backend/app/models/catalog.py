"""Reference data: chains, cities (+ aliases), stores, products."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from geoalchemy2 import WKBElement
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, point


class Chain(Base):
    __tablename__ = "chains"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chain_code: Mapped[str | None] = mapped_column(Text, unique=True)
    slug: Mapped[str | None] = mapped_column(
        Text, unique=True, comment="il-supermarket-scraper enum name, e.g. SHUFERSAL"
    )
    name_he: Mapped[str | None] = mapped_column(Text)
    logo_url: Mapped[str | None] = mapped_column(Text)

    stores: Mapped[list[Store]] = relationship(back_populates="chain")

    def __repr__(self) -> str:
        return f"Chain(id={self.id!r}, slug={self.slug!r})"


class City(Base):
    __tablename__ = "cities"
    __table_args__ = (
        Index("ix_cities_geom", "geom", postgresql_using="gist"),
        Index(
            "ix_cities_name_he_trgm",
            "name_he",
            postgresql_using="gin",
            postgresql_ops={"name_he": "gin_trgm_ops"},
        ),
    )

    code: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
        comment="CBS locality code; negative synthetic codes for names without one",
    )
    name_he: Mapped[str] = mapped_column(Text, unique=True)
    name_en: Mapped[str | None] = mapped_column(Text)
    geom: Mapped[WKBElement | None] = mapped_column(point())

    def __repr__(self) -> str:
        return f"City(code={self.code!r}, name_he={self.name_he!r})"


class CityAlias(Base):
    """Other spellings / non-CBS codes of a city (created by migration 0002)."""

    __tablename__ = "city_aliases"
    __table_args__ = (Index("ix_city_aliases_code", "code"),)

    alias: Mapped[str] = mapped_column(Text, primary_key=True)
    code: Mapped[int] = mapped_column(ForeignKey("cities.code", ondelete="CASCADE"))

    city: Mapped[City] = relationship()


class Store(Base):
    __tablename__ = "stores"
    __table_args__ = (
        UniqueConstraint("chain_id", "store_code"),
        CheckConstraint("channel IN ('store', 'online')", name="channel"),
        CheckConstraint("geom_source IN ('address', 'city')", name="geom_source"),
        Index("stores_geom_gix", "geom", postgresql_using="gist"),
        Index("ix_stores_city_code", "city_code"),
        Index("ix_stores_city", "city"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chain_id: Mapped[int] = mapped_column(ForeignKey("chains.id"))
    store_code: Mapped[str] = mapped_column(Text)
    # 'store' = physical branch, 'online' = the chain's delivery site
    channel: Mapped[str] = mapped_column(Text, server_default=text("'store'"))
    name: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(
        Text, comment="Resolved Hebrew city name (cities.name_he)"
    )
    city_raw: Mapped[str | None] = mapped_column(
        Text, comment="City value exactly as the Stores file sent it"
    )
    city_code: Mapped[int | None] = mapped_column(ForeignKey("cities.code"))
    address: Mapped[str | None] = mapped_column(Text)
    store_type: Mapped[str | None] = mapped_column(Text)
    sub_chain_code: Mapped[str | None] = mapped_column(Text)
    geom: Mapped[WKBElement | None] = mapped_column(
        point(),
        comment="City centroid when the address was not geocoded (geom_source=city)",
    )
    geom_source: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime | None]

    chain: Mapped[Chain] = relationship(back_populates="stores")
    city_ref: Mapped[City | None] = relationship()

    def __repr__(self) -> str:
        return f"Store(id={self.id!r}, chain_id={self.chain_id!r}, store_code={self.store_code!r})"


class Product(Base):
    """An item exactly as the chain publishes it.

    ItemType 1: ``barcode`` is the global barcode (cross-chain key), ``chain_id`` NULL.
    ItemType 0: ``barcode`` is ``int:<chain_code>:<ItemCode>`` and ``chain_id`` is set.
    """

    __tablename__ = "products"
    __table_args__ = (
        Index(
            "products_name_trgm",
            "name_he",
            postgresql_using="gin",
            postgresql_ops={"name_he": "gin_trgm_ops"},
        ),
        Index(
            "products_manufacturer_trgm",
            "manufacturer",
            postgresql_using="gin",
            postgresql_ops={"manufacturer": "gin_trgm_ops"},
        ),
        Index(
            "products_alt_names_trgm",
            "alt_names",
            postgresql_using="gin",
            postgresql_ops={"alt_names": "gin_trgm_ops"},
        ),
        Index("ix_products_chain_id", "chain_id"),
    )

    barcode: Mapped[str] = mapped_column(Text, primary_key=True)
    item_type: Mapped[int | None] = mapped_column(SmallInteger)
    chain_id: Mapped[int | None] = mapped_column(ForeignKey("chains.id"))
    name_he: Mapped[str | None] = mapped_column(Text)
    manufacturer: Mapped[str | None] = mapped_column(Text)
    brand: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    unit_qty: Mapped[Decimal | None]
    unit_type: Mapped[str | None] = mapped_column(Text)
    is_weighted: Mapped[bool] = mapped_column(Boolean, server_default=false())
    updated_at: Mapped[datetime | None]
    alt_names: Mapped[str | None] = mapped_column(Text)
    """Other chains' spellings the name does not show, joined by " | " (migration 0006;
    filled by the loader). For matching only; ``name_he`` is the displayed name."""

    chain: Mapped[Chain | None] = relationship()

    def __repr__(self) -> str:
        return f"Product(barcode={self.barcode!r})"
