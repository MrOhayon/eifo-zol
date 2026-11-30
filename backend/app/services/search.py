"""Product search for ``GET /v1/search`` (docs/contracts.md section 5).

Matching
--------
* Barcode first. A digits-only ``q`` of at least ``BARCODE_MIN_LEN`` digits is looked up as
  a barcode: the code as typed, without leading zeros, zero-padded to EAN-13, and as every
  chain's internal key ``int:<chain_code>:<q>``. When any product matches, only those
  products are returned. Otherwise the query falls through to text search. Any ``q`` that is
  exactly a stored barcode (e.g. ``int:7290027600007:123``) ranks first as well.
* Text. Every whitespace-separated token must occur as a substring of ``name_he`` or of
  ``manufacturer`` (``LIKE``; ``ILIKE`` only for tokens with Latin letters, since Hebrew
  has no case and ILIKE is far slower on a non-C collation); or the whole query is
  trigram-similar to a word sequence of either column (``q <% col``, pg_trgm word
  similarity, threshold ``WORD_SIMILARITY_THRESHOLD``, only for queries of 3+ letters).
  Substring matching keeps 2-letter Hebrew queries working, where trigrams alone find
  nothing; the word-similarity arm tolerates typos ("במבא" -> "במבה"). Both arms use the
  GIN ``gin_trgm_ops`` indexes on ``products.name_he`` / ``products.manufacturer``
  (substrings of fewer than 3 letters fall back to a sequential scan of ``products``).

Ranking
-------
1. exact barcode match, 2. match bucket (name starts with the phrase, name contains the
phrase, all tokens found, manufacturer phrase, fuzzy only), 3. word similarity rounded to one
decimal, 4. ``store_count`` in range, 5. exact similarity, name, barcode.

``store_count`` is computed only for the best ``AGGREGATE_TOP_K`` candidates by keys 1-3
(and 5), so a product outside that bound never reaches a page; ``total`` still counts every
match.

Aggregates
----------
``store_count`` counts the stores inside the location filter
(:func:`app.services.geo.in_range_stores`) whose ``current_prices`` list the product.
``min_price`` / ``max_price`` are computed for the returned page only: the lowest and highest
``best_public_price`` over those stores, i.e. the list price or a valid public promotion per
unit, as product detail reports it (:func:`app.services.offers.best_public_ranges`; club
prices do not count). Products that no store in range sells are still returned with
``min_price``/``max_price`` null and ``store_count`` 0.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Float,
    Integer,
    Numeric,
    and_,
    case,
    cast,
    false,
    func,
    literal,
    or_,
    select,
    text,
)
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter
from app.models import Chain, CurrentPrice, Product
from app.schemas.search import SearchItem, SearchResponse
from app.services.geo import in_range_stores
from app.services.offers import PriceRange, best_public_ranges

BARCODE_MIN_LEN = 7
MIN_QUERY_LEN = 2
"""Shortest accepted query after whitespace normalisation (the iOS client sends 2+)."""
AGGREGATE_TOP_K = 200
EAN13_LEN = 13
MAX_TOKENS = 8
WORD_SIMILARITY_THRESHOLD = 0.5
MIN_FUZZY_LEN = 3
_LATIN = re.compile("[A-Za-z]")

# Match buckets (lower ranks first).
RANK_BARCODE = 0
RANK_NAME_PREFIX = 1
RANK_NAME_PHRASE = 2
RANK_ALL_TOKENS = 3
RANK_MANUFACTURER_PHRASE = 4
RANK_FUZZY = 5


def like_escape(value: str) -> str:
    """Escape ``\\``, ``%`` and ``_`` for a ``LIKE ... ESCAPE '\\'`` pattern."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def normalize_query(q: str) -> str:
    """Collapse whitespace; the result is what is matched and ranked."""
    return " ".join(q.split())


def is_barcode_query(q: str) -> bool:
    return q.isdigit() and len(q) >= BARCODE_MIN_LEN


