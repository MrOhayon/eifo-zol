"""Product search for ``GET /v1/search`` (docs/contracts.md section 5).

Matching
--------
* Barcode first. A digits-only ``q`` of at least ``BARCODE_MIN_LEN`` digits is looked up as
  a barcode: the code as typed, without leading zeros, zero-padded to EAN-13, and as every
  chain's internal key ``int:<chain_code>:<q>``. When any product matches, only those
  products are returned. Otherwise the query falls through to text search. Any ``q`` that is
  exactly a stored barcode (e.g. ``int:7290027600007:123``) ranks first as well.
* Text. Every whitespace-separated token, or one of its singular / plural / construct
  forms (:func:`app.services.basket_match.token_forms`: "עגבניות" also finds "עגבניה",
  "ביצים" finds "12 ביצי משק"), must occur as a substring of ``name_he``, or the token
  itself of ``manufacturer`` (``LIKE``; ``ILIKE`` only for tokens with Latin letters,
  since Hebrew has no case and ILIKE is far slower on a non-C collation). Substring
  matching keeps 2-letter Hebrew queries working. Only when that finds fewer than
  ``FUZZY_MIN_HITS`` products, a second pass also takes names in which every word of 3+
  letters is trigram-similar to a word (``t <% name``, pg_trgm word similarity, threshold
  ``WORD_SIMILARITY_THRESHOLD``), or a trigram-similar manufacturer: typos ("במבא" ->
  "במבה") without one shared word dragging in unrelated names. Both arms use the GIN
  ``gin_trgm_ops`` indexes on ``products.name_he`` / ``products.manufacturer``.

Ranking
-------
1. the exact stored key, then products sold by a store in range, then the rest
   (``store_count`` 0 sorts last, whatever its text match),
2. match tier: whole words of the name, partial words, manufacturer, fuzzy only,
3. plain names before variants (a :data:`~app.services.basket_match.DEMOTED_WORDS` or
   ``EXCLUDED_WORDS`` word, or a multi-pack, that ``q`` lacks: "סטייק צ'יפס" for
   "סטייק"),
4. match bucket: the name is ``q`` (or a form of it), starts with ``q`` as words, starts
   with ``q`` as typed, has the phrase as words, has every word, has every token,
5. word similarity rounded to one decimal, 6. ``store_count`` in range, 7. exact
   similarity, name, barcode.

Whether a product is sold in range is checked for every candidate; ``store_count`` is
computed only for the best ``AGGREGATE_TOP_K`` candidates by keys 1-5 (and 7), so a
product outside that bound never reaches a page; ``total`` still counts every match.

Another chain's spelling of a product (``products.alt_names``) with every word of ``q``
as whole words matches too, ranked with the partial-word names ("נוטרילון שלב 1" for a
product stored as "תרכובת מזון לתינוקות").

A chain-internal ``int:`` code whose name (without punctuation) and size equal another
returned row is the same product listed twice: it is dropped when a global twin is sold
at as many stores in range or more, or when its own chain lists the name twice (one row
per chain stays). A global barcode no store in range sells never hides the chains' own
produce codes. Names and manufacturers are tidied for display
(:mod:`app.services.names`); a unit count of 0 or 1 for a pack whose name says "12 יח"
is reported as that count. Rows of one page that still read alike (name, size and
manufacturer: two global barcodes the chains name the same) carry ``barcode_hint``, the
last digits of each barcode, so the picker can tell them apart.

Fallbacks: a ``q`` no name matches is retried without one word, then two
(:func:`app.services.basket_match.reduced_queries`: never the head noun or a size); a
``q`` with a pack word that finds only a few rows ("שישית מירינדה") lists the single
units after them ("מירינדה 1.5 ליטר").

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
    Text,
    and_,
    case,
    cast,
    exists,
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
from app.services.basket_match import (
    SizeHint,
    non_product_regex,
    pack_alternative,
    preferred_query,
    query_patterns,
    reduced_queries,
    split_size,
    synonym_alternatives,
    token_forms,
)
from app.services.geo import in_range_stores
from app.services.names import (
    display_manufacturer,
    display_name,
    display_size,
    fuller_name,
)
from app.services.offers import PriceRange, best_public_ranges
from app.services.text import MAX_TOKENS, like_escape, normalize_query

BARCODE_MIN_LEN = 7
MIN_QUERY_LEN = 2
"""Shortest accepted query after whitespace normalisation (the iOS client sends 2+)."""
AGGREGATE_TOP_K = 200
EAN13_LEN = 13
WORD_SIMILARITY_THRESHOLD = 0.5
MIN_FUZZY_LEN = 3
_LATIN = re.compile("[A-Za-z]")

# Match buckets (lower ranks first).
RANK_BARCODE = 0
RANK_NAME_EXACT = 1
RANK_NAME_PREFIX = 2
RANK_NAME_STARTS = 3
RANK_NAME_PHRASE = 4
RANK_ALL_WORDS = 5
RANK_NAME_SUBSTRING = 6
RANK_MANUFACTURER = 7
RANK_FUZZY = 8
SIZE_FIT = 0.1
"""A pack within this ``|ln(size / typed size)|`` is "that size"."""
FUZZY_MIN_HITS = 5
"""The typo-tolerant arm runs only when the other arms find fewer products than this."""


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
    """WHERE condition, match bucket, similarity, variant flag and size fit of a
    product."""

    where: ColumnElement
    rank: ColumnElement
    similarity: ColumnElement
    variant: ColumnElement
    size_fit: ColumnElement
    sized: bool = False
    """``q`` names a size: plain products of that size rank first (:func:`_fit_first`)."""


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


def _regex(col: ColumnElement, pattern: str, case_insensitive: bool) -> ColumnElement:
    return col.op("~*" if case_insensitive else "~")(pattern)


def _token_in_name(
    name: ColumnElement,
    forms: tuple[str, ...],
    rx: str,
    ci: bool,
    *,
    whole: bool,
) -> ColumnElement:
    """One token (any of its ``forms``) in ``name``: a substring, or with ``whole`` a
    whole word (the substring test stays as the index-served prefilter)."""
    contains = or_(*(_contains(name, f) for f in forms))
    return and_(contains, _regex(name, rx, ci)) if whole else contains


def _name_ranks(q: str) -> tuple[list[tuple[ColumnElement, int]], ColumnElement]:
    """``(condition, rank)`` pairs of the name buckets of ``q`` (best first) and the
    "every token is a substring of the name" condition."""
    tokens = q.split(" ")[:MAX_TOKENS]
    name = Product.name_he
    pat = query_patterns(q, split_sizes=False)
    assert pat is not None
    ci = pat.case_insensitive
    last = len(tokens) - 1
    forms = [token_forms(t, construct=k < last) for k, t in enumerate(tokens)]
    # Every token (or one of its singular/plural forms) in the name: the last one (still
    # being typed) as a substring, the others as whole words ("חלב טרה" is never "משקה
    # חלבון" by טרה).
    name_tokens = and_(
        *(
            _token_in_name(name, fs, rx, ci, whole=k < last)
            for k, (fs, rx) in enumerate(zip(forms, pat.tokens, strict=True))
        )
    )
    whole_words = and_(*(_regex(name, rx, ci) for rx in pat.tokens))
    ranks = [
        (_regex(name, pat.exact, ci), RANK_NAME_EXACT),
        (_regex(name, pat.prefix, ci), RANK_NAME_PREFIX),
        # Typing a word: "במ" -> "במבה ...", ahead of a cut "... במ" at a name's end.
        (_starts_with(name, q), RANK_NAME_STARTS),
        (_regex(name, pat.phrase, ci), RANK_NAME_PHRASE),
        (whole_words, RANK_ALL_WORDS),
    ]
    return ranks, name_tokens


def _size_fit(hint: SizeHint | None) -> ColumnElement:
    """0 for a product whose pack size is the size typed in ``q`` ("במבה 80 גרם"),
    else 1 (always 0 without a size)."""
    if hint is None:
        return literal(0, Integer)
    if hint.dim is None:
        size: ColumnElement = cast(Product.unit_qty, Float)
        same_dim: ColumnElement = Product.unit_qty > 0
    else:
        thousand = Product.unit_type.in_(("קילוגרם", "ליטר"))
        size = case(
            (Product.is_weighted, 1000.0),
            else_=cast(Product.unit_qty, Float) * case((thousand, 1000.0), else_=1.0),
        )
        dim = case(
            (Product.is_weighted, "m"),
            (Product.unit_type.in_(("גרם", "קילוגרם")), "m"),
            (Product.unit_type.in_(("מיליליטר", "ליטר")), "v"),
            (Product.unit_type == "יחידות", "u"),
            else_=None,
        )
        same_dim = and_(dim == hint.dim, size > 0)
    # ln() only once the size is known to be positive (a size of 0 would raise).
    close = case(
        (same_dim, case((func.abs(func.ln(size / hint.value)) <= SIZE_FIT, 0))),
    )
    return func.coalesce(close, 1)


def _text_match(q: str, *, fuzzy: bool) -> _Match:
    """Text match of ``q``; ``fuzzy`` adds the typo-tolerant word-similarity arm.

    A size in ``q`` ("במבה 80 גרם") is not a name token: it ranks products of that size
    first. A known other name of ``q`` (:data:`PHRASE_SYNONYMS`: "סבון כלים" -> "נוזל
    כלים") matches by name like ``q`` itself, after it.
    """
    raw = q.split(" ")[:MAX_TOKENS]
    names, _, hint = split_size(raw)
    text_q = " ".join(names)
    tokens = text_q.split(" ")
    name = Product.name_he
    manufacturer = Product.manufacturer
    q_lit = literal(text_q)
    pat = query_patterns(text_q, split_sizes=False)
    assert pat is not None
    ci = pat.case_insensitive
    last = len(tokens) - 1
    forms = [token_forms(t, construct=k < last) for k, t in enumerate(tokens)]

    ranks, name_tokens = _name_ranks(text_q)
    # Some tokens may be found in the manufacturer instead, as whole words ("כלים" is
    # not "גליל כימיכלים").
    any_tokens = and_(
        *(
            or_(
                _token_in_name(name, fs, rx, ci, whole=k < last),
                and_(_contains(manufacturer, t), _regex(manufacturer, rx, ci)),
            )
            for k, (t, fs, rx) in enumerate(zip(tokens, forms, pat.tokens, strict=True))
        )
    )
    # Another chain's spelling has every word, as whole words ("נוטרילון שלב 1" for a
    # product stored as "תרכובת מזון לתינוקות"): after the names that have them.
    alt = Product.alt_names
    alt_tokens = and_(
        *(
            _token_in_name(alt, fs, rx, ci, whole=True)
            for fs, rx in zip(forms, pat.tokens, strict=True)
        )
    )
    arms = [any_tokens, alt_tokens]
    # "קולה" is Coca-Cola: names without the brand ("קולה אר סי") rank as variants.
    preferred = preferred_query(text_q)
    not_preferred: ColumnElement | None = None
    if preferred is not None:
        _, preferred_tokens = _name_ranks(preferred)
        arms.append(preferred_tokens)
        not_preferred = ~preferred_tokens
    synonym_ranks: list[tuple[ColumnElement, int]] = []
    for other in synonym_alternatives(text_q):
        other_ranks, other_tokens = _name_ranks(other)
        arms.append(other_tokens)
        synonym_ranks += other_ranks
        synonym_ranks.append((other_tokens, RANK_NAME_SUBSTRING))
    if fuzzy:
        # Fewer than 3 letters have no trigram of their own: the index cannot serve
        # ``<%`` and the similarity is noise. Every word of 3+ letters must be similar
        # to a word of the name, so one shared word ("מתוקה") is not enough.
        long_tokens = [t for t in tokens if len(t) >= MIN_FUZZY_LEN]
        if long_tokens and len(text_q.replace(" ", "")) >= MIN_FUZZY_LEN:
            arms.append(and_(*(literal(t).op("<%")(name) for t in long_tokens)))
            arms.append(q_lit.op("<%")(manufacturer))
    similarity = func.greatest(
        func.coalesce(func.word_similarity(q_lit, name), 0.0),
        func.coalesce(func.word_similarity(q_lit, manufacturer), 0.0),
    )
    rank = case(
        *ranks,
        *synonym_ranks,
        (name_tokens, RANK_NAME_SUBSTRING),
        (alt_tokens, RANK_NAME_SUBSTRING),
        (any_tokens, RANK_MANUFACTURER),
        else_=RANK_FUZZY,
    )
    variants = [p for p in (pat.demote, pat.exclude) if p]
    variant_whens: list[tuple[ColumnElement, int]] = []
    if variants:
        variant_whens.append((name.op("~*")("|".join(variants)), 1))
    if not_preferred is not None:
        variant_whens.append((not_preferred, 1))
    variant = case(*variant_whens, else_=0) if variant_whens else literal(0, Integer)
    # An exact stored key (e.g. an ``int:...`` code pasted in) always ranks first.
    exact = Product.barcode == q
    where = or_(*arms)
    # Coupons, vouchers and delivery fees are no product ("קופון ספרייט שישייה").
    non_product = non_product_regex(text_q)
    if non_product is not None:
        where = and_(where, or_(name.is_(None), name.op("!~*")(non_product)))
    size_fit = _size_fit(hint)
    if hint is not None:
        # A name with none of the words is "that size" only by its maker: Fanta 1.5 L
        # is no "קוקה קולה 1.5 ליטר" because the Coca-Cola company makes it.
        name_hit = or_(
            *(_regex(name, rx, ci) for rx in pat.tokens),
            *(_regex(alt, rx, ci) for rx in pat.tokens),
        )
        size_fit = case((name_hit, size_fit), else_=1)
    return _Match(
        where=or_(exact, where),
        rank=case((exact, RANK_BARCODE), else_=rank),
        similarity=case((exact, 1.0), else_=similarity),
        variant=case((exact, 0), else_=variant),
        size_fit=case((exact, 0), else_=size_fit),
        sized=hint is not None,
    )


def _barcode_match(keys: list[str]) -> _Match:
    return _Match(
        where=Product.barcode.in_(keys),
        rank=literal(RANK_BARCODE, Integer),
        similarity=literal(1.0, Float),
        variant=literal(0, Integer),
        size_fit=literal(0, Integer),
    )


def _set_similarity_threshold(session: Session) -> None:
    # Transaction-local: affects the ``<%`` operator (and its index use) only.
    session.execute(
        text("SELECT set_config('pg_trgm.word_similarity_threshold', :v, true)"),
        {"v": str(WORD_SIMILARITY_THRESHOLD)},
    )


_NORM_NAME = "[^0-9A-Za-zא-ת%]+"


def _tier(rank: ColumnElement) -> ColumnElement:
    """Name-word matches, then partial words, manufacturer, fuzzy. Within a tier a
    variant (a demoted or stand-in word that ``q`` lacks) sorts after plain names."""
    return case(
        (rank <= RANK_ALL_WORDS, 0),
        (rank == RANK_NAME_SUBSTRING, 1),
        (rank == RANK_MANUFACTURER, 2),
        else_=3,
    )


def _fit_first(
    match: _Match, size_fit: ColumnElement, variant: ColumnElement
) -> ColumnElement:
    """0 for a plain product of the size typed in ``q`` ("חלב טרה 1 ליטר": the 1 L
    carton before the 2 L ones, whatever word matched the manufacturer), else 1; always 0
    when ``q`` names no size."""
    if not match.sized:
        return literal(0, Integer)
    return case((and_(size_fit == 0, variant == 0), 0), else_=1)


def _run(
    session: Session, match: _Match, loc: LocationFilter, limit: int, offset: int
) -> tuple[int, list[SearchItem]]:
    in_range = in_range_stores(loc)
    sold_nearby = exists().where(
        CurrentPrice.barcode == Product.barcode,
        CurrentPrice.store_id.in_(select(in_range.c.store_id)),
    )
    rank = cast(match.rank, Integer)
    candidates = (
        select(
            Product.barcode.label("barcode"),
            rank.label("rank"),
            cast(match.similarity, Float).label("similarity"),
            cast(match.variant, Integer).label("variant"),
            cast(match.size_fit, Integer).label("size_fit"),
            # 2: the exact stored key; 1: sold by a store in range; 0: sold nowhere near.
            case((rank == RANK_BARCODE, 2), (sold_nearby, 1), else_=0).label("sold"),
        )
        .where(match.where)
        .cte("candidates")
    )
    bucket = func.round(cast(candidates.c.similarity, Numeric), 1)
    # Only the best AGGREGATE_TOP_K candidates are aggregated over the stores in range
    # (store_count is a ranking key). A broad query such as "חלב" matches about a
    # thousand products; aggregating all of them cost 0.4-0.5 s with 850 stores. Whether
    # a product is sold in range at all is known for every candidate (an index probe
    # each), so the bound never drops a sold product for an unsold one. Pages beyond the
    # bound widen it so deep pagination still has rows.
    top_k = max(AGGREGATE_TOP_K, offset + limit)
    ranked = (
        select(
            candidates.c.barcode,
            candidates.c.rank,
            candidates.c.similarity,
            candidates.c.variant,
            candidates.c.size_fit,
            candidates.c.sold,
            bucket.label("bucket"),
        )
        .join(Product, Product.barcode == candidates.c.barcode)
        .order_by(
            candidates.c.sold.desc(),
            _fit_first(match, candidates.c.size_fit, candidates.c.variant),
            _tier(candidates.c.rank),
            candidates.c.variant.asc(),
            candidates.c.size_fit.asc(),
            candidates.c.rank.asc(),
            bucket.desc(),
            candidates.c.similarity.desc(),
            Product.name_he.asc().nulls_last(),
            Product.barcode.asc(),
        )
        .limit(top_k)
        .cte("ranked")
    )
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
    is_internal = Product.barcode.like("int:%")
    # A chain-internal code with the same name and size as another row is the same
    # product listed twice (Mahsani's "int:" twin of a global barcode): it is dropped
    # when a global twin is sold at least as widely in range, or when its own chain
    # lists it twice. A global barcode no store near the family sells never hides the
    # chains' own produce codes ("מלפפון" of Shufersal and of Rami, each sold here).
    same_product = func.concat_ws(
        "|",
        func.lower(
            func.btrim(func.regexp_replace(Product.name_he, _NORM_NAME, " ", "g"))
        ),
        cast(func.trim_scale(Product.unit_qty), Text),
        Product.unit_type,
    )
    rows_q = (
        select(
            Product.barcode,
            Product.name_he,
            Product.manufacturer,
            Product.item_type,
            Product.chain_id,
            Product.unit_qty,
            Product.unit_type,
            store_count.label("store_count"),
            ranked.c.rank,
            ranked.c.bucket,
            ranked.c.similarity,
            ranked.c.variant,
            ranked.c.size_fit,
            ranked.c.sold,
            is_internal.label("internal"),
            # The same chain's own twins: the most widely sold one stays.
            func.row_number()
            .over(
                partition_by=(same_product, Product.chain_id),
                order_by=(store_count.desc(), Product.barcode.asc()),
            )
            .label("dup"),
            # The widest in-range store count of a global twin (None without one).
            func.max(case((~is_internal, store_count)))
            .over(partition_by=same_product)
            .label("global_count"),
        )
        .select_from(ranked)
        .join(Product, Product.barcode == ranked.c.barcode)
        .outerjoin(counts, counts.c.barcode == ranked.c.barcode)
        .subquery("rows")
    )
    r = rows_q.c
    stmt = (
        select(rows_q)
        .where(
            or_(
                ~r.internal,
                and_(
                    r.dup == 1,
                    or_(r.global_count.is_(None), r.store_count > r.global_count),
                ),
            )
        )
        .order_by(
            r.sold.desc(),
            _fit_first(match, r.size_fit, r.variant),
            _tier(r.rank),
            r.variant.asc(),
            r.size_fit.asc(),
            r.rank.asc(),
            r.bucket.desc(),
            r.store_count.desc(),
            r.similarity.desc(),
            r.name_he.asc().nulls_last(),
            r.barcode.asc(),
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
    unit_qty, unit_type = display_size(
        row.name_he, _decimal_or_none(row.unit_qty), row.unit_type
    )
    return SearchItem(
        barcode=row.barcode,
        name_he=display_name(row.name_he, unit_qty),
        manufacturer=display_manufacturer(row.manufacturer),
        item_type=row.item_type,
        chain_id=row.chain_id,
        unit_qty=unit_qty,
        unit_type=unit_type,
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
            return _response(total, _fuller(session, items, q))
    total, items = _run(session, _text_match(q, fuzzy=False), loc, limit, offset)
    if total == 0:
        # Words that are in no product name ("דוריטוס סגול גדול", "במבה גדולה"): retry
        # without one word, then two, keeping the head noun and any size, as the basket
        # does.
        for reduced in _fewer_words(q):
            total, items = _run(
                session, _text_match(reduced, fuzzy=False), loc, limit, offset
            )
            if total > 0:
                return _response(total, _fuller(session, items, q))
    pack = pack_alternative(q)
    if 0 < total < FUZZY_MIN_HITS and pack is not None and offset == 0:
        # "שישית מירינדה": the few six-packs first, then the single bottles a store
        # sells six of ("מירינדה 1.5 ליטר"), as the basket prices them.
        alt_total, alt_items = _run(
            session, _text_match(pack[0], fuzzy=False), loc, limit, 0
        )
        if alt_total > 0:
            seen = {item.barcode for item in items}
            items += [item for item in alt_items if item.barcode not in seen]
            # Sold rows first, as everywhere (a stable sort keeps each list's order).
            items.sort(key=lambda item: item.store_count == 0)
            return _response(total + alt_total, _fuller(session, items[:limit], q))
    if total < FUZZY_MIN_HITS:
        _set_similarity_threshold(session)
        total, items = _run(session, _text_match(q, fuzzy=True), loc, limit, offset)
    return _response(total, _fuller(session, items, q))


MAX_FALLBACK_RUNS = 8
"""Queries tried, at most, when no product name has every word of ``q``."""


def _fewer_words(q: str) -> list[str]:
    """``q`` without one word, then without two (:func:`reduced_queries`), best first."""
    first = [reduced for reduced, _ in reduced_queries(q)]
    second = [again for reduced in first for again, _ in reduced_queries(reduced)]
    return list(dict.fromkeys(first + second))[:MAX_FALLBACK_RUNS]


HINT_DIGITS = 4


def _fuller(session: Session, items: list[SearchItem], q: str) -> list[SearchItem]:
    """``items`` with a cut stored name replaced by another chain's spelling that names
    more of ``q`` (:func:`app.services.names.fuller_name`): "נוטרילון שלב 1" shows
    "נוטרילון שלב 1 800 גרם", not "תרכובת מזון לתינוקות"."""
    codes = [item.barcode for item in items]
    if not codes:
        return items
    rows = {
        barcode: (name, alt)
        for barcode, name, alt in session.execute(
            select(Product.barcode, Product.name_he, Product.alt_names).where(
                Product.barcode.in_(codes), Product.alt_names.is_not(None)
            )
        )
    }
    out: list[SearchItem] = []
    for item in items:
        name, alt = rows.get(item.barcode, (None, None))
        better = fuller_name(name, alt, q)
        if better is not None and better != name:
            item = item.model_copy(
                update={"name_he": display_name(better, item.unit_qty)}
            )
        out.append(item)
    return out


def _response(total: int, items: list[SearchItem]) -> SearchResponse:
    """The response, with a :attr:`SearchItem.barcode_hint` on rows that read alike."""
    groups: dict[tuple[object, ...], list[SearchItem]] = {}
    for item in items:
        key = (item.name_he, item.unit_qty, item.unit_type, item.manufacturer)
        groups.setdefault(key, []).append(item)
    for twins in groups.values():
        if len(twins) < 2:
            continue
        codes = [item.barcode.rsplit(":", 1)[-1] for item in twins]
        width = HINT_DIGITS
        while width < max(len(c) for c in codes) and len(
            {c[-width:] for c in codes}
        ) < len(codes):
            width += 1
        for item, code in zip(twins, codes, strict=True):
            item.barcode_hint = code[-width:]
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
