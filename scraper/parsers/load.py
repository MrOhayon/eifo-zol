"""Write parsed price-transparency records into PostgreSQL (psycopg 3, no ORM).

The loader consumes the frozen records of :mod:`scraper.parsers.common` (``ChainRec``,
``StoreRec``, ``PriceRec``, ``PromoRec``) and writes the tables of
``backend/alembic/versions/0001_initial.py`` + ``0002_seed_cities.py``. It never imports
the backend ``app`` package: the scraper/parser image is separate from the API image.

Transactions: every ``load_*`` method runs inside the caller's transaction and never
commits. :mod:`scraper.parsers.pipeline` wraps one file in one transaction, so a file
either loads completely or not at all.

Table rules (docs/contracts.md sections 2-3, docs/data-notes.md):

* ``chains``: upsert by ``chain_code``. ``slug`` (the ``ScraperFactory`` name) and
  ``name_he`` are only ever filled or replaced by non-NULL values, so a stub created
  from a price file never blanks what a Stores file wrote.
* ``stores``: upsert by ``(chain_id, store_code)``. The city is resolved in memory with
  :class:`scraper.parsers.stores.CityResolver` over ``cities`` + ``city_aliases``;
  physical stores get the city centroid as ``geom`` with ``geom_source='city'``. Online
  stores get no geom (their Address is a website). A row whose ``geom_source`` is
  ``'address'`` (a future geocoder) keeps its geom. A price/promo file for a store code
  the Stores file has not (yet) listed creates a minimal row (the store code comes from
  the file name when the header disagrees, see
  :func:`scraper.parsers.pipeline.file_store_code`).
* ``products``: upsert by ``barcode`` from the price file's records; the stored row
  improves with every file by the rules of :mod:`scraper.parsers.product_merge` (a
  name cut at 20 characters takes a fuller spelling, a pack size that contradicts the
  name is corrected). Unchanged rows are not rewritten.
* ``prices``: COPY into a temp table, then one INSERT that adds a row only when the price
  differs from that store+barcode's latest row (locked decision "insert only on
  change"). ``observed_at`` is the file time, and a file older than the latest row is
  ignored for that item (out-of-order uploads). Optional heartbeat: see
  :data:`PRICE_HEARTBEAT_ENV`.
* ``promotions`` / ``promotion_items``: upsert by ``(store_id, promo_code)``, items
  replaced by diff, only barcodes with a price at that store are kept (data-notes 5.2
  rule 7; also required by the ``promotion_items -> products`` FK). A PromoFull deletes
  the store's promotions it no longer lists; a Promo (delta) file never deletes.
  Percent promotions (``discounted_price_per_unit`` None, ``discount_rate`` set) are
  stored with ``discounted_price`` NULL and the raw rate: their per-unit price depends
  on the list price at query time and is computed by ``backend/app/services/pricing.py``
  (and :func:`scraper.parsers.promos.effective_unit_price`), so it never goes stale.
* ``ingested_files``: bookkeeping helpers at the bottom of this module.
* ``current_prices`` / ``yearly_min``: :meth:`Loader.refresh_views` runs
  ``REFRESH MATERIALIZED VIEW CONCURRENTLY`` once per batch, and only when
  :meth:`Loader.views_stale` says a price file finished since the last refresh. Both
  views read ``prices`` only, so a batch of promo / Stores files skips the full
  recompute (68-297 s on 6.6M rows, docs review 2026-11-30).
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import astuple, dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

import psycopg
from psycopg import sql

from scraper.parsers.common import (
    ChainRec,
    PriceRec,
    PromoRec,
    StoreRec,
    normalize_chain_code,
    normalize_code,
)
from scraper.parsers.product_merge import ProductRow, merge_product
from scraper.parsers.stores import CityResolver

__all__ = [
    "DEFAULT_DATABASE_URL",
    "MATERIALIZED_VIEWS",
    "PRICE_HEARTBEAT_ENV",
    "Loader",
    "PriceLoadResult",
    "PromoLoadResult",
    "StoreLoadResult",
    "connect",
    "database_url",
    "finish_file",
    "get_ingested_file",
    "latest_file_ts",
    "latest_price_file_ts",
    "libpq_dsn",
    "price_heartbeat_from_env",
    "start_file",
]

log = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = "postgresql+psycopg://eifozol:eifozol-dev@127.0.0.1:5433/eifozol"
"""Same default as ``backend/app/core/config.py`` (the Windows dev DB)."""

MATERIALIZED_VIEWS = ("current_prices", "yearly_min")
"""Refreshed in this order after each batch (both have unique indexes)."""

PRICE_HEARTBEAT_ENV = "PRICE_HEARTBEAT_DAYS"
"""Env var: re-insert an unchanged price once its latest row is this many days old.

