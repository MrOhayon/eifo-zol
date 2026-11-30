"""Basket optimizer (phase 1): which single store sells the whole list cheapest.

For every store inside the location filter (docs/contracts.md section 5, ``POST /v1/basket``):

* each requested barcode is priced with :func:`app.services.pricing.effective_line`
  (list price vs. every valid promotion of that store, club promos only for chains in
  ``club_chains``);
* barcodes the store does not sell are reported in ``missing`` and each adds
  ``MISSING_ITEM_PENALTY`` to the score: ``score = total + penalty * len(missing)``;
* ``penalty`` in the response is that per-item rate;
* stores are sorted by score, then total, then distance (unknown last), then id, and the
  first 20 are returned. Only stores that sell at least one requested item are listed.

ItemType 0 products (``int:<chain_code>:<ItemCode>``) only match stores of their own
chain.

Query plan (:mod:`app.services.offers`): the in-range store ids are read first, then the
current prices and the valid promotions of the requested barcodes at exactly those stores,
each with literal ``ANY`` arrays. Every store is scored with plain ``Decimal`` arithmetic;
API objects (store details, product names, lines) are built only for the stores returned.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Chain, Product, Store
from app.schemas.basket import BasketLine, BasketResponse, BasketStore
from app.schemas.catalog import Store as StoreOut
from app.schemas.products import Promo
from app.services import geo
from app.services.offers import current_offers, in_range_store_ids, promotions_by_offer
from app.services.pricing import (
    LineResult,
    PromoTerms,
    display_unit_price,
    effective_line,
    money,
)

if TYPE_CHECKING:
    from app.api.deps import LocationFilter

MAX_STORES = 20
ZERO = Decimal(0)


def merge_items(items: Iterable[tuple[str, Decimal]]) -> dict[str, Decimal]:
    """Strip barcodes, drop empty ones and sum the qty of duplicates (first-seen order)."""
    merged: dict[str, Decimal] = {}
    for barcode, qty in items:
        code = str(barcode).strip()
        if not code:
            continue
        merged[code] = merged.get(code, ZERO) + Decimal(qty)
    return {code: qty for code, qty in merged.items() if qty > ZERO}


def promo_out(promo: PromoTerms, list_price: Decimal) -> Promo:
    """API ``Promo`` with ``discounted_price`` per unit and the bundle size used."""
    return Promo(
        id=promo.id,
        description=promo.description,
        min_qty=promo.effective_min_qty,
        discounted_price=display_unit_price(promo, list_price),
        club_only=promo.club_only,
        starts_at=promo.starts_at,
        ends_at=promo.ends_at,
    )


@dataclass(slots=True)
class ScoredStore:
    """One store's basket before it is turned into API objects."""

    store_id: int
    chain_id: int
    distance_km: float | None
    total: Decimal = ZERO
    score: Decimal = ZERO
    missing: list[str] = field(default_factory=list)
    lines: list[tuple[str, Decimal, Decimal, LineResult]] = field(default_factory=list)
    """``(barcode, qty, list price, result)`` in request order."""

    def sort_key(self) -> tuple[Decimal, Decimal, int, float, int]:
        distance = self.distance_km
        return (
            self.score,
            self.total,
            1 if distance is None else 0,
            0.0 if distance is None else distance,
            self.store_id,
        )


def score_stores(
    wanted: Mapping[str, Decimal],
    distances: Mapping[int, float | None],
    chain_of: Mapping[int, int],
    offers: Mapping[tuple[int, str], Decimal],
    promos: Mapping[tuple[int, str], list[PromoTerms]],
    *,
    club_chains: frozenset[int],
    penalty: Decimal,
    at: datetime,
) -> list[ScoredStore]:
    """Score every store that sells at least one wanted barcode, best first."""
    selling = sorted({store_id for store_id, _ in offers})
    scored: list[ScoredStore] = []
    for store_id in selling:
        chain_id = chain_of[store_id]
        entry = ScoredStore(
            store_id=store_id, chain_id=chain_id, distance_km=distances.get(store_id)
        )
        club_allowed = chain_id in club_chains
        total = ZERO
        for barcode, qty in wanted.items():
            key = (store_id, barcode)
            list_price = offers.get(key)
            if list_price is None:
                entry.missing.append(barcode)
                continue
            result = effective_line(
                list_price,
                qty,
                promos.get(key, ()),
                club_allowed=club_allowed,
                at=at,
            )
            total += result.total
            entry.lines.append((barcode, qty, list_price, result))
        entry.total = money(total)
        entry.score = money(total + penalty * len(entry.missing))
        scored.append(entry)
    scored.sort(key=ScoredStore.sort_key)
    return scored


