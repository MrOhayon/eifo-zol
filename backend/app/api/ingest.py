"""Raw chain file upload from the Windows scraper (``SCRAPER_SINK=upload``).

``POST /v1/ingest/files`` (``Authorization: Bearer $INGEST_TOKEN``), multipart fields
``chain_slug`` and ``file`` (raw XML or gzip):

0. The token is checked by ``app.core.middleware.IngestPreAuthMiddleware`` before the
   multipart body is read, so an unauthenticated client cannot spool uploads to disk.

1. ``chain_slug`` must be one of ``ENABLED_SCRAPERS``; the file name must look like a
   portal file (``Stores``/``StoresFull``/``Price``/``PriceFull``/``Promo``/``PromoFull`` +
   chain digits + ``-`` separated tokens, optional ``.xml`` / ``.gz`` / ``.xml.gz``).
   Directory parts, ``..`` and any other character are rejected, so the name can never
   leave the archive directory.
2. The upload is streamed (1 MiB chunks) into
   ``$RAW_ARCHIVE_DIR/<chain_slug>/<YYYY-MM-DD>/<file_name>.gz``. A gzip upload is stored
   as sent; anything else is gzipped on the way. ``sha256`` is taken over the
   *decompressed* bytes, so a raw and a gzipped upload of the same file match.
3. ``ingested_files`` keeps one row per ``file_name``. Same name and sha256 as a row that
   is already ``done`` or ``skipped`` -> ``"skipped"`` (nothing written, nothing queued).
   Otherwise the row is (re)set to ``queued`` and the file name is pushed to the Redis list
   ``ingest:queue``. A row that is still ``queued`` with the same content is pushed again,
   so a lost queue entry heals on the next upload; the worker must skip rows already
   ``done``.

Naming rules shared with the parser worker:

* ``file_name`` (row key, queue item, response) is the canonical XML name: the upload's
  base name with ``.gz``/``.xml`` suffixes removed plus ``.xml``.
  ``PriceFull7290027600007-001-036-20261129-030000.gz`` ->
  ``PriceFull7290027600007-001-036-20261129-030000.xml``.
* ``<YYYY-MM-DD>`` is the date of ``ingested_files.file_ts`` (time from the file name,
  Asia/Jerusalem). When the name carries no parseable date, ``file_ts`` is NULL and the
  date is ``received_at`` in Asia/Jerusalem.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import logging
import os
import re
import tempfile
import zlib
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import IO, Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.auth import IngestAuth
from app.core.config import settings
from app.core.db import get_session
from app.models import IngestedFile
from app.schemas.ingest import IngestResponse

logger = logging.getLogger(__name__)

router = APIRouter()

QUEUE_KEY = "ingest:queue"
ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
"""Largest accepted file part, as uploaded (compressed or not)."""
MAX_XML_BYTES = 512 * 1024 * 1024
"""Largest accepted decompressed content (gzip bomb guard).

The parser worker reads a file into memory, decompresses it and builds a full lxml tree
(several times the XML size), so the cap is what one worker can hold. Real PriceFull files
are tens of MB."""
MULTIPART_OVERHEAD_BYTES = 64 * 1024
CHUNK_BYTES = 1024 * 1024
MAX_FILE_NAME_LENGTH = 255

_GZIP_MAGIC = b"\x1f\x8b"
_GZIP_WBITS = 16 + zlib.MAX_WBITS
_INFLATE_STEP_BYTES = 8 * CHUNK_BYTES
_ZERO_PADDING = bytes(1)
# Accepted first bytes of the decompressed content: XML, a UTF-8/UTF-16 BOM, or a zip
# archive (the parser reads the first .xml member of a zip).
_CONTENT_STARTS = (b"<", b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff", b"PK\x03\x04")
_LEADING_WHITESPACE = b" \t\r\n"

_KIND_BY_PREFIX = {
    "storesfull": "stores",
    "stores": "stores",
    "store": "stores",
    "pricefull": "pricefull",
    "price": "price",
    "promofull": "promofull",
    "promo": "promo",
}
# Longest prefixes first in the alternation.
_NAME_RE = re.compile(
    r"^(?P<prefix>storesfull|stores|store|pricefull|price|promofull|promo)"
    r"(?P<chain>[0-9]+)(?P<rest>[-_0-9A-Za-z]*)$",
    re.IGNORECASE,
)
_SUFFIXES = (".gz", ".xml")


class _UploadRejected(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class ParsedName:
    file_name: str
    """Canonical ``<stem>.xml``."""
    kind: str
    """``ingested_files.kind``."""
    chain_code: str
    store_code: str | None
    """Zero-padded to 3 digits like the parser's ``normalize_code``; None for Stores."""
    file_ts: datetime | None
    """Publication time from the name, Asia/Jerusalem, or None."""


