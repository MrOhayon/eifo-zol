"""GET /v1/products/{barcode} (detail) and GET /v1/products/{barcode}/history.

Detail: the current price at every store inside the location filter, each store's
promotions valid now, and ``best_public_price`` / ``best_club_price`` from
:mod:`app.services.pricing`.

* Club prices are shown separately for every chain (``best_club_price`` is set whenever a
  valid club promotion beats the public price), so a non-member still sees what the club
  pays. Stores are sorted by ``best_public_price`` (contract), then distance (nearest
  first, online last), chain name and store id. ``club_chains`` is accepted (shared
  location dependency) but does not change the detail output.
* ``promotions`` lists the store's promotions on this item that are inside their date window
  and are shelf prices (``pricing.is_shelf_promo``), club promotions included, cheapest
  first. ``discounted_price`` is the per-unit price.
* ItemType 0 internal codes are matched only at stores of the chain that owns them.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter, location_filter
from app.api.stores import store_columns, store_from_row
from app.core.db import get_session
from app.models import Chain as ChainModel
from app.models import CurrentPrice, Product, Promotion, PromotionItem
from app.models import Store as StoreModel
from app.schemas.products import (
    HistoryResponse,
    ProductDetail,
    ProductInfo,
    Promo,
    StorePrice,
)
from app.services.basket import promo_out
from app.services.geo import in_range_stores
from app.services.history import DEFAULT_DAYS, MAX_DAYS, price_history, yearly_min
from app.services.pricing import (
    PromoTerms,
    best_prices,
    is_in_window,
    is_shelf_promo,
)
from app.services.products import get_product

router = APIRouter()

BarcodePath = Annotated[str, Path(min_length=1, max_length=64)]


def _get_product(session: Session, barcode: str) -> Product:
    """Exact key first, then the same digits with leading zeros removed/added (UPC-A
    scanned as EAN-13). The response carries the stored barcode."""
    product = get_product(session, barcode)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="product not found"
        )
    return product


def _product_info(product: Product) -> ProductInfo:
    return ProductInfo(
        barcode=product.barcode,
        name_he=product.name_he,
        manufacturer=product.manufacturer,
        item_type=product.item_type,
        chain_id=product.chain_id,
        unit_qty=product.unit_qty,
        unit_type=product.unit_type,
        brand=product.brand,
        category=product.category,
        is_weighted=bool(product.is_weighted),
    )


def _price_rows(session: Session, product: Product, loc: LocationFilter) -> list[Any]:
    in_range = in_range_stores(loc)
    stmt = (
        select(
            *store_columns(in_range),
            CurrentPrice.price,
            CurrentPrice.unit_price,
            CurrentPrice.observed_at,
        )
        .select_from(CurrentPrice)
        .join(in_range, in_range.c.store_id == CurrentPrice.store_id)
        .join(StoreModel, StoreModel.id == CurrentPrice.store_id)
        .join(ChainModel, ChainModel.id == StoreModel.chain_id)
        .where(CurrentPrice.barcode == product.barcode)
    )
    if product.chain_id is not None:
        stmt = stmt.where(StoreModel.chain_id == product.chain_id)
    return list(session.execute(stmt))


def _promos_by_store(
    session: Session, barcode: str, store_ids: list[int], at: datetime
) -> dict[int, list[PromoTerms]]:
    if not store_ids:
        return {}
    stmt = (
        select(Promotion)
        .join(PromotionItem, PromotionItem.promotion_id == Promotion.id)
        .where(
            PromotionItem.barcode == barcode,
            Promotion.store_id.in_(store_ids),
            or_(Promotion.starts_at.is_(None), Promotion.starts_at <= at),
            or_(Promotion.ends_at.is_(None), Promotion.ends_at >= at),
        )
        .order_by(Promotion.store_id, Promotion.id)
    )
    result: dict[int, list[PromoTerms]] = {}
    for promo in session.execute(stmt).scalars():
        result.setdefault(promo.store_id, []).append(PromoTerms.from_row(promo))
    return result


def _promo_sort_key(promo: Promo) -> tuple[int, Decimal, int]:
    price = promo.discounted_price
    return (1 if price is None else 0, price or Decimal(0), promo.id)


def _store_price(row: Any, promos: list[PromoTerms], at: datetime) -> StorePrice:
    list_price = Decimal(row.price)
    valid = [p for p in promos if is_in_window(p, at) and is_shelf_promo(p)]
    public, club = best_prices(list_price, valid, True, at=at)
    shown = sorted((promo_out(p, list_price) for p in valid), key=_promo_sort_key)
    return StorePrice(
        store=store_from_row(row),
        price=list_price,
        unit_price=None if row.unit_price is None else Decimal(row.unit_price),
        observed_at=row.observed_at,
        promotions=shown,
        best_public_price=public,
        best_club_price=club,
    )


def _sort_key(item: StorePrice) -> tuple[Decimal, int, float, str, int]:
    distance = item.store.distance_km
    return (
        item.best_public_price,
        1 if distance is None else 0,
        distance or 0.0,
        item.store.chain_name or "",
        item.store.id,
    )


@router.get(
    "/products/{barcode}",
    response_model=ProductDetail,
    responses={404: {"description": "Unknown barcode"}},
)
def product_detail(
    barcode: BarcodePath,
    session: Annotated[Session, Depends(get_session)],
    loc: Annotated[LocationFilter, Depends(location_filter)],
) -> ProductDetail:
    barcode = barcode.strip()
    product = _get_product(session, barcode)
    at = datetime.now(UTC)
    rows = _price_rows(session, product, loc)
    promos = _promos_by_store(session, product.barcode, [r.store_id for r in rows], at)
    prices = [_store_price(row, promos.get(row.store_id, []), at) for row in rows]
    prices.sort(key=_sort_key)
    return ProductDetail(
        product=_product_info(product),
        prices=prices,
        yearly_min=yearly_min(session, product.barcode),
    )


@router.get(
    "/products/{barcode}/history",
    response_model=HistoryResponse,
    responses={404: {"description": "Unknown barcode"}},
)
def product_history(
    barcode: BarcodePath,
    session: Annotated[Session, Depends(get_session)],
    days: Annotated[int, Query(ge=1, le=MAX_DAYS)] = DEFAULT_DAYS,
) -> HistoryResponse:
    barcode = barcode.strip()
    product = _get_product(session, barcode)
    return price_history(session, product.barcode, days)
