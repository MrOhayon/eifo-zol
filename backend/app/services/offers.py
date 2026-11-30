"""Current offers (list price + valid promotions) for many stores and barcodes at once.

Shared by the basket optimizer, favorites (``current_min_price``) and search
(``min_price``/``max_price``). Every lookup is a separate, explicitly bounded query:

1. :func:`in_range_store_ids` materialises the stores of the location filter (at most a few
   thousand ids) so later queries filter on literal ``store_id = ANY(:ids)`` arrays. A CTE
   over ``stores`` is estimated at a handful of rows, which made the planner nest-loop
   through every store's promotion items for each (store, barcode) pair.
2. :func:`current_offers` reads ``current_prices`` for ``barcode = ANY`` and
   ``store_id = ANY``.
3. :func:`promotions_by_offer` reads the promotions of those barcodes at those stores that
   are inside their date window, once, and groups them by ``(store_id, barcode)``.

:func:`best_public_ranges` answers "cheapest / dearest ``best_public_price`` per barcode in
range" (list price or a valid public promotion, per unit, as product detail reports it) in
one SQL statement, for search pages and favorites.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.models import CurrentPrice, Product, Promotion, PromotionItem, Store
from app.services import geo
from app.services.pricing import (
    ANY_QTY_THRESHOLD,
    BASKET_THRESHOLD_QTY,
    NO_PROMOTION_REWARD_TYPE,
    PromoTerms,
)

if TYPE_CHECKING:
    from app.api.deps import LocationFilter

OfferKey = tuple[int, str]
"""``(store_id, barcode)``."""


def in_range_store_ids(
    session: Session, loc: LocationFilter
) -> dict[int, float | None]:
    """``store_id -> distance_km`` (None without an origin and for online stores)."""
    stmt = geo.in_range_stores_select(loc)
    return {
        int(store_id): None if distance is None else float(distance)
        for store_id, distance in session.execute(stmt)
    }


def current_offers(
    session: Session, barcodes: Sequence[str], store_ids: Iterable[int]
) -> dict[OfferKey, Decimal]:
    """List price per ``(store_id, barcode)`` from ``current_prices``.

    ItemType 0 internal codes are kept only at stores of the chain that owns them.
    """
    ids = sorted(set(store_ids))
    codes = list(dict.fromkeys(barcodes))
    if not ids or not codes:
        return {}
    stmt = (
        select(CurrentPrice.store_id, CurrentPrice.barcode, CurrentPrice.price)
        .join(Store, Store.id == CurrentPrice.store_id)
        .join(Product, Product.barcode == CurrentPrice.barcode)
        .where(
            CurrentPrice.barcode.in_(codes),
            CurrentPrice.store_id.in_(ids),
            or_(Product.chain_id.is_(None), Product.chain_id == Store.chain_id),
        )
    )
    return {
        (store_id, barcode): price for store_id, barcode, price in session.execute(stmt)
    }


def promotions_by_offer(
    session: Session,
    barcodes: Sequence[str],
    store_ids: Iterable[int],
    at: datetime,
    *,
    public_only: bool = False,
) -> dict[OfferKey, list[PromoTerms]]:
    """Promotions inside their date window at ``at``, per ``(store_id, barcode)``.

    Structural validity (shelf price, club rules) is left to :mod:`app.services.pricing`;
    ``public_only`` drops club promotions in SQL. One ``PromoTerms`` object is shared by
    every barcode of the same promotion.
    """
    ids = sorted(set(store_ids))
    codes = list(dict.fromkeys(barcodes))
    if not ids or not codes:
        return {}
    stmt = (
        select(
            PromotionItem.barcode,
            Promotion.store_id,
            Promotion.id,
            Promotion.description,
            Promotion.min_qty,
            Promotion.max_qty,
            Promotion.discounted_price,
            Promotion.discount_rate,
            Promotion.reward_type,
            Promotion.club_only,
            Promotion.is_gift,
            Promotion.starts_at,
            Promotion.ends_at,
        )
        .join(Promotion, Promotion.id == PromotionItem.promotion_id)
        .where(
            PromotionItem.barcode.in_(codes),
            Promotion.store_id.in_(ids),
            or_(Promotion.starts_at.is_(None), Promotion.starts_at <= at),
            or_(Promotion.ends_at.is_(None), Promotion.ends_at >= at),
        )
    )
    if public_only:
        stmt = stmt.where(Promotion.club_only.is_not(True))
    terms: dict[int, PromoTerms] = {}
    result: dict[OfferKey, list[PromoTerms]] = {}
    # Plain tuples: at scale this loop sees tens of thousands of rows.
    for (
        barcode,
        store_id,
        promo_id,
        description,
        min_qty,
        max_qty,
        discounted_price,
        discount_rate,
        reward_type,
        club_only,
        is_gift,
        starts_at,
        ends_at,
    ) in session.execute(stmt):
        promo = terms.get(promo_id)
        if promo is None:
            promo = terms[promo_id] = PromoTerms(
                id=promo_id,
                discounted_price=discounted_price,
                min_qty=min_qty,
                max_qty=max_qty,
                discount_rate=discount_rate,
                reward_type=reward_type,
                club_only=bool(club_only),
                is_gift=bool(is_gift),
                starts_at=starts_at,
                ends_at=ends_at,
                description=description,
            )
        key = (store_id, barcode)
        bucket = result.get(key)
        if bucket is None:
            result[key] = [promo]
        else:
            bucket.append(promo)
    return result


@dataclass(frozen=True, slots=True)
class PriceRange:
    """``best_public_price`` range of one barcode over the stores in range."""

    min_price: Decimal
    max_price: Decimal
    store_count: int


# Per (store, barcode): the best per-unit price a non-member pays, in SQL. Mirrors
# ``pricing.best_prices(list_price, promos, False)[0]`` (see best_public_ranges).
_BEST_PUBLIC_SQL = text(
    """
    WITH offers AS MATERIALIZED (
        SELECT cp.store_id, cp.barcode, cp.price
        FROM current_prices cp
        JOIN stores s ON s.id = cp.store_id
        JOIN products pr ON pr.barcode = cp.barcode
        WHERE cp.barcode = ANY(:codes) AND cp.store_id = ANY(:ids)
          AND (pr.chain_id IS NULL OR pr.chain_id = s.chain_id)
    ),
    promo_units AS MATERIALIZED (
        SELECT pi.barcode, p.store_id,
               round(p.discounted_price, 2) AS unit_price,
               CASE WHEN p.discounted_price IS NULL THEN p.discount_rate END AS rate
        FROM promotion_items pi
        JOIN promotions p ON p.id = pi.promotion_id
        WHERE pi.barcode = ANY(:codes) AND p.store_id = ANY(:ids)
          AND p.club_only IS NOT TRUE
          AND (p.starts_at IS NULL OR p.starts_at <= :at)
          AND (p.ends_at IS NULL OR p.ends_at >= :at)
          AND p.reward_type IS DISTINCT FROM :no_promo
          AND p.is_gift IS NOT TRUE
          AND (p.min_qty IS NULL OR p.min_qty < :basket_threshold)
          AND (p.max_qty IS NULL OR p.max_qty > 0)
          AND (
              p.discounted_price > 0
              OR (
                  p.discounted_price IS NULL
                  AND p.discount_rate > 0 AND p.discount_rate < 100
                  AND (p.min_qty IS NULL OR p.min_qty < :any_qty OR p.min_qty = 1)
              )
          )
    ),
    best AS (
        SELECT o.barcode,
               LEAST(
                   round(o.price, 2),
                   min(LEAST(pu.unit_price, round(o.price * (100 - pu.rate) / 100, 2)))
               ) AS best
        FROM offers o
        LEFT JOIN promo_units pu ON pu.store_id = o.store_id AND pu.barcode = o.barcode
        GROUP BY o.barcode, o.store_id, o.price
    )
    SELECT barcode, min(best) AS min_price, max(best) AS max_price, count(*) AS n
    FROM best
    GROUP BY barcode
    """
)


def best_public_ranges(
    session: Session,
    barcodes: Sequence[str],
    loc: LocationFilter,
    at: datetime,
    *,
    store_ids: Iterable[int] | None = None,
) -> dict[str, PriceRange]:
    """Per barcode: min/max ``best_public_price`` and store count inside ``loc``.

    ``best_public_price`` is the per-unit price a non-member pays at best: the list price or
    a valid public promotion (bundles at their per-unit price, percent promos on one unit),
    rounded to cents, as product detail reports it. Barcodes no store in range sells are
    absent. ``store_ids`` skips the location lookup when the caller already has it.

    Computed in SQL, because search and favorites price up to 100 / 500 barcodes over every
    store in range. It applies the rules of :func:`app.services.pricing.is_valid_promo` and
    :func:`~app.services.pricing.best_unit_price` with ``club_allowed=False``. The per-unit
    promo price is ``round(discounted_price, 2)``; pricing's "N ב-X" bundle recovery gives
    ``round(X / N, 2)``, the same cents whenever the stored per-unit price is ``X / N`` to 4
    decimals (the parser's rule since migration 0003).
    """
    codes = list(dict.fromkeys(barcodes))
    if not codes:
        return {}
    ids = (
        sorted(set(store_ids))
        if store_ids is not None
        else sorted(in_range_store_ids(session, loc))
    )
    if not ids:
        return {}
    rows = session.execute(
        _BEST_PUBLIC_SQL,
        {
            "codes": codes,
            "ids": ids,
            "at": at,
            "no_promo": NO_PROMOTION_REWARD_TYPE,
            "basket_threshold": BASKET_THRESHOLD_QTY,
            "any_qty": ANY_QTY_THRESHOLD,
        },
    )
    return {
        barcode: PriceRange(
            min_price=Decimal(low), max_price=Decimal(high), store_count=int(n)
        )
        for barcode, low, high, n in rows
    }
