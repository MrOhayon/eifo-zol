"""Shared primitives for parsing the Israeli price-transparency XML files.

Every chain parser (stores / prices / promos and the per-chain adapters) builds on
this module, and the DB loader consumes the frozen record dataclasses defined at
the bottom. Everything here is derived from the real files in ``data/samples``
(2026-11-29 download); the comments name the file that motivated each rule.

Conventions shared by all parsers
---------------------------------
* XML is parsed from **bytes** with lxml so the BOM / XML declaration decides the
  encoding (UTF-8 with or without BOM, UTF-16 LE with BOM and no declaration).
* Tag names are matched **case-insensitively by local name** (``ChainID`` vs
  ``ChainId``, ``ZIPCode`` vs ``ZipCode``). Use :func:`child_text`,
  :func:`record_fields` and friends instead of ``findtext``.
* Text is cleaned with :func:`clean_text`: bidi control marks removed (Mahsani
  writes ``1‎ קילוגרם``), whitespace collapsed, empty -> ``None``.
* Store and sub-chain codes are canonicalised with :func:`normalize_code`
  (Shufersal's Stores file says ``36`` while its PriceFull says ``036``).
* Chain codes go through :func:`normalize_chain_code`.
* Money and quantities are :class:`~decimal.Decimal`, parsed with
  :func:`to_decimal`. Floats are rejected everywhere.
* Datetimes are timezone-aware in ``Asia/Jerusalem`` (:func:`parse_datetime`).
* The file **header** (:func:`read_header`) is authoritative for chain / store
  identity. File names are only a hint: Yohananof publishes
  ``PromoFull0000000000000-00-1-202411010501.xml`` whose content is chain
  ``7290803800003`` store ``033``.
"""

from __future__ import annotations

import gzip
import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, fields
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo

from lxml import etree

__all__ = [
    "ISRAEL_TZ",
    "MAX_XML_BYTES",
    "ChainRec",
    "FileHeader",
    "FileKind",
    "FileNameInfo",
    "PriceRec",
    "ProductRec",
    "PromoRec",
    "StoreRec",
    "Unit",
    "UnitInfo",
    "UNIT_LABELS_HE",
    "child",
    "child_text",
    "children",
    "clean_text",
    "decode_xml_bytes",
    "detect_file_kind",
    "effective_item_type",
    "find_path",
    "first_value",
    "is_chain_plu",
    "iter_named",
    "load_xml",
    "local_name",
    "normalize_chain_code",
    "normalize_code",
    "parse_datetime",
    "parse_file_name",
    "parse_unit_word",
    "path_text",
    "product_key",
    "quantize_price",
    "quantize_unit_price",
    "read_header",
    "read_xml_bytes",
    "record_fields",
    "resolve_unit",
    "split_product_key",
    "strip_file_extensions",
    "to_bool",
    "to_decimal",
    "to_int",
    "unit_price",
    "chain_price_per_base",
    "MIN_PACKAGE_BASE",
    "MAX_PACKAGE_BASE",
]

ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")
"""All timestamps in the files are Israel local time without an offset."""

# --------------------------------------------------------------------------------------
# Reading bytes and parsing XML
# --------------------------------------------------------------------------------------

_GZIP_MAGIC = b"\x1f\x8b"
_ZIP_MAGIC = b"PK\x03\x04"
_BOM_UTF8 = b"\xef\xbb\xbf"
_BOM_UTF16_LE = b"\xff\xfe"
_BOM_UTF16_BE = b"\xfe\xff"
_XML_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>", re.IGNORECASE)
_MAX_DECOMPRESS_ROUNDS = 3
MAX_XML_BYTES = 512 * 1024 * 1024
"""Hard cap on decompressed content (per round). The largest real file in ``data/samples``
is 11 MB (Mahsani PriceFull); the cap stops gzip / zip bombs (a 783-byte upload that
inflates to 300 MB) from exhausting the parser worker's memory."""


def _bounded(stream: io.BufferedIOBase | gzip.GzipFile, limit: int) -> bytes:
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"decompressed content exceeds {limit} bytes")
    return data


def read_xml_bytes(source: str | Path | bytes, *, max_bytes: int = MAX_XML_BYTES) -> bytes:
    """Return the raw XML bytes of ``source``, decompressing gzip / zip by magic bytes.

    ``source`` is a filesystem path or the file content itself. Compression is
    detected from the content, never from the extension: the upstream library
    notes that some portals serve gzip under names that do not end in ``.gz``,
    and archived files are stored as ``<original>.gz``. A zip archive yields its
    first ``.xml`` member (or its first member when none ends in ``.xml``).
    Raises ``ValueError`` for empty content and when any decompression round would
    produce more than ``max_bytes`` (checked while inflating, never after).
    """
    data = Path(source).read_bytes() if isinstance(source, (str, Path)) else bytes(source)
    for _ in range(_MAX_DECOMPRESS_ROUNDS):
        if data.startswith(_GZIP_MAGIC):
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = _bounded(stream, max_bytes)
        elif data.startswith(_ZIP_MAGIC):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members = [m for m in archive.infolist() if not m.is_dir()]
                if not members:
                    raise ValueError("zip archive contains no files")
                xml_members = [m for m in members if m.filename.lower().endswith(".xml")]
                member = (xml_members or members)[0]
                if member.file_size > max_bytes:
                    raise ValueError(f"zip member exceeds {max_bytes} bytes")
                with archive.open(member) as stream:
                    data = _bounded(stream, max_bytes)
        else:
            break
    if not data.strip():
        raise ValueError("empty XML content")
    return data


def decode_xml_bytes(data: bytes) -> str:
    """Decode XML bytes to text by sniffing the BOM, for the fallback parse path.

    UTF-8 BOM -> utf-8; UTF-16 BOM -> utf-16; NUL as second byte -> utf-16-le
    without BOM; otherwise strict UTF-8 and finally cp1255 (legacy Hebrew Windows
    code page). The XML declaration is removed from the result because lxml
    refuses a ``str`` that still declares an encoding.
    """
    if data.startswith(_BOM_UTF8):
        text = data[len(_BOM_UTF8) :].decode("utf-8")
    elif data.startswith((_BOM_UTF16_LE, _BOM_UTF16_BE)):
        text = data.decode("utf-16")
    elif len(data) > 1 and data[0] != 0 and data[1] == 0:
        text = data.decode("utf-16-le")
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("cp1255")
    return _XML_DECL_RE.sub("", text, count=1)


