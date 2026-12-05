"""Basket optimizer (phase 1): which single store sells the whole list cheapest.

For every store inside the location filter (docs/contracts.md section 5, ``POST /v1/basket``):

* each requested barcode is priced with :func:`app.services.pricing.effective_line`
  (list price vs. every valid promotion of that store, club promos only for chains in
  ``club_chains``);
* barcodes the store does not sell are reported in ``missing`` and each adds
  ``MISSING_ITEM_PENALTY`` to the score: ``score = total + penalty * len(missing)``;
* ``penalty`` in the response is that per-item rate;
* stores are sorted by coverage first (fewest missing items), then score, then total,
  then distance (unknown last), then id, and the first 20 are returned: a store that has
  1 of 31 items never displaces one that has 30, however cheap its partial total. Only
  stores that sell at least one requested item are listed.

Quantities (:func:`priced_qty`): an item may say what its qty counts with ``unit``:
``"g"`` / ``"kg"`` / ``"ml"`` / ``"l"`` (an amount) or ``"unit"`` (pieces). A weighed
product is priced in kg; a packaged one in the whole number of packs closest to the
amount, at least one (:func:`whole_packs`: 750 g of bread is one 900 g loaf, 1 L of oil
one 750 ml bottle, 1 kg of pasta two 500 g bags). Pieces fill multi-packs when they are
at least half a pack: 12 eggs are one 12-pack, but 2 "טיטולים" are two packs; an item
that names a pack ("3 שישיות מים") always counts packs; "לחמניות" x 6 is one bag of six
and "פיתה" x 5 one bag of pitas (the count from any chain's spelling of the bag, else
its weight: :data:`PIECE_GRAMS`). Without ``unit`` a barcode item's qty is the
number of packs as before, except that a fraction of a packaged product (an older client
sends "750 גרם" as 0.75) is rounded up to whole packs; a free-text item's qty is also
read as pieces when it is at least half the matched product's pack count ("ביצים" x 12 =
one 12-pack, x 2 = two packs).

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
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from math import ceil, floor
from typing import TYPE_CHECKING

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Chain, Product, Store
from app.schemas.basket import BasketLine, BasketResponse, BasketStore, MatchKind
from app.schemas.catalog import Store as StoreOut
from app.schemas.products import Promo
from app.services import geo
from app.services.basket_match import (
    FEW_ITEMS,
    IRREGULAR_FORMS,
    MAX_BOTTLE_ML,
    Candidate,
    ProductShape,
    SizeHint,
    head_index,
    match_queries,
    names_pack,
    product_shape,
    split_size,
    token_forms,
)
from app.services.names import display_name, display_size
from app.services.offers import current_offers, in_range_store_ids, promotions_by_offer
from app.services.pricing import (
    LineResult,
    PromoTerms,
    display_unit_price,
    effective_line,
    money,
)
from app.services.text import MAX_TOKENS, normalize_query

if TYPE_CHECKING:
    from app.api.deps import LocationFilter

MAX_STORES = 20
REF_RADIUS_KM = 25.0
"""The reference product of a free-text item is chosen among the stores within this
radius of the origin (or the requested one, when larger): the same store then prices the
same product whether the family looks 5, 10 or 20 km around (location-6)."""
ZERO = Decimal(0)
ONE = Decimal(1)
KG = Decimal("0.001")

MIN_SCALED_TARGET = 500
"""Only a reference of 500 g / 500 ml or more (meat, flour, oil) is matched in amount by
several smaller packs; one snack bag stands in for another of any size."""
MAX_SUBSTITUTE_PACKS = 4
"""A substitute is bought in up to this many packs to match the reference's size; a
bigger gap means the sizes are not comparable, and one pack is priced."""
UNIT_AMOUNTS = {"g": ("m", 1), "kg": ("m", 1000), "ml": ("v", 1), "l": ("v", 1000)}
"""``unit`` values that make ``qty`` an amount: (dimension, factor to g / ml)."""
PIECE_KG = {
    "סטייק": Decimal("0.3"),
    "אנטריקוט": Decimal("0.3"),
    "פרגית": Decimal("0.15"),
    "חזה": Decimal("0.3"),
    "שניצל": Decimal("0.12"),
    "המבורגר": Decimal("0.125"),
    "נקניקיה": Decimal("0.06"),
    "נקניקייה": Decimal("0.06"),
    "קציצה": Decimal("0.05"),
    "קבב": Decimal("0.07"),
    "פילה": Decimal("0.2"),
    "כרע": Decimal("0.35"),
    "כרעיים": Decimal("0.35"),
    "שוק": Decimal("0.25"),
    "שוקיים": Decimal("0.25"),
    "כנף": Decimal("0.1"),
    "כנפיים": Decimal("0.1"),
    "עוף": Decimal("1.8"),
    "אבוקדו": Decimal("0.25"),
    "תפוח": Decimal("0.2"),
    "בננה": Decimal("0.18"),
    "עגבניה": Decimal("0.15"),
    "מלפפון": Decimal("0.15"),
    "בצל": Decimal("0.15"),
    "פלפל": Decimal("0.2"),
    "גזר": Decimal("0.1"),
    "לימון": Decimal("0.12"),
    "תפוז": Decimal("0.25"),
    "קישוא": Decimal("0.2"),
    "חציל": Decimal("0.35"),
    "בטטה": Decimal("0.3"),
    "אגס": Decimal("0.18"),
    "אפרסק": Decimal("0.15"),
    "נקטרינה": Decimal("0.15"),
    "קלמנטינה": Decimal("0.1"),
    "מנגו": Decimal("0.35"),
    "רימון": Decimal("0.35"),
    "מלון": Decimal("1.5"),
    "אבטיח": Decimal("6"),
    "כרוב": Decimal("1.2"),
}
"""Typical weight of one piece of meat, fish or produce, for a count of pieces
("סטייקים" x 2 pieces = 0.6 kg, not 2 kg; 6 "שניצל" are one 700 g pack, not six).
Looked up by the head noun only: "חזה עוף" is a breast, not a whole "עוף"."""
MIN_PIECE_COUNT = 3
"""A count without ``unit`` of an item with a piece weight is pieces from this many on
("נקניקיות" x 10 is ten sausages); a smaller one stays packs ("שניצל" x 2)."""
PIECE_SLACK = 0.15
"""Pieces may overfill the packs bought by this fraction of a pack: 6 schnitzels of
about 120 g are one 700 g pack, not two."""


@dataclass(frozen=True, slots=True)
class QueryItem:
    """A free-text basket item (``{"q": ..., "qty": ..., "unit": ...}``)."""

    q: str
    qty: Decimal
    unit: str | None = None


@dataclass(frozen=True, slots=True)
class BarcodeItem:
    """A barcode basket item with a ``unit`` (a plain ``(barcode, qty)`` tuple has none)."""

    barcode: str
    qty: Decimal
    unit: str | None = None


@dataclass(frozen=True, slots=True)
class Slot:
    """One distinct requested item: a barcode or a normalized free-text query."""

    barcode: str | None
    query: str | None
    qty: Decimal
    unit: str | None = None

    @property
    def label(self) -> str:
        """What ``missing`` reports: the barcode, or the ``q`` as normalized."""
        return self.barcode if self.barcode is not None else str(self.query)


BasketInput = tuple[str, Decimal] | BarcodeItem | QueryItem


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
    duplicates (same barcode, or same query, with the same ``unit``) sum their qty, in
    first-seen order. A barcode and a query never merge with each other.
    """
    merged: dict[tuple[str, str, str | None], Decimal] = {}
    for item in items:
        if isinstance(item, QueryItem):
            key = ("q", normalize_query(item.q), item.unit)
            qty = item.qty
        elif isinstance(item, BarcodeItem):
            key = ("b", str(item.barcode).strip(), item.unit)
            qty = item.qty
        else:
            barcode, qty = item
            key = ("b", str(barcode).strip(), None)
        if not key[1]:
            continue
        merged[key] = merged.get(key, ZERO) + Decimal(qty)
    return [
        Slot(
            barcode=value if kind == "b" else None,
            query=value if kind == "q" else None,
            qty=qty,
            unit=unit,
        )
        for (kind, value, unit), qty in merged.items()
        if qty > ZERO
    ]


