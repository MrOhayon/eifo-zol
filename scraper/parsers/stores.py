"""Parse a chain's Stores file into :class:`~scraper.parsers.common.ChainRec` and
:class:`~scraper.parsers.common.StoreRec` records, and resolve store cities.

Layouts covered (all six phase-1 chains, ``data/samples`` 2026-11-29)::

    <Root>  (Rami Levy, Carrefour, Yohananof, Victory, Mahsani)   <Chain>  (Shufersal)
      ChainID, ChainName, LastUpdateDate, LastUpdateTime
      SubChains/SubChain/{SubChainID | SubChainId, SubChainName}
        Stores/Store/{StoreID, BikoretNo, StoreType, StoreName, Address, City,
                      ZIPCode | ZipCode}

Encodings differ (UTF-8 with BOM and declaration, UTF-8 bare, UTF-16 LE with BOM and
no declaration); :func:`~scraper.parsers.common.load_xml` handles all of them. Tags
are matched case-insensitively and records are reached with ``iter_named`` so the
wrapper element (``Root`` vs ``Chain``) does not matter. Mahsani publishes two
``<SubChain>`` elements with the same ``SubChainId`` ``003``; each store takes the
sub-chain of its own enclosing element.

Channel (``store`` / ``online``), per docs/data-notes.md section 3 and
docs/open-questions.md 1-3: a store is ``online`` only when the Stores file says
``StoreType=2`` (Schedule 1: "מקוון") **and** its ``Address`` is empty or a web
address (Schedule 1 puts the website in ``Address`` for online stores). This yields
exactly Shufersal 413, Rami Levy 039, Carrefour 471/472/473, Victory 097,
Yohananof 150 and Mahsani 096/097, and keeps Mahsani 020 "להבים" and 011 "עין יהב"
(type 2 with a street address) as ``store``. ``StoreType=3`` ("פיסי מקוון") and an
empty ``StoreType`` stay ``store``; the raw value is kept in ``store_type``. The
store name is never used to decide the channel.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from lxml import etree

from scraper.parsers.common import (
    ChainRec,
    StoreRec,
    child_text,
    clean_text,
    first_value,
    load_xml,
    local_name,
    normalize_chain_code,
    normalize_code,
    parse_datetime,
    read_header,
    record_fields,
)

__all__ = [
    "CityMatch",
    "CityResolver",
    "StoresFile",
    "is_web_address",
    "parse_stores",
    "parse_stores_root",
    "store_channel",
]

# Values that mean "no value" in Stores fields (Yohananof writes Address "unknown").
_PLACEHOLDERS = frozenset({"unknown", "לא ידוע"})

# A web address needs a Latin scheme, "www." or a Latin domain with a known TLD.
# A bare dot is not enough: Mahsani 011 (type 2, physical) has Address "ד.נ.ערבה 86820".
# Victory 097 writes "victoryonline.co. " (truncated at 50 characters, as the spec allows).
_WEB_RE = re.compile(
    r"(?:https?://|www\.|\b[a-z0-9][a-z0-9-]*\.(?:co|com|net|org|il|biz|info|shop|online|store)\b)",
    re.IGNORECASE,
)

STORE_TYPE_ONLINE = "2"
"""Schedule 1 code for an online store (``1`` physical, ``3`` physical and online)."""


def _value(text: str | None) -> str | None:
    """Cleaned text, with placeholder words (``unknown``) turned into ``None``."""
    cleaned = clean_text(text)
    if cleaned is None or cleaned.lower() in _PLACEHOLDERS:
        return None
    return cleaned


def _zip_code(text: str | None) -> str | None:
    """ZIP code as published; ``None`` when empty or all zeros (Yohananof ``0000000``)."""
    cleaned = _value(text)
    if cleaned is None or (cleaned.isdigit() and int(cleaned) == 0):
        return None
    return cleaned


def is_web_address(address: str | None) -> bool:
    """True when ``address`` holds a website (URL, ``www.`` or a Latin domain name)."""
    cleaned = clean_text(address)
    return cleaned is not None and _WEB_RE.search(cleaned) is not None


def store_channel(store_type: str | None, address: str | None) -> str:
    """``"online"`` when ``StoreType`` is ``2`` and the address is empty or a website.

    Everything else (type 1, type 3, empty type, or type 2 with a street address such
    as Mahsani 020 / 011) is ``"store"``. See the module docstring for the evidence.
    """
    if clean_text(store_type) != STORE_TYPE_ONLINE:
        return "store"
    if _value(address) is None or is_web_address(address):
        return "online"
    return "store"


@dataclass(frozen=True, slots=True, kw_only=True)
class StoresFile:
    """A parsed Stores file."""

    chain: ChainRec
    """The chain (``ChainID`` + ``ChainName``); ``slug`` is left ``None`` for the adapter."""
    last_update: datetime | None
    """``LastUpdateDate`` + ``LastUpdateTime`` (Israel time). Months old in Victory and
    Mahsani even though the file is regenerated daily, so do not use it as file time."""
    stores: tuple[StoreRec, ...]
    """Stores in document order, one per ``store_code``."""
    duplicate_store_codes: tuple[str, ...] = ()
    """Store codes that appeared more than once; the first occurrence was kept."""
    skipped: tuple[str, ...] = ()
    """Human-readable reasons for ``<Store>`` elements that produced no record."""


def _sub_chain_of(store: etree._Element) -> tuple[str | None, str | None]:
    """``(SubChainID, SubChainName)`` of the nearest enclosing ``<SubChain>``."""
    for ancestor in store.iterancestors():
        if local_name(ancestor) == "subchain":
            fields_ = record_fields(ancestor)
            return (
                normalize_code(first_value(fields_, "SubChainID")),
                first_value(fields_, "SubChainName"),
            )
    return None, None


def _store_elements(root: etree._Element) -> list[etree._Element]:
    """``<Store>`` records: elements named Store that carry a ``StoreID`` child."""
    found = [root] if local_name(root) == "store" else []
    found.extend(e for e in root.iterdescendants() if local_name(e) == "store")
    return [e for e in found if child_text(e, "StoreID") is not None or len(e) > 0]


def parse_stores_root(root: etree._Element) -> StoresFile:
    """Parse an already loaded Stores document (see :func:`parse_stores`)."""
    header = read_header(root)
    root_fields = record_fields(root)
    chain_code = header.chain_code
    if chain_code is None:
        # Identity comes from the content only; file names are not trusted for it.
        raise ValueError("Stores file has no ChainID")

    try:
        last_update = parse_datetime(
            first_value(root_fields, "LastUpdateDate"), first_value(root_fields, "LastUpdateTime")
        )
    except ValueError:
        last_update = None

    chain = ChainRec(chain_code=chain_code, name=first_value(root_fields, "ChainName"))

    stores: list[StoreRec] = []
    seen: set[str] = set()
    duplicates: list[str] = []
    skipped: list[str] = []
    for element in _store_elements(root):
        fields_ = record_fields(element)
        store_code = normalize_code(first_value(fields_, "StoreID", "StoreId"))
        if store_code is None:
            skipped.append(f"<Store> without StoreID at line {element.sourceline}")
            continue
        if store_code in seen:
            duplicates.append(store_code)
            continue
        seen.add(store_code)

        sub_chain_code, sub_chain_name = _sub_chain_of(element)
        # Some layouts put the sub-chain on the store itself; prefer that when present.
        own_sub_chain = normalize_code(first_value(fields_, "SubChainID", "SubChainId"))
        if own_sub_chain is not None:
            sub_chain_code = own_sub_chain
            sub_chain_name = first_value(fields_, "SubChainName") or sub_chain_name

        store_chain = normalize_chain_code(first_value(fields_, "ChainID", "ChainId"))
        store_type = first_value(fields_, "StoreType")
        address = _value(first_value(fields_, "Address"))
        stores.append(
            StoreRec(
                chain_code=store_chain or chain_code,
                sub_chain_code=sub_chain_code,
                sub_chain_name=sub_chain_name,
                store_code=store_code,
                name=_value(first_value(fields_, "StoreName")),
                address=address,
                city_raw=first_value(fields_, "City"),
                zip_code=_zip_code(first_value(fields_, "ZIPCode", "ZipCode")),
                store_type=store_type,
                bikoret_no=first_value(fields_, "BikoretNo"),
                channel=store_channel(store_type, address),
            )
        )
    return StoresFile(
        chain=chain,
        last_update=last_update,
        stores=tuple(stores),
        duplicate_store_codes=tuple(duplicates),
        skipped=tuple(skipped),
    )


def parse_stores(source: str | Path | bytes) -> StoresFile:
    """Parse a Stores file (path or bytes, plain or gzip/zip) into a :class:`StoresFile`.

    Chain identity comes from the file's ``ChainID`` only (never the file name).
    Raises ``ValueError`` when the file has no chain code (all-zero codes count as
    none) and ``lxml.etree.XMLSyntaxError`` for unparseable content.
    """
    return parse_stores_root(load_xml(source))


# --------------------------------------------------------------------------------------
# City resolution
# --------------------------------------------------------------------------------------

UNKNOWN_CITY_VALUES = frozenset({"", "0"})
"""``City`` values that mean "unknown" (Yohananof writes ``0`` for every store)."""

_NAME_SPLIT_RE = re.compile(r"[\s\-–־,.()/\\|]+")


def _city_key(text: str | None) -> str:
    """Normalised form for city lookups: CBS footnote stars removed, bidi marks and
    whitespace cleaned, gershayim/geresh unified, hyphens treated as spaces."""
    cleaned = clean_text((text or "").replace("*", "")) or ""
    cleaned = cleaned.replace("״", '"').replace("׳", "'")
    return " ".join(t for t in _NAME_SPLIT_RE.split(cleaned) if t)


@dataclass(frozen=True, slots=True, kw_only=True)
class CityMatch:
    """Result of :meth:`CityResolver.resolve`."""

    code: int
    """``cities.code``."""
    name_he: str
    """Canonical ``cities.name_he``."""
    source: str
    """How it was found: ``"code"`` (City is a CBS code), ``"name"`` (exact name_he),
    ``"alias"`` (city_aliases), ``"store_name"`` (City unknown, a city name inside
    StoreName) or ``"address"`` (City unknown, the whole Address is a city name)."""


class CityResolver:
    """Resolve a Stores-file ``City`` to a ``cities`` row, without touching the DB.

    Build it from the ``cities`` / ``city_aliases`` data (DB rows or the seed CSVs in
    ``backend/app/data``). Lookup order, per the cities seed owner:

    1. ``City`` stripped; ``""`` and ``"0"`` are unknown.
    2. Digits that are a ``cities.code``.
    3. Exact ``cities.name_he``.
    4. ``city_aliases.alias`` (aliases include non-CBS digit strings such as ``10044``).
    5. Only when ``City`` is unknown: the longest city name or alias that appears in
       ``StoreName`` as whole words (docs/open-questions.md 4: Yohananof has ``0`` for
       all 51 stores), then an ``Address`` that is exactly a city name. Address
       substrings are never used: Yohananof 012 "רמלה" sits at "שדרות ירושלים ..." and
       039 "קרית שמונה" at "שדרות תל חי 93".
    """

    def __init__(self, cities: Mapping[int, str], aliases: Mapping[str, int] | None = None):
        self._codes: dict[int, str] = dict(cities)
        self._names: dict[str, int] = {}
        for code, name in self._codes.items():
            self._names.setdefault(_city_key(name), code)
        self._aliases: dict[str, int] = {}
        for alias, code in (aliases or {}).items():
            if code in self._codes:
                self._aliases.setdefault(_city_key(alias), code)
        # Whole-word candidates for the StoreName fallback, longest first. Digit-only
        # aliases are not names and are left out.
        candidates: dict[str, int] = {}
        for key, code in [*self._names.items(), *self._aliases.items()]:
            if key and not key.replace(" ", "").isdigit():
                candidates.setdefault(key, code)
        self._candidates: list[tuple[str, int]] = sorted(
            candidates.items(), key=lambda kv: (-len(kv[0]), kv[0])
        )

    @classmethod
    def from_csv(
        cls, cities_csv: str | Path, aliases_csv: str | Path | None = None
    ) -> CityResolver:
        """Load ``cities.csv`` (``code,name_he,...``) and ``city_aliases.csv`` (``alias,code``)."""
        with Path(cities_csv).open(encoding="utf-8", newline="") as fh:
            cities = {int(row["code"]): row["name_he"] for row in csv.DictReader(fh)}
        aliases: dict[str, int] = {}
        if aliases_csv is not None:
            with Path(aliases_csv).open(encoding="utf-8", newline="") as fh:
                aliases = {row["alias"]: int(row["code"]) for row in csv.DictReader(fh)}
        return cls(cities, aliases)

    @classmethod
    def from_rows(
        cls, cities: Iterable[tuple[int, str]], aliases: Iterable[tuple[str, int]] = ()
    ) -> CityResolver:
        """Build from ``(code, name_he)`` and ``(alias, code)`` pairs (e.g. DB query rows)."""
        return cls(dict(cities), dict(aliases))

    def _match(self, code: int, source: str) -> CityMatch:
        return CityMatch(code=code, name_he=self._codes[code], source=source)

    def resolve_value(self, city_raw: str | None) -> CityMatch | None:
        """Steps 1-4: resolve the ``City`` value alone; ``None`` if unknown or unmatched."""
        raw = clean_text((city_raw or "").replace("*", "")) or ""
        if raw in UNKNOWN_CITY_VALUES:
            return None
        if raw.isdigit() and int(raw) in self._codes:
            return self._match(int(raw), "code")
        key = _city_key(raw)
        if key in self._names:
            return self._match(self._names[key], "name")
        if key in self._aliases:
            return self._match(self._aliases[key], "alias")
        return None

    def match_in_text(self, text: str | None) -> CityMatch | None:
        """Longest city name or alias contained in ``text`` as whole words."""
        key = _city_key(text)
        if not key:
            return None
        padded = f" {key} "
        for candidate, code in self._candidates:
            if f" {candidate} " in padded:
                return self._match(code, "store_name")
        return None

    def resolve(self, store: StoreRec) -> CityMatch | None:
        """Resolve a store's city (all five steps); ``None`` when nothing matches."""
        match = self.resolve_value(store.city_raw)
        if match is not None:
            return match
        raw = clean_text(store.city_raw) or ""
        if raw not in UNKNOWN_CITY_VALUES:
            return None
        match = self.match_in_text(store.name)
        if match is not None:
            return match
        address_key = _city_key(store.address)
        if address_key:
            code = self._names.get(address_key, self._aliases.get(address_key))
            if code is not None:
                return self._match(code, "address")
        return None