def _xml_parser(recover: bool) -> etree.XMLParser:
    # Uploads reach the parser through /v1/ingest/files, so never resolve entities
    # or touch the network.
    return etree.XMLParser(resolve_entities=False, no_network=True, recover=recover)


def load_xml(source: str | Path | bytes, *, recover: bool = False) -> etree._Element:
    """Parse a price-transparency file and return its root element.

    Accepts a path or bytes, plain or gzip/zip compressed (see
    :func:`read_xml_bytes`). The bytes go straight to lxml so the BOM and the
    XML declaration choose the encoding; this covers UTF-8 with BOM (most
    PriceFull files), UTF-8 without BOM (Victory, Mahsani) and UTF-16 LE with
    BOM and no declaration (Rami Levy / Carrefour / Yohananof Stores).

    If lxml rejects the bytes (for example a declaration that lies about the
    encoding) the content is decoded with :func:`decode_xml_bytes` and parsed
    again as text. With ``recover=True`` lxml's recovery mode is used for both
    attempts. Raises ``lxml.etree.XMLSyntaxError`` when both attempts fail.
    """
    data = read_xml_bytes(source)
    try:
        root = etree.fromstring(data, _xml_parser(recover))
    except etree.XMLSyntaxError as first_error:
        try:
            text = decode_xml_bytes(data)
            root = etree.fromstring(text, _xml_parser(recover))
        except (UnicodeDecodeError, etree.XMLSyntaxError):
            raise first_error from None
    if root is None:
        raise etree.XMLSyntaxError("document has no root element", None, 0, 0)
    return root


# --------------------------------------------------------------------------------------
# Text and case-insensitive element helpers
# --------------------------------------------------------------------------------------

# Bidi controls and BOM characters seen inside values (Mahsani: "1‎ קילוגרם").
_INVISIBLE = dict.fromkeys(
    map(
        ord,
        "‎‏‪‫‬‭‮⁦⁧⁨⁩﻿​",
    ),
    None,
)
_WHITESPACE_RE = re.compile(r"\s+")


def clean_text(value: str | None) -> str | None:
    """Strip bidi marks, collapse whitespace runs to one space and trim.

    Returns ``None`` for ``None``, empty or whitespace-only input. Codes keep
    their leading zeros (only whitespace is touched).
    """
    if value is None:
        return None
    cleaned = _WHITESPACE_RE.sub(" ", value.translate(_INVISIBLE).replace("\xa0", " ")).strip()
    return cleaned or None


def local_name(element: etree._Element) -> str:
    """Lower-cased local tag name (namespace removed); ``""`` for comments/PIs."""
    tag = element.tag
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


def _names(names: Iterable[str]) -> frozenset[str]:
    return frozenset(name.lower() for name in names)


def children(element: etree._Element, *names: str) -> list[etree._Element]:
    """Direct element children, optionally only those whose local name is in ``names``.

    Matching is case-insensitive. Comments and processing instructions are skipped.
    """
    wanted = _names(names)
    return [
        c for c in element if isinstance(c.tag, str) and (not wanted or local_name(c) in wanted)
    ]


def child(element: etree._Element, *names: str) -> etree._Element | None:
    """First direct child whose local name matches any of ``names`` (case-insensitive).

    ``names`` are alternatives in priority order of appearance in the document,
    e.g. ``child(store, "ZIPCode", "ZipCode")``.
    """
    wanted = _names(names)
    for c in element:
        if isinstance(c.tag, str) and local_name(c) in wanted:
            return c
    return None


def child_text(element: etree._Element, *names: str) -> str | None:
    """Cleaned text (:func:`clean_text`) of the first matching direct child, else ``None``."""
    found = child(element, *names)
    return None if found is None else clean_text(found.text)


def find_path(element: etree._Element, path: str) -> etree._Element | None:
    """Follow a ``/``-separated path of direct children, case-insensitively.

    ``find_path(promo, "Clubs/ClubId")`` handles Yohananof's nested layout. Each
    step takes the first matching child. Returns ``None`` if any step is missing.
    """
    current: etree._Element | None = element
    for step in (s for s in path.split("/") if s):
        if current is None:
            return None
        current = child(current, step)
    return current


def path_text(element: etree._Element, path: str) -> str | None:
    """Cleaned text at :func:`find_path` ``path``, else ``None``."""
    found = find_path(element, path)
    return None if found is None else clean_text(found.text)


def iter_named(element: etree._Element, *names: str) -> Iterator[etree._Element]:
    """All descendants (not ``element`` itself) whose local name is in ``names``.

    Document order, case-insensitive. Use it to reach records regardless of the
    wrapper layout, e.g. ``iter_named(root, "Store")`` works for ``<Root>`` and
    ``<Chain>`` Stores files alike.
    """
    wanted = _names(names)
    for e in element.iterdescendants():
        if isinstance(e.tag, str) and local_name(e) in wanted:
            yield e


def record_fields(element: etree._Element) -> dict[str, str | None]:
    """One-pass ``{lower_local_name: cleaned_text}`` of the leaf children of a record.

    Only children without element children are included (``Groups``,
    ``PromotionItems``, ``Clubs`` and similar containers are skipped; read them
    with :func:`find_path` / :func:`children`). When a name repeats, the first
    occurrence wins. Example: ``record_fields(item)["itemcode"]``.
    """
    out: dict[str, str | None] = {}
    for c in element:
        if not isinstance(c.tag, str) or len(c):
            continue
        name = local_name(c)
        if name not in out:
            out[name] = clean_text(c.text)
    return out


def first_value(record: dict[str, str | None], *names: str) -> str | None:
    """First non-``None`` value in a :func:`record_fields` dict among ``names``.

    Names are matched lower-cased, so ``first_value(f, "ClubID", "ClubId")`` works.
    """
    for name in names:
        value = record.get(name.lower())
        if value is not None:
            return value
    return None


# --------------------------------------------------------------------------------------
# Codes, headers and file names
# --------------------------------------------------------------------------------------


