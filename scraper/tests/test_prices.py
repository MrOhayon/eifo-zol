"""Tests for scraper.parsers.prices against the real PriceFull files of all six chains."""

from __future__ import annotations

import dataclasses
import gzip
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from scraper.parsers.common import (
    ISRAEL_TZ,
    FileKind,
    PriceRec,
    ProductRec,
    Unit,
    product_key,
)
from scraper.parsers.prices import (
    SKIP_BAD_ITEM_CODE,
    SKIP_BAD_ITEM_TYPE,
    SKIP_BAD_PRICE,
    SKIP_MISSING_PRICE,
    SKIP_NON_POSITIVE_PRICE,
    SKIP_PLACEHOLDER_PRICE,
    PricesFile,
    clean_manufacturer,
    parse_prices,
)
from scraper.tests.conftest import CHAINS, REPO_ROOT, fixture_file, fixture_files

SAMPLES_DIR = REPO_ROOT / "data" / "samples"

CHAIN_CODES = {
    "Shufersal": "7290027600007",
    "RamiLevy": "7290058140886",
    "YaynotBitanAndCarrefour": "7290055700007",
    "VictoryNewSource": "7290696200003",
    "Yohananof": "7290803800003",
    "MahsaniAShukNewSource": "7290661400001",
}

# Full 2026-11-29 samples: (<Item> elements, records, duplicate barcodes dropped).
FULL_SAMPLE_COUNTS = {
    # (items seen, records, duplicates, placeholder rows at <= 0.05 skipped)
    "PriceFull7290661400001-001-001-20261129-042042.xml": (13325, 13310, 0, 15),
    "PriceFull7290661400001-003-097-20261129-050358.xml": (12478, 12468, 2, 8),
    "PriceFull7290058140886-001-001-20261129-001017.xml": (12873, 12870, 0, 3),
    "PriceFull7290027600007-001-036-20261129-030000.xml": (5748, 5748, 0, 0),
    "PriceFull7290696200003-001-009-20261129-080546.xml": (8202, 8199, 0, 3),
    "PriceFull7290055700007-001-002-20261129-130547.xml": (5787, 5786, 0, 1),
    "PriceFull7290803800003-000-001-20261129-004032.xml": (10727, 10727, 0, 0),
}


def _all_fixture_price_files() -> list[Path]:
    return [p for chain in CHAINS for p in fixture_files(chain, "PriceFull")]


@pytest.fixture(scope="module")
def parsed() -> dict[str, PricesFile]:
    return {p.name: parse_prices(p) for p in _all_fixture_price_files()}


def _by_barcode(pf: PricesFile) -> dict[str, PriceRec]:
    return {r.barcode: r for r in pf.prices}


def _fixture(parsed: dict[str, PricesFile], chain: str) -> PricesFile:
    return parsed[fixture_file(chain, "PriceFull").name]


def assert_record_invariants(pf: PricesFile, rec: PriceRec) -> None:
    """Checks every record must pass: no floats, Decimal money, the product-key rule."""
    for f in dataclasses.fields(rec):
        assert not isinstance(getattr(rec, f.name), float), f.name
    assert isinstance(rec.price, Decimal) and rec.price > 0
    assert rec.price == rec.price.quantize(Decimal("0.01"))
    assert rec.quantity is None or isinstance(rec.quantity, Decimal)
    if rec.unit_price is None:
        assert rec.unit_price_unit is None
    else:
        assert isinstance(rec.unit_price, Decimal)
        assert rec.unit_price == rec.unit_price.quantize(Decimal("0.0001"))
        assert rec.unit_price_unit in (Unit.KILOGRAM, Unit.LITER)
    assert rec.chain_code == pf.chain_code and rec.store_code == pf.store_code
    assert rec.item_type in (0, 1)
    assert rec.barcode == product_key(rec.item_type, rec.item_code, rec.chain_code)
    assert rec.barcode.startswith("int:") == (rec.item_type == 0)
    if rec.item_type == 0:
        assert rec.barcode == f"int:{rec.chain_code}:{rec.item_code}"
    else:
        assert rec.barcode == rec.item_code
    assert rec.item_code == rec.item_code.strip() and " " not in rec.item_code
    assert rec.price_updated_at is None or rec.price_updated_at.tzinfo is not None
    assert rec.manufacturer is None or clean_manufacturer(rec.manufacturer) == rec.manufacturer