def barcode_candidates(q: str, chain_codes: list[str]) -> list[str]:
    """Product keys a scanned/typed numeric code may be stored under."""
    variants: list[str] = [q]
    stripped = q.lstrip("0")
    if stripped and stripped != q:
        variants.append(stripped)
    if len(q) < EAN13_LEN:
        variants.append(q.zfill(EAN13_LEN))
    for code in chain_codes:
        variants.append(f"int:{code}:{q}")
        if stripped and stripped != q:
            variants.append(f"int:{code}:{stripped}")
    return list(dict.fromkeys(variants))


@dataclass(frozen=True, slots=True)
class _Match:
    """WHERE condition, match bucket and similarity of a product for one query."""

    where: ColumnElement
    rank: ColumnElement
    similarity: ColumnElement


def _needs_ilike(fragment: str) -> bool:
    """Only Latin letters have case. Plain LIKE is ~10x cheaper than ILIKE on non-C
    collations, which matters when a short query forces a sequential scan."""
    return _LATIN.search(fragment) is not None


def _like(col: ColumnElement, pattern: str, fragment: str) -> ColumnElement:
    if _needs_ilike(fragment):
        return col.ilike(pattern, escape="\\")
    return col.like(pattern, escape="\\")


def _contains(col: ColumnElement, fragment: str) -> ColumnElement:
    return _like(col, f"%{like_escape(fragment)}%", fragment)


def _starts_with(col: ColumnElement, fragment: str) -> ColumnElement:
    return _like(col, f"{like_escape(fragment)}%", fragment)


def _text_match(q: str) -> _Match:
    tokens = q.split(" ")[:MAX_TOKENS]
    name = Product.name_he
    manufacturer = Product.manufacturer
    q_lit = literal(q)

    all_tokens = and_(
        *(or_(_contains(name, t), _contains(manufacturer, t)) for t in tokens)
    )
    # Fewer than 3 letters have no trigram of their own: the index cannot serve ``<%``
    # and the similarity is noise, so short queries are substring-only.
    fuzzy = (
        or_(q_lit.op("<%")(name), q_lit.op("<%")(manufacturer))
        if len(q.replace(" ", "")) >= MIN_FUZZY_LEN
        else false()
    )
    similarity = func.greatest(
        func.coalesce(func.word_similarity(q_lit, name), 0.0),
        func.coalesce(func.word_similarity(q_lit, manufacturer), 0.0),
    )
    rank = case(
        (_starts_with(name, q), RANK_NAME_PREFIX),
        (_contains(name, q), RANK_NAME_PHRASE),
        (all_tokens, RANK_ALL_TOKENS),
        (_contains(manufacturer, q), RANK_MANUFACTURER_PHRASE),
        else_=RANK_FUZZY,
    )
    # An exact stored key (e.g. an ``int:...`` code pasted in) always ranks first.
    exact = Product.barcode == q
    return _Match(
        where=or_(exact, all_tokens, fuzzy),
        rank=case((exact, RANK_BARCODE), else_=rank),
        similarity=case((exact, 1.0), else_=similarity),
    )


def _barcode_match(keys: list[str]) -> _Match:
    return _Match(
        where=Product.barcode.in_(keys),
        rank=literal(RANK_BARCODE, Integer),
        similarity=literal(1.0, Float),
    )


def _set_similarity_threshold(session: Session) -> None:
    # Transaction-local: affects the ``<%`` operator (and its index use) only.
    session.execute(
        text("SELECT set_config('pg_trgm.word_similarity_threshold', :v, true)"),
        {"v": str(WORD_SIMILARITY_THRESHOLD)},
    )


