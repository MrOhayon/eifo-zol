"""One raw file in, rows in the database out: parse by file kind, load, book-keep.

Entry points:

* :func:`process_file` - one file (path to plain XML, ``.gz`` or ``.zip``). Used by the
  local sink of ``scraper/runner/run.py`` and by ``scraper/runner/worker.py``.
* :func:`process_batch` - several files in dependency order, with one materialized-view
  refresh at the end (what the worker does with each drained batch).
* :func:`refresh_views` - ``REFRESH MATERIALIZED VIEW CONCURRENTLY`` for both views.

Naming and digests follow ``scraper/runner/archive.py`` so the runner, the ingest API
and the worker agree on ``ingested_files``: the key is the canonical name
``<file_stem>.xml`` (:func:`canonical_file_name`) and ``sha256`` is the digest of the
**decompressed XML** (:func:`content_sha256`).

Ordering (:func:`batch_order_key`): Stores files first (store rows, cities), then price
files, then promotion files, each group by publication time with full files before
deltas. A promotion file needs its store's prices: the promos parser classifies items
against the store's list prices and drops items the store does not sell. When the store
has no price rows yet, :func:`process_file` raises :class:`MissingPrices` (unless
``require_prices=False``) instead of loading a PromoFull that would delete every
promotion of the store; callers retry it after the store's PriceFull.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from scraper.parsers.common import (
    FileHeader,
    FileKind,
    load_xml,
    parse_file_name,
    read_header,
    read_xml_bytes,
    strip_file_extensions,
)
from scraper.parsers.load import (
    MATERIALIZED_VIEWS,
    Loader,
    connect,
    finish_file,
    get_ingested_file,
    latest_file_ts,
    latest_price_file_ts,
    price_heartbeat_from_env,
    start_file,
)

__all__ = [
    "FileResult",
    "file_store_code",
    "MissingPrices",
    "batch_order_key",
    "canonical_file_name",
    "content_sha256",
    "is_placeholder_chain_name",
    "process_batch",
    "process_file",
    "refresh_views",
    "vacuum_views",
]

log = logging.getLogger(__name__)

_KIND_GROUP = {
    FileKind.STORES: 0,
    FileKind.PRICE_FULL: 1,
    FileKind.PRICE: 1,
    FileKind.PROMO_FULL: 2,
    FileKind.PROMO: 2,
}
_FULL_KINDS = (FileKind.STORES, FileKind.PRICE_FULL, FileKind.PROMO_FULL)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_PLACEHOLDER_CHAIN_RE = re.compile(r"^[A-Za-z]+(0+)(?:-|$)")


class MissingPrices(RuntimeError):
    """A promotion file arrived before its store has any price rows. Retry it later."""


class StaleFile(RuntimeError):
    """A promotion file older than one already loaded for its store; it is skipped."""


def _connection_lost(conn: psycopg.Connection) -> bool:
    """True when ``conn`` can no longer be used (server gone, network down)."""
    return bool(conn.closed or conn.broken)


@dataclass(slots=True)
class FileResult:
    """Outcome of :func:`process_file`. ``str(result)`` is the status."""

    file_name: str
    kind: str | None
    status: str
    """``done``, ``skipped``, ``failed`` or ``deferred`` (``MissingPrices``)."""
    reason: str | None = None
    chain_slug: str | None = None
    chain_code: str | None = None
    store_code: str | None = None
    parse_seconds: float = 0.0
    load_seconds: float = 0.0
    counts: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return self.status


# --------------------------------------------------------------------------------------
# Naming helpers (shared with the runner and the ingest API)
# --------------------------------------------------------------------------------------


def canonical_file_name(name: str | Path) -> str:
    """``ingested_files.file_name``: ``<file_stem>.xml`` (directories and ``.gz`` /
    ``.xml`` / ``.zip`` suffixes removed). Same as ``scraper.runner.archive.xml_file_name``."""
    stem = strip_file_extensions(str(name))
    if not stem:
        raise ValueError(f"file name has no stem: {name!r}")
    return f"{stem}.xml"


def content_sha256(data: bytes) -> str:
    """Hex SHA-256 of the decompressed XML bytes (gzip / zip are unwrapped first)."""
    return hashlib.sha256(read_xml_bytes(data)).hexdigest()


def is_placeholder_chain_name(name: str) -> bool:
    """True for names whose chain code is all zeros (Yohananof's stale
    ``PromoFull0000000000000-00-1-...`` legacy files, superseded per data-notes 2.1)."""
    stem = strip_file_extensions(name)
    return _PLACEHOLDER_CHAIN_RE.match(stem) is not None


def batch_order_key(name: str) -> tuple[int, datetime, int, str]:
    """Sort key: Stores, then prices, then promotions; within a group by publication
    time, full before delta at the same time, then by name."""
    info = parse_file_name(name)
    group = _KIND_GROUP.get(info.kind, 3) if info.kind else 3
    ts = info.file_ts or _EPOCH
    return (group, ts, 0 if info.kind in _FULL_KINDS else 1, info.file_name)


# --------------------------------------------------------------------------------------
# Processing
# --------------------------------------------------------------------------------------


def file_store_code(name: str, header: FileHeader) -> str | None:
    """The store a Price / Promo file belongs to: the file name's store code when it
    disagrees with the header's ``StoreID``, else the header's.

    Yayno Bitan / Carrefour (7290055700007) publish PriceFull files whose header carries
    an older, shorter store code: ``PriceFull7290055700007-001-426-...`` says StoreID 232
    (the Stores file lists store 426 as "קרפור סיטי קניון גבעתיים (2320)"), 464 says 417,
    473 says 520. Loaded under the header code, the prices landed on placeholder store
    rows with no city, or on another real branch (417, Kiryat Ono, got branch 464's
    prices). The chain's PromoFull headers and its Stores file use the file-name codes, so
    the file name is the identity that matches the rest of the chain's data. The other
    phase-1 chains always agree (2026-12-04 archive: 0 of 1,883 files differ). The file
    name is only used when it names the same chain as the header.
    """
    info = parse_file_name(name)
    if (
        info.store_code is not None
        and header.store_code is not None
        and info.store_code != header.store_code
        and (info.chain_code is None or info.chain_code == header.chain_code)
    ):
        log.warning(
            "%s: header StoreID %s differs from the file name's store %s; using the file name",
            name,
            header.store_code,
            info.store_code,
        )
        return info.store_code
    return header.store_code if header.store_code is not None else info.store_code


def _resolve_slug(chain_slug: str | None, chain_code: str | None) -> str | None:
    """The ``chains.slug`` to write: the given slug when it fits the chain code, else the
    chain adapter's slug. A slug that belongs to another chain's adapter is dropped."""
    from scraper.parsers.chains import ADAPTERS, adapter_for_slug, get_adapter

    adapter = get_adapter(chain_code)
    if chain_slug:
        slug = chain_slug.strip().upper()
        try:
            owner = adapter_for_slug(slug)
        except KeyError:
            return slug
        if chain_code is None or owner.chain_code == chain_code or chain_code not in ADAPTERS:
            return slug
        log.warning(
            "chain slug %s does not match chain code %s; using the adapter's", slug, chain_code
        )
    return adapter.slug


def _load(
    loader: Loader,
    kind: FileKind,
    data: bytes,
    name: str,
    chain_slug: str | None,
    result: FileResult,
    *,
    require_prices: bool,
) -> None:
    """Parse ``data`` as ``kind`` and write it with ``loader`` (inside the open transaction)."""
    if kind is FileKind.STORES:
        from scraper.parsers.stores import parse_stores

        started = time.perf_counter()
        parsed = parse_stores(data)
        result.parse_seconds = time.perf_counter() - started
        result.chain_code = parsed.chain.chain_code
        slug = _resolve_slug(chain_slug, parsed.chain.chain_code)
        result.chain_slug = slug
        started = time.perf_counter()
        loaded = loader.load_stores(parsed.chain, parsed.stores, slug=slug)
        result.load_seconds = time.perf_counter() - started
        result.counts = {
            "stores": loaded.stores_in_file,
            "inserted": loaded.inserted,
            "updated": loaded.updated,
            "city_resolved": loaded.city_resolved,
            "city_unresolved": loaded.city_unresolved,
            "duplicate_store_codes": list(parsed.duplicate_store_codes),
        }
        return

    if kind in (FileKind.PRICE_FULL, FileKind.PRICE):
        from scraper.parsers.prices import parse_prices_root

        started = time.perf_counter()
        price_root = load_xml(data)
        parsed_prices = parse_prices_root(
            price_root,
            file_name=name,
            store_code=file_store_code(name, read_header(price_root)),
        )
        result.parse_seconds = time.perf_counter() - started
        result.chain_code = parsed_prices.chain_code
        result.store_code = parsed_prices.store_code
        slug = _resolve_slug(chain_slug, parsed_prices.chain_code)
        result.chain_slug = slug
        observed_at = parsed_prices.file_ts or parse_file_name(name).file_ts or datetime.now(UTC)
        started = time.perf_counter()
        loaded_prices = loader.load_prices(
            parsed_prices.chain_code,
            parsed_prices.store_code,
            parsed_prices.prices,
            observed_at=observed_at,
            slug=slug,
            sub_chain_code=parsed_prices.header.sub_chain_code,
            newer_file_at=latest_price_file_ts(
                loader.conn, slug, parsed_prices.store_code, exclude=name
            ),
        )
        result.load_seconds = time.perf_counter() - started
        result.counts = {
            "items_seen": parsed_prices.items_seen,
            "records": loaded_prices.records,
            "parser_duplicates": parsed_prices.duplicates,
            "parser_skipped": dict(parsed_prices.skipped),
            "products_written": loaded_prices.products_written,
            "prices_inserted": loaded_prices.prices_inserted,
            "unchanged": loaded_prices.unchanged,
            "stale": loaded_prices.stale,
            "heartbeats": loaded_prices.heartbeats,
            "store_created": loaded_prices.store_created,
            "observed_at": observed_at.isoformat(),
        }
        return

    # Promo / PromoFull: the parser needs the store's list prices, read from the DB.
    from scraper.parsers.promos import parse_promos_root

    started = time.perf_counter()
    root = load_xml(data)
    header = read_header(root)
    xml_seconds = time.perf_counter() - started
    if header.chain_code is None or header.store_code is None:
        raise ValueError(
            f"promo file header lacks ChainID/StoreID (chain={header.chain_code!r},"
            f" store={header.store_code!r})"
        )
    store_code = file_store_code(name, header)
    if store_code != header.store_code:
        header = replace(header, store_code=store_code)
    result.chain_code = header.chain_code
    result.store_code = header.store_code
    slug = _resolve_slug(chain_slug, header.chain_code)
    result.chain_slug = slug
    file_ts = parse_file_name(name).file_ts
    if file_ts is not None:
        # A PromoFull replaces the store's promotions, so an older file loaded after a
        # newer one (a retried delivery, a long deferral) would roll the store back.
        same = latest_file_ts(
            loader.conn, slug, header.store_code, kinds=(kind.value,), exclude=name
        )
        other_kind = "promo" if kind is FileKind.PROMO_FULL else "promofull"
        other = latest_file_ts(
            loader.conn, slug, header.store_code, kinds=(other_kind,), exclude=name
        )
        if (same is not None and same >= file_ts) or (other is not None and other > file_ts):
            newest = max(t for t in (same, other) if t is not None)
            raise StaleFile(
                f"a newer promotion file of store {header.store_code}"
                f" ({newest.isoformat()}) is already loaded"
            )
    started = time.perf_counter()
    list_prices = loader.store_list_prices(header.chain_code, header.store_code)
    lookup_seconds = time.perf_counter() - started
    if not list_prices and require_prices:
        raise MissingPrices(
            f"store {header.chain_code}/{header.store_code} has no prices yet;"
            " load its PriceFull before this promotion file"
        )
    started = time.perf_counter()
    # An empty mapping would tell the parser "the store sells nothing" and drop every
    # item; None (forced load without prices) applies the structural rules only.
    parsed_promos = parse_promos_root(
        root, list_prices=list_prices or None, file_name=name, store_code=header.store_code
    )
    result.parse_seconds = xml_seconds + time.perf_counter() - started
    started = time.perf_counter()
    loaded_promos = loader.load_promos(
        header.chain_code,
        header.store_code,
        parsed_promos.promotions,
        full=kind is FileKind.PROMO_FULL,
        slug=slug,
        sub_chain_code=header.sub_chain_code,
    )
    result.load_seconds = lookup_seconds + time.perf_counter() - started
    stats = parsed_promos.stats
    result.counts = {
        "promotions_seen": stats.promotions_seen,
        "records": loaded_promos.records,
        "employee_promotions_skipped": stats.employee_promotions_skipped,
        "parser_items_not_in_store": stats.items_not_in_store,
        "kinds": dict(stats.kinds),
        "promotions_written": loaded_promos.promotions_written,
        "promotions_unchanged": loaded_promos.promotions_unchanged,
        "promotions_deleted": loaded_promos.promotions_deleted,
        "promotions_without_priced_items": loaded_promos.promotions_without_priced_items,
        "duplicate_codes": loaded_promos.duplicate_codes,
        "items_kept": loaded_promos.items_kept,
        "items_without_price": loaded_promos.items_without_price,
        "items_inserted": loaded_promos.items_inserted,
        "items_deleted": loaded_promos.items_deleted,
        "store_created": loaded_promos.store_created,
        "list_prices": len(list_prices),
    }


def process_file(
    path: str | Path,
    chain_slug: str | None = None,
    *,
    file_name: str | None = None,
    conn: psycopg.Connection | None = None,
    loader: Loader | None = None,
    refresh: bool = True,
    force: bool = False,
    require_prices: bool = True,
    raise_errors: bool = True,
) -> FileResult:
    """Parse and load one raw file, recording it in ``ingested_files``.

    * ``chain_slug``: ``ScraperFactory`` name (``chains.slug``); when omitted, the chain
      adapter's slug for the file's chain code is used.
    * ``file_name``: the ``ingested_files`` key; defaults to
      :func:`canonical_file_name` of ``path``.
    * ``conn`` / ``loader``: reuse a connection (and its caches) across files. Without
      either a connection to ``DATABASE_URL`` is opened and closed here.
    * ``refresh``: refresh the materialized views after a successful load. Batch callers
      pass ``False`` and call :func:`refresh_views` once.
    * ``force``: load even when the same name + sha256 is already ``done``.
    * ``require_prices``: raise :class:`MissingPrices` for a promotion file whose store
      has no prices (see the module docstring).
    * ``raise_errors``: re-raise a failure after recording it (the runner retries on an
      exception); ``False`` returns a ``failed`` / ``deferred`` result instead. A lost
      database connection is always raised (nothing could be recorded), so the worker
      can put its batch back on the queue.

    An older promotion file than one already loaded for the store is ``skipped``.

    The file's rows are written in one transaction; on any error it is rolled back and the
    file is marked ``failed`` (or left ``queued`` with the reason, for ``MissingPrices``).
    """
    path = Path(path)
    name = file_name or canonical_file_name(path.name)
    info = parse_file_name(name)
    kind = info.kind
    result = FileResult(
        file_name=name,
        kind=kind.value if kind else None,
        status="failed",
        chain_slug=chain_slug,
        store_code=info.store_code,
    )

    own_conn = conn is None and loader is None
    if loader is None:
        conn = conn or connect()
        loader = Loader(conn, price_heartbeat=price_heartbeat_from_env())
    conn = loader.conn
    try:
        data = read_xml_bytes(path)
        sha = hashlib.sha256(data).hexdigest()

        existing = get_ingested_file(conn, name)
        conn.commit()
        if (
            not force
            and existing is not None
            and existing.status in ("done", "skipped")
            and existing.sha256 == sha
        ):
            result.status = "skipped"
            result.reason = f"already {existing.status} with the same sha256"
            return result

        slug_hint = chain_slug or (existing.chain_slug if existing else None)
        if kind is None or is_placeholder_chain_name(name):
            reason = (
                "placeholder chain code 0000000000000 (stale legacy file)"
                if kind is not None
                else "unknown file kind"
            )
            start_file(
                conn,
                name,
                chain_slug=slug_hint,
                kind=kind.value if kind else None,
                store_code=info.store_code,
                file_ts=info.file_ts,
                sha256=sha,
                status="skipped",
            )
            finish_file(conn, name, status="skipped", error=reason)
            conn.commit()
            result.status = "skipped"
            result.reason = reason
            return result

        start_file(
            conn,
            name,
            chain_slug=slug_hint,
            kind=kind.value,
            store_code=info.store_code,
            file_ts=info.file_ts,
            sha256=sha,
        )
        conn.commit()

        try:
            _load(loader, kind, data, name, slug_hint, result, require_prices=require_prices)
            finish_file(
                conn,
                name,
                status="done",
                store_code=result.store_code,
                chain_slug=result.chain_slug,
            )
            conn.commit()
        except StaleFile as exc:
            conn.rollback()
            loader.reset_caches()
            finish_file(
                conn,
                name,
                status="skipped",
                error=str(exc),
                store_code=result.store_code,
                chain_slug=result.chain_slug,
            )
            conn.commit()
            result.status = "skipped"
            result.reason = str(exc)
            return result
        except MissingPrices as exc:
            conn.rollback()
            loader.reset_caches()
            finish_file(conn, name, status="queued", error=str(exc))
            conn.commit()
            result.status = "deferred"
            result.reason = str(exc)
            if raise_errors:
                raise
            return result
        except Exception as exc:
            if _connection_lost(conn):
                # Nothing can be recorded; the caller (worker / runner) must retry.
                loader.reset_caches()
                result.reason = f"{type(exc).__name__}: {exc}"
                raise
            conn.rollback()
            loader.reset_caches()
            message = f"{type(exc).__name__}: {exc}"
            try:
                finish_file(conn, name, status="failed", error=message)
                conn.commit()
            except psycopg.Error:
                conn.rollback()
                log.exception("could not record failure of %s", name)
            result.status = "failed"
            result.reason = message
            log.error("failed to load %s: %s", name, message)
            if raise_errors:
                raise
            return result

        result.status = "done"
        if refresh:
            started = time.perf_counter()
            refreshed = loader.refresh_views_if_stale()
            conn.commit()
            if refreshed:
                vacuum_views(conn)
                result.counts["refresh_seconds"] = round(time.perf_counter() - started, 3)
        log.info(
            "loaded %s (%s) parse=%.2fs load=%.2fs %s",
            name,
            result.kind,
            result.parse_seconds,
            result.load_seconds,
            result.counts,
        )
        return result
    except Exception as exc:
        if result.status == "failed" and result.reason is None:
            # Failure before the load step (unreadable file, DB error on bookkeeping).
            result.reason = f"{type(exc).__name__}: {exc}"
            try:
                conn.rollback()
            except psycopg.Error:
                pass
        if raise_errors or _connection_lost(conn):
            raise
        return result
    finally:
        if own_conn:
            conn.close()


def vacuum_views(conn: psycopg.Connection) -> None:
    """``VACUUM (ANALYZE)`` both materialized views after a refresh.

    A concurrent refresh leaves dead tuples and a cold visibility map, so the API's
    index-only scans on ``current_prices`` fall back to heap fetches and the planner
    works from stale statistics. VACUUM cannot run inside a transaction: this switches
    the connection to autocommit for the duration (the caller must have committed).
    Failures are logged, never raised: the views are already refreshed.
    """
    previous = conn.autocommit
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            for view in MATERIALIZED_VIEWS:
                cur.execute(sql.SQL("VACUUM (ANALYZE) {}").format(sql.Identifier(view)))
    except psycopg.Error as exc:
        log.warning("VACUUM of the materialized views failed: %s", exc)
    finally:
        try:
            conn.autocommit = previous
        except psycopg.Error:
            pass


def refresh_views(conn: psycopg.Connection | None = None) -> float:
    """Refresh ``current_prices`` and ``yearly_min`` concurrently; returns the seconds taken."""
    own = conn is None
    conn = conn or connect()
    try:
        started = time.perf_counter()
        Loader(conn).refresh_views()
        conn.commit()
        vacuum_views(conn)
        return time.perf_counter() - started
    finally:
        if own:
            conn.close()


def process_batch(
    files: Iterable[tuple[str | Path, str | None] | tuple[str | Path, str | None, str | None]],
    *,
    conn: psycopg.Connection | None = None,
    force: bool = False,
    require_prices: bool = True,
) -> list[FileResult]:
    """Process ``(path, chain_slug[, file_name])`` entries in :func:`batch_order_key` order.

    Failures do not stop the batch (each is recorded in ``ingested_files``). The
    materialized views are refreshed once at the end when at least one file loaded and
    a price file finished since the last refresh (:meth:`Loader.views_stale`).
    """
    entries = []
    for entry in files:
        path, slug = entry[0], entry[1]
        name = entry[2] if len(entry) > 2 and entry[2] else canonical_file_name(Path(path).name)  # type: ignore[misc]
        entries.append((Path(path), slug, name))
    entries.sort(key=lambda e: batch_order_key(e[2]))

    own = conn is None
    conn = conn or connect()
    loader = Loader(conn, price_heartbeat=price_heartbeat_from_env())
    results: list[FileResult] = []
    try:
        for path, slug, name in entries:
            results.append(
                process_file(
                    path,
                    slug,
                    file_name=name,
                    loader=loader,
                    refresh=False,
                    force=force,
                    require_prices=require_prices,
                    raise_errors=False,
                )
            )
        if any(r.status == "done" for r in results):
            started = time.perf_counter()
            refreshed = loader.refresh_views_if_stale()
            conn.commit()
            if refreshed:
                vacuum_views(conn)
                log.info("refreshed materialized views in %.2fs", time.perf_counter() - started)
        return results
    finally:
        if own:
            conn.close()