def _name_date(token: str) -> tuple[int, int, int] | None:
    if not token.isdigit() or len(token) not in (8, 12, 14):
        return None
    year, month, day = int(token[:4]), int(token[4:6]), int(token[6:8])
    if not (2000 <= year <= 2099 and 1 <= month <= 12 and 1 <= day <= 31):
        return None
    return year, month, day


def _name_time(digits: str) -> tuple[int, int, int] | None:
    """``HHMMSS`` / ``HHMM`` / ``HH``; 3 digits (Shufersal Stores ``-020``) -> hour only."""
    if not digits.isdigit():
        return None
    if len(digits) == 3:
        digits = digits[:2]
    if len(digits) not in (2, 4, 6):
        return None
    hour = int(digits[0:2])
    minute = int(digits[2:4]) if len(digits) >= 4 else 0
    second = int(digits[4:6]) if len(digits) == 6 else 0
    if hour > 23 or minute > 59 or second > 59:
        return None
    return hour, minute, second


def _normalize_code(token: str) -> str:
    return str(int(token)).zfill(3) if token.isdigit() else token


def parse_upload_name(raw_name: str | None) -> ParsedName:
    """Validate an uploaded file name and read kind, store and time from it.

    Raises ``ValueError`` with an English message for anything that is not a plain
    portal file name. The token rules mirror ``scraper.parsers.common.parse_file_name``.
    """
    if not raw_name:
        raise ValueError("file has no name")
    name = raw_name.strip()
    if (
        not name
        or len(name) > MAX_FILE_NAME_LENGTH
        or any(ch in name for ch in ("/", "\\", "\x00", ":"))
        or name.startswith(".")
    ):
        raise ValueError("file name must be a plain base name")
    stem = name
    changed = True
    while changed:
        changed = False
        for suffix in _SUFFIXES:
            if stem.lower().endswith(suffix):
                stem = stem[: -len(suffix)]
                changed = True
    match = _NAME_RE.match(stem)
    if match is None:
        raise ValueError(
            "file name must look like Stores/Price/PriceFull/Promo/PromoFull<chain>-..."
            "[.xml][.gz]"
        )
    kind = _KIND_BY_PREFIX[match.group("prefix").lower()]
    tokens = [t for t in re.split(r"[-_]", match.group("rest")) if t]

    file_ts: datetime | None = None
    code_tokens: list[str] = []
    for idx, token in enumerate(tokens):
        ymd = _name_date(token)
        if ymd is None:
            continue
        hms: tuple[int, int, int] | None = None
        if len(token) > 8:
            hms = _name_time(token[8:])
        elif idx + 1 < len(tokens):
            hms = _name_time(tokens[idx + 1])
        try:
            file_ts = datetime(*ymd, *(hms or (0, 0, 0)), tzinfo=ISRAEL_TZ)
        except ValueError:
            file_ts = None
        code_tokens = tokens[:idx]
        break
    else:
        code_tokens = [t for t in tokens if t.isdigit()]

    store_code: str | None = None
    if kind != "stores" and code_tokens:
        store_code = _normalize_code(code_tokens[-1])
    return ParsedName(
        file_name=f"{stem}.xml",
        kind=kind,
        chain_code=match.group("chain"),
        store_code=store_code,
        file_ts=file_ts,
    )