def _run(
    session: Session, match: _Match, loc: LocationFilter, limit: int, offset: int
) -> tuple[int, list[SearchItem]]:
    candidates = (
        select(
            Product.barcode.label("barcode"),
            cast(match.rank, Integer).label("rank"),
            cast(match.similarity, Float).label("similarity"),
        )
        .where(match.where)
        .cte("candidates")
    )
    bucket = func.round(cast(candidates.c.similarity, Numeric), 1)
    # Only the best AGGREGATE_TOP_K candidates by text relevance are aggregated over the
    # stores in range (store_count is the next ranking key). A broad query such as "חלב"
    # matches about a thousand products; aggregating all of them cost 0.4-0.5 s with 850
    # stores. Pages beyond the bound widen it so deep pagination still has rows.
    top_k = max(AGGREGATE_TOP_K, offset + limit)
    ranked = (
        select(
            candidates.c.barcode,
            candidates.c.rank,
            candidates.c.similarity,
            bucket.label("bucket"),
        )
        .join(Product, Product.barcode == candidates.c.barcode)
        .order_by(
            candidates.c.rank.asc(),
            bucket.desc(),
            candidates.c.similarity.desc(),
            Product.name_he.asc().nulls_last(),
            Product.barcode.asc(),
        )
        .limit(top_k)
        .cte("ranked")
    )
    in_range = in_range_stores(loc)
    counts = (
        select(
            CurrentPrice.barcode.label("barcode"),
            func.count().label("store_count"),
        )
        .join(in_range, in_range.c.store_id == CurrentPrice.store_id)
        .where(CurrentPrice.barcode.in_(select(ranked.c.barcode)))
        .group_by(CurrentPrice.barcode)
        .cte("counts")
    )
    store_count = func.coalesce(counts.c.store_count, 0)
    stmt = (
        select(
            Product.barcode,
            Product.name_he,
            Product.manufacturer,
            Product.item_type,
            Product.chain_id,
            Product.unit_qty,
            Product.unit_type,
            store_count.label("store_count"),
        )
        .select_from(ranked)
        .join(Product, Product.barcode == ranked.c.barcode)
        .outerjoin(counts, counts.c.barcode == ranked.c.barcode)
        .order_by(
            ranked.c.rank.asc(),
            ranked.c.bucket.desc(),
            store_count.desc(),
            ranked.c.similarity.desc(),
            Product.name_he.asc().nulls_last(),
            Product.barcode.asc(),
        )
        .limit(limit)
        .offset(offset)
    )
    rows = session.execute(stmt).all()
    total = int(
        session.execute(select(func.count()).select_from(candidates)).scalar_one()
    )
    if not rows:
        return total, []
    prices = best_public_ranges(
        session, [row.barcode for row in rows], loc, datetime.now(UTC)
    )
    return total, [_item(row, prices.get(row.barcode)) for row in rows]


def _item(row: Any, prices: PriceRange | None) -> SearchItem:
    return SearchItem(
        barcode=row.barcode,
        name_he=row.name_he,
        manufacturer=row.manufacturer,
        item_type=row.item_type,
        chain_id=row.chain_id,
        unit_qty=_decimal_or_none(row.unit_qty),
        unit_type=row.unit_type,
        min_price=None if prices is None else prices.min_price,
        max_price=None if prices is None else prices.max_price,
        store_count=int(row.store_count),
    )


def _decimal_or_none(value: Any) -> Decimal | None:
    return None if value is None else Decimal(value)


def search_products(
    session: Session, q: str, loc: LocationFilter, limit: int, offset: int
) -> SearchResponse:
    """Run a search; ``q`` must be non-empty after :func:`normalize_query`."""
    q = normalize_query(q)
    if not q:
        return SearchResponse(total=0, items=[])
    if is_barcode_query(q):
        chain_codes = [
            c
            for c in session.execute(
                select(Chain.chain_code).where(Chain.chain_code.is_not(None))
            ).scalars()
        ]
        keys = barcode_candidates(q, chain_codes)
        total, items = _run(session, _barcode_match(keys), loc, limit, offset)
        if total > 0:
            return SearchResponse(total=total, items=items)
    _set_similarity_threshold(session)
    total, items = _run(session, _text_match(q), loc, limit, offset)
    return SearchResponse(total=total, items=items)


__all__ = [
    "AGGREGATE_TOP_K",
    "BARCODE_MIN_LEN",
    "MIN_QUERY_LEN",
    "WORD_SIMILARITY_THRESHOLD",
    "barcode_candidates",
    "is_barcode_query",
    "like_escape",
    "normalize_query",
    "search_products",
]