@pytest.mark.parametrize("path", _all_fixture_price_files(), ids=lambda p: p.parent.name)
def test_fixture_files_parse_cleanly(parsed: dict[str, PricesFile], path: Path) -> None:
    pf = parsed[path.name]
    chain = path.parent.name
    assert pf.chain_code == CHAIN_CODES[chain]
    assert pf.header.chain_code == CHAIN_CODES[chain]
    assert pf.kind is FileKind.PRICE_FULL
    assert pf.file_name == path.name
    assert pf.file_ts is not None and pf.file_ts.date().isoformat() == "2026-11-29"
    assert pf.items_seen > 0
    # The only rows a real file loses are 0.01 placeholders (vouchers, coupons, fees).
    assert set(pf.skipped) <= {SKIP_PLACEHOLDER_PRICE}
    assert len(pf.prices) == pf.items_seen - sum(pf.skipped.values())
    assert pf.duplicates == 0
    assert len({r.barcode for r in pf.prices}) == len(pf.prices)
    for rec in pf.prices:
        assert_record_invariants(pf, rec)


def test_header_store_codes(parsed: dict[str, PricesFile]) -> None:
    stores = {(pf.chain_code, pf.store_code, pf.header.sub_chain_code) for pf in parsed.values()}
    assert stores == {
        ("7290027600007", "036", "001"),
        ("7290058140886", "001", "001"),
        ("7290055700007", "002", "001"),
        ("7290696200003", "009", "001"),
        ("7290803800003", "001", "000"),
        ("7290661400001", "001", "001"),
        ("7290661400001", "097", "003"),
    }


def test_rami_levy_unknown_unit_qty_uses_unit_of_measure(parsed: dict[str, PricesFile]) -> None:
    rec = _by_barcode(_fixture(parsed, "RamiLevy"))["7290017023212"]
    assert rec.name == "רביעיית פחיות שוופס"
    assert rec.manufacturer == "יפאורה"
    assert rec.raw_unit_qty == "לא ידוע"
    assert rec.raw_unit_of_measure == "ליטר"
    assert rec.quantity == Decimal("1.32")
    assert rec.unit_type == "ליטר"
    assert rec.price == Decimal("12.50")
    assert rec.unit_price == Decimal("9.4697")
    assert rec.unit_price_unit is Unit.LITER
    assert rec.is_weighted is False
    assert rec.allow_discount is True
    assert rec.price_updated_at == datetime(2025, 2, 18, 15, 52, 25, tzinfo=ISRAEL_TZ)
    assert all(r.item_type == 1 for r in _fixture(parsed, "RamiLevy").prices)


def test_rami_levy_weighted_item(parsed: dict[str, PricesFile]) -> None:
    rec = _by_barcode(_fixture(parsed, "RamiLevy"))["7290002929130"]
    assert rec.is_weighted is True
    assert rec.quantity == Decimal("1.00")
    assert rec.unit_price == Decimal("118.0000") and rec.unit_price_unit is Unit.KILOGRAM
    assert rec.manufacturer is None  # published as "לא ידוע"


def test_shufersal_internal_item_with_13_digit_code(parsed: dict[str, PricesFile]) -> None:
    pf = _fixture(parsed, "Shufersal")
    rec = _by_barcode(pf)["int:7290027600007:7290003444009"]
    assert rec.item_type == 0
    assert rec.item_code == "7290003444009"
    assert "7290003444009" not in _by_barcode(pf)
    assert rec.quantity == Decimal("42.00") and rec.unit_type == "גרם"
    assert rec.unit_price == Decimal("188.0952") and rec.unit_price_unit is Unit.KILOGRAM
    product = rec.product()
    assert product == ProductRec(
        barcode="int:7290027600007:7290003444009",
        item_type=0,
        item_code="7290003444009",
        chain_code="7290027600007",
        name=rec.name,
        manufacturer="הרשי שוקולד",
        unit_qty=Decimal("42.00"),
        unit_type="גרם",
        is_weighted=False,
    )