def normalize_code(value: str | int | None) -> str | None:
    """Canonical store / sub-chain code: digits zero-padded to at least 3 characters.

    ``"36"`` -> ``"036"``, ``"0036"`` -> ``"036"``, ``"756"`` -> ``"756"``,
    ``"1000"`` -> ``"1000"``, ``"0"`` -> ``"000"``. Shufersal's Stores file writes
    ``StoreID`` ``36`` and ``SubChainID`` ``1`` while its PriceFull header and
    file name use ``036`` / ``001``; every record must use this form so the
    loader can join them. Non-digit codes are returned cleaned but unchanged.
    """
    text = clean_text(str(value)) if value is not None else None
    if text is None:
        return None
    if text.isdigit():
        return str(int(text)).zfill(3)
    return text


def normalize_chain_code(value: str | int | None) -> str | None:
    """Cleaned chain code (13-digit GS1 company prefix); all-zero codes become ``None``.

    Yohananof names a PromoFull ``PromoFull0000000000000-...``; zero is a
    placeholder, not a chain.
    """
    text = clean_text(str(value)) if value is not None else None
    if text is None or (text.isdigit() and int(text) == 0):
        return None
    return text


@dataclass(frozen=True, slots=True, kw_only=True)
class FileHeader:
    """Identity block at the top of Price / PriceFull / Promo / PromoFull files.

    The header is authoritative for the chain identity. For the store, the pipeline
    prefers the file name's code when the two disagree (Yayno Bitan / Carrefour PriceFull
    headers carry an old store code; see :func:`scraper.parsers.pipeline.file_store_code`).
    """

    chain_code: str | None
    """``ChainID`` / ``ChainId``, via :func:`normalize_chain_code`."""
    sub_chain_code: str | None
    """``SubChainID`` / ``SubChainId``, via :func:`normalize_code`."""
    store_code: str | None
    """``StoreID`` / ``StoreId``, via :func:`normalize_code`."""
    bikoret_no: str | None
    """``BikoretNo`` check digit as published."""


def read_header(root: etree._Element) -> FileHeader:
    """Read the identity header from the root's direct children (any tag case)."""
    fields_ = record_fields(root)
    return FileHeader(
        chain_code=normalize_chain_code(first_value(fields_, "ChainID")),
        sub_chain_code=normalize_code(first_value(fields_, "SubChainID")),
        store_code=normalize_code(first_value(fields_, "StoreID")),
        bikoret_no=first_value(fields_, "BikoretNo"),
    )


class FileKind(StrEnum):
    """File kinds; values equal the ``ingested_files.kind`` CHECK constraint."""

    STORES = "stores"
    PRICE = "price"
    PRICE_FULL = "pricefull"
    PROMO = "promo"
    PROMO_FULL = "promofull"


# Longest prefixes first so "PriceFull" is not taken for "Price".
_KIND_PREFIXES: tuple[tuple[str, FileKind], ...] = (
    ("storesfull", FileKind.STORES),
    ("stores", FileKind.STORES),
    ("store", FileKind.STORES),
    ("pricefull", FileKind.PRICE_FULL),
    ("promofull", FileKind.PROMO_FULL),
    ("price", FileKind.PRICE),
    ("promo", FileKind.PROMO),
)
_EXTENSIONS = (".gz", ".xml", ".zip")


def strip_file_extensions(name: str) -> str:
    """Base name without directories and without any ``.gz`` / ``.xml`` / ``.zip`` suffixes."""
    stem = re.split(r"[\\/]", name)[-1]
    changed = True
    while changed:
        changed = False
        for ext in _EXTENSIONS:
            if stem.lower().endswith(ext):
                stem = stem[: -len(ext)]
                changed = True
    return stem


def detect_file_kind(name: str) -> FileKind | None:
    """Detect the file kind from a file name (directories and extensions ignored).

    Prefix match first (``Stores``/``StoresFull``/``PriceFull``/``PromoFull``/
    ``Price``/``Promo``, any case), then the same order as a substring match,
    mirroring the upstream ``FileTypesFilters``. Returns ``None`` if unknown.
    """
    stem = strip_file_extensions(name).lower()
    for prefix, kind in _KIND_PREFIXES:
        if stem.startswith(prefix):
            return kind
    for prefix, kind in _KIND_PREFIXES:
        if prefix in stem:
            return kind
    return None


@dataclass(frozen=True, slots=True, kw_only=True)
class FileNameInfo:
    """What a file name says. A hint only: :func:`read_header` wins on conflicts."""

    file_name: str
    """Base name as given (directories removed, extensions kept)."""
    kind: FileKind | None
    """Detected kind, ``None`` if the name matches no known prefix."""
    chain_code: str | None
    """Digits right after the kind prefix; ``None`` when absent or all zeros."""
    sub_chain_code: str | None
    """Sub-chain token for price/promo names with two code tokens, else ``None``."""
    store_code: str | None
    """Store token for price/promo names (:func:`normalize_code`); ``None`` for Stores files."""
    file_ts: datetime | None
    """Publication time from the name, Israel time, aware; ``None`` if not parseable."""


_NAME_RE = re.compile(r"^(?P<prefix>[A-Za-z]+)(?P<chain>\d+)?(?P<rest>.*)$")


def _parse_name_date(token: str) -> tuple[int, int, int] | None:
    if not token.isdigit() or len(token) not in (8, 12, 14):
        return None
    year, month, day = int(token[:4]), int(token[4:6]), int(token[6:8])
    if not (2000 <= year <= 2099 and 1 <= month <= 12 and 1 <= day <= 31):
        return None
    return year, month, day


def _parse_name_time(digits: str) -> tuple[int, int, int] | None:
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