def sized_slot(slot: Slot) -> Slot:
    """A free-text item whose ``q`` names a weight or volume and whose qty has no unit
    counts that size: "קוקה קולה 1.5 ליטר" x 6 is 9 L, priced like ``{"qty": 9000,
    "unit": "ml"}`` (six 1.5 L bottles, nine 1 L ones). Not for an item that names a pack
    ("שישיית מים 1.5 ליטר" counts six-packs) or a bare number ("קולה 1.5")."""
    if slot.query is None or slot.unit is not None or names_pack(slot.query):
        return slot
    _, _, hint = split_size(normalize_query(slot.query).split(" ")[:MAX_TOKENS])
    if hint is None or hint.dim not in ("m", "v"):
        return slot
    amount = slot.qty * Decimal(str(hint.value))
    return replace(slot, qty=amount, unit="g" if hint.dim == "m" else "ml")


def _kg(value: Decimal) -> Decimal:
    return max(value.quantize(KG), KG).normalize()


def piece_kg(query: str | None) -> Decimal | None:
    """Typical weight of one piece named by ``query`` (:data:`PIECE_KG`), if known.

    Only the head noun counts, in its construct forms when a word follows it ("תפוחי
    אדמה" -> "תפוח"): "כרעיים עוף" is a leg, never the whole chicken of "עוף".
    """
    if not query:
        return None
    tokens = normalize_query(query).split(" ")
    head = head_index(tokens)
    if head is None:
        return None
    for form in token_forms(tokens[head], construct=head < len(tokens) - 1):
        if form in PIECE_KG:
            return PIECE_KG[form]
    return None