Default ``0`` = off, which is the locked rule "insert a prices row only when the price
changes". With the 13-month retention policy that rule eventually deletes the only row
of a price that has been stable for 13 months, and the item then disappears from
``current_prices``; it also leaves ``yearly_min`` after 12 stable months. A value such
as ``28`` keeps one row per item-store at least every 4 weeks, and also bounds how far
back the change check has to look (recent, uncompressed chunks only). Turning it on is
a decision for the owner (it changes a locked decision)."""


# --------------------------------------------------------------------------------------
# Connection helpers
# --------------------------------------------------------------------------------------


def database_url() -> str:
    """``DATABASE_URL`` from the environment, else the local dev default."""
    return os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL


def libpq_dsn(url: str) -> str:
    """Turn a SQLAlchemy URL (``postgresql+psycopg://``) into a libpq URI psycopg accepts."""
    return re.sub(r"^postgres(?:ql)?\+[a-z0-9_]+://", "postgresql://", url.strip())


def connect(url: str | None = None, **kwargs: object) -> psycopg.Connection:
    """Open a psycopg connection (autocommit off) to ``url`` or :func:`database_url`."""
    conn = psycopg.connect(libpq_dsn(url or database_url()), **kwargs)  # type: ignore[arg-type]
    conn.execute("SET TIME ZONE 'UTC'")
    conn.commit()
    return conn


def price_heartbeat_from_env() -> timedelta | None:
    """:data:`PRICE_HEARTBEAT_ENV` as a ``timedelta``; ``None`` when unset, empty or 0."""
    raw = (os.environ.get(PRICE_HEARTBEAT_ENV) or "").strip()
    if not raw:
        return None
    days = float(raw)
    if days < 0:
        raise ValueError(f"{PRICE_HEARTBEAT_ENV} must be >= 0, got {raw!r}")
    return timedelta(days=days) if days > 0 else None


# --------------------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------------------


@dataclass(slots=True)
class StoreLoadResult:
    chain_id: int
    stores_in_file: int = 0
    inserted: int = 0
    updated: int = 0
    city_resolved: int = 0
    city_unresolved: list[str] = field(default_factory=list)
    """Store codes whose city could not be resolved (no geom)."""


@dataclass(slots=True)
class PriceLoadResult:
    chain_id: int
    store_id: int
    observed_at: datetime
    records: int = 0
    duplicate_barcodes: int = 0
    """Records dropped because the same barcode appeared again in the input."""
    products_written: int = 0
    """Products inserted or changed (unchanged products are not rewritten)."""
    prices_inserted: int = 0
    unchanged: int = 0
    stale: int = 0
    """Records not inserted because the file is not newer than what the store has."""
    heartbeats: int = 0
    """Unchanged prices re-inserted by the heartbeat (0 when it is off)."""
    store_created: bool = False


@dataclass(slots=True)
class PromoLoadResult:
    chain_id: int
    store_id: int
    records: int = 0
    duplicate_codes: int = 0
    promotions_written: int = 0
    """Promotions inserted or changed."""
    promotions_unchanged: int = 0
    promotions_without_priced_items: int = 0
    """Records dropped because none of their barcodes has a price at this store."""
    promotions_deleted: int = 0
    items_kept: int = 0
    items_without_price: int = 0
    items_inserted: int = 0
    items_deleted: int = 0
    store_created: bool = False


# --------------------------------------------------------------------------------------
# SQL
# --------------------------------------------------------------------------------------

# "Best row" rule for products: :func:`scraper.parsers.product_merge.merge_product`
# decides, per incoming record, whether the name, manufacturer or pack size improves on
# the stored row (a name cut at 20 characters takes a fuller spelling that keeps its
# words; a pack size that contradicts the name takes the one the name states). Every
# rule only moves towards a better value, so the chains do not flap a row every hour.
# The merge runs in Python against a snapshot of the stored rows; the UPDATE applies a
# change only while the row still equals that snapshot, so a concurrent loader that
# improved the row first is never overwritten (the next file re-evaluates it), and a
# barcode inserted concurrently is left to its first writer.
_PRODUCT_COLUMNS = (
    "item_type",
    "chain_id",
    "name_he",
    "manufacturer",
    "unit_qty",
    "unit_type",
    "is_weighted",
    "alt_names",
)

_STAGE_PRODUCTS = """
    CREATE TEMP TABLE stage_products ON COMMIT DROP AS
    SELECT p.barcode, p.item_type, p.chain_id, p.name_he, p.manufacturer, p.unit_qty,
           p.unit_type, p.is_weighted, p.alt_names, true AS is_new,
           p.item_type AS old_item_type, p.chain_id AS old_chain_id,
           p.name_he AS old_name_he, p.manufacturer AS old_manufacturer,
           p.unit_qty AS old_unit_qty, p.unit_type AS old_unit_type,
           p.is_weighted AS old_is_weighted, p.alt_names AS old_alt_names
    FROM products p
    WITH NO DATA
"""

_INSERT_NEW_PRODUCTS = """
    INSERT INTO products (barcode, item_type, chain_id, name_he, manufacturer, unit_qty,
                          unit_type, is_weighted, alt_names, updated_at)
    SELECT barcode, item_type, chain_id, name_he, manufacturer, unit_qty, unit_type,
           is_weighted, alt_names, now()
    FROM stage_products
    WHERE is_new
    ON CONFLICT (barcode) DO NOTHING
"""

_UPDATE_PRODUCTS = """
    UPDATE products p SET
        item_type = s.item_type,
        chain_id = s.chain_id,
        name_he = s.name_he,
        manufacturer = s.manufacturer,
        unit_qty = s.unit_qty,
        unit_type = s.unit_type,
        is_weighted = s.is_weighted,
        alt_names = s.alt_names,
        updated_at = now()
    FROM stage_products s
    WHERE NOT s.is_new
      AND p.barcode = s.barcode
      AND (p.item_type, p.chain_id, p.name_he, p.manufacturer, p.unit_qty, p.unit_type,
           p.is_weighted, p.alt_names)
          IS NOT DISTINCT FROM
          (s.old_item_type, s.old_chain_id, s.old_name_he, s.old_manufacturer,
           s.old_unit_qty, s.old_unit_type, s.old_is_weighted, s.old_alt_names)
"""

# Latest prices row per staged barcode = the newest of the store's ``current_prices``
# row (as of the last refresh) and any ``prices`` row written after that refresh. Rows
# written after a refresh are always newer than the store's newest ``current_prices``
# row (``%(bound)s``), because a file is only loaded when it is newer than everything
# the store has (see ``load_prices``). The bounded lookback keeps the scan on the newest
# chunk instead of a year of (compressed) history.
_STAGE_LATEST = """
    CREATE TEMP TABLE stage_latest ON COMMIT DROP AS
    SELECT s.barcode, s.price, s.unit_price,
           CASE WHEN r.observed_at IS NOT NULL THEN r.price ELSE c.price END AS last_price,
           COALESCE(r.observed_at, c.observed_at) AS last_at
    FROM stage_items s
    LEFT JOIN current_prices c ON c.store_id = %(store_id)s AND c.barcode = s.barcode
    LEFT JOIN LATERAL (
        SELECT p.price, p.observed_at
        FROM prices p
        WHERE p.store_id = %(store_id)s
          AND p.barcode = s.barcode
          AND p.observed_at > %(bound)s
        ORDER BY p.observed_at DESC
        LIMIT 1
    ) r ON true
"""

_PRICE_COUNTS = """
    SELECT
        count(*) FILTER (WHERE last_at IS NOT NULL AND last_price = price
                         AND (%(since)s::timestamptz IS NULL OR last_at > %(since)s))
            AS unchanged,
        count(*) FILTER (WHERE last_at IS NOT NULL AND last_price = price
                         AND %(since)s::timestamptz IS NOT NULL AND last_at <= %(since)s)
            AS heartbeats
    FROM stage_latest
"""

_INSERT_PRICES = """
    INSERT INTO prices (store_id, barcode, price, unit_price, observed_at)
    SELECT %(store_id)s, barcode, price, unit_price, %(ts)s
    FROM stage_latest
    WHERE last_at IS NULL
       OR (last_at < %(ts)s
           AND (last_price <> price
                OR (%(since)s::timestamptz IS NOT NULL AND last_at <= %(since)s)))
    ON CONFLICT DO NOTHING
"""

# Newest price per barcode at one store (the promos parser's ``list_prices``), from the
# same two sources as ``_STAGE_LATEST``.
_STORE_LIST_PRICES = """
    SELECT DISTINCT ON (barcode) barcode, price
    FROM (
        SELECT barcode, price, observed_at FROM current_prices WHERE store_id = %(store_id)s
        UNION ALL
        SELECT barcode, price, observed_at FROM prices
        WHERE store_id = %(store_id)s AND observed_at > %(bound)s
    ) latest
    ORDER BY barcode, observed_at DESC
"""

_NEG_INFINITY = "-infinity"

_PROMO_COLUMNS = (
    "promo_code",
    "description",
    "reward_type",
    "min_qty",
    "max_qty",
    "discounted_price",
    "discount_rate",
    "club_only",
    "is_gift",
    "starts_at",
    "ends_at",
    "updated_at",
)


# --------------------------------------------------------------------------------------
# The loader
# --------------------------------------------------------------------------------------


class Loader:
    """Writes records for one connection. Caches chain ids, store ids and the city resolver.

    The caches only hold ids of rows that exist, so a rolled-back transaction must call
    :meth:`reset_caches` (the pipeline does this on failure).
    """

    def __init__(self, conn: psycopg.Connection, *, price_heartbeat: timedelta | None = None):
        self.conn = conn
        self.price_heartbeat = price_heartbeat
        self._chain_ids: dict[str, int] = {}
        self._store_ids: dict[tuple[int, str], int] = {}
        self._resolver: CityResolver | None = None
        self._city_geoms: dict[int, bool] = {}
        self.prices_inserted_since_refresh = 0
        """``prices`` rows this loader inserted since its last :meth:`refresh_views`."""

    def reset_caches(self) -> None:
        """Forget cached ids (after a rollback the rows they point to may not exist)."""
        self._chain_ids.clear()
        self._store_ids.clear()

    # ---------------------------------------------------------------- chains

    def upsert_chain(
        self, chain_code: str, *, slug: str | None = None, name: str | None = None
    ) -> int:
        """Insert or update a chain; returns ``chains.id``. NULL never overwrites a value.

        If ``slug`` is already taken by a different chain code, the slug is not set (and a
        warning is logged) instead of failing the file on ``chains_slug_key``.
        """
        code = normalize_chain_code(chain_code)
        if code is None:
            raise ValueError(f"invalid chain code {chain_code!r}")
        slug = slug.strip().upper() if slug and slug.strip() else None
        with self.conn.cursor() as cur:
            if slug is not None:
                cur.execute("SELECT chain_code FROM chains WHERE slug = %s", (slug,))
                owner = cur.fetchone()
                if owner is not None and owner[0] != code:
                    log.warning(
                        "slug %s already belongs to chain %s; not assigning it to %s",
                        slug,
                        owner[0],
                        code,
                    )
                    slug = None
            cur.execute(
                """
                INSERT INTO chains AS c (chain_code, slug, name_he)
                VALUES (%(code)s, %(slug)s, %(name)s)
                ON CONFLICT (chain_code) DO UPDATE SET
                    slug = COALESCE(EXCLUDED.slug, c.slug),
                    name_he = COALESCE(EXCLUDED.name_he, c.name_he)
                WHERE (c.slug, c.name_he) IS DISTINCT FROM
                      (COALESCE(EXCLUDED.slug, c.slug), COALESCE(EXCLUDED.name_he, c.name_he))
                RETURNING id
                """,
                {"code": code, "slug": slug, "name": name},
            )
            row = cur.fetchone()
            if row is None:
                cur.execute("SELECT id FROM chains WHERE chain_code = %s", (code,))
                row = cur.fetchone()
        assert row is not None
        self._chain_ids[code] = row[0]
        return row[0]

    def chain_id(self, chain_code: str, *, slug: str | None = None) -> int:
        """Id of ``chain_code``, creating a stub chain when it is unknown."""
        code = normalize_chain_code(chain_code)
        if code is None:
            raise ValueError(f"invalid chain code {chain_code!r}")
        cached = self._chain_ids.get(code)
        if cached is not None and slug is None:
            return cached
        return self.upsert_chain(code, slug=slug)

    # ---------------------------------------------------------------- cities

    def city_resolver(self) -> CityResolver:
        """Resolver over ``cities`` + ``city_aliases`` (loaded once per loader)."""
        if self._resolver is None:
            with self.conn.cursor() as cur:
                cur.execute("SELECT code, name_he, geom IS NOT NULL FROM cities")
                rows = cur.fetchall()
                cur.execute("SELECT alias, code FROM city_aliases")
                aliases = cur.fetchall()
            self._city_geoms = {code: has_geom for code, _, has_geom in rows}
            self._resolver = CityResolver.from_rows(
                ((code, name) for code, name, _ in rows), aliases
            )
        return self._resolver

    # ---------------------------------------------------------------- stores

    def load_stores(
        self, chain: ChainRec, stores: Sequence[StoreRec], *, slug: str | None = None
    ) -> StoreLoadResult:
        """Upsert the chain and every store of a Stores file. Stores not in the file stay."""
        chain_id = self.upsert_chain(chain.chain_code, slug=slug or chain.slug, name=chain.name)
        result = StoreLoadResult(chain_id=chain_id, stores_in_file=len(stores))
        resolver = self.city_resolver()
        rows = []
        seen: set[str] = set()
        for store in stores:
            code = normalize_code(store.store_code)
            if code is None or code in seen:
                continue
            seen.add(code)
            match = resolver.resolve(store)
            if match is not None:
                result.city_resolved += 1
            else:
                result.city_unresolved.append(code)
            rows.append(
                (
                    code,
                    store.channel,
                    store.name,
                    match.name_he if match else None,
                    store.city_raw,
                    match.code if match else None,
                    store.address,
                    store.store_type,
                    normalize_code(store.sub_chain_code),
                )
            )
        with self.conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE stage_stores (
                    store_code text, channel text, name text, city text, city_raw text,
                    city_code integer, address text, store_type text, sub_chain_code text
                ) ON COMMIT DROP
                """
            )
            with cur.copy(
                "COPY stage_stores (store_code, channel, name, city, city_raw, city_code,"
                " address, store_type, sub_chain_code) FROM STDIN"
            ) as copy:
                for row in rows:
                    copy.write_row(row)
            cur.execute(
                """
                WITH src AS (
                    SELECT s.*,
                           CASE WHEN s.channel = 'store' THEN c.geom END AS geom,
                           CASE WHEN s.channel = 'store' AND c.geom IS NOT NULL
                                THEN 'city' END AS geom_source
                    FROM stage_stores s
                    LEFT JOIN cities c ON c.code = s.city_code
                )
                INSERT INTO stores AS st (chain_id, store_code, channel, name, city, city_raw,
                                          city_code, address, store_type, sub_chain_code,
                                          geom, geom_source, updated_at)
                SELECT %(chain_id)s, store_code, channel, name, city, city_raw, city_code,
                       address, store_type, sub_chain_code, geom, geom_source, now()
                FROM src
                ON CONFLICT (chain_id, store_code) DO UPDATE SET
                    channel = EXCLUDED.channel,
                    name = EXCLUDED.name,
                    city = EXCLUDED.city,
                    city_raw = EXCLUDED.city_raw,
                    city_code = EXCLUDED.city_code,
                    address = EXCLUDED.address,
                    store_type = EXCLUDED.store_type,
                    sub_chain_code = EXCLUDED.sub_chain_code,
                    geom = CASE WHEN st.geom_source = 'address' THEN st.geom
                                ELSE EXCLUDED.geom END,
                    geom_source = CASE WHEN st.geom_source = 'address' THEN st.geom_source
                                       ELSE EXCLUDED.geom_source END,
                    updated_at = EXCLUDED.updated_at
                WHERE (st.channel, st.name, st.city, st.city_raw, st.city_code, st.address,
                       st.store_type, st.sub_chain_code, st.geom_source)
                      IS DISTINCT FROM
                      (EXCLUDED.channel, EXCLUDED.name, EXCLUDED.city, EXCLUDED.city_raw,
                       EXCLUDED.city_code, EXCLUDED.address, EXCLUDED.store_type,
                       EXCLUDED.sub_chain_code,
                       CASE WHEN st.geom_source = 'address' THEN st.geom_source
                            ELSE EXCLUDED.geom_source END)
                   OR (st.geom_source IS DISTINCT FROM 'address'
                       AND st.geom::text IS DISTINCT FROM EXCLUDED.geom::text)
                RETURNING (xmax = 0) AS inserted, id, store_code
                """,
                {"chain_id": chain_id},
            )
            for inserted, store_id, code in cur.fetchall():
                if inserted:
                    result.inserted += 1
                else:
                    result.updated += 1
                self._store_ids[(chain_id, code)] = store_id
        return result

    def store_id(
        self,
        chain_code: str,
        store_code: str,
        *,
        slug: str | None = None,
        sub_chain_code: str | None = None,
    ) -> tuple[int, int, bool]:
        """``(chain_id, store_id, created)`` for a store, creating a minimal row if needed.

        Price and promo files can arrive before the chain's Stores file lists a store;
        the minimal row (chain, code, sub-chain, ``channel='store'``) is completed by the
        next Stores file.
        """
        chain_id = self.chain_id(chain_code, slug=slug)
        code = normalize_code(store_code)
        if code is None:
            raise ValueError(f"invalid store code {store_code!r}")
        cached = self._store_ids.get((chain_id, code))
        if cached is not None:
            return chain_id, cached, False
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO stores (chain_id, store_code, sub_chain_code, updated_at)
                VALUES (%s, %s, %s, now())
                ON CONFLICT (chain_id, store_code) DO NOTHING
                RETURNING id
                """,
                (chain_id, code, normalize_code(sub_chain_code)),
            )
            row = cur.fetchone()
            created = row is not None
            if row is None:
                cur.execute(
                    "SELECT id FROM stores WHERE chain_id = %s AND store_code = %s",
                    (chain_id, code),
                )
                row = cur.fetchone()
        assert row is not None
        if created:
            log.info("created minimal store row chain=%s store=%s", chain_code, code)
        self._store_ids[(chain_id, code)] = row[0]
        return chain_id, row[0], created

    # ---------------------------------------------------------------- prices

    def load_prices(
        self,
        chain_code: str,
        store_code: str,
        records: Iterable[PriceRec],
        *,
        observed_at: datetime,
        slug: str | None = None,
        sub_chain_code: str | None = None,
        newer_file_at: datetime | None = None,
    ) -> PriceLoadResult:
        """Upsert products and insert changed prices of one Price / PriceFull file.

        ``observed_at`` is the file's publication time (aware datetime); every new row of
        the file gets it. When the store already has prices at or after ``observed_at``,
        or ``newer_file_at`` (the time of the newest price file already loaded for the
        store) is at or after it, the file is *stale*: products are still upserted but no
        price row is written. Records of another chain or store than the header raise.
        """
        if observed_at.tzinfo is None:
            raise ValueError("observed_at must be timezone-aware")
        chain_id, store_id, created = self.store_id(
            chain_code, store_code, slug=slug, sub_chain_code=sub_chain_code
        )
        result = PriceLoadResult(
            chain_id=chain_id, store_id=store_id, observed_at=observed_at, store_created=created
        )
        code = normalize_chain_code(chain_code)
        store = normalize_code(store_code)
        by_barcode: dict[str, PriceRec] = {}
        for rec in records:
            result.records += 1
            if (
                normalize_chain_code(rec.chain_code) != code
                or normalize_code(rec.store_code) != store
            ):
                raise ValueError(
                    f"record {rec.barcode} is for chain {rec.chain_code} store {rec.store_code},"
                    f" not {code} {store}"
                )
            if rec.barcode in by_barcode:
                result.duplicate_barcodes += 1
            by_barcode[rec.barcode] = rec  # the last record of a barcode wins

        with self.conn.cursor() as cur:
            cur.execute(
                """
                CREATE TEMP TABLE stage_items ON COMMIT DROP AS
                SELECT p.barcode, p.item_type, p.chain_id, p.name_he, p.manufacturer,
                       p.unit_qty, p.unit_type, p.is_weighted, pr.price, pr.unit_price
                FROM products p CROSS JOIN prices pr
                WITH NO DATA
                """
            )
            with cur.copy(
                "COPY stage_items (barcode, item_type, chain_id, name_he, manufacturer,"
                " unit_qty, unit_type, is_weighted, price, unit_price) FROM STDIN"
            ) as copy:
                for rec in by_barcode.values():
                    copy.write_row(
                        (
                            rec.barcode,
                            rec.item_type,
                            chain_id if rec.item_type == 0 else None,
                            rec.name,
                            rec.manufacturer,
                            rec.quantity,
                            rec.unit_type,
                            rec.is_weighted,
                            rec.price,
                            rec.unit_price,
                        )
                    )
            cur.execute("CREATE UNIQUE INDEX ON stage_items (barcode)")
            cur.execute("ANALYZE stage_items")
            result.products_written = self._upsert_products(cur, chain_id, by_barcode.values())

            bound, store_latest = self._store_price_bounds(store_id)
            if newer_file_at is not None and (store_latest is None or newer_file_at > store_latest):
                store_latest = newer_file_at
            if store_latest is not None and observed_at <= store_latest:
                # An older (or the same) file arriving after a newer one: the newer file
                # already describes the store, so none of these prices is inserted.
                result.stale = len(by_barcode)
                return result

            since = observed_at - self.price_heartbeat if self.price_heartbeat else None
            cur.execute(_STAGE_LATEST, {"store_id": store_id, "bound": bound})
            cur.execute(_PRICE_COUNTS, {"since": since})
            unchanged, heartbeats = cur.fetchone()  # type: ignore[misc]
            cur.execute(_INSERT_PRICES, {"store_id": store_id, "ts": observed_at, "since": since})
            result.prices_inserted = cur.rowcount
            self.prices_inserted_since_refresh += max(cur.rowcount, 0)
            result.unchanged = unchanged
            result.heartbeats = heartbeats
        return result

    def _upsert_products(
        self, cur: psycopg.Cursor, chain_id: int, records: Iterable[PriceRec]
    ) -> int:
        """Insert new products and apply :func:`merge_product` to stored ones.

        Returns the number of rows inserted or changed (unchanged rows are not written).
        See the comment at :data:`_PRODUCT_COLUMNS` for the concurrency rule.
        """
        incoming = {
            rec.barcode: ProductRow(
                rec.item_type,
                chain_id if rec.item_type == 0 else None,
                rec.name,
                rec.manufacturer,
                rec.quantity,
                rec.unit_type,
                rec.is_weighted,
            )
            for rec in records
        }
        if not incoming:
            return 0
        cur.execute(
            "SELECT barcode, " + ", ".join(_PRODUCT_COLUMNS) + " FROM products"
            " WHERE barcode = ANY(%s)",
            (list(incoming),),
        )
        stored = {row[0]: ProductRow(*row[1:]) for row in cur.fetchall()}
        rows = []
        for barcode, new in incoming.items():
            old = stored.get(barcode)
            merged = merge_product(old, new)
            if old is not None and merged == old:
                continue
            rows.append(
                (barcode, *astuple(merged), old is None, *(astuple(old) if old else (None,) * 8))
            )
        if not rows:
            return 0
        cur.execute(_STAGE_PRODUCTS)
        with cur.copy(
            "COPY stage_products (barcode, item_type, chain_id, name_he, manufacturer,"
            " unit_qty, unit_type, is_weighted, alt_names, is_new, old_item_type,"
            " old_chain_id, old_name_he, old_manufacturer, old_unit_qty, old_unit_type,"
            " old_is_weighted, old_alt_names)"
            " FROM STDIN"
        ) as copy:
            for row in rows:
                copy.write_row(row)
        cur.execute("ANALYZE stage_products")
        cur.execute(_INSERT_NEW_PRODUCTS)
        written = max(cur.rowcount, 0)
        cur.execute(_UPDATE_PRODUCTS)
        return written + max(cur.rowcount, 0)

    def _store_price_bounds(self, store_id: int) -> tuple[str | datetime, datetime | None]:
        """``(bound, latest)`` for a store.

        ``bound`` is the newest ``observed_at`` of the store in ``current_prices`` (or
        ``-infinity`` when the view has no row of it): every ``prices`` row newer than
        that was written after the last refresh. ``latest`` is the newest ``observed_at``
        of the store overall (``None`` for a store without prices).
        """
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT max(observed_at) FROM current_prices WHERE store_id = %s", (store_id,)
            )
            view_max = cur.fetchone()[0]  # type: ignore[index]
            bound: str | datetime = view_max if view_max is not None else _NEG_INFINITY
            cur.execute(
                "SELECT max(observed_at) FROM prices WHERE store_id = %s AND observed_at > %s",
                (store_id, bound),
            )
            recent_max = cur.fetchone()[0]  # type: ignore[index]
        return bound, recent_max if recent_max is not None else view_max

    def store_list_prices(self, chain_code: str, store_code: str) -> dict[str, Decimal]:
        """``{barcode: latest price}`` at a store (the promos parser's ``list_prices``).

        Combines ``current_prices`` with the ``prices`` rows written since its last
        refresh, so a PriceFull loaded earlier in the same batch is already visible.
        Empty when the store is unknown.
        """
        code = normalize_chain_code(chain_code)
        store = normalize_code(store_code)
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.id FROM stores s JOIN chains c ON c.id = s.chain_id
                WHERE c.chain_code = %s AND s.store_code = %s
                """,
                (code, store),
            )
            row = cur.fetchone()
            if row is None:
                return {}
            bound, _ = self._store_price_bounds(row[0])
            cur.execute(_STORE_LIST_PRICES, {"store_id": row[0], "bound": bound})
            return {barcode: price for barcode, price in cur.fetchall()}

    # ---------------------------------------------------------------- promotions

    def load_promos(
        self,
        chain_code: str,
        store_code: str,
        promos: Sequence[PromoRec],
        *,
        full: bool,
        slug: str | None = None,
        sub_chain_code: str | None = None,
    ) -> PromoLoadResult:
        """Upsert the promotions of one Promo / PromoFull file.

        ``full=True`` (PromoFull) also deletes the store's promotions that are not in
        ``promos``. Items without a price row at the store are dropped, and a promotion
        left with no items is not stored (and is deleted by a PromoFull).
        """
        chain_id, store_id, created = self.store_id(
            chain_code, store_code, slug=slug, sub_chain_code=sub_chain_code
        )
        result = PromoLoadResult(chain_id=chain_id, store_id=store_id, store_created=created)
        code = normalize_chain_code(chain_code)
        store = normalize_code(store_code)
        by_code: dict[str, PromoRec] = {}
        for promo in promos:
            result.records += 1
            if (
                normalize_chain_code(promo.chain_code) != code
                or normalize_code(promo.store_code) != store
            ):
                raise ValueError(
                    f"promotion {promo.promo_code} is for chain {promo.chain_code} store"
                    f" {promo.store_code}, not {code} {store}"
                )
            if promo.promo_code in by_code:
                # The promos parser emits unique codes (variants get "<id>~<hash>"); a
                # repeat would make the upsert touch one row twice, so keep the first.
                result.duplicate_codes += 1
                log.warning("duplicate promo_code %s at store %s", promo.promo_code, store_id)
                continue
            by_code[promo.promo_code] = promo

        with self.conn.cursor() as cur:
            cur.execute(
                sql.SQL(
                    "CREATE TEMP TABLE stage_promos ON COMMIT DROP AS"
                    " SELECT {cols} FROM promotions WITH NO DATA"
                ).format(cols=sql.SQL(", ").join(map(sql.Identifier, _PROMO_COLUMNS)))
            )
            cur.execute(
                "CREATE TEMP TABLE stage_promo_items (promo_code text, barcode text) ON COMMIT DROP"
            )
            with cur.copy(
                sql.SQL("COPY stage_promos ({cols}) FROM STDIN").format(
                    cols=sql.SQL(", ").join(map(sql.Identifier, _PROMO_COLUMNS))
                )
            ) as copy:
                for promo in by_code.values():
                    copy.write_row(
                        (
                            promo.promo_code,
                            promo.description,
                            promo.reward_type,
                            promo.min_qty,
                            promo.max_qty,
                            promo.discounted_price_per_unit,
                            promo.discount_rate,
                            promo.club_only,
                            promo.is_gift,
                            promo.starts_at,
                            promo.ends_at,
                            promo.updated_at,
                        )
                    )
            with cur.copy("COPY stage_promo_items (promo_code, barcode) FROM STDIN") as copy:
                for promo in by_code.values():
                    for barcode in dict.fromkeys(promo.barcodes):
                        copy.write_row((promo.promo_code, barcode))
            cur.execute("ANALYZE stage_promos")
            cur.execute("ANALYZE stage_promo_items")

            # Keep only items the store has a price for (also satisfies the products FK).
            cur.execute(
                """
                CREATE TEMP TABLE stage_items_ok ON COMMIT DROP AS
                SELECT DISTINCT i.promo_code, i.barcode
                FROM stage_promo_items i
                WHERE EXISTS (SELECT 1 FROM current_prices c
                              WHERE c.store_id = %(store_id)s AND c.barcode = i.barcode)
                   OR EXISTS (SELECT 1 FROM prices p
                              WHERE p.store_id = %(store_id)s AND p.barcode = i.barcode
                                AND p.observed_at > %(bound)s)
                """,
                {"store_id": store_id, "bound": self._store_price_bounds(store_id)[0]},
            )
            cur.execute(
                "SELECT (SELECT count(*) FROM stage_promo_items),"
                " (SELECT count(*) FROM stage_items_ok)"
            )
            total_items, ok_items = cur.fetchone()  # type: ignore[misc]
            result.items_kept = ok_items
            result.items_without_price = total_items - ok_items
            cur.execute(
                """
                DELETE FROM stage_promos sp
                WHERE NOT EXISTS (SELECT 1 FROM stage_items_ok i
                                  WHERE i.promo_code = sp.promo_code)
                """
            )
            result.promotions_without_priced_items = cur.rowcount
            cur.execute("CREATE UNIQUE INDEX ON stage_promos (promo_code)")

            cur.execute(
                """
                INSERT INTO promotions AS p (store_id, promo_code, description, reward_type,
                    min_qty, max_qty, discounted_price, discount_rate, club_only, is_gift,
                    starts_at, ends_at, updated_at)
                SELECT %(store_id)s, promo_code, description, reward_type, min_qty, max_qty,
                       discounted_price, discount_rate, COALESCE(club_only, false),
                       COALESCE(is_gift, false), starts_at, ends_at,
                       COALESCE(updated_at, now())
                FROM stage_promos
                ON CONFLICT (store_id, promo_code) DO UPDATE SET
                    description = EXCLUDED.description,
                    reward_type = EXCLUDED.reward_type,
                    min_qty = EXCLUDED.min_qty,
                    max_qty = EXCLUDED.max_qty,
                    discounted_price = EXCLUDED.discounted_price,
                    discount_rate = EXCLUDED.discount_rate,
                    club_only = EXCLUDED.club_only,
                    is_gift = EXCLUDED.is_gift,
                    starts_at = EXCLUDED.starts_at,
                    ends_at = EXCLUDED.ends_at,
                    updated_at = EXCLUDED.updated_at
                WHERE (p.description, p.reward_type, p.min_qty, p.max_qty, p.discounted_price,
                       p.discount_rate, p.club_only, p.is_gift, p.starts_at, p.ends_at)
                      IS DISTINCT FROM
                      (EXCLUDED.description, EXCLUDED.reward_type, EXCLUDED.min_qty,
                       EXCLUDED.max_qty, EXCLUDED.discounted_price, EXCLUDED.discount_rate,
                       EXCLUDED.club_only, EXCLUDED.is_gift, EXCLUDED.starts_at,
                       EXCLUDED.ends_at)
                """,
                {"store_id": store_id},
            )
            result.promotions_written = cur.rowcount
            cur.execute("SELECT count(*) FROM stage_promos")
            result.promotions_unchanged = cur.fetchone()[0] - result.promotions_written  # type: ignore[index]

            if full:
                cur.execute(
                    """
                    DELETE FROM promotions p
                    WHERE p.store_id = %(store_id)s
                      AND NOT EXISTS (SELECT 1 FROM stage_promos sp
                                      WHERE sp.promo_code = p.promo_code)
                    """,
                    {"store_id": store_id},
                )
                result.promotions_deleted = cur.rowcount
            else:
                # A delta file can still drop a promotion it lists when none of its
                # items is priced at the store any more.
                cur.execute(
                    """
                    DELETE FROM promotions p
                    USING stage_promo_items i
                    WHERE p.store_id = %(store_id)s AND p.promo_code = i.promo_code
                      AND NOT EXISTS (SELECT 1 FROM stage_promos sp
                                      WHERE sp.promo_code = p.promo_code)
                    """,
                    {"store_id": store_id},
                )
                result.promotions_deleted = cur.rowcount

            # Replace items by diff, so an unchanged PromoFull writes nothing.
            cur.execute(
                """
                DELETE FROM promotion_items pi
                USING promotions p
                WHERE pi.promotion_id = p.id
                  AND p.store_id = %(store_id)s
                  AND EXISTS (SELECT 1 FROM stage_promos sp WHERE sp.promo_code = p.promo_code)
                  AND NOT EXISTS (SELECT 1 FROM stage_items_ok i
                                  WHERE i.promo_code = p.promo_code AND i.barcode = pi.barcode)
                """,
                {"store_id": store_id},
            )
            result.items_deleted = cur.rowcount
            cur.execute(
                """
                INSERT INTO promotion_items (promotion_id, barcode)
                SELECT p.id, i.barcode
                FROM stage_items_ok i
                JOIN stage_promos sp ON sp.promo_code = i.promo_code
                JOIN promotions p ON p.store_id = %(store_id)s AND p.promo_code = i.promo_code
                ON CONFLICT (promotion_id, barcode) DO NOTHING
                """,
                {"store_id": store_id},
            )
            result.items_inserted = cur.rowcount
        return result

    # ---------------------------------------------------------------- views

    def refresh_views(self) -> None:
        """``REFRESH MATERIALIZED VIEW CONCURRENTLY`` for ``current_prices`` and ``yearly_min``.

        Runs in the caller's transaction; commit afterwards. CONCURRENTLY keeps the views
        readable by the API during the refresh (both have unique indexes).
        """
        with self.conn.cursor() as cur:
            for view in MATERIALIZED_VIEWS:
                cur.execute(
                    sql.SQL("REFRESH MATERIALIZED VIEW CONCURRENTLY {}").format(
                        sql.Identifier(view)
                    )
                )
        self.prices_inserted_since_refresh = 0

    def views_stale(self) -> bool:
        """True when ``current_prices`` / ``yearly_min`` may lag behind ``prices``.

        Stale when this loader inserted price rows since its last refresh, or when any
        Price / PriceFull file finished (``ingested_files.status = 'done'``) after the
        views' last ``VACUUM`` (the pipeline vacuums right after every refresh, see
        ``scraper.parsers.pipeline.vacuum_views``). The second check covers another
        process, or a crash between a load and its refresh. A missing vacuum time (never
        vacuumed, statistics reset) counts as stale, so the check only ever errs towards
        refreshing.
        """
        if self.prices_inserted_since_refresh:
            return True
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT EXISTS (
                    SELECT 1 FROM ingested_files f
                    WHERE f.kind IN ('price', 'pricefull') AND f.status = 'done'
                      AND (f.processed_at IS NULL OR f.processed_at >= COALESCE(
                          (SELECT min(s.last_vacuum) FROM pg_stat_user_tables s
                           WHERE s.relname = ANY(%(views)s)
                           HAVING count(s.last_vacuum) = %(n)s),
                          '-infinity'::timestamptz))
                )
                """,
                {"views": list(MATERIALIZED_VIEWS), "n": len(MATERIALIZED_VIEWS)},
            )
            return bool(cur.fetchone()[0])  # type: ignore[index]

    def refresh_views_if_stale(self) -> bool:
        """:meth:`refresh_views` when :meth:`views_stale`; returns whether it refreshed."""
        if not self.views_stale():
            log.info("materialized views are current (no price file since the last refresh)")
            return False
        self.refresh_views()
        return True