def parse_file_name(name: str) -> FileNameInfo:
    """Parse kind, chain, sub-chain, store and timestamp from a portal file name.

    Shapes seen in the samples and in the upstream library::

        PriceFull7290027600007-001-036-20261129-030000.xml   chain-sub-store-date-HHMMSS
        Stores7290027600007-000-20261129-020.xml             chain-000-date-HH? (Shufersal)
        Stores7290696200003-000-20261129060100-060100.xml    chain-000-dateHHMMSS-HHMMSS
        PromoFull0000000000000-00-1-202411010501.xml         zero chain, dateHHMM
        StoresFull7290875100001-000-202502250510             (library docstring)
        Price7290875100001-009-202601121522                  chain-store-dateHHMM

    The date token is the first all-digit token of 8, 12 or 14 digits that is a
    valid ``YYYYMMDD`` date. Code tokens between the chain and the date are read
    as ``[sub_chain, store]`` (two tokens) or ``[store]`` (one token); Stores
    files have no store (their ``000`` token is a placeholder). The time comes
    from the date token itself (12/14 digits) or from the next token (6, 4 or
    2 digits; 3 digits keep only the hour, so Shufersal's ``-020`` -> 02:00,
    matching its content ``LastUpdateTime`` 02:01:01).
    """
    base = re.split(r"[\\/]", name)[-1]
    stem = strip_file_extensions(base)
    kind = detect_file_kind(stem)
    match = _NAME_RE.match(stem)
    chain_code: str | None = None
    tokens: list[str] = []
    if match:
        chain_code = normalize_chain_code(match.group("chain"))
        tokens = [t for t in match.group("rest").split("-") if t]

    date_idx: int | None = None
    ymd: tuple[int, int, int] | None = None
    for idx, token in enumerate(tokens):
        ymd = _parse_name_date(token)
        if ymd:
            date_idx = idx
            break

    file_ts: datetime | None = None
    if date_idx is not None and ymd is not None:
        date_token = tokens[date_idx]
        hms: tuple[int, int, int] | None = None
        if len(date_token) > 8:
            hms = _parse_name_time(date_token[8:])
        elif date_idx + 1 < len(tokens):
            hms = _parse_name_time(tokens[date_idx + 1])
        hour, minute, second = hms or (0, 0, 0)
        try:
            file_ts = datetime(*ymd, hour, minute, second, tzinfo=ISRAEL_TZ)
        except ValueError:
            file_ts = None
        code_tokens = tokens[:date_idx]
    else:
        code_tokens = [t for t in tokens if t.isdigit()]

    sub_chain_code: str | None = None
    store_code: str | None = None
    if kind is not FileKind.STORES:
        if len(code_tokens) >= 2:
            sub_chain_code = normalize_code(code_tokens[-2])
            store_code = normalize_code(code_tokens[-1])
        elif len(code_tokens) == 1:
            store_code = normalize_code(code_tokens[0])

    return FileNameInfo(
        file_name=base,
        kind=kind,
        chain_code=chain_code,
        sub_chain_code=sub_chain_code,
        store_code=store_code,
        file_ts=file_ts,
    )


_CHAIN_PLU_RE = re.compile(r"7290000000\d{3}")
"""The ``7290000000000``-``7290000000999`` block: chains publish their own produce and
service codes here as ItemType 1, and they collide across chains (Shufersal
7290000000138 is white cabbage, Rami Levy's is sweet potato; Shufersal 7290000000091 is
red pepper, Rami Levy's is its delivery fee, Yohananof's a toy drone)."""


def is_chain_plu(item_code: str | int | None) -> bool:
    """True for an ItemCode in the chain-own block :data:`_CHAIN_PLU_RE`."""
    if item_code is None:
        return False
    return _CHAIN_PLU_RE.fullmatch(str(item_code).strip().replace(" ", "")) is not None


def effective_item_type(item_type: int, item_code: str | int | None) -> int:
    """The ItemType a record is stored under: ``0`` for a :func:`is_chain_plu` code
    published as ItemType 1 (it is one chain's code, not a cross-chain barcode)."""
    return 0 if item_type == 1 and is_chain_plu(item_code) else item_type


def product_key(item_type: str | int | None, item_code: str | int | None, chain_code: str) -> str:
    """Product primary key (``products.barcode``) per contracts §2.

    * ItemType ``1`` -> the ItemCode itself (global barcode, the cross-chain key).
    * ItemType ``0`` -> ``"int:<chain_code>:<ItemCode>"`` (chain-internal code,
      compared only within that chain), even when the code looks like a
      13-digit barcode (Shufersal publishes some as ItemType 0).
    * ItemType ``1`` in the chain-own block ``7290000000000``-``7290000000999``
      (:func:`is_chain_plu`) -> ``"int:<chain_code>:<ItemCode>"`` too: the chains reuse
      these codes for different products (Shufersal's white cabbage is Rami Levy's
      sweet potato), so they are never a cross-chain key. A scanned code of the block
      still resolves: search looks a numeric query up as every chain's internal key.

    The ItemCode is stripped of whitespace; leading zeros are kept. Raises
    ``ValueError`` for an empty ItemCode, an ItemType other than 0/1 (Shufersal
    PromoFull has coupon rows with ``ItemType`` empty and ItemCode
    ``0000000000000``: the caller decides whether to skip them), or a missing
    chain code for an internal item.
    """
    code = clean_text(str(item_code)) if item_code is not None else None
    if code is None:
        raise ValueError("empty ItemCode")
    code = code.replace(" ", "")
    kind = to_int(item_type) if not isinstance(item_type, int) else item_type
    if isinstance(item_type, bool) or kind not in (0, 1):
        raise ValueError(f"unsupported ItemType {item_type!r} for ItemCode {code!r}")
    if kind == 1 and not is_chain_plu(code):
        return code
    chain = normalize_chain_code(chain_code)
    if chain is None:
        raise ValueError(f"internal ItemCode {code!r} needs a chain code")
    return f"int:{chain}:{code}"


def split_product_key(key: str) -> tuple[str | None, str]:
    """Inverse of :func:`product_key`: ``(chain_code or None, item_code)``.

    ``"7290017023212"`` -> ``(None, "7290017023212")``;
    ``"int:7290027600007:121"`` -> ``("7290027600007", "121")``.
    """
    if key.startswith("int:"):
        _, chain, code = key.split(":", 2)
        return chain, code
    return None, key


# --------------------------------------------------------------------------------------
# Scalars: Decimal, int, bool, datetime
# --------------------------------------------------------------------------------------

_DECIMAL_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
_PRICE_STEP = Decimal("0.01")
_UNIT_PRICE_STEP = Decimal("0.0001")
_UNIT_PRICE_LIMIT = Decimal("1000000")  # prices.unit_price is NUMERIC(10,4)


