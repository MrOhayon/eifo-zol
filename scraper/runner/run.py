"""Scraper runner CLI: download, archive, deliver.

Usage (from the repo root)::

    python -m scraper.runner.run [--env-file .env] once  [--chain SHUFERSAL] [--limit 5]
    python -m scraper.runner.run [--env-file .env] loop
    python -m scraper.runner.run [--env-file .env] deliver

``once``
    One pass for every chain in ``ENABLED_SCRAPERS``. Steps:

    1. Download new files with the upstream library.
    2. Archive each one as gzip under ``RAW_ARCHIVE_DIR/<slug>/<date>/``.
    3. Deliver everything still pending to ``SCRAPER_SINK``:
       * ``upload``: POST to ``UPLOAD_URL``.
       * ``local``: ``scraper.parsers.pipeline.process_file``.

    Used by the Windows scheduled task (hourly).
``loop``
    ``once`` every ``SCRAPE_INTERVAL_MINUTES``, until SIGTERM/SIGINT (Docker).
``deliver``
    Only step 3. Use it to retry failed uploads without scraping.

How the upstream library is driven
----------------------------------
``il_supermarket_scarper.ScarpingTask`` is a thread wrapper around
``MainScrapperRunner``. ``MainScrapperRunner`` runs one process per chain, writes each
downloaded file through a ``FileOutput``, and remembers what it downloaded in a status
database (``verified_downloads``: listing hash + name + sha256), so a file is never
downloaded twice.

The runner calls ``MainScrapperRunner`` directly, in the foreground, and overrides
``_init_file_outputs`` to change two things:

* **Output.** ``DiskFileOutput`` writes into a staging folder in the state dir. After
  the pass, every staged file is new or changed content: the library writes nothing
  for an unchanged file (``SaveDecision.REWROTE_SAME``). Staged files are archived,
  then deleted. A crash between download and archive leaves them staged, and the next
  run picks them up.
* **Status database.** The library's JSON status database rewrites its whole file on
  every insert, and it journals one event for every file *listed* on a portal
  (thousands per run for Shufersal). Run hourly, that file grows without bound and
  each run gets slower. :class:`SqliteStatusDatabase` keeps only what the library
  reads back (``verified_downloads``) plus download failures. Rows older than
  ``SCRAPER_STATUS_KEEP_DAYS`` are pruned.

``ScarpingTask.consume()`` is not used. It returns the per-chain ``FileOutput``
objects, not results; queue output would push whole files through a
``multiprocessing.Manager`` queue.

File selection
--------------
* Only ``SCRAPER_FILE_TYPES`` (default Stores + PriceFull + PromoFull).
* Files whose chain code is ``0000000000000`` are never downloaded: they are stale
  Yohananof legacy PromoFull files (docs/data-notes.md §2.1).
* Price/promo files must carry a date from the last ``SCRAPER_DAYS_BACK`` days
  (default 1: today and yesterday, Israel time) in their name. Stores files are
  exempt, because some chains republish them only every few days.
* When one pass downloads several Stores files of one chain (laibcatalog lists two
  a second apart), only the newest is delivered; the others are archived and marked
  ``skipped``.
"""

from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import multiprocessing
import os
import re
import signal
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from il_supermarket_scarper.scrapper_runner import MainScrapperRunner
from il_supermarket_scarper.scrappers_factory import ScraperFactory
from il_supermarket_scarper.utils.databases.base import AbstractDataBase
from il_supermarket_scarper.utils.files.file_output import DiskFileOutput
from il_supermarket_scarper.utils.files.file_types import FileTypesFilters
from il_supermarket_scarper.utils.scraping.folders_name import DumpFolderNames

from scraper.parsers.common import FileKind
from scraper.runner.archive import (
    ArchivedFile,
    DeliveryStats,
    Ledger,
    archive_staged_file,
    deliver_pending,
    now_israel,
    prune_archive,
)
from scraper.runner.upload import Uploader

log = logging.getLogger("scraper.runner")

REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_SCRAPERS = (
    "SHUFERSAL",
    "RAMI_LEVY",
    "YOHANANOF",
    "VICTORY_NEW_SOURCE",
    "YAYNO_BITAN_AND_CARREFOUR",
    "MAHSANI_ASHUK_NEW_SOURCE",
)
DEFAULT_FILE_TYPES = (
    FileTypesFilters.STORE_FILE.name,
    FileTypesFilters.PRICE_FULL_FILE.name,
    FileTypesFilters.PROMO_FULL_FILE.name,
)
SINKS = ("local", "upload")

EXIT_OK = 0
EXIT_FAILURES = 1
EXIT_CONFIG = 2
EXIT_LOCKED = 3

_ZERO_CHAIN_RE = re.compile(r"^[A-Za-z]+0{13}(?!\d)")


class ConfigError(ValueError):
    """Invalid runner configuration (bad env value)."""


# --------------------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------------------

_ENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def parse_env_file(path: str | Path) -> dict[str, str]:
    """Minimal dotenv parser: ``KEY=value`` lines, ``#`` comments, optional quotes.

    Unquoted values lose a trailing `` # comment``. Double-quoted values understand
    ``\\n``, ``\\t``, ``\\"`` and ``\\\\``; single-quoted values are literal.
    """
    result: dict[str, str] = {}
    text = Path(path).read_text(encoding="utf-8-sig")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _ENV_LINE_RE.match(line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            inner = value[1:-1]
            value = re.sub(
                r"\\(.)",
                lambda m: {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(
                    m.group(1), "\\" + m.group(1)
                ),
                inner,
            )
        elif len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        result[key] = value
    return result


def load_env_file(path: str | Path, environ: dict[str, str] | None = None) -> dict[str, str]:
    """Load ``path`` into ``environ`` (default ``os.environ``) without overriding keys
    that are already set and non-empty. Returns the parsed values."""
    target = os.environ if environ is None else environ
    values = parse_env_file(path)
    for key, value in values.items():
        if not target.get(key):
            target[key] = value
    return values


def _get(env: Mapping[str, str], key: str, default: str = "") -> str:
    value = env.get(key)
    return default if value is None or value.strip() == "" else value.strip()


def _int(env: Mapping[str, str], key: str, default: int, minimum: int | None = None) -> int:
    raw = _get(env, key, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be an integer, got {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{key} must be >= {minimum}, got {value}")
    return value


def _float(env: Mapping[str, str], key: str, default: float, minimum: float) -> float:
    raw = _get(env, key, str(default))
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be a number, got {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{key} must be >= {minimum}, got {value}")
    return value


def _csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _resolve(path: str, base: Path) -> Path:
    candidate = Path(os.path.expandvars(os.path.expanduser(path)))
    return (candidate if candidate.is_absolute() else base / candidate).resolve()


def validate_scrapers(names: Sequence[str]) -> tuple[str, ...]:
    active = set(ScraperFactory.all_scrapers_name())
    result: list[str] = []
    for raw in names:
        name = raw.strip().upper()
        if not name:
            continue
        if name not in active:
            raise ConfigError(
                f"unknown or deprecated scraper {name!r}; see ScraperFactory "
                "(il_supermarket_scarper/scrappers_factory.py)"
            )
        if not ScraperFactory.is_scraper_enabled(getattr(ScraperFactory, name)):
            raise ConfigError(f"scraper {name!r} is disabled (DISABLED_SCRAPPERS)")
        if name not in result:
            result.append(name)
    if not result:
        raise ConfigError("no scraper enabled (ENABLED_SCRAPERS is empty)")
    return tuple(result)


def validate_file_types(names: Sequence[str]) -> tuple[str, ...]:
    valid = FileTypesFilters.all_types()
    result: list[str] = []
    for raw in names:
        name = raw.strip().upper()
        if name not in valid:
            raise ConfigError(f"unknown file type {raw!r}; valid: {', '.join(valid)}")
        if name not in result:
            result.append(name)
    if not result:
        raise ConfigError("SCRAPER_FILE_TYPES is empty")
    return tuple(result)


@dataclass(frozen=True, kw_only=True)
class RunnerConfig:
    enabled_scrapers: tuple[str, ...]
    sink: str
    raw_archive_dir: Path
    state_dir: Path
    upload_url: str
    ingest_token: str = field(repr=False)
    interval_minutes: float
    file_types: tuple[str, ...]
    days_back: int | None
    """``None`` = no date filter on price/promo file names."""
    limit: int | None
    """Max files per chain per pass (upstream ``limit``); ``None`` = all."""
    processes: int
    upload_concurrency: int
    upload_timeout: float
    upload_attempts: int
    max_delivery_attempts: int
    archive_keep_days: int
    status_keep_days: int
    ledger_keep_days: int
    log_level: str
    log_file: Path | None

    @property
    def staging_dir(self) -> Path:
        return self.state_dir / "staging"

    @property
    def status_dir(self) -> Path:
        return self.state_dir / "status"

    @property
    def work_dir(self) -> Path:
        return self.state_dir / "work"

    @property
    def quarantine_dir(self) -> Path:
        return self.state_dir / "quarantine"

    @property
    def ledger_path(self) -> Path:
        return self.state_dir / "deliveries.sqlite3"

    @property
    def lock_path(self) -> Path:
        return self.state_dir / "runner.lock"

    @classmethod
    def from_env(cls, env: Mapping[str, str], base_dir: Path | None = None) -> RunnerConfig:
        base = (base_dir or Path.cwd()).resolve()
        scrapers = validate_scrapers(
            _csv(_get(env, "ENABLED_SCRAPERS", ",".join(DEFAULT_SCRAPERS)))
        )
        sink = _get(env, "SCRAPER_SINK", "local").lower()
        if sink not in SINKS:
            raise ConfigError(f"SCRAPER_SINK must be one of {SINKS}, got {sink!r}")
        raw_dir = _resolve(_get(env, "RAW_ARCHIVE_DIR", "data/raw"), base)
        state_raw = _get(env, "SCRAPER_STATE_DIR")
        state_dir = _resolve(state_raw, base) if state_raw else raw_dir / "_state"
        days_raw = _get(env, "SCRAPER_DAYS_BACK", "1").lower()
        if days_raw in ("all", "none", "off"):
            days_back: int | None = None
        else:
            days_back = _int(env, "SCRAPER_DAYS_BACK", 1, minimum=0)
        limit_raw = _get(env, "SCRAPER_LIMIT")
        limit = _int(env, "SCRAPER_LIMIT", 0, minimum=1) if limit_raw else None
        log_file_raw = _get(env, "SCRAPER_LOG_FILE")
        if log_file_raw.lower() in ("-", "none", "off"):
            log_file: Path | None = None
        elif log_file_raw:
            log_file = _resolve(log_file_raw, base)
        else:
            log_file = state_dir / "logs" / "runner.log"
        log_level = _get(env, "SCRAPER_LOG_LEVEL", "INFO").upper()
        if log_level not in logging.getLevelNamesMapping():
            raise ConfigError(f"SCRAPER_LOG_LEVEL is not a logging level: {log_level!r}")
        config = cls(
            enabled_scrapers=scrapers,
            sink=sink,
            raw_archive_dir=raw_dir,
            state_dir=state_dir,
            upload_url=_get(env, "UPLOAD_URL"),
            ingest_token=_get(env, "INGEST_TOKEN"),
            interval_minutes=_float(env, "SCRAPE_INTERVAL_MINUTES", 60, minimum=1),
            file_types=validate_file_types(
                _csv(_get(env, "SCRAPER_FILE_TYPES", ",".join(DEFAULT_FILE_TYPES)))
            ),
            days_back=days_back,
            limit=limit,
            processes=_int(env, "SCRAPER_PROCESSES", min(6, len(scrapers)), minimum=1),
            upload_concurrency=_int(env, "SCRAPER_UPLOAD_CONCURRENCY", 4, minimum=1),
            upload_timeout=_float(env, "SCRAPER_UPLOAD_TIMEOUT", 120, minimum=5),
            upload_attempts=_int(env, "SCRAPER_UPLOAD_ATTEMPTS", 5, minimum=1),
            max_delivery_attempts=_int(env, "SCRAPER_MAX_DELIVERY_ATTEMPTS", 48, minimum=1),
            archive_keep_days=_int(env, "SCRAPER_ARCHIVE_KEEP_DAYS", 0, minimum=0),
            status_keep_days=_int(env, "SCRAPER_STATUS_KEEP_DAYS", 7, minimum=1),
            ledger_keep_days=_int(env, "SCRAPER_LEDGER_KEEP_DAYS", 120, minimum=1),
            log_level=log_level,
            log_file=log_file,
        )
        config.check_sink()
        return config

    def check_sink(self) -> None:
        if self.sink == "upload":
            if not self.upload_url:
                raise ConfigError("SCRAPER_SINK=upload needs UPLOAD_URL")
            if not self.upload_url.lower().startswith(("http://", "https://")):
                raise ConfigError(f"UPLOAD_URL must be http(s): {self.upload_url!r}")
            if not self.ingest_token:
                raise ConfigError("SCRAPER_SINK=upload needs INGEST_TOKEN")


# --------------------------------------------------------------------------------------
# Upstream status database (SQLite)
# --------------------------------------------------------------------------------------

_STATUS_SCHEMA = """
CREATE TABLE IF NOT EXISTS verified_downloads (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name    TEXT,
    listing_hash TEXT,
    recorded_at  TEXT NOT NULL,
    document     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_verified_recorded_at ON verified_downloads (recorded_at);
CREATE TABLE IF NOT EXISTS failures (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name   TEXT,
    recorded_at TEXT NOT NULL,
    error       TEXT
);
CREATE INDEX IF NOT EXISTS ix_failures_recorded_at ON failures (recorded_at);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    task_id     TEXT PRIMARY KEY,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    listed      INTEGER NOT NULL DEFAULT 0,
    downloaded  INTEGER NOT NULL DEFAULT 0,
    completed   INTEGER
);
CREATE INDEX IF NOT EXISTS ix_runs_started_at ON runs (started_at);
"""


@dataclass(frozen=True, slots=True)
class ScrapeRunRecord:
    """One upstream ``scrape()`` call of a chain, as journalled by the status database."""

    task_id: str
    started_at: datetime
    finished_at: datetime | None
    listed: int
    """Files the portal listed (before any filter)."""
    downloaded: int
    """Files the library tried to download (after filters; includes failures)."""
    completed: bool | None


def _utc_iso(value: datetime | None = None) -> str:
    """UTC ISO-8601 with microseconds: sorts correctly as text."""
    return (value or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="microseconds")


class SqliteStatusDatabase(AbstractDataBase):
    """Upstream ``AbstractDataBase`` backed by one SQLite file per chain.

    The library reads back only ``list_documents("verified_downloads")``. Those rows are
    stored in full. From the ``events`` journal only failures are kept (event
    ``failed``, or ``downloaded`` with an ``error_message``). ``saw`` and
    ``downloaded`` events are only counted in memory; the counts are written to
    ``runs`` when the library reports the end of the scrape (``global_status``
    ``estimated_size``). No row is written per listed file.

    The object is pickled into the worker process of its chain, so the connection is
    opened lazily and is never pickled.
    """

    VERIFIED = "verified_downloads"

    def __init__(self, database_name: str, path: str | Path) -> None:
        super().__init__(database_name)
        self.path = str(Path(path))
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self._listed = 0
        self._downloaded = 0
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            conn.executescript(_STATUS_SCHEMA)

    def __getstate__(self) -> dict[str, Any]:
        state = self.__dict__.copy()
        state["_conn"] = None
        state["_lock"] = None
        return state

    def __setstate__(self, state: dict[str, Any]) -> None:
        self.__dict__.update(state)
        self._lock = threading.RLock()
        self._listed = 0
        self._downloaded = 0

    def _connection(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                conn = sqlite3.connect(self.path, timeout=60, check_same_thread=False)
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                self._conn = conn
            return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _touch(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES ('last_modified', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (_utc_iso(),),
        )

    def _do_insert_document(self, collection_name, document):  # noqa: ANN001 - upstream API
        now = _utc_iso()
        with self._lock:
            if collection_name == "events":
                status = document.get("status")
                if status == "saw":
                    self._listed += 1
                    return
                if status == "downloaded":
                    self._downloaded += 1
            conn = self._connection()
            with conn:
                if collection_name == "global_status":
                    self._journal_run(conn, document, now)
                elif collection_name == self.VERIFIED:
                    conn.execute(
                        "INSERT INTO verified_downloads (file_name, listing_hash, recorded_at,"
                        " document) VALUES (?, ?, ?, ?)",
                        (
                            document.get("file_name"),
                            document.get("listing_hash"),
                            now,
                            json.dumps(document, default=str, ensure_ascii=False),
                        ),
                    )
                elif collection_name == "events":
                    status = document.get("status")
                    error = None
                    if status == "failed":
                        error = str(document.get("execption") or "download failed")
                    elif status == "downloaded" and document.get("error_message"):
                        error = str(document.get("error_message"))
                    if error is None:
                        return
                    conn.execute(
                        "INSERT INTO failures (file_name, recorded_at, error) VALUES (?, ?, ?)",
                        (document.get("file_name"), now, error[:2000]),
                    )
                self._touch(conn)

    def _journal_run(self, conn: sqlite3.Connection, document: dict[str, Any], now: str) -> None:
        status = document.get("status")
        task_id = document.get("task_id")
        if not task_id:
            return
        if status == "started":
            self._listed, self._downloaded = 0, 0
            conn.execute(
                "INSERT OR IGNORE INTO runs (task_id, started_at) VALUES (?, ?)",
                (str(task_id), now),
            )
        elif status == "estimated_size":
            completed = document.get("completed_successfully")
            conn.execute(
                "INSERT INTO runs (task_id, started_at, finished_at, listed, downloaded,"
                " completed) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(task_id) DO UPDATE SET"
                " finished_at = excluded.finished_at, listed = excluded.listed,"
                " downloaded = excluded.downloaded, completed = excluded.completed",
                (
                    str(task_id),
                    now,
                    now,
                    self._listed,
                    self._downloaded,
                    None if completed is None else int(bool(completed)),
                ),
            )

    def list_documents(self, collection_name):  # noqa: ANN001 - upstream API
        if collection_name != self.VERIFIED:
            return []
        with self._lock:
            rows = (
                self._connection()
                .execute("SELECT document FROM verified_downloads ORDER BY id")
                .fetchall()
            )
        return [json.loads(row[0]) for row in rows]

    def find_document(self, collection_name, query):  # noqa: ANN001 - upstream API
        for document in self.list_documents(collection_name):
            if all(item in document.items() for item in query.items()):
                return document
        return None

    def get_last_modified(self):
        with self._lock:
            row = (
                self._connection()
                .execute("SELECT value FROM meta WHERE key = 'last_modified'")
                .fetchone()
            )
        return datetime.fromisoformat(row[0]) if row and row[0] else None

    def _update_last_modified(self):
        with self._lock:
            conn = self._connection()
            with conn:
                self._touch(conn)

    def prune(self, older_than: datetime) -> tuple[int, int]:
        """Delete verified rows and failures recorded before ``older_than``."""
        cutoff = _utc_iso(older_than)
        with self._lock:
            conn = self._connection()
            with conn:
                verified = conn.execute(
                    "DELETE FROM verified_downloads WHERE recorded_at < ?", (cutoff,)
                ).rowcount
                failures = conn.execute(
                    "DELETE FROM failures WHERE recorded_at < ?", (cutoff,)
                ).rowcount
                conn.execute("DELETE FROM runs WHERE started_at < ?", (cutoff,))
        return verified, failures

    def runs_since(self, since: datetime) -> list[ScrapeRunRecord]:
        with self._lock:
            rows = (
                self._connection()
                .execute(
                    "SELECT task_id, started_at, finished_at, listed, downloaded, completed"
                    " FROM runs WHERE started_at >= ? ORDER BY started_at",
                    (_utc_iso(since),),
                )
                .fetchall()
            )
        return [
            ScrapeRunRecord(
                task_id=row[0],
                started_at=datetime.fromisoformat(row[1]),
                finished_at=datetime.fromisoformat(row[2]) if row[2] else None,
                listed=row[3],
                downloaded=row[4],
                completed=None if row[5] is None else bool(row[5]),
            )
            for row in rows
        ]

    def failures_since(self, since: datetime) -> list[tuple[str | None, str | None]]:
        with self._lock:
            rows = (
                self._connection()
                .execute(
                    "SELECT file_name, error FROM failures WHERE recorded_at >= ? ORDER BY id",
                    (_utc_iso(since),),
                )
                .fetchall()
            )
        return [(row[0], row[1]) for row in rows]


def status_database(config: RunnerConfig, slug: str) -> SqliteStatusDatabase:
    return SqliteStatusDatabase(DumpFolderNames[slug].value, config.status_dir / f"{slug}.sqlite3")


# --------------------------------------------------------------------------------------
# Scraping
# --------------------------------------------------------------------------------------


class StagingScraperRunner(MainScrapperRunner):
    """``MainScrapperRunner`` with disk output into ``staging_dir/<DumpFolderName>`` and
    a :class:`SqliteStatusDatabase` per chain."""

    def __init__(self, config: RunnerConfig, scrapers: Sequence[str]) -> None:
        self._config = config
        super().__init__(
            enabled_scrapers=list(scrapers),
            multiprocessing=min(config.processes, len(scrapers)),
            output_configuration={
                "output_mode": "disk",
                "base_storage_path": str(config.staging_dir),
            },
        )

    def _init_file_outputs(self):
        self._file_outputs = {
            slug: DiskFileOutput(
                storage_path=str(self._config.staging_dir / DumpFolderNames[slug].value)
            )
            for slug in self.enabled_scrapers
        }
        self._status_databases = {
            slug: status_database(self._config, slug) for slug in self.enabled_scrapers
        }
        # Workers get pickled copies that connect on first use; the parent keeps none
        # open while they run (a forked worker would otherwise inherit it).
        for database in self._status_databases.values():
            database.close()

    def close(self) -> None:
        for database in self._status_databases.values():
            database.close()


def build_file_name_regex(days_back: int | None, today: datetime | None = None) -> str:
    """Regex for the upstream ``file_name_regex`` (``re.search`` on the listed name).

    Always rejects names whose chain code is ``0000000000000``. With ``days_back``,
    non-Stores names must contain ``-<YYYYMMDD>`` for one of the last ``days_back``
    days or today (Israel time).
    """
    no_zero_chain = r"(?![A-Za-z]+0{13}(?!\d))"
    if days_back is None:
        return rf"^{no_zero_chain}"
    day = (today or now_israel()).date()
    dates = "|".join(
        (day - timedelta(days=offset)).strftime("%Y%m%d") for offset in range(days_back + 1)
    )
    return rf"^{no_zero_chain}(?:(?i:stores)|.*-(?:{dates}))"


@dataclass(slots=True)
class ScrapeStats:
    chains: tuple[str, ...] = ()
    failures: list[str] = field(default_factory=list)
    crashed: bool = False


def prune_status(config: RunnerConfig, scrapers: Sequence[str]) -> None:
    cutoff = datetime.now(UTC) - timedelta(days=config.status_keep_days)
    for slug in scrapers:
        database = status_database(config, slug)
        try:
            verified, failures = database.prune(cutoff)
        finally:
            database.close()
        if verified or failures:
            log.info(
                "%s: pruned %d verified rows and %d failures older than %d days",
                slug,
                verified,
                failures,
                config.status_keep_days,
            )


def scrape(config: RunnerConfig, scrapers: Sequence[str]) -> ScrapeStats:
    """Run one upstream pass for ``scrapers``; downloaded files land in staging."""
    stats = ScrapeStats(chains=tuple(scrapers))
    started = datetime.now(UTC)
    prune_status(config, scrapers)
    regex = build_file_name_regex(config.days_back)
    log.info(
        "scraping %s: types=%s limit=%s regex=%s",
        ",".join(scrapers),
        ",".join(config.file_types),
        config.limit,
        regex,
    )
    runner = StagingScraperRunner(config, scrapers)
    try:
        runner.run(
            limit=config.limit,
            files_types=list(config.file_types),
            file_name_regex=regex,
            when_date=None,
            single_pass=True,
        )
    except Exception:  # noqa: BLE001 - keep whatever was downloaded before the crash
        log.exception("upstream scraper run crashed")
        stats.crashed = True
    finally:
        runner.close()
    for slug in scrapers:
        database = status_database(config, slug)
        try:
            for file_name, error in database.failures_since(started):
                msg = f"{slug}: {file_name or '?'}: {error}"
                log.warning("download failed: %s", msg)
                stats.failures.append(msg)
            records = database.runs_since(started)
            if not records:
                msg = f"{slug}: the scraper did not start (see the log above)"
                log.warning(msg)
                stats.failures.append(msg)
            for record in records:
                log.info(
                    "%s: portal listed %d files, %d passed the filters and were fetched",
                    slug,
                    record.listed,
                    record.downloaded,
                )
                if record.completed is False:
                    msg = f"{slug}: the upstream scrape ended with an error"
                    log.warning(msg)
                    stats.failures.append(msg)
                elif record.listed == 0:
                    msg = f"{slug}: the portal listed no files (blocked, down, or listing bug)"
                    log.warning(msg)
                    stats.failures.append(msg)
        finally:
            database.close()
    return stats


# --------------------------------------------------------------------------------------
# Archiving staged files
# --------------------------------------------------------------------------------------


@dataclass(slots=True)
class CollectStats:
    archived: int = 0
    to_deliver: int = 0
    unchanged: int = 0
    superseded: int = 0
    ignored: int = 0
    errors: list[str] = field(default_factory=list)


def _quarantine(config: RunnerConfig, slug: str, staged: Path) -> Path:
    target_dir = config.quarantine_dir / slug
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{int(time.time())}-{staged.name}"
    os.replace(staged, target)
    return target


def collect_staged(
    config: RunnerConfig, ledger: Ledger, scrapers: Sequence[str] | None = None
) -> CollectStats:
    """Archive every staged file, register it in the ledger, delete it from staging."""
    stats = CollectStats()
    received_at = now_israel()
    for slug in scrapers or config.enabled_scrapers:
        folder = config.staging_dir / DumpFolderNames[slug].value
        if not folder.is_dir():
            continue
        new_stores: list[ArchivedFile] = []
        for staged in sorted(folder.iterdir()):
            if not staged.is_file() or staged.name.startswith("."):
                continue
            if _ZERO_CHAIN_RE.match(staged.name):
                log.info("%s: ignoring zero-chain file %s", slug, staged.name)
                staged.unlink()
                stats.ignored += 1
                continue
            try:
                archived = archive_staged_file(config.raw_archive_dir, slug, staged, received_at)
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the run
                moved = _quarantine(config, slug, staged)
                msg = f"{slug}: cannot archive {staged.name}: {exc} (moved to {moved})"
                log.error(msg)
                stats.errors.append(msg)
                continue
            stats.archived += 1
            needs_delivery = ledger.register(archived)
            staged.unlink()
            if not needs_delivery:
                stats.unchanged += 1
                continue
            if archived.kind is None:
                ledger.mark_skipped(archived.file_name, archived.sha256, "unknown file kind")
                stats.ignored += 1
                continue
            if archived.kind is FileKind.STORES:
                new_stores.append(archived)
            stats.to_deliver += 1
            log.info("%s: archived %s (%d bytes)", slug, archived.path, archived.size)
        if len(new_stores) > 1:
            new_stores.sort(key=lambda a: (a.file_ts.isoformat() if a.file_ts else "", a.file_name))
            newest = new_stores[-1]
            for older in new_stores[:-1]:
                ledger.mark_skipped(
                    older.file_name, older.sha256, f"superseded by {newest.file_name}"
                )
                stats.superseded += 1
                stats.to_deliver -= 1
    return stats


# --------------------------------------------------------------------------------------
# Sinks
# --------------------------------------------------------------------------------------


class LocalPipelineSink:
    """Loads archived files into the database on this host (``SCRAPER_SINK=local``).

    One connection and one :class:`scraper.parsers.load.Loader` serve the whole pass.
    Each file goes through ``scraper.parsers.pipeline.process_file`` with
    ``refresh=False``; :meth:`finish` refreshes the materialized views once at the end
    when at least one file loaded. A promotion file whose store has no prices yet
    raises ``MissingPrices``: the ledger marks it failed and the next pass retries it,
    after the store's PriceFull has loaded. Imports are lazy so ``upload`` mode does
    not need the database stack.
    """

    concurrency = 1

    def __init__(self) -> None:
        from scraper.parsers import load, pipeline  # noqa: PLC0415 - optional, heavy

        self._pipeline = pipeline
        self._conn = load.connect()
        self._loader = load.Loader(self._conn, price_heartbeat=load.price_heartbeat_from_env())
        self._loaded = 0

    def deliver(self, archived: ArchivedFile) -> str:
        result = self._pipeline.process_file(
            archived.path,
            archived.chain_slug,
            file_name=archived.file_name,
            loader=self._loader,
            refresh=False,
        )
        status = str(result)
        if status == "done":
            self._loaded += 1
        return f"local:{status}"

    def finish(self) -> None:
        if self._loaded:
            seconds = self._pipeline.refresh_views(self._conn)
            log.info("refreshed materialized views in %.1fs after %d files", seconds, self._loaded)

    def close(self) -> None:
        self._conn.close()


class UploadSink:
    def __init__(self, config: RunnerConfig) -> None:
        self.concurrency = config.upload_concurrency
        self._uploader = Uploader(
            config.upload_url,
            config.ingest_token,
            timeout=config.upload_timeout,
            max_attempts=config.upload_attempts,
        )

    def deliver(self, archived: ArchivedFile) -> str:
        return self._uploader.deliver(archived)

    def finish(self) -> None:
        return None

    def close(self) -> None:
        self._uploader.close()


def make_sink(config: RunnerConfig) -> LocalPipelineSink | UploadSink:
    if config.sink == "upload":
        return UploadSink(config)
    return LocalPipelineSink()


def deliver(config: RunnerConfig, ledger: Ledger) -> DeliveryStats:
    try:
        sink = make_sink(config)
    except Exception as exc:  # noqa: BLE001 - missing module or database down
        msg = f"{config.sink} sink unavailable ({type(exc).__name__}: {exc}); files stay pending"
        log.error(msg)
        return DeliveryStats(aborted=True, errors=[msg])
    try:
        stats = deliver_pending(
            ledger,
            sink.deliver,
            concurrency=sink.concurrency,
            max_attempts=config.max_delivery_attempts,
        )
        try:
            sink.finish()
        except Exception as exc:  # noqa: BLE001 - reported, retried by the next pass
            msg = f"{config.sink} sink finish failed: {type(exc).__name__}: {exc}"
            log.error(msg)
            stats.errors.append(msg)
        return stats
    finally:
        sink.close()


# --------------------------------------------------------------------------------------
# Run lock
# --------------------------------------------------------------------------------------


class RunLockedError(RuntimeError):
    pass


class RunLock:
    """Exclusive, non-blocking lock on a file; released when the process exits."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fh: Any = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")  # noqa: SIM115 - held for the lock's lifetime
        try:
            if os.name == "nt":
                import msvcrt  # noqa: PLC0415

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl  # noqa: PLC0415

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            fh.close()
            raise RunLockedError(f"another runner holds {self.path}") from exc
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()} {datetime.now().astimezone().isoformat()}\n".encode())
        fh.flush()
        self._fh = fh

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt  # noqa: PLC0415

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl  # noqa: PLC0415

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None

    def __enter__(self) -> RunLock:
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


# --------------------------------------------------------------------------------------
# Passes
# --------------------------------------------------------------------------------------


@dataclass(slots=True)
class RunSummary:
    scrape: ScrapeStats | None = None
    collect: CollectStats | None = None
    delivery: DeliveryStats | None = None
    pending_after: int = 0
    pruned_archive: int = 0
    pruned_ledger: int = 0

    @property
    def ok(self) -> bool:
        if self.scrape is not None and (self.scrape.crashed or self.scrape.failures):
            return False
        if self.collect is not None and self.collect.errors:
            return False
        if self.delivery is not None and (
            self.delivery.failed
            or self.delivery.missing
            or self.delivery.aborted
            or self.delivery.errors
        ):
            return False
        return True

    def describe(self) -> str:
        parts: list[str] = []
        if self.scrape is not None:
            parts.append(
                f"scrape: chains={len(self.scrape.chains)} problems="
                f"{len(self.scrape.failures)} crashed={self.scrape.crashed}"
            )
        if self.collect is not None:
            c = self.collect
            parts.append(
                f"archive: new={c.archived} to_deliver={c.to_deliver} unchanged={c.unchanged}"
                f" superseded={c.superseded} ignored={c.ignored} errors={len(c.errors)}"
            )
        if self.delivery is not None:
            d = self.delivery
            parts.append(
                f"deliver: ok={d.delivered} failed={d.failed} missing={d.missing}"
                f" aborted={d.aborted}"
            )
        parts.append(f"pending={self.pending_after}")
        if self.pruned_archive or self.pruned_ledger:
            parts.append(f"pruned: archive={self.pruned_archive} ledger={self.pruned_ledger}")
        return "; ".join(parts)


def _pending_count(ledger: Ledger, config: RunnerConfig) -> int:
    return len(ledger.pending(max_attempts=config.max_delivery_attempts))


def run_once(
    config: RunnerConfig,
    *,
    scrapers: Sequence[str] | None = None,
    do_scrape: bool = True,
    do_deliver: bool = True,
) -> RunSummary:
    """One pass under the run lock. Raises :class:`RunLockedError` if another runs."""
    chains = tuple(scrapers or config.enabled_scrapers)
    summary = RunSummary()
    for directory in (config.raw_archive_dir, config.state_dir, config.staging_dir):
        directory.mkdir(parents=True, exist_ok=True)
    with RunLock(config.lock_path), Ledger(config.ledger_path) as ledger:
        if do_scrape:
            summary.scrape = scrape(config, chains)
        # Staged files of every enabled chain, so leftovers of a crashed run are kept.
        leftovers = sorted(set(chains) | set(config.enabled_scrapers))
        summary.collect = collect_staged(config, ledger, leftovers)
        if do_deliver:
            summary.delivery = deliver(config, ledger)
        summary.pruned_archive = prune_archive(
            config.raw_archive_dir, config.archive_keep_days, ledger
        )
        summary.pruned_ledger = ledger.prune(now_israel() - timedelta(days=config.ledger_keep_days))
        summary.pending_after = _pending_count(ledger, config)
    log.info("pass finished: %s", summary.describe())
    for msg in (summary.delivery.errors if summary.delivery else [])[:50]:
        log.warning("delivery error: %s", msg)
    return summary


def run_loop(config: RunnerConfig, stop: threading.Event, **kwargs: Any) -> None:
    interval = config.interval_minutes * 60
    log.info("loop: every %.0f minutes, sink=%s", config.interval_minutes, config.sink)
    while not stop.is_set():
        started = time.monotonic()
        try:
            run_once(config, **kwargs)
        except RunLockedError as exc:
            log.warning("skipping this pass: %s", exc)
        except Exception:  # noqa: BLE001 - the loop must survive a bad pass
            log.exception("pass failed")
        elapsed = time.monotonic() - started
        wait = max(0.0, interval - elapsed)
        if wait:
            log.info("next pass in %.0f s", wait)
        stop.wait(wait)
    log.info("loop stopped")


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------


def setup_logging(config: RunnerConfig) -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.setLevel(config.log_level)
    # httpx logs every request at INFO; the runner logs each delivery itself.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s [%(processName)s] %(message)s")
    if sys.stderr is not None:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(fmt)
        root.addHandler(stream)
    if config.log_file is not None:
        config.log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            config.log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)


def _pin_sys_path() -> None:
    """Make every ``sys.path`` entry absolute (and include the repo root) before the
    working directory changes, so spawned workers can still import ``scraper``."""
    cwd = os.getcwd()
    sys.path[:] = [os.path.abspath(p) if p else cwd for p in sys.path]
    root = str(REPO_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)


def _report_config_error(exc: BaseException) -> None:
    """Print, and also append to ``scraper-runner-error.log`` in the working directory:
    under ``pythonw.exe`` (scheduled task) there is no console to print to."""
    message = f"configuration error: {exc}"
    if sys.stderr is not None:
        print(message, file=sys.stderr)
    try:
        with open("scraper-runner-error.log", "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().astimezone().isoformat()} {message}\n")
    except OSError:
        pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scraper.runner.run",
        description="Download price-transparency files, archive them, deliver them.",
    )
    parser.add_argument(
        "--env-file",
        action="append",
        default=[],
        help="dotenv file to load first (does not override variables already set)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--chain",
            action="append",
            default=[],
            help="limit to these scrapers (repeat, or comma list)",
        )
        p.add_argument("--sink", choices=SINKS, help="override SCRAPER_SINK")

    once = sub.add_parser("once", help="one scrape + archive + deliver pass")
    common(once)
    once.add_argument("--limit", type=int, help="max files per chain (SCRAPER_LIMIT)")
    once.add_argument("--file-types", help="comma list, e.g. STORE_FILE,PRICE_FULL_FILE")
    once.add_argument("--days-back", help="SCRAPER_DAYS_BACK (number or 'all')")
    once.add_argument("--no-deliver", action="store_true", help="scrape and archive only")

    loop = sub.add_parser("loop", help="run 'once' every SCRAPE_INTERVAL_MINUTES")
    common(loop)

    deliver_p = sub.add_parser("deliver", help="only deliver pending archived files")
    deliver_p.add_argument("--sink", choices=SINKS, help="override SCRAPER_SINK")
    return parser


def config_from_args(args: argparse.Namespace, environ: Mapping[str, str]) -> RunnerConfig:
    env = dict(environ)
    if getattr(args, "sink", None):
        env["SCRAPER_SINK"] = args.sink
    if getattr(args, "limit", None) is not None:
        env["SCRAPER_LIMIT"] = str(args.limit)
    if getattr(args, "file_types", None):
        env["SCRAPER_FILE_TYPES"] = args.file_types
    if getattr(args, "days_back", None) is not None:
        env["SCRAPER_DAYS_BACK"] = str(args.days_back)
    return RunnerConfig.from_env(env)


_STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)


def make_stop_handler(stop: threading.Event, main_pid: int) -> Callable[[int, object], None]:
    """SIGINT/SIGTERM handler for ``loop``: the main process finishes its pass, then exits.

    The library's ``multiprocessing.Pool`` forks its workers after this handler is installed and
    ends every pass with ``Pool.terminate()`` (SIGTERM to each worker). A worker that inherited the
    handler would only set its own copy of ``stop`` and keep running, so the parent waited for it
    forever. In any process other than ``main_pid`` the handler restores the default action and
    re-sends the signal, so the worker dies as ``terminate()`` expects.
    """

    def _stop(signum: int, _frame: object) -> None:
        if os.getpid() != main_pid:
            signal.signal(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)
            return
        log.info("signal %s received, stopping after this pass", signum)
        stop.set()

    return _stop


def _default_stop_signals() -> None:
    for sig in _STOP_SIGNALS:
        signal.signal(sig, signal.SIG_DFL)


def install_stop_handlers(stop: threading.Event) -> None:
    handler = make_stop_handler(stop, os.getpid())
    for sig in _STOP_SIGNALS:
        signal.signal(sig, handler)
    # Forked children start with the default actions (POSIX only; the pid check above covers the rest).
    if hasattr(os, "register_at_fork"):
        os.register_at_fork(after_in_child=_default_stop_signals)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        for env_file in args.env_file:
            load_env_file(Path(env_file).resolve())
        config = config_from_args(args, os.environ)
        chain_args = [c for raw in getattr(args, "chain", None) or [] for c in _csv(raw)]
        chains = validate_scrapers(chain_args) if chain_args else None
    except (ConfigError, OSError) as exc:
        _report_config_error(exc)
        return EXIT_CONFIG
    setup_logging(config)
    _pin_sys_path()
    config.work_dir.mkdir(parents=True, exist_ok=True)
    # The library writes cookie files into the working directory.
    os.chdir(config.work_dir)
    log.info(
        "config: sink=%s archive=%s state=%s chains=%s",
        config.sink,
        config.raw_archive_dir,
        config.state_dir,
        ",".join(chains or config.enabled_scrapers),
    )

    if args.command == "loop":
        stop = threading.Event()
        install_stop_handlers(stop)
        run_loop(config, stop, scrapers=chains)
        return EXIT_OK

    try:
        if args.command == "deliver":
            summary = run_once(config, do_scrape=False)
        else:
            summary = run_once(config, scrapers=chains, do_deliver=not args.no_deliver)
    except RunLockedError as exc:
        log.warning("%s", exc)
        return EXIT_LOCKED
    return EXIT_OK if summary.ok else EXIT_FAILURES


if __name__ == "__main__":
    multiprocessing.freeze_support()
    # Re-import under the package name so classes pickled into worker processes are
    # ``scraper.runner.run.*`` rather than ``__main__.*``.
    from scraper.runner.run import main as _main

    sys.exit(_main())
