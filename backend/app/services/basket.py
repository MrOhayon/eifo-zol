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

Free-text items (``q`` instead of ``barcode``) are resolved per store by
:mod:`app.services.basket_match`: the reference product where the store sells it
(``match = "exact"``), else the store's own closest product (``match = "similar"``; ties
of bucket and pack size go to the lowest effective price for the requested qty), else
the item is missing there and ``missing`` lists the ``q``.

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
from app.schemas.basket import BasketLine, BasketResponse, BasketStore, MatchKind
from app.schemas.catalog import Store as StoreOut
from app.schemas.products import Promo
from app.services import geo
from app.services.basket_match import Candidate, match_queries
from app.services.offers import current_offers, in_range_store_ids, promotions_by_offer
from app.services.pricing import (
    LineResult,
    PromoTerms,
    display_unit_price,
    effective_line,
    money,
)
from app.services.search import normalize_query

if TYPE_CHECKING:
    from app.api.deps import LocationFilter

MAX_STORES = 20
ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class QueryItem:
    """A free-text basket item (``{"q": ..., "qty": ...}``)."""

    q: str
    qty: Decimal


@dataclass(frozen=True, slots=True)
class Slot:
    """One distinct requested item: a barcode or a normalized free-text query."""

    barcode: str | None
    query: str | None
    qty: Decimal

    @property
    def label(self) -> str:
        """What ``missing`` reports: the barcode, or the ``q`` as normalized."""
        return self.barcode if self.barcode is not None else str(self.query)


BasketInput = tuple[str, Decimal] | QueryItem


def merge_items(items: Iterable[tuple[str, Decimal]]) -> dict[str, Decimal]:
    """Strip barcodes, drop empty ones and sum the qty of duplicates (first-seen order)."""
    merged: dict[str, Decimal] = {}
    for barcode, qty in items:
        code = str(barcode).strip()
        if not code:
            continue
        merged[code] = merged.get(code, ZERO) + Decimal(qty)
    return {code: qty for code, qty in merged.items() if qty > ZERO}


def merge_slots(items: Iterable[BasketInput]) -> list[Slot]:
    """Barcode tuples and :class:`QueryItem` s merged into distinct slots.

    Barcodes are stripped, queries normalized like search; empty keys are dropped and
    duplicates (same barcode, or same query) sum their qty, in first-seen order. A barcode
    and a query never merge with each other.
    """
    merged: dict[tuple[str, str], Decimal] = {}
    for item in items:
        if isinstance(item, QueryItem):
            key = ("q", normalize_query(item.q))
            qty = item.qty
        else:
            barcode, qty = item
            key = ("b", str(barcode).strip())
        if not key[1]:
            continue
        merged[key] = merged.get(key, ZERO) + Decimal(qty)
    return [
        Slot(
            barcode=value if kind == "b" else None,
            query=value if kind == "q" else None,
            qty=qty,
        )
        for (kind, value), qty in merged.items()
        if qty > ZERO
    ]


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
class PricedLine:
    """One slot priced at one store."""

    slot: Slot
    barcode: str
    list_price: Decimal
    result: LineResult
    match: MatchKind | None
    """None for barcode items."""
    qty: Decimal
    """Priced qty: the slot's, times the candidate's pack factor ("שישית" -> 6)."""


@dataclass(slots=True)
class ScoredStore:
    """One store's basket before it is turned into API objects."""

    store_id: int
    chain_id: int
    distance_km: float | None
    total: Decimal = ZERO
    score: Decimal = ZERO
    missing: list[str] = field(default_factory=list)
    lines: list[PricedLine] = field(default_factory=list)
    """In request order."""

    def sort_key(self) -> tuple[Decimal, Decimal, int, float, int]:
        distance = self.distance_km
        return (
            self.score,
            self.total,
            1 if distance is None else 0,
            0.0 if distance is None else distance,
            self.store_id,
        )


def _price_candidates(
    store_id: int,
    candidates: list[Candidate],
    qty: Decimal,
    promos: Mapping[tuple[int, str], list[PromoTerms]],
    *,
    club_allowed: bool,
    at: datetime,
) -> tuple[Candidate, LineResult]:
    """The candidate with the lowest effective line total (then list price, barcode)."""
    best: tuple[Decimal, Decimal, str] | None = None
    chosen: tuple[Candidate, LineResult] | None = None
    for cand in candidates:
        result = effective_line(
            cand.price,
            qty * cand.qty_factor,
            promos.get((store_id, cand.barcode), ()),
            club_allowed=club_allowed,
            at=at,
        )
        key = (result.total, cand.price, cand.barcode)
        if best is None or key < best:
            best, chosen = key, (cand, result)
    assert chosen is not None
    return chosen