def to_decimal(value: str | int | Decimal | None) -> Decimal | None:
    """Strict Decimal parse. Empty / whitespace / ``None`` -> ``None``.

    Accepts ``str`` in plain decimal notation (``"12.50"``, ``"11.9"``, ``".5"``,
    ``"-3"``, surrounding whitespace allowed), ``int`` and finite ``Decimal``.
    Raises ``TypeError`` for ``float`` and ``bool`` (prices are never floats) and
    ``ValueError`` for anything else: exponents, thousands separators,
    ``NaN``/``Infinity`` or text.
    """
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"refusing to convert {type(value).__name__} to Decimal: {value!r}")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"non-finite Decimal {value!r}")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if not isinstance(value, str):
        raise TypeError(f"unsupported type {type(value).__name__}")
    text = clean_text(value)
    if text is None:
        return None
    if not _DECIMAL_RE.match(text):
        raise ValueError(f"not a decimal number: {value!r}")
    try:
        return Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - the regex already guarantees validity
        raise ValueError(f"not a decimal number: {value!r}") from exc


def to_int(value: str | int | None) -> int | None:
    """Strict int parse. Empty -> ``None``; ``"1"``, ``" 03 "``, ``"2.0"`` -> int.

    A value with a non-zero fraction (``"4.4"``, seen in Mahsani ``IsGiftItem``)
    raises ``ValueError``; so does any non-number. ``bool``/``float`` raise ``TypeError``.
    """
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"refusing to convert {type(value).__name__} to int: {value!r}")
    if isinstance(value, int):
        return value
    number = to_decimal(value)
    if number is None:
        return None
    if number != number.to_integral_value():
        raise ValueError(f"not an integer: {value!r}")
    return int(number)


_TRUE = frozenset({"1", "true", "yes", "y", "כן"})
_FALSE = frozenset({"0", "false", "no", "n", "לא"})