def counts_pieces(slot: Slot, piece_weight: Decimal | None) -> bool:
    """The qty of a free-text item counts pieces of ``piece_weight`` each: with ``unit``
    "unit", or a bare count of at least :data:`MIN_PIECE_COUNT` ("נקניקיות" x 10). Not for
    an item that names a pack ("2 מארזי שניצל")."""
    if piece_weight is None or slot.query is None or names_pack(slot.query):
        return False
    if slot.unit == "unit":
        return True
    return slot.unit is None and slot.qty >= MIN_PIECE_COUNT


def singular_head(query: str | None) -> bool:
    """The head noun of ``query`` is one of :data:`PIECE_NOUNS` ("ביצה"): a count of it
    is pieces, never packs. Other singular-looking heads ("נייר טואלט", "במבה") keep the
    "a small count is packs" rule."""
    if not query:
        return False
    tokens = normalize_query(query).split(" ")
    head = head_index(tokens)
    return head is not None and tokens[head] in PIECE_NOUNS


PIECE_GRAMS = {"פיתה": 70.0, "לחמניה": 75.0, "לחמנייה": 75.0}
"""Typical weight of one piece of bread sold in bags, for a bag whose name gives no
count ("פיתות" x 10 of a 500 g bag is two bags, not ten)."""
PIECE_NOUNS = frozenset(IRREGULAR_FORMS) | frozenset(PIECE_GRAMS)
"""Singular nouns of a piece sold in multi-packs ("ביצה" x 2 is one carton, "פיתה" x 5
one bag)."""


def piece_grams(query: str | None) -> float | None:
    """Weight of one piece named by the head noun of ``query`` (:data:`PIECE_GRAMS`)."""
    if not query:
        return None
    tokens = normalize_query(query).split(" ")
    head = head_index(tokens)
    if head is None:
        return None
    for form in token_forms(tokens[head], construct=head < len(tokens) - 1):
        if form in PIECE_GRAMS:
            return PIECE_GRAMS[form]
    return None


