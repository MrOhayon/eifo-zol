"""Raw-file archive and the delivery ledger.

Archive layout (contracts §2)::

    $RAW_ARCHIVE_DIR/<chain_slug>/<YYYY-MM-DD>/<file_stem>.xml.gz

* ``chain_slug`` is the upstream ``ScraperFactory`` enum name (``SHUFERSAL``), which is
  also ``chains.slug``.
* ``YYYY-MM-DD`` is the publication date taken from the file name (Israel time, see
  :func:`scraper.parsers.common.parse_file_name`); when the name carries no date, the
  date the file was archived (Israel time) is used.
* ``file_stem`` is the portal file name without ``.gz`` / ``.xml`` / ``.zip``. The
  archived member is always the decompressed XML, so the archived name is
  ``<file_stem>.xml`` + ``.gz``.
* The gzip stream is written with ``mtime=0`` and no embedded file name, so the same
  XML always produces the same bytes. ``sha256`` everywhere in this package is the
  digest of the **decompressed XML**, not of the gzip stream.

The ledger (SQLite, one file in the state dir) records every archived file and whether
it was delivered to the sink (``upload`` or ``local``). The upstream library never
downloads a file twice, so the ledger is what lets a failed delivery be retried from
the archive on a later run, and what stops a file with an unchanged digest from being
delivered again.
"""

from __future__ import annotations

import gzip
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from scraper.parsers.common import (
    ISRAEL_TZ,
    FileKind,
    parse_file_name,
    read_xml_bytes,
    strip_file_extensions,
)

log = logging.getLogger(__name__)

ARCHIVE_SUFFIX = ".xml.gz"
GZIP_LEVEL = 6

KIND_ORDER: tuple[FileKind, ...] = (
    FileKind.STORES,
    FileKind.PRICE_FULL,
    FileKind.PRICE,
    FileKind.PROMO_FULL,
    FileKind.PROMO,
)
"""Delivery order. Stores first (store rows), full prices before deltas, promotions last
(promotion_items reference products created by the price files)."""

STATUS_PENDING = "pending"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"
LEDGER_STATUSES = (STATUS_PENDING, STATUS_DONE, STATUS_FAILED, STATUS_SKIPPED)


# --------------------------------------------------------------------------------------
# Naming
# --------------------------------------------------------------------------------------


def now_israel() -> datetime:
    return datetime.now(ISRAEL_TZ)


def xml_file_name(name: str) -> str:
    """``PriceFull7290027600007-001-036-20261129-030000.gz`` -> ``...-030000.xml``."""
    stem = strip_file_extensions(name)
    if not stem:
        raise ValueError(f"file name has no stem: {name!r}")
    return f"{stem}.xml"


def archive_file_name(name: str) -> str:
    """Archived file name: ``<file_stem>.xml.gz``."""
    return xml_file_name(name) + ".gz"


def archive_date(name: str, received_at: datetime | None = None) -> date:
    """Publication date from the file name (Israel time), else the receive date."""
    file_ts = parse_file_name(name).file_ts
    if file_ts is not None:
        return file_ts.astimezone(ISRAEL_TZ).date()
    received = received_at or now_israel()
    if received.tzinfo is None:
        received = received.replace(tzinfo=ISRAEL_TZ)
    return received.astimezone(ISRAEL_TZ).date()


def archive_path(
    root: str | Path, chain_slug: str, name: str, received_at: datetime | None = None
) -> Path:
    """``<root>/<chain_slug>/<YYYY-MM-DD>/<file_stem>.xml.gz``."""
    slug = chain_slug.strip().upper()
    if not slug or any(sep in slug for sep in ("/", "\\", "..")):
        raise ValueError(f"invalid chain slug: {chain_slug!r}")
    day = archive_date(name, received_at).isoformat()
    return Path(root) / slug / day / archive_file_name(name)


def gzip_bytes(data: bytes) -> bytes:
    """Deterministic gzip: no timestamp, no embedded file name."""
    return gzip.compress(data, compresslevel=GZIP_LEVEL, mtime=0)


def sha256_hex(data: bytes) -> str:
    return sha256(data).hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        raise


# --------------------------------------------------------------------------------------
# Archiving
# --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ArchivedFile:
    """One file in the raw archive."""

    chain_slug: str
    file_name: str
    """Canonical name: ``<file_stem>.xml`` (``ingested_files.file_name``)."""
    path: Path
    """Absolute path of the ``.xml.gz`` in the archive."""
    sha256: str
    """Digest of the decompressed XML."""
    kind: FileKind | None
    file_ts: datetime | None
    size: int
    """Size of the archived gzip in bytes."""

    @property
    def upload_name(self) -> str:
        return self.path.name