def _store_details(session: Session, entries: list[ScoredStore]) -> dict[int, StoreOut]:
    if not entries:
        return {}
    distances = {e.store_id: e.distance_km for e in entries}
    rows = session.execute(
        select(
            Store.id,
            Store.chain_id,
            Chain.name_he.label("chain_name"),
            Store.store_code,
            Store.name,
            Store.city,
            Store.address,
            Store.channel,
            geo.geog_lat(Store.geom).label("lat"),
            geo.geog_lon(Store.geom).label("lon"),
        )
        .join(Chain, Chain.id == Store.chain_id)
        .where(Store.id.in_(list(distances)))
    )
    return {
        row.id: StoreOut(
            id=row.id,
            chain_id=row.chain_id,
            chain_name=row.chain_name,
            store_code=row.store_code,
            name=row.name,
            city=row.city,
            address=row.address,
            channel=row.channel,
            lat=row.lat,
            lon=row.lon,
            distance_km=distances[row.id],
        )
        for row in rows
    }


def _basket_store(
    entry: ScoredStore,
    store: StoreOut,
    names: Mapping[str, str | None],
    rate: Decimal,
) -> BasketStore:
    return BasketStore(
        store=store,
        total=entry.total,
        available_count=len(entry.lines),
        missing=entry.missing,
        penalty=rate,
        score=entry.score,
        lines=[
            BasketLine(
                barcode=barcode,
                name_he=names.get(barcode),
                qty=qty,
                unit_price=money(list_price),
                line_total=result.total,
                promo_applied=None
                if result.promo is None
                else promo_out(result.promo, list_price),
            )
            for barcode, qty, list_price, result in entry.lines
        ],
    )


def compute_basket(
    session: Session,
    items: list[tuple[str, Decimal]],
    loc: LocationFilter,
    club_chains: Iterable[int],
    *,
    at: datetime | None = None,
    penalty: Decimal | None = None,
    limit: int = MAX_STORES,
) -> BasketResponse:
    """Cheapest stores for ``items`` (barcode, qty) inside ``loc``.

    ``club_chains``: chain ids whose club promotions the shopper may use. ``at`` (default
    now, UTC) is the moment promotions must be valid at. ``penalty`` defaults to
    ``settings.missing_item_penalty``.
    """
    wanted = merge_items(items)
    if not wanted:
        return BasketResponse(stores=[], items_count=0)
    when = at if at is not None else datetime.now(UTC)
    rate = money(settings.missing_item_penalty if penalty is None else penalty)
    codes = list(wanted)

    distances = in_range_store_ids(session, loc)
    offers = current_offers(session, codes, distances)
    if not offers:
        return BasketResponse(stores=[], items_count=len(wanted))
    selling = sorted({store_id for store_id, _ in offers})
    promos = promotions_by_offer(session, codes, selling, when)
    chain_of = {
        int(store_id): int(chain_id)
        for store_id, chain_id in session.execute(
            select(Store.id, Store.chain_id).where(Store.id.in_(selling))
        )
    }
    scored = score_stores(
        wanted,
        distances,
        chain_of,
        offers,
        promos,
        club_chains=frozenset(int(c) for c in club_chains),
        penalty=rate,
        at=when,
    )[:limit]

    stores = _store_details(session, scored)
    names = {
        barcode: name
        for barcode, name in session.execute(
            select(Product.barcode, Product.name_he).where(Product.barcode.in_(codes))
        )
    }
    return BasketResponse(
        stores=[_basket_store(e, stores[e.store_id], names, rate) for e in scored],
        items_count=len(wanted),
    )