def bag_of_pieces(
    shape: ProductShape | None, grams: float | None
) -> ProductShape | None:
    """``shape`` with a piece count estimated from its weight when the item counts
    pieces of bread (``grams`` each) and no spelling of the bag gives one: a 500 g bag
    of pitas holds about seven."""
    if (
        shape is None
        or grams is None
        or shape.weighted
        or shape.pack > 1
        or shape.dim != "m"
        or not shape.size
    ):
        return shape
    count = round(shape.size / grams)
    return replace(shape, pack=count) if count >= 2 else shape


def whole_packs(ratio: float) -> int:
    """Packs closest to an amount of ``ratio`` packs, at least one: 1 L of oil is one
    750 ml bottle, not two; 1 kg of pasta two 500 g bags; 1.5 L two 1 L bottles.

    Halfway, the smaller count wins unless it is a single pack: 500 g of cheese is two
    200 g packs (400 g, as a store selling the 400 g pack prices it), not three; one 1 L
    bottle would fall a third short of 1.5 L."""
    down = floor(ratio + 1e-9)
    if ratio - down > 0.5 + 1e-9 or (abs(ratio - down - 0.5) <= 1e-9 and down < 2):
        return max(1, down + 1)
    return max(1, down)


def priced_qty(
    qty: Decimal,
    unit: str | None,
    shape: ProductShape | None,
    *,
    pieces: bool,
    factor: int = 1,
    exact: bool = True,
    target_dim: str | None = None,
    target_size: float | None = None,
    piece_weight: Decimal | None = None,
    packs: bool = False,
    singular: bool = False,
    piece_count: bool = False,
) -> Decimal:
    """The qty to price of one product: kg for a weighed one, else whole packs.

    ``singular``: the item names one piece ("ביצה" x 2), so any count of pieces fills
    multi-packs: two eggs are one carton, while 2 "טיטולים" stay two packs.

    ``piece_count``: ``qty`` counts pieces of ``piece_weight`` each (a free-text item,
    :func:`counts_pieces`): a pack by weight holds as many as fit ("שניצל" x 6 is one
    700 g pack, "גזר" x 6 one 1 kg bag), a multi-pack is filled by them; never more
    packs than pieces. A weighed product takes their weight only with ``unit`` "unit"
    (a bare count of it may be an older client's kg).

    ``unit``: what ``qty`` counts (see the module docstring). ``pieces``: a unit-less
    count may be pieces (free-text items). ``factor``: a dropped pack word ("שישית" x 6).
    ``packs``: the item names a pack ("2 שישיות מים"), so a count is of packs even with
    ``unit`` "unit". A substitute (``exact`` False) in another pack size than the target
    is bought for the same amount: two 500 g packs for a 1 kg reference (never for a
    dropped pack word: six 500 ml bottles for "שישית", not eighteen).
    """
    if packs:
        # "3 שישיות מים" is three six-packs, with or without unit "unit" (#48).
        pieces = False
        if unit == "unit":
            unit = None
    n = qty * factor
    if shape is None:
        return n
    if unit in UNIT_AMOUNTS:
        dim, mult = UNIT_AMOUNTS[unit]
        amount = n * mult
        if shape.weighted:
            return _kg(amount / 1000)
        if shape.dim == dim and shape.size:
            return Decimal(whole_packs(float(amount) / shape.size))
        return ONE
    if shape.weighted:
        # Only an explicit count of pieces: an older client sends "3 ק"ג" of tomatoes
        # as a bare 3, which stays 3 kg of a weighed product.
        if unit == "unit" and piece_weight is not None:
            return _kg(n * piece_weight)
        if not exact and target_dim == "m" and target_size:
            return _kg(n * Decimal(str(target_size)) / 1000)
        return n
    if (
        piece_count
        and piece_weight is not None
        and factor == 1
        and n == n.to_integral_value()
    ):
        if shape.pack > 1:
            return Decimal(ceil(n / shape.pack))
        if shape.dim == "m" and shape.size:
            fill = float(n * piece_weight) * 1000 / shape.size
            return Decimal(min(int(n), max(1, ceil(fill - PIECE_SLACK))))
    if n != n.to_integral_value():
        # A fraction of a pack: an older client's "750 גרם" sent as 0.75 (kg).
        if unit is None and shape.dim == "m" and shape.size:
            return Decimal(whole_packs(float(n) * 1000 / shape.size))
        return Decimal(max(1, ceil(n)))
    if shape.pack > 1 and (
        factor > 1 or ((unit == "unit" or pieces) and (singular or n * 2 >= shape.pack))
    ):
        # Pieces fill multi-packs: 12 eggs are one carton, 6 x "שישית" bottles one
        # six-pack. A small count is of packs: 2 "טיטולים" are two packs, not 2 diapers.
        return Decimal(ceil(n / shape.pack))
    if (
        factor == 1
        and not exact
        and target_dim in ("m", "v")
        and target_dim == shape.dim
        and target_size
        and target_size >= MIN_SCALED_TARGET
        and shape.size
    ):
        # Two 500 g packs stand in for 1 kg; a 1 L bottle still stands in for 1.5 L.
        packs = max(1, floor(target_size / shape.size + 0.25))
        if packs <= MAX_SUBSTITUTE_PACKS:
            return n * packs
    return n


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
    """Priced qty (:func:`priced_qty`): kg for a weighed product, else packs."""
    weighted: bool = False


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

    def sort_key(self) -> tuple[int, Decimal, Decimal, int, float, int]:
        distance = self.distance_km
        return (
            len(self.missing),
            self.score,
            self.total,
            1 if distance is None else 0,
            0.0 if distance is None else distance,
            self.store_id,
        )