def score_stores(
    slots: list[Slot],
    distances: Mapping[int, float | None],
    chain_of: Mapping[int, int],
    offers: Mapping[tuple[int, str], Decimal],
    matches: Mapping[int, Mapping[int, list[Candidate]]],
    promos: Mapping[tuple[int, str], list[PromoTerms]],
    *,
    club_chains: frozenset[int],
    penalty: Decimal,
    at: datetime,
) -> list[ScoredStore]:
    """Score every store that sells at least one wanted item, best first.

    ``offers``: list price per ``(store_id, barcode)`` for barcode slots. ``matches``:
    per slot index of a query slot, ``store_id -> candidates``.
    """
    selling = {store_id for store_id, _ in offers}
    for per_store in matches.values():
        selling.update(per_store)
    scored: list[ScoredStore] = []
    for store_id in sorted(selling):
        chain_id = chain_of[store_id]
        entry = ScoredStore(
            store_id=store_id, chain_id=chain_id, distance_km=distances.get(store_id)
        )
        club_allowed = chain_id in club_chains
        total = ZERO
        for index, slot in enumerate(slots):
            if slot.barcode is not None:
                list_price = offers.get((store_id, slot.barcode))
                if list_price is None:
                    entry.missing.append(slot.label)
                    continue
                result = effective_line(
                    list_price,
                    slot.qty,
                    promos.get((store_id, slot.barcode), ()),
                    club_allowed=club_allowed,
                    at=at,
                )
                line = PricedLine(
                    slot, slot.barcode, list_price, result, None, slot.qty
                )
            else:
                candidates = matches.get(index, {}).get(store_id)
                if not candidates:
                    entry.missing.append(slot.label)
                    continue
                cand, result = _price_candidates(
                    store_id,
                    candidates,
                    slot.qty,
                    promos,
                    club_allowed=club_allowed,
                    at=at,
                )
                line = PricedLine(
                    slot,
                    cand.barcode,
                    cand.price,
                    result,
                    "exact" if cand.exact else "similar",
                    slot.qty * cand.qty_factor,
                )
            total += line.result.total
            entry.lines.append(line)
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
                barcode=line.barcode,
                name_he=names.get(line.barcode),
                qty=line.qty,
                unit_price=money(line.list_price),
                line_total=line.result.total,
                promo_applied=None
                if line.result.promo is None
                else promo_out(line.result.promo, line.list_price),
                query=line.slot.query,
                match=line.match,
            )
            for line in entry.lines
        ],
    )


def compute_basket(
    session: Session,
    items: Iterable[BasketInput],
    loc: LocationFilter,
    club_chains: Iterable[int],
    *,
    at: datetime | None = None,
    penalty: Decimal | None = None,
    limit: int = MAX_STORES,
) -> BasketResponse:
    """Cheapest stores for ``items`` inside ``loc``.

    ``items``: ``(barcode, qty)`` tuples and/or :class:`QueryItem` free-text items.
    ``club_chains``: chain ids whose club promotions the shopper may use. ``at`` (default
    now, UTC) is the moment promotions must be valid at. ``penalty`` defaults to
    ``settings.missing_item_penalty``.
    """
    slots = merge_slots(items)
    if not slots:
        return BasketResponse(stores=[], items_count=0)
    when = at if at is not None else datetime.now(UTC)
    rate = money(settings.missing_item_penalty if penalty is None else penalty)
    codes = [s.barcode for s in slots if s.barcode is not None]
    query_slots = [(i, s.query) for i, s in enumerate(slots) if s.query is not None]

    distances = in_range_store_ids(session, loc)
    offers = current_offers(session, codes, distances)
    matches: dict[int, dict[int, list[Candidate]]] = {}
    if query_slots:
        found = match_queries(session, [str(q) for _, q in query_slots], distances)
        matches = {
            index: per_store
            for (index, _), per_store in zip(query_slots, found, strict=True)
            if per_store
        }
    selling = {store_id for store_id, _ in offers}
    priced_codes = set(codes)
    for per_store in matches.values():
        selling.update(per_store)
        for candidates in per_store.values():
            priced_codes.update(c.barcode for c in candidates)
    if not selling:
        return BasketResponse(stores=[], items_count=len(slots))
    promos = promotions_by_offer(session, sorted(priced_codes), selling, when)
    chain_of = {
        int(store_id): int(chain_id)
        for store_id, chain_id in session.execute(
            select(Store.id, Store.chain_id).where(Store.id.in_(sorted(selling)))
        )
    }
    scored = score_stores(
        slots,
        distances,
        chain_of,
        offers,
        matches,
        promos,
        club_chains=frozenset(int(c) for c in club_chains),
        penalty=rate,
        at=when,
    )[:limit]

    stores = _store_details(session, scored)
    shown = sorted({line.barcode for e in scored for line in e.lines})
    names = {
        barcode: name
        for barcode, name in session.execute(
            select(Product.barcode, Product.name_he).where(Product.barcode.in_(shown))
        )
    }
    return BasketResponse(
        stores=[_basket_store(e, stores[e.store_id], names, rate) for e in scored],
        items_count=len(slots),
    )
