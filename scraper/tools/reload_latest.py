"""Reload the newest raw files of every store with the current loader.

A loader change that rewrites what is stored per product (merged names, ``alt_names``,
chain-own PLU keys, file-name store codes) only reaches rows that a new file touches. The
hourly files come in over a day, and a store whose file did not change is not loaded
again (same name and sha256), so after such a deploy the database mixes old and new rows.
This tool reloads, from the raw archive, for every chain:

1. the newest Stores file (per chain code found in the chain's folder);
2. per store, the newest PriceFull, then the newest PromoFull of that store.

Only the date folders of the last ``--days`` days are read, counted back from the
chain's newest date folder (default 2: the newest folder and the one before it), so a
store whose file for today has not arrived yet is reloaded from yesterday's. A PromoFull
whose store has no PriceFull in that window is not loaded (it needs the store's prices).

Files are loaded with ``process_file(..., force=True, refresh=False)``: Stores files
one by one first, then stores in a small process pool (``--workers``), each store's
PriceFull before its PromoFull. Deadlocks between workers are retried, failures get one
more sequential pass, and ``current_prices`` / ``yearly_min`` are refreshed once at the
end. Reloading the file that is already the store's newest writes no new price rows
(the loader counts them as ``stale``); its products are still upserted, which is the
point. Without ``--apply`` it only prints what it would load and never connects to the
database.

Archive layout (``scraper/runner/archive.py``, ``backend/app/api/ingest.py``)::

    <root>/<CHAIN_SLUG>/<YYYY-MM-DD>/<file_stem>.xml.gz

``<root>`` is ``--root``, else ``RAW_ARCHIVE_DIR``, else ``data/raw`` in the repo. The
chains are ``--chains``, else ``ENABLED_SCRAPERS``, else every chain folder.

On the server (compose; the ``parser-worker`` image has the ``scraper`` package,
``DATABASE_URL`` and the ``rawdata`` volume at ``RAW_ARCHIVE_DIR=/data/raw``)::

    docker compose run --rm parser-worker python -m scraper.tools.reload_latest            # dry run
    docker compose run --rm parser-worker python -m scraper.tools.reload_latest --apply

From the repo root, with ``DATABASE_URL`` set::

    python -m scraper.tools.reload_latest --chains SHUFERSAL,RAMI_LEVY --apply
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from scraper.parsers.common import FileKind, parse_file_name

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RAW_ARCHIVE_DIR = REPO_ROOT / "data" / "raw"
ARCHIVE_SUFFIX = ".xml.gz"
DEADLOCK_RETRIES = 3

log = logging.getLogger("scraper.reload_latest")

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


# --------------------------------------------------------------------------------------
# File selection (no database)
# --------------------------------------------------------------------------------------


@dataclass(slots=True)
class StoreFiles:
    """The files to reload for one store."""

    chain_code: str | None
    store_code: str
    price_full: Path
    promo_full: Path | None = None


@dataclass(slots=True)
class ChainSelection:
    """What :func:`select_chain` picked for one chain folder."""

    chain_slug: str
    days: list[str] = field(default_factory=list)
    """Date folders read, newest first."""
    stores_files: list[Path] = field(default_factory=list)
    """Newest Stores file per chain code."""
    stores: list[StoreFiles] = field(default_factory=list)
    promo_without_price: int = 0
    """Stores with a PromoFull but no PriceFull in the window (not loaded)."""
    ignored: int = 0
    """Archive files of another kind (Price / Promo deltas, placeholder, unknown)."""

    @property
    def promo_count(self) -> int:
        return sum(1 for s in self.stores if s.promo_full is not None)


def _is_placeholder(name: str) -> bool:
    from scraper.parsers.pipeline import is_placeholder_chain_name

    return is_placeholder_chain_name(name)


def _ts_key(path: Path) -> tuple[datetime, str]:
    """Newest = latest publication time from the name (no time counts as oldest),
    ties broken by name."""
    return (parse_file_name(path.name).file_ts or _EPOCH, path.name)


def date_folders(chain_dir: Path, days: int, anchor: date | None = None) -> list[Path]:
    """Date folders of ``chain_dir`` within ``days`` days back from ``anchor`` (default:
    the newest date folder), newest first. Folders that are not ``YYYY-MM-DD`` are
    ignored."""
    dated: list[tuple[date, Path]] = []
    if chain_dir.is_dir():
        for child in chain_dir.iterdir():
            if not child.is_dir():
                continue
            try:
                dated.append((date.fromisoformat(child.name), child))
            except ValueError:
                continue
    if not dated:
        return []
    end = anchor or max(d for d, _ in dated)
    start = end - timedelta(days=max(days, 1) - 1)
    return [p for d, p in sorted(dated, reverse=True) if start <= d <= end]


def select_chain(
    root: Path, chain_slug: str, days: int = 2, anchor: date | None = None
) -> ChainSelection:
    """Pick the newest Stores file per chain code and, per store (chain code + the file
    name's store code, the identity :func:`scraper.parsers.pipeline.file_store_code`
    loads under), the newest PriceFull and PromoFull."""
    selection = ChainSelection(chain_slug=chain_slug)
    folders = date_folders(root / chain_slug, days, anchor)
    selection.days = [f.name for f in folders]

    stores_files: dict[str | None, Path] = {}
    newest: dict[tuple[str | None, str], dict[FileKind, Path]] = defaultdict(dict)
    for folder in folders:
        for path in folder.iterdir():
            if not path.is_file() or not path.name.endswith(ARCHIVE_SUFFIX):
                continue
            info = parse_file_name(path.name)
            if info.kind is None or _is_placeholder(path.name):
                selection.ignored += 1
                continue
            if info.kind is FileKind.STORES:
                prev = stores_files.get(info.chain_code)
                if prev is None or _ts_key(path) > _ts_key(prev):
                    stores_files[info.chain_code] = path
                continue
            if info.kind not in (FileKind.PRICE_FULL, FileKind.PROMO_FULL) or not info.store_code:
                selection.ignored += 1
                continue
            slot = newest[(info.chain_code, info.store_code)]
            prev = slot.get(info.kind)
            if prev is None or _ts_key(path) > _ts_key(prev):
                slot[info.kind] = path

    selection.stores_files = sorted(stores_files.values(), key=_ts_key)
    for (chain_code, store_code), kinds in sorted(
        newest.items(), key=lambda kv: (kv[0][0] or "", kv[0][1])
    ):
        price = kinds.get(FileKind.PRICE_FULL)
        if price is None:
            selection.promo_without_price += 1
            continue
        selection.stores.append(
            StoreFiles(
                chain_code=chain_code,
                store_code=store_code,
                price_full=price,
                promo_full=kinds.get(FileKind.PROMO_FULL),
            )
        )
    return selection


def select_all(
    root: Path, chains: Iterable[str], days: int = 2, anchor: date | None = None
) -> list[ChainSelection]:
    return [select_chain(root, slug, days, anchor) for slug in chains]


def chains_from(value: str | None, root: Path) -> list[str]:
    """``--chains`` / ``ENABLED_SCRAPERS`` (comma separated), else every chain folder of
    the archive (folders starting with ``_`` or ``.`` are state, not chains)."""
    if value:
        out = [c.strip().upper() for c in value.split(",") if c.strip()]
        if out:
            return list(dict.fromkeys(out))
    if not root.is_dir():
        return []
    return sorted(
        p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))
    )


def interleave(selections: Sequence[ChainSelection], groups: int) -> list[list[tuple[Path, str]]]:
    """Spread the stores round-robin over ``groups`` task lists, chains interleaved, each
    store's PriceFull directly before its PromoFull (same task, so same worker)."""
    jobs: list[list[tuple[Path, str]]] = []
    queues = [[(sel.chain_slug, s) for s in sel.stores] for sel in selections]
    while any(queues):
        for queue in queues:
            if queue:
                slug, store = queue.pop(0)
                items = [(store.price_full, slug)]
                if store.promo_full is not None:
                    items.append((store.promo_full, slug))
                jobs.append(items)
    tasks: list[list[tuple[Path, str]]] = [[] for _ in range(max(groups, 1))]
    for idx, items in enumerate(jobs):
        tasks[idx % len(tasks)].extend(items)
    return [t for t in tasks if t]