def to_bool(value: str | int | bool | None) -> bool | None:
    """Flag parse for ``bIsWeighted`` / ``AllowDiscount`` and similar.

    ``"1"``/``"true"`` -> ``True``, ``"0"``/``"false"`` -> ``False`` (any case),
    empty/``None`` -> ``None``, ints 0/1 accepted; anything else -> ``ValueError``.
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value in (0, 1):
            return bool(value)
        raise ValueError(f"not a flag: {value!r}")
    text = clean_text(value)
    if text is None:
        return None
    lowered = text.lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    raise ValueError(f"not a flag: {value!r}")


def quantize_price(value: Decimal) -> Decimal:
    """Round to 2 decimals, half-up (``prices.price`` NUMERIC(10,2), JSON ``"12.50"``)."""
    return value.quantize(_PRICE_STEP, rounding=ROUND_HALF_UP)


def quantize_unit_price(value: Decimal) -> Decimal:
    """Round to 4 decimals, half-up (``prices.unit_price`` NUMERIC(10,4))."""
    return value.quantize(_UNIT_PRICE_STEP, rounding=ROUND_HALF_UP)


_DATETIME_RE = re.compile(
    r"^(?P<y>\d{4})-(?P<mo>\d{1,2})-(?P<d>\d{1,2})"
    r"(?:[T ](?P<time>\d{1,2}:\d{2}(?::\d{2}(?:\.\d{1,7})?)?))?$"
)
_TIME_RE = re.compile(r"^(?P<h>\d{1,2}):(?P<mi>\d{2})(?::(?P<s>\d{2})(?:\.(?P<f>\d{1,7}))?)?$")


def _parse_time_text(text: str) -> tuple[int, int, int, int]:
    match = _TIME_RE.match(text)
    if not match:
        raise ValueError(f"not a time: {text!r}")
    fraction = (match.group("f") or "0")[:6].ljust(6, "0")
    return int(match.group("h")), int(match.group("mi")), int(match.group("s") or 0), int(fraction)


def parse_datetime(value: str | None, time_value: str | None = None) -> datetime | None:
    """Parse a file timestamp into an aware ``Asia/Jerusalem`` datetime.

    Shapes in the samples: ``2026-11-29T03:00:00.000``, ``2026-11-29T03:00:00``
    (PriceUpdateTime / PromotionStartDateTime), ``2026-11-29 02:01`` (Yohananof
    legacy ``PromotionUpdateDate``) and a bare date ``2026-11-29`` with the time
    in a separate element (Stores ``LastUpdateDate`` + ``LastUpdateTime``,
    Yohananof legacy ``PromotionStartDate`` + ``PromotionStartHour``).

    ``time_value`` is used only when ``value`` has no time part; a bare date with
    no ``time_value`` means midnight. Note that in the standard promo layout
    ``PromotionStartDateTime`` already carries the time and ``PromotionStartHour``
    merely repeats it (Rami Levy, Carrefour), so do not combine those two.
    Empty -> ``None``; malformed -> ``ValueError``.
    """
    text = clean_text(value)
    if text is None:
        return None
    match = _DATETIME_RE.match(text)
    if not match:
        raise ValueError(f"not a datetime: {value!r}")
    time_text = match.group("time") or clean_text(time_value)
    hour = minute = second = micro = 0
    if time_text:
        hour, minute, second, micro = _parse_time_text(time_text)
    return datetime(
        int(match.group("y")),
        int(match.group("mo")),
        int(match.group("d")),
        hour,
        minute,
        second,
        micro,
        tzinfo=ISRAEL_TZ,
    )


# --------------------------------------------------------------------------------------
# Units and unit price
# --------------------------------------------------------------------------------------


class Unit(StrEnum):
    """Canonical unit of a package ``Quantity``."""

    GRAM = "g"
    KILOGRAM = "kg"
    MILLILITER = "ml"
    LITER = "l"
    UNIT = "unit"
    METER = "m"
    CENTIMETER = "cm"


UNIT_LABELS_HE: dict[Unit, str] = {
    Unit.GRAM: "גרם",
    Unit.KILOGRAM: "קילוגרם",
    Unit.MILLILITER: "מיליליטר",
    Unit.LITER: "ליטר",
    Unit.UNIT: "יחידות",
    Unit.METER: "מטרים",
    Unit.CENTIMETER: 'ס"מ',
}
"""Hebrew display label per unit, spelled as the chains spell it. Goes to ``products.unit_type``."""

# Unit words after removing digits, dots and spaces and normalising gershayim/geresh.
# Every UnitQty / UnitOfMeasure word in the 2026-11-29 PriceFull samples is covered:
# גרם, קילוגרם, קילוגרמים, מיליליטר, ליטר, יחידות, מטרים, ס"מ, לא ידוע (unknown).
_UNIT_WORDS: dict[str, Unit] = {
    "גרם": Unit.GRAM,
    "גרמים": Unit.GRAM,
    "גר": Unit.GRAM,
    "גר'": Unit.GRAM,
    "ג'": Unit.GRAM,
    "קילוגרם": Unit.KILOGRAM,
    "קילוגרמים": Unit.KILOGRAM,
    "קילו": Unit.KILOGRAM,
    'ק"ג': Unit.KILOGRAM,
    "קג": Unit.KILOGRAM,
    "מיליליטר": Unit.MILLILITER,
    "מיליליטרים": Unit.MILLILITER,
    "מיליליטרים'": Unit.MILLILITER,
    'מ"ל': Unit.MILLILITER,
    "מל": Unit.MILLILITER,
    "ליטר": Unit.LITER,
    "ליטרים": Unit.LITER,
    "ל'": Unit.LITER,
    "יחידה": Unit.UNIT,
    "יחידות": Unit.UNIT,
    "יח'": Unit.UNIT,
    "יח": Unit.UNIT,
    "מטר": Unit.METER,
    "מטרים": Unit.METER,
    'ס"מ': Unit.CENTIMETER,
    "סמ": Unit.CENTIMETER,
}
# Factor from the unit to the per-kg / per-liter base unit used for unit_price.
_TO_BASE: dict[Unit, tuple[Unit, Decimal]] = {
    Unit.GRAM: (Unit.KILOGRAM, Decimal("0.001")),
    Unit.KILOGRAM: (Unit.KILOGRAM, Decimal("1")),
    Unit.MILLILITER: (Unit.LITER, Decimal("0.001")),
    Unit.LITER: (Unit.LITER, Decimal("1")),
}
_UNIT_STRIP_RE = re.compile(r"[\d.,\s]+")


def parse_unit_word(text: str | None) -> Unit | None:
    """Map a raw ``UnitQty`` / ``UnitOfMeasure`` value to a :class:`Unit`.

    Digits are ignored wherever they are: ``"100 גרם"``, ``"גרם 100"``,
    ``"1ליטר"``, ``"1‎ קילוגרם"`` and ``"קילוגרם "`` all work. The leading or
    trailing number of ``UnitOfMeasure`` is the reference amount of
    ``UnitOfMeasurePrice`` and never part of the package quantity. Unknown words
    (``"לא ידוע"``, empty, a bare ``"1"``) -> ``None``.
    """
    cleaned = clean_text(text)
    if cleaned is None:
        return None
    word = _UNIT_STRIP_RE.sub("", cleaned.replace("״", '"').replace("׳", "'"))
    return _UNIT_WORDS.get(word)


@dataclass(frozen=True, slots=True, kw_only=True)
class UnitInfo:
    """Resolved package size of an item."""

    quantity: Decimal | None
    """``Quantity`` as published (in ``unit``), ``None`` if empty."""
    unit: Unit | None
    """Unit of ``quantity``: from ``UnitQty``; if that is unknown or empty, from the unit
    word in ``UnitOfMeasure``."""
    base_unit: Unit | None
    """``Unit.KILOGRAM`` or ``Unit.LITER`` when ``unit`` is a mass/volume, else ``None``."""
    base_quantity: Decimal | None
    """``quantity`` expressed in ``base_unit``; ``None`` if not normalisable or
    ``quantity <= 0``."""

    @property
    def label_he(self) -> str | None:
        """Hebrew label of ``unit`` for ``products.unit_type`` (``None`` if unknown)."""
        return UNIT_LABELS_HE.get(self.unit) if self.unit else None


def resolve_unit(
    quantity: str | Decimal | None, unit_qty: str | None, unit_of_measure: str | None
) -> UnitInfo:
    """Resolve an item's ``Quantity`` + ``UnitQty`` + ``UnitOfMeasure`` (raw XML values).

    In every sample, ``UnitQty`` is the unit word of ``Quantity`` (``גרם`` with
    Quantity ``200.00``) and ``UnitOfMeasure`` is the unit of
    ``UnitOfMeasurePrice`` (``100 גרם``). When ``UnitQty`` is ``לא ידוע`` or empty
    (Rami Levy, Carrefour, Victory) the word in ``UnitOfMeasure`` names the unit of
    ``Quantity`` (Rami Levy: ``לא ידוע`` / ``ליטר`` / ``1.32`` for a 4 x 330 ml pack;
    ``לא ידוע`` / ``100 קילוגרם`` / ``1.00`` for a 1 kg bag).
    """
    qty = quantity if isinstance(quantity, Decimal) else to_decimal(quantity)
    unit = parse_unit_word(unit_qty) or parse_unit_word(unit_of_measure)
    base_unit: Unit | None = None
    base_quantity: Decimal | None = None
    if unit in _TO_BASE:
        base_unit, factor = _TO_BASE[unit]
        if qty is not None and qty > 0:
            base_quantity = qty * factor
    return UnitInfo(quantity=qty, unit=unit, base_unit=base_unit, base_quantity=base_quantity)


MIN_PACKAGE_BASE = Decimal("0.002")
"""Smallest package (kg / l) whose unit price is shown. Below it the published Quantity
is a unit mix-up in every sample but one: Victory "חלב 3% מהדרין בקבוק" and "מיץ
תפוחים צלול 1 ליטר" say Quantity 1 מיליליטר (7,200 / 16,900 per liter), Victory "גולד
ציפס ... 1.5 קג" 1.5 גרם, Rami Levy "בצק לכיסונים" 1.00 גרם; 31 rows below 2 g/ml in
the 2026-11-29 samples. The exception is Rami Levy "זעפרן 0.50 גרם", which loses its
(correct) unit price: showing none beats showing a wrong one."""
MAX_PACKAGE_BASE = Decimal(50)
"""Largest package (kg / l) whose unit price is shown. Above it the Quantity is in the
wrong unit: Carrefour "לחם אחיד פרוס מאפיית" 900.00 ליטר (0.0112 per liter), Victory
"חלב 3% בד"צ 1.5 ליטר" 1500 ליטר, Rami Levy "נוזל אוריג'ינל אולטר" 1015.00; 29 rows
above 50 kg/l in the samples, none of them a real 50+ kg package."""
_CHAIN_UNIT_PRICE_RATIO = Decimal(2)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def chain_price_per_base(
    unit_of_measure_price: Decimal | None, unit_of_measure: str | None
) -> Decimal | None:
    """The chain's own ``UnitOfMeasurePrice`` per kg / liter, or None.

    ``UnitOfMeasure`` names the reference amount: ``100 גרם``, ``גרם 100`` (laibcatalog),
    ``1 קילוגרם``, ``ליטר``. A reference above 1 kg / l (Rami Levy's ``100 קילוגרם``,
    where the published price is per kg) or a non-mass/volume unit gives None.
    """
    if unit_of_measure_price is None or unit_of_measure_price <= 0:
        return None
    text = clean_text(unit_of_measure)
    if text is None:
        return None
    number = _NUMBER_RE.search(text)
    amount = Decimal(number.group(0)) if number else Decimal(1)
    unit = parse_unit_word(_NUMBER_RE.sub(" ", text))
    if unit not in _TO_BASE or amount <= 0:
        return None
    reference = amount * _TO_BASE[unit][1]
    if reference > 1:
        return None
    return unit_of_measure_price / reference


def unit_price(
    price: Decimal | None,
    quantity: str | Decimal | None,
    unit_qty: str | None,
    unit_of_measure: str | None,
    *,
    is_weighted: bool = False,
    unit_of_measure_price: Decimal | None = None,
) -> Decimal | None:
    """Price per kg (mass) or per liter (volume), 4 decimals, or ``None``.

    ``price`` is the item price for the published ``Quantity`` (for weighted
    items Quantity is 1 kg, so the result is the shelf price per kg). Returns
    ``None`` when the unit is not a mass/volume (units, meters, cm, unknown),
    when Quantity is empty or <= 0 (Rami Levy publishes ``0.00``), or when the
    result does not fit ``NUMERIC(10,4)``.

    Implausible source data gives None rather than a wrong unit price:

    * a package below :data:`MIN_PACKAGE_BASE` or above :data:`MAX_PACKAGE_BASE`;
    * a non-weighted item published as exactly 1 kg / 1 liter whose own
      ``UnitOfMeasurePrice`` (``unit_of_measure_price``, normalised by
      :func:`chain_price_per_base`) differs from the result by more than 2x. Quantity 1
      is a placeholder there: Victory "נייר טואלט קלינקס לבן" (36.90 "per kg", chain
      0.14), Mahsani "עוגיות מיני קוקיס" (19.90 vs 3.32), "מקסימה 6קג" (49.90 vs 8.32);
      52 rows in the samples (Victory 38, Mahsani 14). When the two agree nothing
      changes.
    """
    if price is None:
        return None
    info = resolve_unit(quantity, unit_qty, unit_of_measure)
    base = info.base_quantity
    if base is None or base < MIN_PACKAGE_BASE or base > MAX_PACKAGE_BASE:
        return None
    raw = price / base
    if not is_weighted and info.quantity == 1 and info.unit in (Unit.KILOGRAM, Unit.LITER):
        chain = chain_price_per_base(unit_of_measure_price, unit_of_measure)
        if chain is not None and (
            raw > chain * _CHAIN_UNIT_PRICE_RATIO or chain > raw * _CHAIN_UNIT_PRICE_RATIO
        ):
            return None
    value = quantize_unit_price(raw)
    if abs(value) >= _UNIT_PRICE_LIMIT:
        return None
    return value


# --------------------------------------------------------------------------------------
# Records emitted by every parser and consumed by the loader
# --------------------------------------------------------------------------------------


def _reject_floats(record: object) -> None:
    """Fail fast if a numeric field received a float (prices are NUMERIC end to end)."""
    for f in fields(record):  # type: ignore[arg-type]
        if isinstance(getattr(record, f.name), float):
            raise TypeError(f"{type(record).__name__}.{f.name} must be Decimal, got float")


@dataclass(frozen=True, slots=True, kw_only=True)
class ChainRec:
    """A retail chain (``chains`` row)."""

    chain_code: str
    """13-digit chain code (``ChainID``), :func:`normalize_chain_code`. Unique key."""
    name: str | None
    """``ChainName`` from the Stores file, Hebrew, cleaned; ``chains.name_he``."""
    slug: str | None = None
    """``ScraperFactory`` enum name (e.g. ``SHUFERSAL``) set by the chain adapter;
    ``chains.slug``."""


@dataclass(frozen=True, slots=True, kw_only=True)
class StoreRec:
    """One ``<Store>`` of a Stores file (``stores`` row). Key: ``(chain_code, store_code)``."""

    chain_code: str
    """Chain code from the Stores file header, :func:`normalize_chain_code`."""
    sub_chain_code: str | None
    """``SubChainID``/``SubChainId`` of the enclosing ``<SubChain>``, :func:`normalize_code`."""
    sub_chain_name: str | None
    """``SubChainName`` of the enclosing ``<SubChain>``."""
    store_code: str
    """``StoreID``, :func:`normalize_code` (``"036"``). Same form as in price/promo records."""
    name: str | None
    """``StoreName`` as published."""
    address: str | None
    """``Address`` as published (street and number, free text)."""
    city_raw: str | None
    """``City`` exactly as published: a CBS settlement code (``"3000"``, ``"0"`` = unknown)
    or a Hebrew name. The loader resolves it to ``stores.city`` / ``city_code`` via ``cities``."""
    zip_code: str | None
    """``ZIPCode``/``ZipCode``; ``None`` when empty or all zeros (Yohananof ``0000000``)."""
    store_type: str | None
    """``StoreType`` as published (``"1"``, ``"2"``, ``"3"``); meaning is chain-specific."""
    bikoret_no: str | None = None
    """``BikoretNo`` check digit."""
    channel: str = "store"
    """``"store"`` or ``"online"``. Set ``"online"`` only when the chain adapter has
    verified from the Stores file that this store code is the delivery site."""

    def __post_init__(self) -> None:
        if self.channel not in ("store", "online"):
            raise ValueError(f"invalid channel {self.channel!r}")


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductRec:
    """A product (``products`` row). Key: ``barcode``."""

    barcode: str
    """:func:`product_key` output: global barcode or ``int:<chain_code>:<ItemCode>``."""
    item_type: int
    """``ItemType``: 1 = global barcode, 0 = chain-internal code."""
    item_code: str
    """``ItemCode`` as published (stripped, leading zeros kept)."""
    chain_code: str | None
    """Owning chain for internal items (ItemType 0), ``None`` for global barcodes.
    The loader maps it to ``products.chain_id``."""
    name: str | None
    """``ItemName`` (Hebrew); ``products.name_he``."""
    manufacturer: str | None
    """``ManufactureName``; ``None`` for empty or ``"לא ידוע"``."""
    unit_qty: Decimal | None
    """Numeric package size = XML ``Quantity`` (NOT XML ``UnitQty``, which is a word);
    ``products.unit_qty``."""
    unit_type: str | None
    """Hebrew label of the unit of ``unit_qty`` (:data:`UNIT_LABELS_HE`); ``products.unit_type``."""
    is_weighted: bool
    """``bIsWeighted`` = 1: sold by weight, price is per kg."""

    def __post_init__(self) -> None:
        _reject_floats(self)


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceRec:
    """One ``<Item>`` of a Price / PriceFull file: the shelf price at one store.

    Field mapping to the DB: ``prices.price`` <- ``price``, ``prices.unit_price`` <-
    ``unit_price``, ``prices.observed_at`` is the loader's choice (file time or
    ``price_updated_at``); :meth:`product` gives the ``products`` row, where
    ``products.unit_qty`` <- ``quantity`` and ``products.unit_type`` <- ``unit_type``.
    """

    chain_code: str
    """Chain code from the file header (:func:`read_header`)."""
    store_code: str
    """Store code from the file header, :func:`normalize_code`."""
    barcode: str
    """:func:`product_key` of (``item_type``, ``item_code``, ``chain_code``)."""
    item_type: int
    """``ItemType``: 1 = global barcode, 0 = chain-internal code."""
    item_code: str
    """``ItemCode`` as published."""
    name: str | None
    """``ItemName``."""
    manufacturer: str | None
    """``ManufactureName``; ``None`` for empty or ``"לא ידוע"``."""
    raw_unit_qty: str | None
    """XML ``UnitQty`` verbatim (cleaned): the unit WORD of ``quantity`` (``"גרם"``,
    ``"לא ידוע"``). Kept for audit; not numeric."""
    raw_unit_of_measure: str | None
    """XML ``UnitOfMeasure`` verbatim (cleaned): the reference unit of the chain's own
    ``UnitOfMeasurePrice`` (``"100 גרם"``)."""
    quantity: Decimal | None
    """XML ``Quantity``: numeric package size in ``unit_type`` units; ``products.unit_qty``."""
    unit_type: str | None
    """Hebrew label of the resolved unit of ``quantity`` (:func:`resolve_unit`)."""
    is_weighted: bool
    """``bIsWeighted`` = 1."""
    price: Decimal
    """``ItemPrice`` (shekels, Decimal, 2 decimals as published)."""
    unit_price: Decimal | None
    """Price per kg or per liter (:func:`unit_price`), 4 decimals; ``None`` if not normalisable."""
    unit_price_unit: Unit | None
    """``Unit.KILOGRAM`` / ``Unit.LITER`` saying what ``unit_price`` is per, else ``None``."""
    price_updated_at: datetime | None
    """``PriceUpdateTime``, aware Israel time."""
    allow_discount: bool | None = None
    """``AllowDiscount`` as published: per Schedule 2 of the regulations, 1 = the item
    takes part in a promotion (not "may be discounted")."""

    def __post_init__(self) -> None:
        _reject_floats(self)
        if not isinstance(self.price, Decimal):
            raise TypeError("PriceRec.price must be Decimal")

    def product(self) -> ProductRec:
        """The ``products`` row this price belongs to."""
        return ProductRec(
            barcode=self.barcode,
            item_type=self.item_type,
            item_code=self.item_code,
            chain_code=self.chain_code if self.item_type == 0 else None,
            name=self.name,
            manufacturer=self.manufacturer,
            unit_qty=self.quantity,
            unit_type=self.unit_type,
            is_weighted=self.is_weighted,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PromoRec:
    """One promotion at one store (``promotions`` row + its ``promotion_items``).

    Key: ``(chain_code, store_code, promo_code)``. A PromoFull replaces the
    store's active promotions with the set of PromoRecs it yields.
    """

    chain_code: str
    """Chain code from the file header."""
    store_code: str
    """Store code from the file header, :func:`normalize_code`."""
    promo_code: str
    """``PromotionID``/``PromotionId`` as published."""
    description: str | None
    """``PromotionDescription`` (Hebrew, e.g. ``"2 ב-24"``)."""
    starts_at: datetime | None
    """Start of the validity window, aware Israel time."""
    ends_at: datetime | None
    """End of the validity window, aware Israel time."""
    min_qty: Decimal | None
    """Minimum quantity to trigger the promo (``MinQty``); kg for weighted items."""
    max_qty: Decimal | None
    """Maximum quantity the promo applies to: ``MaxQty``, else ``RedemptionLimit`` times the
    bundle size (redemptions per customer); ``None`` if unlimited/empty."""
    discounted_price_per_unit: Decimal | None
    """Effective price of ONE unit (or 1 kg) under the promo, after the chain adapter's
    per-chain rule for ``DiscountedPrice`` with ``MinQty > 1`` (bundle total vs per unit)."""
    discount_rate: Decimal | None
    """``DiscountRate`` as published (its scale is chain-specific; see the adapter)."""
    reward_type: int | None
    """``RewardType`` code as published (item level, or promo level in Yohananof's legacy
    layout); its meaning is interpreted by the chain adapter."""
    club_only: bool
    """True when the promo is restricted to a club (``ClubID``/``Clubs/ClubId`` not 0)."""
    is_gift: bool
    """True when the promo gives a free gift item."""
    barcodes: tuple[str, ...]
    """:func:`product_key` outputs of the promoted items (NOT raw ItemCodes), deduplicated,
    document order."""
    updated_at: datetime | None = None
    """``PromotionUpdateTime``/``PromotionUpdateDate``, aware Israel time."""
    raw_club_id: str | None = None
    """``ClubID`` text verbatim (e.g. ``"0 - כלל הלקוחות"``,
    ``"(2=מועדון קרפור אשראי|2=מועדון אפליקציה)"``), kept for audit."""

    def __post_init__(self) -> None:
        _reject_floats(self)
        if not isinstance(self.barcodes, tuple):
            raise TypeError("PromoRec.barcodes must be a tuple")
