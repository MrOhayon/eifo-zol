"""Parser worker: consumes the Redis list ``ingest:queue`` and loads each archived file.

``POST /v1/ingest/files`` archives an uploaded file under
``$RAW_ARCHIVE_DIR/<chain_slug>/<YYYY-MM-DD>/<file_stem>.xml.gz``, writes its
``ingested_files`` row (status ``queued``) and pushes the file name to ``ingest:queue``.
This worker:

1. ``BLPOP``\\s one name, then drains up to ``--batch-size`` more without blocking, so a
   burst of uploads becomes one batch with one materialized-view refresh.
2. Resolves each name to its archived file: ``chain_slug`` and ``received_at`` come from
   the ``ingested_files`` row, the path from ``scraper.runner.archive.archive_path``; if
   the file is not there, any ``<RAW_ARCHIVE_DIR>/<slug>/*/<file_stem>.*`` is used.
3. Processes the batch with :func:`scraper.parsers.pipeline.process_batch` (Stores, then
   prices, then promotions; one ``REFRESH MATERIALIZED VIEW CONCURRENTLY`` at the end).
   ``ingested_files.status`` becomes ``done`` / ``skipped`` / ``failed``.
4. A promotion file whose store has no prices yet is *deferred*: it goes to the sorted
   set ``ingest:deferred`` and is pushed back to the queue after ``--defer-seconds``.
   After ``--max-defers`` attempts it is loaded anyway (its items without a price at the
   store are dropped, as data-notes 5.2 rule 7 says).

Queue payload: the file name (``<file_stem>.xml``, as ``ingested_files.file_name``). A
JSON object ``{"file_name": ..., "chain_slug": ..., "path": ...}`` is accepted too.

If the database is unreachable the drained names are pushed back to the head of the
queue and the worker retries with a backoff, so no file is lost.

Environment: ``DATABASE_URL``, ``REDIS_URL``, ``RAW_ARCHIVE_DIR`` (same names and
defaults as ``backend/app/core/config.py``), optional ``PRICE_HEARTBEAT_DAYS``
(see :mod:`scraper.parsers.load`).

Run: ``python -m scraper.runner.worker`` (``--once`` drains the queue and exits).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import redis

from scraper.parsers.common import strip_file_extensions
from scraper.parsers.load import connect, finish_file, get_ingested_file
from scraper.parsers.pipeline import FileResult, canonical_file_name, process_batch, process_file

__all__ = [
    "DEFERRED_KEY",
    "QUEUE_KEY",
    "QueueItem",
    "Worker",
    "WorkerConfig",
    "main",
    "parse_payload",
    "resolve_archive_path",
]

log = logging.getLogger("scraper.worker")

QUEUE_KEY = "ingest:queue"
"""Redis list the ingest API pushes file names to (docs/contracts.md section 5)."""
DEFERRED_KEY = "ingest:deferred"
"""Sorted set of deferred file names, scored by the time they may be retried."""
DEFER_COUNT_KEY = "ingest:deferred:count"
"""Hash ``file_name -> number of deferrals``."""

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REDIS_URL = "redis://localhost:6379/0"
DEFAULT_RAW_ARCHIVE_DIR = REPO_ROOT / "data" / "raw"


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    database_url: str | None = None
    redis_url: str = DEFAULT_REDIS_URL
    raw_archive_dir: Path = DEFAULT_RAW_ARCHIVE_DIR
    batch_size: int = 200
    block_timeout: int = 5
    defer_seconds: int = 300
    max_defers: int = 6

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None, **overrides: Any) -> WorkerConfig:
        env = os.environ if environ is None else environ
        values: dict[str, Any] = {
            "database_url": env.get("DATABASE_URL") or None,
            "redis_url": env.get("REDIS_URL") or DEFAULT_REDIS_URL,
            "raw_archive_dir": Path(env.get("RAW_ARCHIVE_DIR") or DEFAULT_RAW_ARCHIVE_DIR),
        }
        values.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**values)


@dataclass(frozen=True, slots=True)
class QueueItem:
    """One decoded queue entry."""

    file_name: str
    chain_slug: str | None = None
    path: Path | None = None
    raw: str = ""
    """The payload exactly as popped (pushed back unchanged on a DB outage)."""


def parse_payload(raw: bytes | str) -> QueueItem:
    """Decode a queue entry: a bare file name or a JSON object with ``file_name``."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    text = text.strip()
    if text.startswith("{"):
        body = json.loads(text)
        name = str(body["file_name"]).strip()
        path = body.get("path")
        return QueueItem(
            file_name=name,
            chain_slug=(body.get("chain_slug") or None),
            path=Path(path) if path else None,
            raw=text,
        )
    if not text:
        raise ValueError("empty queue entry")
    return QueueItem(file_name=text, raw=text)