# --------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------


@dataclass(slots=True)
class Outcome:
    path: str
    chain_slug: str
    kind: str | None
    status: str
    reason: str | None = None
    stale: int = 0


def _is_deadlock(reason: str | None) -> bool:
    text = (reason or "").lower()
    return "deadlock" in text or "could not serialize" in text


def _load_one(path: Path, slug: str, state: dict) -> Outcome:  # noqa: ANN001
    """Load one file with retries on deadlocks and a reconnect on a lost connection."""
    from scraper.parsers.load import Loader, connect, price_heartbeat_from_env
    from scraper.parsers.pipeline import process_file

    result = None
    error: str | None = None
    for attempt in range(DEADLOCK_RETRIES + 1):
        try:
            if state.get("loader") is None:
                state["loader"] = Loader(connect(), price_heartbeat=price_heartbeat_from_env())
            result = process_file(
                path, slug, loader=state["loader"], refresh=False, force=True, raise_errors=False
            )
            error = None
        except Exception as exc:  # noqa: BLE001 - lost connection: reconnect and retry
            error = f"{type(exc).__name__}: {exc}"
            loader = state.pop("loader", None)
            if loader is not None:
                try:
                    loader.conn.close()
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(1 + attempt)
            continue
        if result.status == "failed" and _is_deadlock(result.reason) and attempt < DEADLOCK_RETRIES:
            time.sleep(1 + attempt)
            continue
        break
    if result is None or error is not None:
        return Outcome(str(path), slug, None, "failed", error)
    return Outcome(
        str(path),
        slug,
        result.kind,
        result.status,
        result.reason,
        int(result.counts.get("stale") or 0),
    )