def hidden_pack_unit(cand: Candidate, shape: ProductShape | None) -> bool:
    """``cand`` stands in for one of N bottles (a dropped pack word, "שישית מים" -> 6 x
    "מים") but is a drink too big for one bottle whose name hides its count: it is the
    pack itself, bought once per pack asked for, never N times."""
    return (
        cand.qty_factor > 1
        and shape is not None
        and not shape.weighted
        and shape.dim == "v"
        and shape.pack == 1
        and shape.size is not None
        and shape.size > MAX_BOTTLE_ML
    )


def same_pack(
    shape: ProductShape | None, ref_shape: ProductShape | None
) -> ProductShape | None:
    """``shape`` with the reference's pack count when it is a pack of the same size
    whose name hides the count: "מים מינרלים טבעיים" filed as 9 L stands in for "מי עדן
    6" (9 L), so 6 bottles are one pack of it, not six.

    Only a drink too big for one bottle hides a count: a six-pack filed at its bottle
    size ("שישיית סודה" as 1.5 L) makes a same-size 1.5 L bottle one bottle, not a pack.
    """
    if (
        shape is None
        or ref_shape is None
        or shape.pack > 1
        or ref_shape.pack <= 1
        or shape.weighted
        or shape.dim != "v"
        or shape.dim != ref_shape.dim
        or not shape.size
        or not ref_shape.size
        or shape.size <= MAX_BOTTLE_ML
        or abs(shape.size - ref_shape.size) > 0.02 * ref_shape.size
    ):
        return shape
    return replace(shape, pack=ref_shape.pack)


COMPARABLE_PACKS = 4
"""A substitute multi-pack of up to this many times the reference's pack count is a
bundle of the same packs ("מגבונים" 9-bundle for a 4-pack); a bigger count is its
contents (120 wipes in one pack)."""


