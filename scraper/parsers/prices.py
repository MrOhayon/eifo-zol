"""Parse Price / PriceFull files into :class:`~scraper.parsers.common.PriceRec` records.

Layout (identical in all six phase-1 chains, ``data/samples`` 2026-11-29)::

    <Root>
      ChainID, SubChainID, StoreID, BikoretNo        (the identity header)
      Items/Item/{PriceUpdateTime, ItemCode, ItemType, ItemName, ManufactureName,
                  UnitQty, Quantity, UnitOfMeasure, bIsWeighted, ItemPrice,
                  UnitOfMeasurePrice, AllowDiscount, ItemStatus, ...}

Rules applied here:

* Identity (chain, store) comes from the file header (:func:`read_header`). A file
  whose header lacks either is rejected. The only exception is the ``store_code``
  override of :func:`parse_prices_root`, which the pipeline passes when the file name
  names a different store (Yayno Bitan / Carrefour, see
  :func:`scraper.parsers.pipeline.file_store_code`).
* ``barcode`` is :func:`product_key` (ItemType 1 -> ItemCode, ItemType 0 ->
  ``int:<chain>:<ItemCode>``). Rows with an ItemType other than 0/1 are skipped.
* ``price`` is ``ItemPrice`` as Decimal, rounded to 2 decimals (Victory and Mahsani
  publish ``15.6``); rows with an empty, non-numeric, non-positive or oversized price
  are skipped and counted.
* Placeholder rows priced at or below :data:`PLACEHOLDER_PRICE` (0.05) are skipped:
  every such row in the 2026-11-29 samples (31, all at 0.01) is a voucher, coupon, fee
  or test code, not a product ("תו סיבוס", "קופון אונליין 150ש הנחה", "מונית 3 נוסעים",
  Rami Levy 7290000333333 "פריט כללי קנייה מהיר", Carrefour 7290000004664 "שעועית
  ירוקה קפואה 2"), and as a global barcode it would become the cheapest search result.
  0.10 rows (bags, "מכולת") are kept.
* Unit fields go through :func:`resolve_unit` / :func:`unit_price` (per kg / liter);
  ``UnitOfMeasurePrice`` is used only to reject a placeholder Quantity of 1 kg / l.
* ``ManufactureName`` placeholders become ``None``: ``לא ידוע`` (Rami Levy,
  Yohananof), ``Unknown`` (Yohananof), and values with no letter or digit such as
  ``---`` (Shufersal, Victory) and ``,`` (Carrefour). Real words such as ``כללי`` stay.
* A barcode that appears twice in one file (Mahsani 097: 7290002753223 and
  7290006229427) yields one record: the row with the latest ``PriceUpdateTime``
  wins, and on a tie the later row in the document. The loader can then upsert the
  batch without hitting the same key twice.
* ``ItemStatus`` is empty in every chain (docs/data-notes.md section 4) and is ignored.
  ``AllowDiscount`` is kept as published and is informational only.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from lxml import etree

from scraper.parsers.common import (
    FileHeader,
    FileKind,
    PriceRec,
    effective_item_type,
    first_value,
    iter_named,
    load_xml,
    parse_datetime,
    parse_file_name,
    product_key,
    quantize_price,
    read_header,
    record_fields,
    resolve_unit,
    to_bool,
    to_decimal,
    to_int,
    unit_price,
)

__all__ = [
    "ItemSkipped",
    "PricesFile",
    "SKIP_BAD_ITEM_CODE",
    "SKIP_BAD_ITEM_TYPE",
    "SKIP_BAD_PRICE",
    "SKIP_MISSING_PRICE",
    "SKIP_NON_POSITIVE_PRICE",
    "SKIP_PLACEHOLDER_PRICE",
    "PLACEHOLDER_PRICE",
    "clean_manufacturer",
    "parse_item",
    "parse_prices",
    "parse_prices_root",
]

SKIP_BAD_ITEM_CODE = "missing ItemCode"
SKIP_BAD_ITEM_TYPE = "unsupported ItemType"
SKIP_MISSING_PRICE = "missing ItemPrice"
SKIP_BAD_PRICE = "invalid ItemPrice"
SKIP_NON_POSITIVE_PRICE = "non-positive ItemPrice"
SKIP_PLACEHOLDER_PRICE = "placeholder ItemPrice"

PLACEHOLDER_PRICE = Decimal("0.05")
"""``ItemPrice`` at or below this is a placeholder row (see the module docstring)."""

_PRICE_LIMIT = Decimal("100000000")  # prices.price is NUMERIC(10,2)
_MANUFACTURER_PLACEHOLDERS = frozenset({"לא ידוע", "unknown"})
_HAS_WORD_CHAR = re.compile(r"\w")


class ItemSkipped(ValueError):
    """Raised by :func:`parse_item` for a row that cannot become a price record."""

    def __init__(self, reason: str, item_code: str | None) -> None:
        super().__init__(f"{reason}: ItemCode {item_code!r}")
        self.reason = reason
        self.item_code = item_code


def clean_manufacturer(value: str | None) -> str | None:
    """``ManufactureName`` without placeholders (see the module docstring)."""
    if value is None:
        return None
    if value.lower() in _MANUFACTURER_PLACEHOLDERS or not _HAS_WORD_CHAR.search(value):
        return None
    return value


def _optional_decimal(value: str | None) -> Decimal | None:
    try:
        return to_decimal(value)
    except ValueError:
        return None


def _optional_bool(value: str | None) -> bool | None:
    try:
        return to_bool(value)
    except ValueError:
        return None


def _optional_datetime(value: str | None) -> datetime | None:
    try:
        return parse_datetime(value)
    except ValueError:
        return None


def parse_item(item: etree._Element, *, chain_code: str, store_code: str) -> PriceRec:
    """Build the :class:`PriceRec` of one ``<Item>``; raise :class:`ItemSkipped` if unusable."""
    f = record_fields(item)
    item_code = first_value(f, "ItemCode")
    if item_code is None:
        raise ItemSkipped(SKIP_BAD_ITEM_CODE, None)
    item_code = item_code.replace(" ", "")

    try:
        item_type = to_int(first_value(f, "ItemType"))
        barcode = product_key(item_type, item_code, chain_code)
    except ValueError as exc:
        raise ItemSkipped(SKIP_BAD_ITEM_TYPE, item_code) from exc
    if item_type is None:  # product_key already rejects it; keeps the type narrow
        raise ItemSkipped(SKIP_BAD_ITEM_TYPE, item_code)
    # A chain-own code published as ItemType 1 is stored as an internal item (its key
    # is already "int:..."), so the loader sets chain_id like for any ItemType 0.
    item_type = effective_item_type(item_type, item_code)

    raw_price = first_value(f, "ItemPrice")
    if raw_price is None:
        raise ItemSkipped(SKIP_MISSING_PRICE, item_code)
    try:
        price = to_decimal(raw_price)
    except ValueError as exc:
        raise ItemSkipped(SKIP_BAD_PRICE, item_code) from exc
    if price is None:
        raise ItemSkipped(SKIP_MISSING_PRICE, item_code)
    price = quantize_price(price)
    if price <= 0:
        raise ItemSkipped(SKIP_NON_POSITIVE_PRICE, item_code)
    if price <= PLACEHOLDER_PRICE:
        raise ItemSkipped(SKIP_PLACEHOLDER_PRICE, item_code)
    if price >= _PRICE_LIMIT:
        raise ItemSkipped(SKIP_BAD_PRICE, item_code)

    raw_unit_qty = first_value(f, "UnitQty")
    raw_unit_of_measure = first_value(f, "UnitOfMeasure")
    quantity = _optional_decimal(first_value(f, "Quantity"))
    unit = resolve_unit(quantity, raw_unit_qty, raw_unit_of_measure)
    is_weighted = bool(_optional_bool(first_value(f, "bIsWeighted")))
    per_unit = unit_price(
        price,
        quantity,
        raw_unit_qty,
        raw_unit_of_measure,
        is_weighted=is_weighted,
        unit_of_measure_price=_optional_decimal(first_value(f, "UnitOfMeasurePrice")),
    )

    return PriceRec(
        chain_code=chain_code,
        store_code=store_code,
        barcode=barcode,
        item_type=item_type,
        item_code=item_code,
        name=first_value(f, "ItemName", "ManufactureItemDescription"),
        manufacturer=clean_manufacturer(first_value(f, "ManufactureName", "ManufacturerName")),
        raw_unit_qty=raw_unit_qty,
        raw_unit_of_measure=raw_unit_of_measure,
        quantity=quantity,
        unit_type=unit.label_he,
        is_weighted=is_weighted,
        price=price,
        unit_price=per_unit,
        unit_price_unit=unit.base_unit if per_unit is not None else None,
        price_updated_at=_optional_datetime(first_value(f, "PriceUpdateTime", "PriceUpdateDate")),
        allow_discount=_optional_bool(first_value(f, "AllowDiscount")),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class PricesFile:
    """A parsed Price / PriceFull file."""

    header: FileHeader
    """Identity header as read from the file."""
    chain_code: str
    """``header.chain_code`` (never ``None`` here)."""
    store_code: str
    """The store the records belong to: ``header.store_code``, or the ``store_code``
    override passed to :func:`parse_prices_root` (never ``None`` here)."""
    file_name: str | None
    """Base file name when known (for ``ingested_files``)."""
    kind: FileKind | None
    """``FileKind.PRICE_FULL`` / ``FileKind.PRICE`` from the file name, else ``None``."""
    file_ts: datetime | None
    """Publication time from the file name (a hint), else ``None``."""
    prices: tuple[PriceRec, ...]
    """One record per barcode, in document order of the kept row."""
    items_seen: int
    """Number of ``<Item>`` elements in the file."""
    duplicates: int = 0
    """Rows dropped because a later or newer row had the same barcode."""
    skipped: Counter[str] = field(default_factory=Counter)
    """Rows that produced no record, by reason (``SKIP_*`` constants)."""
    skipped_codes: tuple[tuple[str, str | None], ...] = ()
    """``(reason, ItemCode)`` of every skipped row, for logging."""


def _is_newer(candidate: PriceRec, current: PriceRec) -> bool:
    """True when ``candidate`` (a later row) should replace ``current``."""
    if candidate.price_updated_at is None or current.price_updated_at is None:
        return True
    return candidate.price_updated_at >= current.price_updated_at


def parse_prices_root(
    root: etree._Element, *, file_name: str | None = None, store_code: str | None = None
) -> PricesFile:
    """Parse an already loaded Price / PriceFull document (see :func:`parse_prices`).

    ``store_code`` overrides the header's ``StoreID`` for every record (the pipeline
    passes the file name's store code when the two disagree, see
    :func:`scraper.parsers.pipeline.file_store_code`).
    """
    header = read_header(root)
    if header.chain_code is None or (header.store_code is None and store_code is None):
        raise ValueError(
            f"price file header lacks ChainID/StoreID (chain={header.chain_code!r}, "
            f"store={header.store_code!r})"
        )
    chain_code = header.chain_code
    store_code = store_code or header.store_code
    assert store_code is not None

    kept: dict[str, PriceRec] = {}
    order: dict[str, int] = {}
    duplicates = 0
    skipped: Counter[str] = Counter()
    skipped_codes: list[tuple[str, str | None]] = []
    items_seen = 0
    for index, item in enumerate(iter_named(root, "Item")):
        items_seen += 1
        try:
            rec = parse_item(item, chain_code=chain_code, store_code=store_code)
        except ItemSkipped as exc:
            skipped[exc.reason] += 1
            skipped_codes.append((exc.reason, exc.item_code))
            continue
        current = kept.get(rec.barcode)
        if current is None:
            kept[rec.barcode] = rec
            order[rec.barcode] = index
            continue
        duplicates += 1
        if _is_newer(rec, current):
            kept[rec.barcode] = rec
            order[rec.barcode] = index

    prices = tuple(sorted(kept.values(), key=lambda r: order[r.barcode]))
    name_info = parse_file_name(file_name) if file_name else None
    kind = name_info.kind if name_info else None
    if kind not in (FileKind.PRICE, FileKind.PRICE_FULL):
        kind = None
    return PricesFile(
        header=header,
        chain_code=chain_code,
        store_code=store_code,
        file_name=name_info.file_name if name_info else None,
        kind=kind,
        file_ts=name_info.file_ts if name_info else None,
        prices=prices,
        items_seen=items_seen,
        duplicates=duplicates,
        skipped=skipped,
        skipped_codes=tuple(skipped_codes),
    )


def parse_prices(
    source: str | Path | bytes, *, file_name: str | None = None, store_code: str | None = None
) -> PricesFile:
    """Parse a Price or PriceFull file (path or bytes, plain or gzip/zip).

    ``file_name`` defaults to the path's name and only feeds ``kind`` / ``file_ts``.
    Raises ``ValueError`` when the header has no chain or store code and
    ``lxml.etree.XMLSyntaxError`` for unparseable content. Bad rows never raise; they
    are counted in :attr:`PricesFile.skipped`.
    """
    if file_name is None and isinstance(source, (str, Path)):
        file_name = Path(source).name
    return parse_prices_root(load_xml(source), file_name=file_name, store_code=store_code)