def test_shufersal_dash_manufacturer_is_none(parsed: dict[str, PricesFile]) -> None:
    rec = _by_barcode(_fixture(parsed, "Shufersal"))["10900302814"]
    assert rec.unit_type == "מטרים" and rec.unit_price is None  # meters: no unit price
    assert rec.product().chain_code is None  # global barcode
    assert clean_manufacturer("---") is None


def test_carrefour_values(parsed: dict[str, PricesFile]) -> None:
    by_barcode = _by_barcode(_fixture(parsed, "YaynotBitanAndCarrefour"))
    rec = by_barcode["7290119388509"]
    assert rec.quantity == Decimal("350.00")
    assert rec.raw_unit_of_measure == "100 מיליליטר"
    assert rec.unit_price == Decimal("37.1429") and rec.unit_price_unit is Unit.LITER
    weighted = by_barcode["int:7290055700007:1963"]
    assert weighted.is_weighted is True and weighted.manufacturer == "כללי"
    assert clean_manufacturer(",") is None


def test_victory_prices_are_quantized(parsed: dict[str, PricesFile]) -> None:
    rec = _by_barcode(_fixture(parsed, "VictoryNewSource"))["int:7290696200003:14"]
    assert rec.price == Decimal("15.60") and str(rec.price) == "15.60"
    assert rec.quantity is None and rec.unit_type is None and rec.unit_price is None
    assert rec.allow_discount is False
    assert rec.price_updated_at == datetime(2018, 11, 1, 18, 2, 15, tzinfo=ISRAEL_TZ)


def test_mahsani_values(parsed: dict[str, PricesFile]) -> None:
    pf = parsed["PriceFull7290661400001-001-001-20261129-042042.xml"]
    by_barcode = _by_barcode(pf)
    weighted = by_barcode["int:7290661400001:56"]
    assert weighted.is_weighted is True
    assert weighted.price == Decimal("40.39") and weighted.unit_price == Decimal("40.3900")
    grams = by_barcode["int:7290661400001:6590"]
    assert grams.raw_unit_of_measure == "גרם 100"
    assert grams.quantity == Decimal("55") and grams.unit_price == Decimal("70.9091")
    online = parsed["PriceFull7290661400001-003-097-20261129-050358.xml"]
    assert online.store_code == "097" and online.header.sub_chain_code == "003"


def test_yohananof_values(parsed: dict[str, PricesFile]) -> None:
    by_barcode = _by_barcode(_fixture(parsed, "Yohananof"))
    rec = by_barcode["int:7290803800003:1022788"]
    assert rec.is_weighted is True and rec.raw_unit_of_measure == "1קילוגרם"
    assert rec.unit_price == Decimal("139.0000")
    assert rec.price_updated_at == datetime(2026, 8, 2, 8, 29, tzinfo=ISRAEL_TZ)
    assert by_barcode["int:7290803800003:101114"].manufacturer is None  # "לא ידוע"


# --------------------------------------------------------------------------------------
# Synthetic edge cases (real rows, rearranged)
# --------------------------------------------------------------------------------------

_HEADER = (
    "<Root><ChainID>7290661400001</ChainID><SubChainID>003</SubChainID>"
    "<StoreID>097</StoreID><BikoretNo>0</BikoretNo><Items>{items}</Items></Root>"
)