def reference_packs(
    slot: Slot,
    ref_shape: ProductShape | None,
    *,
    piece_weight: Decimal | None = None,
    packs: bool = False,
    singular: bool = False,
    piece_count: bool = False,
) -> Decimal | None:
    """Packs of the reference multi-pack that ``slot``'s count buys, when that count was
    read as pieces of it ("טונה במים" x 4 is one 4-pack); None otherwise (a count of
    packs, an amount, a single-piece or weighed reference)."""
    if (
        ref_shape is None
        or ref_shape.weighted
        or ref_shape.pack <= 1
        or slot.query is None
        or slot.unit in UNIT_AMOUNTS
        or packs
    ):
        return None
    bought = priced_qty(
        slot.qty,
        slot.unit,
        ref_shape,
        pieces=True,
        piece_weight=piece_weight,
        singular=singular,
        piece_count=piece_count,
    )
    return bought if bought < slot.qty else None


def substitute_packs(
    qty: Decimal,
    shape: ProductShape | None,
    ref_shape: ProductShape | None,
    ref_packs: Decimal,
) -> Decimal | None:
    """Packs of a substitute for ``qty`` pieces that buy ``ref_packs`` packs of the
    reference: a bundle of the same packs is filled by the pieces (4 packs of wipes are
    one 9-bundle), a single pack is bought for the reference's amount, never more packs
    than pieces (one 4 x 160 g pack of tuna is two 392 g packs, not four). None: price
    it the usual way."""
    if shape is None or ref_shape is None or shape.weighted:
        return None
    if 1 < shape.pack <= COMPARABLE_PACKS * ref_shape.pack:
        return Decimal(ceil(qty / shape.pack))
    if (
        shape.pack <= 1
        and shape.dim in ("m", "v")
        and shape.dim == ref_shape.dim
        and shape.size
        and ref_shape.size
    ):
        ratio = float(ref_packs) * ref_shape.size / shape.size
        return Decimal(min(max(1, ceil(qty)), whole_packs(ratio)))
    return None