def archive_bytes(
    root: str | Path,
    chain_slug: str,
    name: str,
    data: bytes,
    received_at: datetime | None = None,
) -> ArchivedFile:
    """Store ``data`` (raw XML, or gzip/zip of it) under the archive layout.

    The content is decompressed first (by magic bytes) so the archive always holds
    gzip(XML). An existing file at the same path is replaced atomically.
    """
    xml = read_xml_bytes(data)
    target = archive_path(root, chain_slug, name, received_at).resolve()
    packed = gzip_bytes(xml)
    _atomic_write(target, packed)
    info = parse_file_name(name)
    return ArchivedFile(
        chain_slug=chain_slug.strip().upper(),
        file_name=xml_file_name(name),
        path=target,
        sha256=sha256_hex(xml),
        kind=info.kind,
        file_ts=info.file_ts,
        size=len(packed),
    )


def archive_staged_file(
    root: str | Path, chain_slug: str, staged: Path, received_at: datetime | None = None
) -> ArchivedFile:
    """Archive a file the scraper wrote to its staging folder. The staged file is kept;
    the caller deletes it after the ledger has recorded the archive."""
    return archive_bytes(root, chain_slug, staged.name, staged.read_bytes(), received_at)


def read_archived_xml(path: str | Path) -> bytes:
    return read_xml_bytes(Path(path))


# --------------------------------------------------------------------------------------
# Ledger
# --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class LedgerEntry:
    file_name: str
    chain_slug: str
    kind: str | None
    file_ts: datetime | None
    sha256: str
    archive_path: Path
    status: str
    attempts: int
    last_error: str | None
    detail: str | None
    created_at: datetime
    updated_at: datetime

    def to_archived(self) -> ArchivedFile:
        size = self.archive_path.stat().st_size if self.archive_path.exists() else 0
        return ArchivedFile(
            chain_slug=self.chain_slug,
            file_name=self.file_name,
            path=self.archive_path,
            sha256=self.sha256,
            kind=FileKind(self.kind) if self.kind else None,
            file_ts=self.file_ts,
            size=size,
        )


_SCHEMA = """
CREATE TABLE IF NOT EXISTS deliveries (
    file_name    TEXT PRIMARY KEY,
    chain_slug   TEXT NOT NULL,
    kind         TEXT,
    file_ts      TEXT,
    sha256       TEXT NOT NULL,
    archive_path TEXT NOT NULL,
    status       TEXT NOT NULL,
    attempts     INTEGER NOT NULL DEFAULT 0,
    last_error   TEXT,
    detail       TEXT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_deliveries_status ON deliveries (status);
CREATE INDEX IF NOT EXISTS ix_deliveries_updated_at ON deliveries (updated_at);
"""