def _item(code: str, price: str, updated: str, name: str, item_type: str = "1") -> str:
    return (
        f"<Item><PriceUpdateTime>{updated}</PriceUpdateTime><ItemCode>{code}</ItemCode>"
        f"<ItemType>{item_type}</ItemType><ItemName>{name}</ItemName><ManufactureName />"
        "<UnitQty>גרם</UnitQty><Quantity>250</Quantity><UnitOfMeasure>גרם 100</UnitOfMeasure>"
        f"<bIsWeighted>0</bIsWeighted><ItemPrice>{price}</ItemPrice>"
        "<AllowDiscount>1</AllowDiscount><ItemStatus /></Item>"
    )


def _doc(*items: str) -> bytes:
    return _HEADER.format(items="".join(items)).encode("utf-8")


def test_duplicate_barcode_latest_update_wins() -> None:
    # Mahsani 097 lists 7290002753223 twice (12:15:53 and 12:15:58).
    pf = parse_prices(
        _doc(
            _item("7290002753223", "12.9", "2025-06-24T12:15:58.000", "newer"),
            _item("111", "5", "2025-01-01T00:00:00.000", "other"),
            _item("7290002753223", "13.9", "2025-06-24T12:15:53.000", "older"),
        )
    )
    assert pf.items_seen == 3 and pf.duplicates == 1
    assert [r.barcode for r in pf.prices] == ["7290002753223", "111"]
    assert _by_barcode(pf)["7290002753223"].name == "newer"


def test_duplicate_barcode_tie_takes_later_row() -> None:
    pf = parse_prices(
        _doc(
            _item("7290002753223", "12.9", "2025-06-24T12:15:53.000", "first"),
            _item("7290002753223", "12.9", "2025-06-24T12:15:53.000", "second"),
        )
    )
    assert pf.duplicates == 1 and [r.name for r in pf.prices] == ["second"]


def test_same_code_different_item_type_are_different_products() -> None:
    pf = parse_prices(
        _doc(
            _item("40084107", "3", "2025-01-01T00:00:00", "a", item_type="0"),
            _item("40084107", "3", "2025-01-01T00:00:00", "b", item_type="1"),
        )
    )
    assert {r.barcode for r in pf.prices} == {"int:7290661400001:40084107", "40084107"}
    assert pf.duplicates == 0


def test_chain_own_code_published_as_item_type_1_is_an_internal_item() -> None:
    # The 7290000000xxx block is each chain's own produce / service codes.
    pf = parse_prices(_doc(_item("7290000000138", "2.9", "2025-01-01T00:00:00", "כרוב לבן")))
    (rec,) = pf.prices
    assert rec.barcode == "int:7290661400001:7290000000138"
    assert rec.item_type == 0 and rec.item_code == "7290000000138"
    assert rec.product().chain_code == "7290661400001"
    assert_record_invariants(pf, rec)


def test_bad_rows_are_skipped_and_counted() -> None:
    pf = parse_prices(
        _doc(
            _item("1", "5.00", "2025-01-01T00:00:00", "ok"),
            _item("", "5.00", "2025-01-01T00:00:00", "no code"),
            _item("0000000000000", "5.00", "2025-01-01T00:00:00", "coupon", item_type=""),
            _item("3", "5.00", "2025-01-01T00:00:00", "type 7", item_type="7"),
            _item("4", "", "2025-01-01T00:00:00", "no price"),
            _item("5", "abc", "2025-01-01T00:00:00", "bad price"),
            _item("6", "0.00", "2025-01-01T00:00:00", "zero"),
            _item("7", "-1", "2025-01-01T00:00:00", "negative"),
            _item("8", "1E+2", "2025-01-01T00:00:00", "exponent"),
            _item("9", "4.50", "not a date", "bad date"),
            # Rami Levy 7290000333333 "פריט כללי קנייה מהיר" at 0.01; a 0.10 bag is kept.
            _item("7290000333333", "0.01", "2025-01-01T00:00:00", "placeholder"),
            _item("7290000000010", "0.10", "2025-01-01T00:00:00", "bag"),
        )
    )
    assert [r.item_code for r in pf.prices] == ["1", "9", "7290000000010"]
    assert pf.prices[1].price_updated_at is None
    assert pf.skipped == {
        SKIP_BAD_ITEM_CODE: 1,
        SKIP_BAD_ITEM_TYPE: 2,
        SKIP_MISSING_PRICE: 1,
        SKIP_BAD_PRICE: 2,
        SKIP_NON_POSITIVE_PRICE: 2,
        SKIP_PLACEHOLDER_PRICE: 1,
    }
    assert (SKIP_BAD_ITEM_TYPE, "0000000000000") in pf.skipped_codes
    assert (SKIP_PLACEHOLDER_PRICE, "7290000333333") in pf.skipped_codes
    assert pf.items_seen == 12