# --------------------------------------------------------------------------------------
# ingested_files bookkeeping
# --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IngestedFileRow:
    file_name: str
    chain_slug: str | None
    kind: str | None
    store_code: str | None
    file_ts: datetime | None
    sha256: str | None
    status: str
    error: str | None
    received_at: datetime
    processed_at: datetime | None


def get_ingested_file(conn: psycopg.Connection, file_name: str) -> IngestedFileRow | None:
    """The ``ingested_files`` row of ``file_name``, or ``None``."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT file_name, chain_slug, kind, store_code, file_ts, sha256, status, error,
                   received_at, processed_at
            FROM ingested_files WHERE file_name = %s
            """,
            (file_name,),
        )
        row = cur.fetchone()
    return IngestedFileRow(*row) if row else None


def start_file(
    conn: psycopg.Connection,
    file_name: str,
    *,
    chain_slug: str | None,
    kind: str | None,
    store_code: str | None,
    file_ts: datetime | None,
    sha256: str | None,
    status: str = "queued",
) -> None:
    """Insert or refresh the file's row (status ``queued`` while it is being processed).

    Existing values are kept where the new one is NULL (the ingest API may have written
    the row first).
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ingested_files AS f (file_name, chain_slug, kind, store_code, file_ts,
                                             sha256, status, error, processed_at)
            VALUES (%(name)s, %(slug)s, %(kind)s, %(store)s, %(ts)s, %(sha)s, %(status)s,
                    NULL, NULL)
            ON CONFLICT (file_name) DO UPDATE SET
                chain_slug = COALESCE(EXCLUDED.chain_slug, f.chain_slug),
                kind = COALESCE(EXCLUDED.kind, f.kind),
                store_code = COALESCE(EXCLUDED.store_code, f.store_code),
                file_ts = COALESCE(EXCLUDED.file_ts, f.file_ts),
                sha256 = COALESCE(EXCLUDED.sha256, f.sha256),
                status = EXCLUDED.status,
                error = NULL,
                processed_at = NULL
            """,
            {
                "name": file_name,
                "slug": chain_slug,
                "kind": kind,
                "store": store_code,
                "ts": file_ts,
                "sha": sha256,
                "status": status,
            },
        )