def resolve_archive_path(
    root: Path, chain_slug: str | None, file_name: str, received_at: Any = None
) -> Path | None:
    """Locate the archived file of ``file_name`` under ``root``.

    First the exact path the archive writes
    (``<root>/<slug>/<date>/<file_stem>.xml.gz``), then any file of any date of that
    slug (or of every slug when the slug is unknown) whose stem matches; the newest one
    wins.
    """
    stem = strip_file_extensions(file_name)
    if chain_slug:
        from scraper.runner.archive import archive_path

        try:
            exact = archive_path(root, chain_slug, file_name, received_at)
        except ValueError:
            exact = None
        if exact is not None and exact.is_file():
            return exact
    slug_dirs = [root / chain_slug.strip().upper()] if chain_slug else [root / "*"]
    candidates: list[Path] = []
    for slug_dir in slug_dirs:
        pattern = f"{slug_dir.name}/*/{stem}*"
        candidates.extend(
            p for p in root.glob(pattern) if p.is_file() and strip_file_extensions(p.name) == stem
        )
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


class Worker:
    """The consume-process loop. ``redis_client`` and ``conn`` can be injected (tests)."""

    def __init__(
        self,
        config: WorkerConfig,
        *,
        redis_client: redis.Redis | None = None,
        conn: psycopg.Connection | None = None,
    ) -> None:
        self.config = config
        # redis-py 8 defaults socket_timeout to 5 s, which equals BLPOP's own 5 s block: an idle queue then
        # raised TimeoutError and crash-looped the worker. The read timeout must outlast the block.
        self.redis = redis_client or redis.Redis.from_url(
            config.redis_url,
            socket_timeout=config.block_timeout + 25,
            socket_connect_timeout=10,
        )
        self._conn = conn
        self._own_conn = conn is None
        self.stopping = False

    # ------------------------------------------------------------------ plumbing

    @property
    def conn(self) -> psycopg.Connection:
        if self._conn is None or self._conn.closed:
            self._conn = connect(self.config.database_url)
            self._own_conn = True
        return self._conn

    def close(self) -> None:
        if self._own_conn and self._conn is not None and not self._conn.closed:
            self._conn.close()

    def stop(self, *_: object) -> None:
        log.info("stop requested")
        self.stopping = True

    def release_deferred(self, now: float | None = None) -> int:
        """Move deferred names whose time has come back to the end of the queue."""
        now = time.time() if now is None else now
        due = self.redis.zrangebyscore(DEFERRED_KEY, "-inf", now)
        for raw in due:
            # ZREM first: only the worker that removed it re-queues it.
            if self.redis.zrem(DEFERRED_KEY, raw):
                self.redis.rpush(QUEUE_KEY, raw)
        return len(due)

    def pop_batch(self, block: bool = True) -> list[bytes]:
        """One blocking pop plus a non-blocking drain, up to ``batch_size`` entries."""
        first: Any
        if block:
            try:
                popped = self.redis.blpop([QUEUE_KEY], timeout=self.config.block_timeout)
            except redis.exceptions.TimeoutError:
                # a slow reply is an empty pop, not a reason to die (the main loop just polls again)
                log.warning("blpop: socket timeout, treating as an empty queue")
                return []
            if popped is None:
                return []
            first = popped[1]
        else:
            first = self.redis.lpop(QUEUE_KEY)
            if first is None:
                return []
        batch = [first]
        if self.config.batch_size > 1:
            more = self.redis.lpop(QUEUE_KEY, self.config.batch_size - 1)
            if more:
                batch.extend(more)
        return batch

    def requeue_front(self, raws: Sequence[bytes | str]) -> None:
        """Push entries back to the head of the queue, keeping their order."""
        if raws:
            self.redis.lpush(QUEUE_KEY, *reversed(list(raws)))

    # ------------------------------------------------------------------ processing

    def _defer(self, item: QueueItem) -> None:
        count = int(self.redis.hincrby(DEFER_COUNT_KEY, item.file_name, 1))
        due = time.time() + self.config.defer_seconds
        self.redis.zadd(DEFERRED_KEY, {item.raw or item.file_name: due})
        log.info(
            "deferred %s (attempt %d), retry after %ds",
            item.file_name,
            count,
            self.config.defer_seconds,
        )

    def process(self, raws: Sequence[bytes | str]) -> list[FileResult]:
        """Process one popped batch. Raises ``psycopg.OperationalError`` on a DB outage."""
        conn = self.conn
        items: list[QueueItem] = []
        for raw in raws:
            try:
                items.append(parse_payload(raw))
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                log.error("dropping malformed queue entry %r: %s", raw, exc)

        entries: list[tuple[Path, str | None, str]] = []
        forced: list[tuple[Path, str | None, str]] = []
        results: list[FileResult] = []
        for item in items:
            row = get_ingested_file(conn, item.file_name)
            conn.commit()
            slug = item.chain_slug or (row.chain_slug if row else None)
            path = item.path if item.path and item.path.is_file() else None
            if path is None:
                path = resolve_archive_path(
                    self.config.raw_archive_dir,
                    slug,
                    item.file_name,
                    row.received_at if row else None,
                )
            if path is None:
                message = f"archived file not found under {self.config.raw_archive_dir}"
                log.error("%s: %s", item.file_name, message)
                if row is not None:
                    finish_file(conn, item.file_name, status="failed", error=message)
                    conn.commit()
                results.append(
                    FileResult(file_name=item.file_name, kind=None, status="failed", reason=message)
                )
                continue
            defers = int(self.redis.hget(DEFER_COUNT_KEY, item.file_name) or 0)
            entry = (path, slug, item.file_name)
            (forced if defers >= self.config.max_defers else entries).append(entry)

        by_name = {i.file_name: i for i in items}
        results.extend(process_batch(entries, conn=conn))
        for path, slug, name in forced:
            log.warning(
                "%s: loading without store prices after %d deferrals", name, self.config.max_defers
            )
            results.append(
                process_file(
                    path,
                    slug,
                    file_name=name,
                    conn=conn,
                    refresh=True,
                    require_prices=False,
                    raise_errors=False,
                )
            )
        for result in results:
            if result.status == "deferred" and result.file_name in by_name:
                self._defer(by_name[result.file_name])
            elif result.status in ("done", "skipped", "failed"):
                self.redis.hdel(DEFER_COUNT_KEY, result.file_name)
            log.info(
                "%s %s parse=%.2fs load=%.2fs %s",
                result.status,
                result.file_name,
                result.parse_seconds,
                result.load_seconds,
                result.reason or "",
            )
        return results

    def run(self, *, once: bool = False) -> int:
        """Loop until stopped (``once``: until the queue is empty). Returns files handled."""
        handled = 0
        backoff = 1.0
        while not self.stopping:
            self.release_deferred()
            raws = self.pop_batch(block=not once)
            if not raws:
                if once:
                    break
                continue
            try:
                handled += len(self.process(raws))
                backoff = 1.0
            except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                # Raised only when the connection itself is unusable (process_file
                # records ordinary per-file errors as 'failed'). Files of this batch that
                # already finished come back as 'skipped' (same name and sha256).
                log.error("database unavailable (%s); re-queuing %d entries", exc, len(raws))
                self.requeue_front(raws)
                if self._conn is not None and not self._conn.closed:
                    try:
                        self._conn.close()
                    except psycopg.Error:
                        pass
                self._conn = None
                if once:
                    raise
                time.sleep(backoff)
                backoff = min(backoff * 2, 60.0)
        return handled


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Eifo Zol parser worker (Redis ingest:queue)")
    parser.add_argument("--once", action="store_true", help="drain the queue, then exit")
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--block-timeout", type=int, default=None, help="BLPOP timeout, seconds")
    parser.add_argument("--defer-seconds", type=int, default=None)
    parser.add_argument("--max-defers", type=int, default=None)
    parser.add_argument("--env-file", type=Path, default=None, help="load KEY=VALUE lines first")
    parser.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"))
    parser.add_argument(
        "--file",
        action="append",
        default=[],
        metavar="NAME",
        help="process this ingested file name now (bypasses the queue); repeatable",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if args.env_file is not None:
        from scraper.runner.run import load_env_file

        load_env_file(args.env_file)

    config = WorkerConfig.from_env(
        batch_size=args.batch_size,
        block_timeout=args.block_timeout,
        defer_seconds=args.defer_seconds,
        max_defers=args.max_defers,
    )
    worker = Worker(config)
    signal.signal(signal.SIGINT, worker.stop)
    signal.signal(signal.SIGTERM, worker.stop)
    try:
        if args.file:
            results = worker.process([canonical_file_name(n) for n in args.file])
            return 0 if all(r.status in ("done", "skipped") for r in results) else 1
        handled = worker.run(once=args.once)
        log.info("worker stopped after %d files", handled)
        return 0
    finally:
        worker.close()


if __name__ == "__main__":
    sys.exit(main())