def test_header_without_store_is_rejected() -> None:
    xml = b"<Root><ChainID>7290661400001</ChainID><Items></Items></Root>"
    with pytest.raises(ValueError):
        parse_prices(xml, file_name="PriceFull7290661400001-003-097-20261129-050358.xml")
    zero_chain = b"<Root><ChainID>0000000000000</ChainID><StoreID>1</StoreID><Items/></Root>"
    with pytest.raises(ValueError):
        parse_prices(zero_chain)


def test_header_tag_case_and_price_kind() -> None:
    xml = (
        "<root><ChainId>7290661400001</ChainId><SubChainId>3</SubChainId><StoreId>97</StoreId>"
        "<items>" + _item("1", "2.5", "2026-11-29T05:00:00", "x").lower() + "</items></root>"
    ).encode()
    pf = parse_prices(xml, file_name="Price7290661400001-003-097-202611290600.xml.gz")
    assert (pf.chain_code, pf.store_code, pf.header.sub_chain_code) == (
        "7290661400001",
        "097",
        "003",
    )
    assert pf.kind is FileKind.PRICE
    assert pf.file_ts == datetime(2026, 11, 29, 6, 0, tzinfo=ISRAEL_TZ)
    assert [r.price for r in pf.prices] == [Decimal("2.50")]


def test_bytes_inputs_gzip_and_utf16() -> None:
    path = fixture_file("Yohananof", "PriceFull")
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    plain = parse_prices(path)
    zipped = parse_prices(gzip.compress(raw), file_name=path.name + ".gz")
    assert zipped.prices == plain.prices and zipped.kind is FileKind.PRICE_FULL
    text = re.sub(r"^<\?xml[^>]*\?>", "", raw.decode("utf-8-sig"))
    utf16 = parse_prices(b"\xff\xfe" + text.encode("utf-16-le"))
    assert utf16.prices == plain.prices
    assert utf16.file_name is None and utf16.kind is None and utf16.file_ts is None


# --------------------------------------------------------------------------------------
# Smoke run over the full local samples (gitignored; skipped when absent)
# --------------------------------------------------------------------------------------


def _sample_price_files() -> list[Path]:
    if not SAMPLES_DIR.is_dir():
        return []
    return sorted(p for p in SAMPLES_DIR.glob("*/Price*") if p.is_file())


@pytest.mark.skipif(not _sample_price_files(), reason="data/samples not present")
@pytest.mark.parametrize("path", _sample_price_files(), ids=lambda p: p.name)
def test_full_samples_smoke(path: Path) -> None:
    pf = parse_prices(path)
    chain = path.parent.name
    if chain in CHAIN_CODES:
        assert pf.chain_code == CHAIN_CODES[chain]
    assert set(pf.skipped) <= {SKIP_PLACEHOLDER_PRICE}, pf.skipped_codes[:10]
    placeholders = pf.skipped.get(SKIP_PLACEHOLDER_PRICE, 0)
    assert len(pf.prices) == pf.items_seen - pf.duplicates - placeholders
    assert len({r.barcode for r in pf.prices}) == len(pf.prices)
    for rec in pf.prices:
        assert_record_invariants(pf, rec)
    if path.name in FULL_SAMPLE_COUNTS:
        assert (pf.items_seen, len(pf.prices), pf.duplicates, placeholders) == (
            FULL_SAMPLE_COUNTS[path.name]
        )