def finish_file(
    conn: psycopg.Connection,
    file_name: str,
    *,
    status: str,
    error: str | None = None,
    store_code: str | None = None,
    chain_slug: str | None = None,
) -> None:
    """Set the final status (``done`` / ``failed`` / ``skipped``) and ``processed_at``.

    ``store_code`` / ``chain_slug`` (from the file content) fill or correct the values
    taken from the file name when the row was started."""
    if status not in ("done", "failed", "skipped", "queued"):
        raise ValueError(f"invalid status {status!r}")
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE ingested_files
            SET status = %(status)s, error = %(error)s, processed_at = now(),
                store_code = COALESCE(%(store)s, store_code),
                chain_slug = COALESCE(%(slug)s, chain_slug)
            WHERE file_name = %(name)s
            """,
            {
                "status": status,
                "error": error[:4000] if error else None,
                "store": store_code,
                "slug": chain_slug,
                "name": file_name,
            },
        )


def chain_slugs_by_code(conn: psycopg.Connection) -> Mapping[str, str]:
    """``{chain_code: slug}`` of every chain that has a slug."""
    with conn.cursor() as cur:
        cur.execute("SELECT chain_code, slug FROM chains WHERE slug IS NOT NULL")
        return dict(cur.fetchall())


def latest_file_ts(
    conn: psycopg.Connection,
    chain_slug: str | None,
    store_code: str | None,
    *,
    kinds: Sequence[str],
    exclude: str,
) -> datetime | None:
    """Publication time of the newest file of ``kinds`` already ``done`` for a store.

    Matched by ``chain_slug`` + ``store_code`` in ``ingested_files`` (``exclude`` is the
    file being loaded). For prices this catches an older file that arrives after a newer
    one which changed no price (and so left no newer ``prices`` row); for promotions it
    is the only ordering guard. ``None`` when unknown.
    """
    if not chain_slug or not store_code:
        return None
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT max(file_ts) FROM ingested_files
            WHERE status = 'done' AND kind = ANY(%s)
              AND chain_slug = %s AND store_code = %s AND file_name <> %s
            """,
            (list(kinds), chain_slug, normalize_code(store_code), exclude),
        )
        row = cur.fetchone()
    return row[0] if row else None


def latest_price_file_ts(
    conn: psycopg.Connection, chain_slug: str | None, store_code: str | None, *, exclude: str
) -> datetime | None:
    """:func:`latest_file_ts` for Price / PriceFull files."""
    return latest_file_ts(
        conn, chain_slug, store_code, kinds=("price", "pricefull"), exclude=exclude
    )