def _iso(value: datetime | None) -> str | None:
    """UTC ISO-8601 with microseconds, so stored timestamps compare correctly as text."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=ISRAEL_TZ)
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def _from_iso(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


class Ledger:
    """Delivery state of archived files, keyed by canonical file name.

    Thread-safe (one connection guarded by a lock). Rows:

    * ``pending``: archived, not delivered yet (new file, or new content).
    * ``done``: the sink accepted it (upload answered ``queued``/``skipped``, or the
      local pipeline returned).
    * ``failed``: the last attempt failed; retried on later runs until
      ``max_attempts`` is reached.
    * ``skipped``: deliberately not delivered (e.g. an older Stores file superseded
      by a newer one in the same run).
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> Ledger:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @staticmethod
    def _entry(row: sqlite3.Row) -> LedgerEntry:
        return LedgerEntry(
            file_name=row["file_name"],
            chain_slug=row["chain_slug"],
            kind=row["kind"],
            file_ts=_from_iso(row["file_ts"]),
            sha256=row["sha256"],
            archive_path=Path(row["archive_path"]),
            status=row["status"],
            attempts=row["attempts"],
            last_error=row["last_error"],
            detail=row["detail"],
            created_at=_from_iso(row["created_at"]) or now_israel(),
            updated_at=_from_iso(row["updated_at"]) or now_israel(),
        )

    def get(self, file_name: str) -> LedgerEntry | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM deliveries WHERE file_name = ?", (file_name,)
            ).fetchone()
        return self._entry(row) if row else None

    def register(self, archived: ArchivedFile) -> bool:
        """Record an archived file. Returns ``True`` when it needs delivery.

        A file whose name and digest match a ``done`` or ``skipped`` row is not
        delivered again. New content under a known name resets the row to
        ``pending`` with zero attempts.
        """
        now = _iso(now_israel())
        kind = archived.kind.value if archived.kind else None
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT sha256, status FROM deliveries WHERE file_name = ?",
                (archived.file_name,),
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO deliveries (file_name, chain_slug, kind, file_ts, sha256,"
                    " archive_path, status, attempts, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
                    (
                        archived.file_name,
                        archived.chain_slug,
                        kind,
                        _iso(archived.file_ts),
                        archived.sha256,
                        str(archived.path),
                        STATUS_PENDING,
                        now,
                        now,
                    ),
                )
                return True
            if row["sha256"] == archived.sha256:
                # Same content: keep the outcome, refresh the location.
                self._conn.execute(
                    "UPDATE deliveries SET archive_path = ?, updated_at = ? WHERE file_name = ?",
                    (str(archived.path), now, archived.file_name),
                )
                return row["status"] in (STATUS_PENDING, STATUS_FAILED)
            self._conn.execute(
                "UPDATE deliveries SET chain_slug = ?, kind = ?, file_ts = ?, sha256 = ?,"
                " archive_path = ?, status = ?, attempts = 0, last_error = NULL,"
                " detail = NULL, updated_at = ? WHERE file_name = ?",
                (
                    archived.chain_slug,
                    kind,
                    _iso(archived.file_ts),
                    archived.sha256,
                    str(archived.path),
                    STATUS_PENDING,
                    now,
                    archived.file_name,
                ),
            )
            return True

    def _set(
        self,
        file_name: str,
        sha: str,
        status: str,
        *,
        error: str | None = None,
        detail: str | None = None,
        count_attempt: bool,
    ) -> bool:
        """Update a row if its digest still matches (a newer archive wins)."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE deliveries SET status = ?, last_error = ?, detail = ?,"
                " attempts = attempts + ?, updated_at = ? WHERE file_name = ? AND sha256 = ?",
                (
                    status,
                    error,
                    detail,
                    1 if count_attempt else 0,
                    _iso(now_israel()),
                    file_name,
                    sha,
                ),
            )
            return cur.rowcount == 1

    def mark_done(self, file_name: str, sha: str, detail: str | None = None) -> bool:
        return self._set(file_name, sha, STATUS_DONE, detail=detail, count_attempt=True)

    def mark_failed(self, file_name: str, sha: str, error: str) -> bool:
        return self._set(file_name, sha, STATUS_FAILED, error=error[:2000], count_attempt=True)

    def mark_skipped(self, file_name: str, sha: str, reason: str) -> bool:
        return self._set(file_name, sha, STATUS_SKIPPED, detail=reason, count_attempt=False)

    def pending(self, max_attempts: int | None = None) -> list[LedgerEntry]:
        """Rows to deliver (``pending``, and ``failed`` below ``max_attempts``), in
        delivery order: by kind (:data:`KIND_ORDER`), then file time, then name."""
        sql = "SELECT * FROM deliveries WHERE status = ?"
        params: list[object] = [STATUS_PENDING]
        if max_attempts is None:
            sql += " OR status = ?"
            params.append(STATUS_FAILED)
        else:
            sql += " OR (status = ? AND attempts < ?)"
            params.extend([STATUS_FAILED, max_attempts])
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        entries = [self._entry(r) for r in rows]
        return sort_for_delivery(entries)

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS n FROM deliveries GROUP BY status"
            ).fetchall()
        return {r["status"]: r["n"] for r in rows}

    def prune(self, older_than: datetime) -> int:
        """Delete ``done``/``skipped`` rows last touched before ``older_than``."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "DELETE FROM deliveries WHERE status IN (?, ?) AND updated_at < ?",
                (STATUS_DONE, STATUS_SKIPPED, _iso(older_than)),
            )
            return cur.rowcount


def _kind_rank(kind: str | FileKind | None) -> int:
    for idx, candidate in enumerate(KIND_ORDER):
        if kind == candidate or kind == candidate.value:
            return idx
    return len(KIND_ORDER)


def _ts_key(value: datetime | None) -> str:
    return _iso(value) or ""


def sort_for_delivery(entries: Iterable[LedgerEntry]) -> list[LedgerEntry]:
    return sorted(
        entries,
        key=lambda e: (_kind_rank(e.kind), e.chain_slug, _ts_key(e.file_ts), e.file_name),
    )


# --------------------------------------------------------------------------------------
# Delivery
# --------------------------------------------------------------------------------------


class FatalDeliveryError(Exception):
    """Stops the whole delivery pass (e.g. the server rejected the ingest token)."""


@dataclass(slots=True)
class DeliveryStats:
    delivered: int = 0
    failed: int = 0
    missing: int = 0
    aborted: bool = False
    errors: list[str] = field(default_factory=list)

    def merge(self, other: DeliveryStats) -> None:
        self.delivered += other.delivered
        self.failed += other.failed
        self.missing += other.missing
        self.aborted = self.aborted or other.aborted
        self.errors.extend(other.errors)