def _price_candidates(
    store_id: int,
    candidates: list[Candidate],
    slot: Slot,
    shapes: Mapping[str, ProductShape],
    promos: Mapping[tuple[int, str], list[PromoTerms]],
    *,
    club_allowed: bool,
    at: datetime,
    ref_shape: ProductShape | None = None,
) -> tuple[Candidate, LineResult, Decimal]:
    """The candidate with the lowest effective line total (then list price, barcode),
    its line and its priced qty. ``ref_shape``: the reference product's shape, whose
    pack count a substitute of the very same size shares (:func:`same_pack`)."""
    best: tuple[Decimal, Decimal, str] | None = None
    chosen: tuple[Candidate, LineResult, Decimal] | None = None
    piece_weight = piece_kg(slot.query)
    packs = names_pack(slot.query)
    grams = None if slot.unit in UNIT_AMOUNTS else piece_grams(slot.query)
    # A count of pitas or rolls is pieces too ("פיתות 3" is three pitas, one bag).
    singular = singular_head(slot.query) or grams is not None
    piece_count = counts_pieces(slot, piece_weight)
    ref_packs = reference_packs(
        slot,
        ref_shape,
        piece_weight=piece_weight,
        packs=packs,
        singular=singular,
        piece_count=piece_count,
    )
    for cand in candidates:
        shape = shapes.get(cand.barcode)
        if not cand.exact:
            shape = same_pack(shape, ref_shape)
        shape = bag_of_pieces(shape, grams)
        hidden = hidden_pack_unit(cand, shape)
        qty = None
        if not cand.exact and cand.qty_factor == 1 and ref_packs is not None:
            qty = substitute_packs(slot.qty, shape, ref_shape, ref_packs)
        if qty is None:
            qty = priced_qty(
                slot.qty,
                slot.unit,
                shape,
                pieces=not hidden,
                factor=1 if hidden else cand.qty_factor,
                exact=cand.exact,
                target_dim=cand.target_dim,
                target_size=cand.target_size,
                piece_weight=piece_weight,
                packs=packs,
                singular=singular,
                piece_count=piece_count,
            )
        result = effective_line(
            cand.price,
            qty,
            promos.get((store_id, cand.barcode), ()),
            club_allowed=club_allowed,
            at=at,
            weighted=shape is not None and shape.weighted,
        )
        key = (result.total, cand.price, cand.barcode)
        if best is None or key < best:
            best, chosen = key, (cand, result, qty)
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
    shapes: Mapping[str, ProductShape] | None = None,
    names: Mapping[str, str | None] | None = None,
) -> list[ScoredStore]:
    """Score every store that sells at least one wanted item, best first.

    ``offers``: list price per ``(store_id, barcode)`` for barcode slots. ``matches``:
    per slot index of a query slot, ``store_id -> candidates``. ``shapes``: pack shape
    per barcode (:func:`priced_qty`); without one a qty is priced as given. ``names``:
    product names (a weighed barcode item counted in pieces).
    """
    shapes = shapes or {}
    names = names or {}
    selling = {store_id for store_id, _ in offers}
    for per_store in matches.values():
        selling.update(per_store)
    # The reference product of each query slot: the candidate some store sells exactly.
    ref_shapes: dict[int, ProductShape | None] = {
        index: next(
            (
                shapes.get(c.barcode)
                for candidates in per_store.values()
                for c in candidates
                if c.exact
            ),
            None,
        )
        for index, per_store in matches.items()
    }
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
                shape = shapes.get(slot.barcode)
                qty = priced_qty(
                    slot.qty,
                    slot.unit,
                    shape,
                    pieces=slot.unit == "unit",
                    piece_weight=piece_kg(names.get(slot.barcode))
                    if slot.unit == "unit"
                    else None,
                )
                result = effective_line(
                    list_price,
                    qty,
                    promos.get((store_id, slot.barcode), ()),
                    club_allowed=club_allowed,
                    at=at,
                    weighted=shape is not None and shape.weighted,
                )
                line = PricedLine(
                    slot,
                    slot.barcode,
                    list_price,
                    result,
                    None,
                    qty,
                    shape is not None and shape.weighted,
                )
            else:
                candidates = matches.get(index, {}).get(store_id)
                if not candidates:
                    entry.missing.append(slot.label)
                    continue
                cand, result, qty = _price_candidates(
                    store_id,
                    candidates,
                    slot,
                    shapes,
                    promos,
                    club_allowed=club_allowed,
                    at=at,
                    ref_shape=ref_shapes.get(index),
                )
                shape = shapes.get(cand.barcode)
                line = PricedLine(
                    slot,
                    cand.barcode,
                    cand.price,
                    result,
                    "exact" if cand.exact else "similar",
                    qty,
                    shape is not None and shape.weighted,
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
            Store.geom_source,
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
            geom_source=row.geom_source,
        )
        for row in rows
    }


def _basket_store(
    entry: ScoredStore,
    store: StoreOut,
    names: Mapping[str, str | None],
    rate: Decimal,
    sizes: Mapping[str, tuple[Decimal | None, str | None]] | None = None,
) -> BasketStore:
    sizes = sizes or {}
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
                is_weighted=True if line.weighted else None,
                unit_qty=sizes.get(line.barcode, (None, None))[0],
                unit_type=sizes.get(line.barcode, (None, None))[1],
            )
            for line in entry.lines
        ],
    )


def priced_store_count(session: Session, store_ids: Iterable[int]) -> int:
    """How many of ``store_ids`` have any current price: a branch whose price feed is
    missing or stale is no branch to shop at."""
    ids = sorted(set(store_ids))
    if not ids:
        return 0
    return int(
        session.execute(
            text(
                "SELECT count(*) FROM unnest(CAST(:ids AS integer[])) AS s(id) "
                "WHERE EXISTS (SELECT 1 FROM current_prices cp WHERE cp.store_id = s.id)"
            ),
            {"ids": ids},
        ).scalar_one()
    )