def archive_dir_for(chain_slug: str, archive_date: date) -> Path:
    return Path(settings.raw_archive_dir) / chain_slug / archive_date.isoformat()


@lru_cache(maxsize=4)
def _redis_for(url: str) -> Redis:
    return Redis.from_url(url, socket_timeout=5, socket_connect_timeout=5)


def get_redis() -> Redis:
    """FastAPI dependency: the queue Redis (``REDIS_URL``). Overridden in tests."""
    return _redis_for(settings.redis_url)


@dataclass(slots=True)
class _Stored:
    sha256: str
    uploaded_bytes: int
    content_bytes: int


def _write_gzip_archive(source: IO[bytes], target: IO[bytes]) -> _Stored:
    """Copy ``source`` into ``target`` as gzip and hash the decompressed content.

    Raises ``_UploadRejected`` for empty, oversized, corrupt or non-XML content.
    """
    digest = hashlib.sha256()
    uploaded = 0
    content = 0
    head = b""
    head_checked = False

    def feed_content(data: bytes) -> None:
        nonlocal content, head, head_checked
        if not data:
            return
        content += len(data)
        if content > MAX_XML_BYTES:
            raise _UploadRejected(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"decompressed file exceeds {MAX_XML_BYTES} bytes",
            )
        digest.update(data)
        if not head_checked:
            head = (head + data[:64]).lstrip(_LEADING_WHITESPACE)
            if len(head) >= 4:
                head_checked = True
                if not head.startswith(_CONTENT_STARTS):
                    raise _UploadRejected(
                        status.HTTP_422_UNPROCESSABLE_CONTENT,
                        "file content is not XML",
                    )

    def read_chunk() -> bytes:
        nonlocal uploaded
        chunk = source.read(CHUNK_BYTES)
        uploaded += len(chunk)
        if uploaded > MAX_UPLOAD_BYTES:
            raise _UploadRejected(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"file exceeds {MAX_UPLOAD_BYTES} bytes",
            )
        return chunk

    first = read_chunk()
    while len(first) < 2:
        more = read_chunk()
        if not more:
            break
        first += more

    if first.startswith(_GZIP_MAGIC):
        # Stored as sent. Decompress only to hash and validate; a gzip stream may hold
        # several members, and zero padding after the last member is legal.
        decompressor = zlib.decompressobj(wbits=_GZIP_WBITS)
        chunk = first
        try:
            while chunk:
                target.write(chunk)
                data = chunk
                while data:
                    feed_content(decompressor.decompress(data, _INFLATE_STEP_BYTES))
                    data = decompressor.unconsumed_tail
                    if decompressor.eof:
                        rest = decompressor.unused_data
                        if rest.strip(_ZERO_PADDING):
                            decompressor = zlib.decompressobj(wbits=_GZIP_WBITS)
                            data = rest
                chunk = read_chunk()
            feed_content(decompressor.flush())
        except zlib.error as exc:
            raise _UploadRejected(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"invalid gzip data: {exc}"
            ) from exc
        if not decompressor.eof:
            raise _UploadRejected(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "gzip data is truncated"
            )
    else:
        # mtime=0 and no embedded name: the same content always gives the same archive.
        with gzip.GzipFile(
            filename="", mode="wb", fileobj=target, compresslevel=6, mtime=0
        ) as gz:
            chunk = first
            while chunk:
                feed_content(chunk)
                gz.write(chunk)
                chunk = read_chunk()

    if content == 0:
        raise _UploadRejected(status.HTTP_422_UNPROCESSABLE_CONTENT, "file is empty")
    if not head_checked and not head.startswith(_CONTENT_STARTS):
        raise _UploadRejected(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "file content is not XML"
        )
    return _Stored(
        sha256=digest.hexdigest(), uploaded_bytes=uploaded, content_bytes=content
    )