DeliverFn = Callable[[ArchivedFile], str | None]
"""Delivers one archived file; returns an optional detail string (e.g. the server's
``status``). Raises on failure; :class:`FatalDeliveryError` aborts the pass."""


def _phases(entries: list[LedgerEntry]) -> Iterator[list[LedgerEntry]]:
    current: list[LedgerEntry] = []
    rank: int | None = None
    for entry in entries:
        entry_rank = _kind_rank(entry.kind)
        if rank is not None and entry_rank != rank:
            yield current
            current = []
        rank = entry_rank
        current.append(entry)
    if current:
        yield current


def deliver_pending(
    ledger: Ledger,
    deliver: DeliverFn,
    *,
    concurrency: int = 1,
    max_attempts: int | None = None,
) -> DeliveryStats:
    """Deliver every pending ledger row, one kind at a time (:data:`KIND_ORDER`).

    Within a kind, up to ``concurrency`` files are delivered in parallel. A kind
    finishes before the next one starts, so every Stores file reaches the sink before
    any price file, and every price file before any promotion file.
    """
    stats = DeliveryStats()
    entries = ledger.pending(max_attempts=max_attempts)
    if not entries:
        return stats
    workers = max(1, concurrency)
    abort = threading.Event()
    stats_lock = threading.Lock()

    def one(entry: LedgerEntry) -> None:
        if abort.is_set():
            return
        if not entry.archive_path.exists():
            msg = f"{entry.file_name}: archive file missing at {entry.archive_path}"
            log.error(msg)
            ledger.mark_failed(entry.file_name, entry.sha256, msg)
            with stats_lock:
                stats.missing += 1
                stats.errors.append(msg)
            return
        try:
            detail = deliver(entry.to_archived())
        except FatalDeliveryError as exc:
            abort.set()
            msg = f"{entry.file_name}: {exc}"
            log.error("delivery aborted: %s", msg)
            ledger.mark_failed(entry.file_name, entry.sha256, str(exc))
            with stats_lock:
                stats.failed += 1
                stats.aborted = True
                stats.errors.append(msg)
            return
        except Exception as exc:  # noqa: BLE001 - every failure is recorded and retried later
            msg = f"{entry.file_name}: {type(exc).__name__}: {exc}"
            log.warning("delivery failed: %s", msg)
            ledger.mark_failed(entry.file_name, entry.sha256, f"{type(exc).__name__}: {exc}")
            with stats_lock:
                stats.failed += 1
                stats.errors.append(msg)
            return
        ledger.mark_done(entry.file_name, entry.sha256, detail)
        with stats_lock:
            stats.delivered += 1
        log.info("delivered %s (%s)", entry.file_name, detail or "ok")

    for phase in _phases(entries):
        if abort.is_set():
            break
        if workers == 1 or len(phase) == 1:
            for entry in phase:
                one(entry)
        else:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="deliver") as pool:
                list(pool.map(one, phase))
    return stats


# --------------------------------------------------------------------------------------
# Retention
# --------------------------------------------------------------------------------------


def prune_archive(
    root: str | Path, keep_days: int, ledger: Ledger, today: date | None = None
) -> int:
    """Delete archived files in date folders older than ``keep_days`` days.

    Only files the ledger marks ``done`` or ``skipped`` (or does not know at all) are
    removed; pending and failed files stay until delivered. Empty folders are removed.
    ``keep_days <= 0`` keeps everything. Returns the number of files deleted.
    """
    if keep_days <= 0:
        return 0
    root = Path(root)
    if not root.is_dir():
        return 0
    cutoff = (today or now_israel().date()) - timedelta(days=keep_days)
    removed = 0
    for slug_dir in root.iterdir():
        if not slug_dir.is_dir() or slug_dir.name.startswith((".", "_")):
            continue
        for day_dir in slug_dir.iterdir():
            if not day_dir.is_dir():
                continue
            try:
                day = date.fromisoformat(day_dir.name)
            except ValueError:
                continue
            if day >= cutoff:
                continue
            for item in day_dir.iterdir():
                if not item.is_file() or not item.name.endswith(ARCHIVE_SUFFIX):
                    continue
                entry = ledger.get(item.name[: -len(".gz")])
                if entry is not None and entry.status not in (STATUS_DONE, STATUS_SKIPPED):
                    continue
                item.unlink()
                removed += 1
            if not any(day_dir.iterdir()):
                shutil.rmtree(day_dir, ignore_errors=True)
    return removed