def city_found(session: Session, loc: LocationFilter) -> bool | None:
    """False when ``loc`` names a city that neither the city table nor any store knows
    (a typo: only online stores are left); None without a city."""
    if loc.city is None or loc.has_point:
        return None
    known = session.execute(select(geo.city_name(loc.city))).scalar_one_or_none()
    if known is not None:
        return True
    return (
        session.execute(select(Store.id).where(Store.city == loc.city).limit(1)).first()
        is not None
    )


def _amount_hint(slot: Slot) -> SizeHint | None:
    """The pack size an amount asks for ("750 גרם" -> 750 g), for the reference."""
    if slot.unit not in UNIT_AMOUNTS:
        return None
    dim, mult = UNIT_AMOUNTS[slot.unit]
    return SizeHint(dim, float(slot.qty) * mult)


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
    slots = [sized_slot(slot) for slot in merge_slots(items)]
    if not slots:
        return BasketResponse(stores=[], items_count=0)
    when = at if at is not None else datetime.now(UTC)
    rate = money(settings.missing_item_penalty if penalty is None else penalty)
    codes = [s.barcode for s in slots if s.barcode is not None]
    query_slots = [(i, s.query) for i, s in enumerate(slots) if s.query is not None]

    distances = in_range_store_ids(session, loc)
    # Branches without current prices (a missing or stale feed) do not count: 0 still
    # means "no branch to shop at here", not "the products were not found".
    in_range = priced_store_count(session, distances)
    found_city = city_found(session, loc)
    ref_ids: list[int] | None = None
    offers = current_offers(session, codes, distances)
    matches: dict[int, dict[int, list[Candidate]]] = {}
    if query_slots:
        # A city is a centroid and a radius too: the same widening keeps a city
        # search on the products a GPS search finds (location-6).
        if distances and loc.has_location and loc.radius_km < REF_RADIUS_KM:
            wide = replace(loc, radius_km=REF_RADIUS_KM)
            ref_ids = sorted(set(in_range_store_ids(session, wide)) | set(distances))
        found = match_queries(
            session,
            [str(q) for _, q in query_slots],
            distances,
            [_amount_hint(slots[i]) for i, _ in query_slots],
            ref_store_ids=ref_ids,
            few=[
                slots[i].unit not in UNIT_AMOUNTS and slots[i].qty < FEW_ITEMS
                for i, _ in query_slots
            ],
        )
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
        return BasketResponse(
            stores=[],
            items_count=len(slots),
            stores_in_range=in_range,
            city_found=found_city,
        )
    promos = promotions_by_offer(session, sorted(priced_codes), selling, when)
    chain_of = {
        int(store_id): int(chain_id)
        for store_id, chain_id in session.execute(
            select(Store.id, Store.chain_id).where(Store.id.in_(sorted(selling)))
        )
    }
    shapes: dict[str, ProductShape] = {}
    names: dict[str, str | None] = {}
    labels: dict[str, str | None] = {}
    sizes: dict[str, tuple[Decimal | None, str | None]] = {}
    for row in session.execute(
        select(
            Product.barcode,
            Product.name_he,
            Product.unit_qty,
            Product.unit_type,
            Product.is_weighted,
            Product.alt_names,
        ).where(Product.barcode.in_(sorted(priced_codes)))
    ):
        names[row.barcode] = row.name_he
        labels[row.barcode] = display_name(row.name_he, row.unit_qty)
        sizes[row.barcode] = display_size(
            row.name_he,
            None if row.unit_qty is None else Decimal(row.unit_qty),
            row.unit_type,
        )
        shapes[row.barcode] = product_shape(
            row.name_he,
            row.unit_qty,
            row.unit_type,
            bool(row.is_weighted),
            row.alt_names,
        )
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
        shapes=shapes,
        names=names,
    )[:limit]

    stores = _store_details(session, scored)
    return BasketResponse(
        stores=[
            _basket_store(e, stores[e.store_id], labels, rate, sizes) for e in scored
        ],
        items_count=len(slots),
        stores_in_range=in_range,
        city_found=found_city,
    )