def _reject(status_code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail)


@router.post(
    "/ingest/files",
    response_model=IngestResponse,
    summary="Upload one raw chain file (Bearer INGEST_TOKEN)",
    max_body_size=MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD_BYTES,
    form_limits={"max_files": 1, "max_fields": 4},
)
def upload_file(
    _auth: IngestAuth,
    chain_slug: Annotated[str, Form(max_length=64)],
    file: Annotated[UploadFile, File(description="Raw XML or gzip")],
    session: Annotated[Session, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> IngestResponse:
    slug = chain_slug.strip().upper()
    if slug not in settings.enabled_scrapers:
        raise _reject(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"chain_slug {chain_slug!r} is not an enabled scraper",
        )
    try:
        parsed = parse_upload_name(file.filename)
    except ValueError as exc:
        raise _reject(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    received_at = datetime.now(ISRAEL_TZ)
    archive_date = (parsed.file_ts or received_at).astimezone(ISRAEL_TZ).date()
    target_dir = archive_dir_for(slug, archive_date)
    target_path = target_dir / f"{parsed.file_name}.gz"
    # Belt and braces: the name regex already excludes separators and dots-only names.
    if target_path.resolve().parent != target_dir.resolve():
        raise _reject(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid file name")

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error("cannot create archive dir %s: %s", target_dir, exc)
        raise _reject(
            status.HTTP_503_SERVICE_UNAVAILABLE, "raw archive is not writable"
        ) from exc

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{parsed.file_name}.", suffix=".part", dir=target_dir
    )
    tmp_path = Path(tmp_name)
    try:
        try:
            with os.fdopen(fd, "wb") as tmp:
                stored = _write_gzip_archive(file.file, tmp)
                tmp.flush()
                os.fsync(tmp.fileno())
        except _UploadRejected as exc:
            raise _reject(exc.status_code, exc.detail) from exc

        existing = session.execute(
            select(IngestedFile.sha256, IngestedFile.status)
            .where(IngestedFile.file_name == parsed.file_name)
            .with_for_update()
        ).one_or_none()
        if (
            existing is not None
            and existing.sha256 == stored.sha256
            and existing.status in ("done", "skipped")
        ):
            session.commit()  # nothing changed; ends the transaction and its row lock
            logger.info("ingest %s: unchanged, skipped", parsed.file_name)
            return IngestResponse(file_name=parsed.file_name, status="skipped")

        values = {
            "file_name": parsed.file_name,
            "chain_slug": slug,
            "kind": parsed.kind,
            "store_code": parsed.store_code,
            "file_ts": parsed.file_ts,
            "sha256": stored.sha256,
            "status": "queued",
            "error": None,
            "received_at": received_at,
            "processed_at": None,
        }
        stmt = insert(IngestedFile).values(**values)
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[IngestedFile.file_name],
                set_={k: stmt.excluded[k] for k in values if k != "file_name"},
            )
        )
        os.replace(tmp_path, target_path)
        session.commit()
    finally:
        with contextlib.suppress(FileNotFoundError):
            tmp_path.unlink()

    try:
        redis.rpush(QUEUE_KEY, parsed.file_name)
    except RedisError as exc:
        logger.error("ingest %s: enqueue failed: %s", parsed.file_name, exc)
        session.execute(
            update(IngestedFile)
            .where(IngestedFile.file_name == parsed.file_name)
            .values(status="failed", error=f"enqueue failed: {exc}")
        )
        session.commit()
        raise _reject(
            status.HTTP_503_SERVICE_UNAVAILABLE, "ingest queue is unavailable"
        ) from exc

    logger.info(
        "ingest %s: queued (%d bytes uploaded, %d bytes XML, sha256 %s)",
        parsed.file_name,
        stored.uploaded_bytes,
        stored.content_bytes,
        stored.sha256,
    )
    return IngestResponse(file_name=parsed.file_name, status="queued")