def run_task(items: list[tuple[str, str]]) -> list[Outcome]:
    """Pool task: load ``(path, chain_slug)`` items in order on one connection."""
    state: dict = {}
    out = [_load_one(Path(p), slug, state) for p, slug in items]
    if state.get("loader") is not None:
        state["loader"].conn.close()
    return out


def _print_selection(selections: Sequence[ChainSelection], root: Path) -> None:
    print(f"archive: {root}")
    for sel in selections:
        days = ", ".join(sel.days) if sel.days else "no date folders"
        print(
            f"{sel.chain_slug}: days [{days}]; Stores {len(sel.stores_files)},"
            f" PriceFull {len(sel.stores)}, PromoFull {sel.promo_count},"
            f" PromoFull without PriceFull {sel.promo_without_price} (not loaded),"
            f" other files {sel.ignored} (ignored)"
        )
        for path in sel.stores_files:
            print(f"    stores file {path.parent.name}/{path.name}")


def _print_outcomes(outcomes: Sequence[Outcome]) -> None:
    by_chain: dict[str, Counter] = defaultdict(Counter)
    stale: Counter = Counter()
    for o in outcomes:
        by_chain[o.chain_slug][f"{o.kind or '?'}:{o.status}"] += 1
        stale[o.chain_slug] += o.stale
    for slug in sorted(by_chain):
        parts = ", ".join(f"{k} {v}" for k, v in sorted(by_chain[slug].items()))
        print(f"{slug}: {parts}; stale price records (already current) {stale[slug]}")
    bad = [o for o in outcomes if o.status not in ("done", "skipped")]
    for o in bad[:50]:
        print(f"    {o.status}: {Path(o.path).name}: {o.reason}")
    if len(bad) > 50:
        print(f"    ... and {len(bad) - 50} more")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="load the files (default: dry run)")
    parser.add_argument("--chains", help="comma-separated chain slugs (default: ENABLED_SCRAPERS)")
    parser.add_argument("--days", type=int, default=2, help="date folders to look back (default 2)")
    parser.add_argument("--workers", type=int, default=3, help="loader processes (default 3)")
    parser.add_argument("--root", help="raw archive root (default: RAW_ARCHIVE_DIR)")
    args = parser.parse_args(argv)

    root = Path(args.root or os.environ.get("RAW_ARCHIVE_DIR") or DEFAULT_RAW_ARCHIVE_DIR)
    chains = chains_from(args.chains or os.environ.get("ENABLED_SCRAPERS"), root)
    if not chains:
        print(f"no chains (set --chains or ENABLED_SCRAPERS; archive {root})", file=sys.stderr)
        return 2
    selections = select_all(root, chains, days=args.days)
    _print_selection(selections, root)
    total = sum(len(s.stores_files) + len(s.stores) + s.promo_count for s in selections)
    if not args.apply:
        print(f"dry run: {total} files would be loaded; run again with --apply")
        return 0
    if total == 0:
        print("nothing to load")
        return 0

    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(processName)s %(message)s")
    from scraper.parsers.pipeline import refresh_views

    started = time.perf_counter()
    outcomes: list[Outcome] = []
    state: dict = {}
    for sel in selections:
        for path in sel.stores_files:
            outcomes.append(_load_one(path, sel.chain_slug, state))
    if state.get("loader") is not None:
        state["loader"].conn.close()
    print(f"stores files loaded in {time.perf_counter() - started:.0f}s", flush=True)

    workers = max(args.workers, 1)
    tasks = interleave(selections, workers * 8)
    payload = [[(str(p), slug) for p, slug in task] for task in tasks]
    done_tasks = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for out in pool.map(run_task, payload):
            outcomes.extend(out)
            done_tasks += 1
            print(
                f"task {done_tasks}/{len(payload)} done, {time.perf_counter() - started:.0f}s",
                flush=True,
            )

    retry = [o for o in outcomes if o.status in ("failed", "deferred")]
    if retry:
        print(f"retrying {len(retry)} files one by one", flush=True)
        state = {}
        retried = {o.path: _load_one(Path(o.path), o.chain_slug, state) for o in retry}
        if state.get("loader") is not None:
            state["loader"].conn.close()
        outcomes = [retried.get(o.path, o) for o in outcomes]

    _print_outcomes(outcomes)
    seconds = refresh_views()
    print(f"views refreshed in {seconds:.0f}s; total {time.perf_counter() - started:.0f}s")
    failed = sum(1 for o in outcomes if o.status in ("failed", "deferred"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
