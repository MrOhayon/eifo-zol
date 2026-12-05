"""Tests for scraper.parsers.common against the trimmed real fixtures."""

from __future__ import annotations

import dataclasses
import gzip
import io
import zipfile
from datetime import datetime
from decimal import Decimal

import pytest
from lxml import etree

from scraper.parsers.common import (
    ISRAEL_TZ,
    UNIT_LABELS_HE,
    ChainRec,
    FileKind,
    PriceRec,
    ProductRec,
    PromoRec,
    StoreRec,
    Unit,
    chain_price_per_base,
    child,
    child_text,
    children,
    clean_text,
    decode_xml_bytes,
    detect_file_kind,
    effective_item_type,
    find_path,
    first_value,
    is_chain_plu,
    iter_named,
    load_xml,
    local_name,
    normalize_chain_code,
    normalize_code,
    parse_datetime,
    parse_file_name,
    parse_unit_word,
    path_text,
    product_key,
    quantize_price,
    quantize_unit_price,
    read_header,
    read_xml_bytes,
    record_fields,
    resolve_unit,
    split_product_key,
    strip_file_extensions,
    to_bool,
    to_decimal,
    to_int,
    unit_price,
)
from scraper.tests.conftest import CHAINS, FIXTURES_DIR, fixture_file, fixture_files

CHAIN_CODES = {
    "MahsaniAShukNewSource": "7290661400001",
    "RamiLevy": "7290058140886",
    "Shufersal": "7290027600007",
    "VictoryNewSource": "7290696200003",
    "YaynotBitanAndCarrefour": "7290055700007",
    "Yohananof": "7290803800003",
}
ALL_FIXTURES = sorted(p for p in FIXTURES_DIR.glob("*/*.xml"))


def _price_items(chain: str) -> list[dict[str, str | None]]:
    root = load_xml(fixture_file(chain, "PriceFull"))
    return [record_fields(i) for i in iter_named(root, "Item")]


# --------------------------------------------------------------------------------------
# Fixture sanity
# --------------------------------------------------------------------------------------


def test_every_chain_has_stores_pricefull_promofull() -> None:
    for chain in CHAINS:
        for prefix in ("Stores", "PriceFull", "PromoFull"):
            assert fixture_files(chain, prefix), f"{chain} lacks {prefix}"


@pytest.mark.parametrize("path", ALL_FIXTURES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_fixture_parses_and_has_records(path) -> None:
    root = load_xml(path)
    kind = detect_file_kind(path.name)
    record_tag = {
        FileKind.STORES: "Store",
        FileKind.PRICE_FULL: "Item",
        FileKind.PROMO_FULL: "Promotion",
    }[kind]
    records = list(iter_named(root, record_tag))
    assert records
    if kind is FileKind.PRICE_FULL:
        assert len(records) >= 40


def test_promofull_fixtures_cover_multi_item_and_club_promos() -> None:
    for chain in CHAINS:
        root = load_xml(fixture_file(chain, "PromoFull"))
        promos = list(iter_named(root, "Promotion"))
        multi = [
            p
            for p in promos
            if len(list(iter_named(p, "PromotionItem")) or list(iter_named(p, "Item"))) >= 2
        ]
        assert multi, chain
        clubs = {
            first_value(record_fields(p), "ClubID") or path_text(p, "Clubs/ClubId") for p in promos
        }
        assert any(c and not c.startswith("0") for c in clubs), (chain, clubs)


# --------------------------------------------------------------------------------------
# Reading and parsing
# --------------------------------------------------------------------------------------


def test_utf16_stores_without_declaration() -> None:
    path = fixture_file("RamiLevy", "Stores")
    assert path.read_bytes()[:2] == b"\xff\xfe"
    root = load_xml(path)
    assert local_name(root) == "root"
    assert child_text(root, "ChainName") == "רמי לוי שיווק השקמה"
    first = next(iter_named(root, "Store"))
    assert child_text(first, "StoreName") == "תלפיות"
    assert child_text(first, "City") == "3000"


def test_utf8_bom_and_declaration_with_chain_root() -> None:
    path = fixture_file("Shufersal", "Stores")
    assert path.read_bytes()[:3] == b"\xef\xbb\xbf"
    root = load_xml(path)
    assert local_name(root) == "chain"
    assert len(list(iter_named(root, "Store"))) == 418


def test_utf8_without_bom() -> None:
    path = fixture_file("VictoryNewSource", "PriceFull")
    assert path.read_bytes()[:6] == b"<Root>"
    header = read_header(load_xml(path))
    assert header.chain_code == CHAIN_CODES["VictoryNewSource"]


def test_gzip_detected_by_magic_not_extension(tmp_path) -> None:
    original = fixture_file("RamiLevy", "Stores").read_bytes()
    packed = gzip.compress(original)
    named_gz = tmp_path / "Stores.xml.gz"
    named_xml = tmp_path / "Stores.xml"
    named_gz.write_bytes(packed)
    named_xml.write_bytes(packed)
    for source in (named_gz, named_xml, packed, str(named_gz)):
        assert read_xml_bytes(source) == original
        assert child_text(load_xml(source), "ChainID") == CHAIN_CODES["RamiLevy"]


def test_zip_archive() -> None:
    original = fixture_file("Yohananof", "Stores").read_bytes()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("readme.txt", b"not xml")
        archive.writestr("Stores.xml", original)
    assert read_xml_bytes(buffer.getvalue()) == original


def test_decompression_is_bounded() -> None:
    # A zip-in-gzip bomb: 8 MiB of zeros inside a zip inside a gzip, a few KB on the wire.
    payload = b"<Root>" + b"\0" * (8 * 1024 * 1024)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("PriceFull.xml", payload)
    bomb = gzip.compress(buffer.getvalue())
    assert len(bomb) < 64 * 1024
    with pytest.raises(ValueError, match="exceeds"):
        read_xml_bytes(bomb, max_bytes=1024 * 1024)
    # Plain gzip over the cap is stopped while inflating as well.
    with pytest.raises(ValueError, match="exceeds"):
        read_xml_bytes(gzip.compress(payload), max_bytes=1024 * 1024)
    # Within the cap the same layers still decode.
    assert read_xml_bytes(bomb, max_bytes=len(payload)) == payload
    # Multi-member gzip (concatenated streams) decodes in full.
    original = fixture_file("RamiLevy", "Stores").read_bytes()
    half = len(original) // 2
    assert read_xml_bytes(gzip.compress(original[:half]) + gzip.compress(original[half:])) == (
        original
    )


def test_empty_content_rejected() -> None:
    with pytest.raises(ValueError):
        load_xml(b"   ")
    with pytest.raises(ValueError):
        load_xml(gzip.compress(b""))


def test_lying_declaration_falls_back_to_bom_sniffing() -> None:
    data = '<?xml version="1.0" encoding="UTF-16"?><Root><ChainName>שופרסל</ChainName></Root>'
    root = load_xml(data.encode("utf-8"))
    assert child_text(root, "ChainName") == "שופרסל"


def test_decode_xml_bytes_variants() -> None:
    assert decode_xml_bytes(b"\xef\xbb\xbf<?xml version='1.0'?><a/>") == "<a/>"
    assert decode_xml_bytes("<a>ש</a>".encode("utf-16")) == "<a>ש</a>"
    assert decode_xml_bytes("<a/>".encode("utf-16-le")) == "<a/>"
    assert decode_xml_bytes("<a>ש</a>".encode("cp1255")) == "<a>ש</a>"


def test_malformed_xml_raises_and_recover_mode() -> None:
    with pytest.raises(etree.XMLSyntaxError):
        load_xml(b"<Root><A>1</A>")
    root = load_xml(b"<Root><A>1</A>", recover=True)
    assert child_text(root, "a") == "1"


def test_external_entities_are_not_resolved(tmp_path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET", encoding="utf-8")
    doc = (
        f'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "{secret.as_uri()}">]>'
        "<r><v>&x;</v></r>"
    ).encode()
    root = load_xml(doc)
    assert "TOPSECRET" not in etree.tostring(root, encoding="unicode")


# --------------------------------------------------------------------------------------
# Text and element helpers
# --------------------------------------------------------------------------------------


def test_clean_text() -> None:
    assert clean_text(None) is None
    assert clean_text("   ") is None
    assert clean_text("\u200e") is None
    assert clean_text("1\u200e קילוגרם") == "1 קילוגרם"
    assert clean_text("  שופרסל\u00a0  דיל \r\n") == "שופרסל דיל"
    assert clean_text("007") == "007"


def test_zip_code_any_case_in_all_stores_files() -> None:
    for chain in CHAINS:
        root = load_xml(fixture_file(chain, "Stores"))
        stores = list(iter_named(root, "Store"))
        zips = [child_text(s, "ZIPCode") for s in stores]
        assert zips == [child_text(s, "zipcode") for s in stores]
        assert any(zips), chain


def test_sub_chain_id_any_case() -> None:
    victory = load_xml(fixture_file("VictoryNewSource", "Stores"))  # SubChainId
    rami = load_xml(fixture_file("RamiLevy", "Stores"))  # SubChainID
    for root in (victory, rami):
        sub_chain = next(iter_named(root, "SubChain"))
        assert child_text(sub_chain, "SubChainID") == "001"


def test_children_child_skip_comments_and_match_case() -> None:
    root = etree.fromstring(b"<R><!-- c --><?pi x?><a>1</a><A>2</A><b><c>3</c></b></R>")
    assert [e.text for e in children(root, "A")] == ["1", "2"]
    assert len(children(root)) == 3
    assert child(root, "B") is not None
    assert child(root, "missing") is None
    assert child_text(root, "missing") is None
    assert path_text(root, "B/C") == "3"
    assert find_path(root, "b/x") is None
    assert find_path(root, "x/y") is None


def test_record_fields_and_first_value_on_price_item() -> None:
    fields = _price_items("RamiLevy")[0]
    assert set(fields) >= {"itemcode", "itemtype", "itemprice", "unitqty", "quantity"}
    assert first_value(fields, "ItemCode") == fields["itemcode"]
    assert first_value(fields, "Nope", "ItemType") == "1"


def test_record_fields_skips_containers_and_keeps_first() -> None:
    root = etree.fromstring(b"<P><Id>1</Id><Id>2</Id><Clubs><ClubId>5</ClubId></Clubs></P>")
    assert record_fields(root) == {"id": "1"}


def test_yohananof_legacy_promo_layout_paths() -> None:
    path = FIXTURES_DIR / "Yohananof" / "PromoFull0000000000000-00-1-202411010501.xml"
    root = load_xml(path)
    promos = list(iter_named(root, "Promotion"))
    clubs = {path_text(p, "Clubs/ClubId") for p in promos}
    assert {"0", "5"} <= clubs
    first = promos[0]
    assert first_value(record_fields(first), "PromotionID") is not None
    items = children(find_path(first, "PromotionItems"), "Item")
    assert items and child_text(items[0], "ItemCode")


# --------------------------------------------------------------------------------------
# Codes, headers, file names
# --------------------------------------------------------------------------------------


def test_normalize_code() -> None:
    assert normalize_code("36") == "036"
    assert normalize_code(" 036 ") == "036"
    assert normalize_code("0036") == "036"
    assert normalize_code(1) == "001"
    assert normalize_code("756") == "756"
    assert normalize_code("1000") == "1000"
    assert normalize_code("0") == "000"
    assert normalize_code("") is None
    assert normalize_code(None) is None
    assert normalize_code("A12") == "A12"


def test_normalize_chain_code() -> None:
    assert normalize_chain_code(" 7290027600007 ") == "7290027600007"
    assert normalize_chain_code("0000000000000") is None
    assert normalize_chain_code("") is None


@pytest.mark.parametrize("chain", CHAINS)
def test_store_codes_unique_per_chain_and_cover_price_promo_headers(chain) -> None:
    """(chain_code, store_code) is the store key: unique across sub-chains, and every
    price/promo header store exists in the chain's Stores file."""
    root = load_xml(fixture_file(chain, "Stores"))
    codes = [normalize_code(child_text(s, "StoreID")) for s in iter_named(root, "Store")]
    assert len(codes) == len(set(codes))
    for prefix in ("PriceFull", "PromoFull"):
        for path in fixture_files(chain, prefix):
            assert read_header(load_xml(path)).store_code in set(codes), path.name


def test_shufersal_store_codes_join_after_normalisation() -> None:
    stores = load_xml(fixture_file("Shufersal", "Stores"))
    raw_ids = {child_text(s, "StoreID") for s in iter_named(stores, "Store")}
    assert "36" in raw_ids and "036" not in raw_ids
    price_header = read_header(load_xml(fixture_file("Shufersal", "PriceFull")))
    assert price_header.store_code == "036"
    assert price_header.store_code in {normalize_code(c) for c in raw_ids}


def test_all_store_codes_are_three_digits_after_normalisation() -> None:
    for chain in CHAINS:
        root = load_xml(fixture_file(chain, "Stores"))
        codes = [normalize_code(child_text(s, "StoreID")) for s in iter_named(root, "Store")]
        assert codes and all(c and len(c) == 3 and c.isdigit() for c in codes), chain


@pytest.mark.parametrize("chain", CHAINS)
def test_read_header_price_and_promo(chain) -> None:
    for prefix in ("PriceFull", "PromoFull"):
        for path in fixture_files(chain, prefix):
            header = read_header(load_xml(path))
            assert header.chain_code == CHAIN_CODES[chain]
            assert header.store_code and len(header.store_code) == 3
            assert header.sub_chain_code and len(header.sub_chain_code) == 3


def test_header_wins_over_misleading_yohananof_name() -> None:
    path = FIXTURES_DIR / "Yohananof" / "PromoFull0000000000000-00-1-202411010501.xml"
    header = read_header(load_xml(path))
    assert (header.chain_code, header.sub_chain_code, header.store_code) == (
        "7290803800003",
        "001",
        "033",
    )
    info = parse_file_name(path.name)
    assert info.chain_code is None
    assert info.store_code == "001"
    assert info.file_ts == datetime(2024, 11, 1, 5, 1, tzinfo=ISRAEL_TZ)


def test_detect_file_kind() -> None:
    cases = {
        "PriceFull7290027600007-001-036-20261129-030000.xml": FileKind.PRICE_FULL,
        "PromoFull7290027600007-001-117-20261129-030000.xml.gz": FileKind.PROMO_FULL,
        "Price7290875100001-009-202601121522": FileKind.PRICE,
        "Promo7290700100008-000-207-20250224-103225.gz": FileKind.PROMO,
        "Stores7290027600007-000-20261129-020.xml": FileKind.STORES,
        "StoresFull7290875100001-000-202502250510": FileKind.STORES,
        "pricefull7290058140886-001-001-20261129-001017.XML": FileKind.PRICE_FULL,
        r"C:\raw\SHUFERSAL\2026-11-29\PromoFull7290027600007-001-117.xml.gz": FileKind.PROMO_FULL,
        "readme.txt": None,
    }
    for name, kind in cases.items():
        assert detect_file_kind(name) is kind, name


def test_every_fixture_name_kind() -> None:
    for path in ALL_FIXTURES:
        kind = detect_file_kind(path.name)
        expected = {
            "Stores": FileKind.STORES,
            "PriceFull": FileKind.PRICE_FULL,
            "PromoFull": FileKind.PROMO_FULL,
        }
        assert kind is next(v for k, v in expected.items() if path.name.startswith(k))


def test_strip_file_extensions() -> None:
    assert strip_file_extensions("a/b/Price1-2.xml.gz") == "Price1-2"
    assert strip_file_extensions("Price1-2.GZ") == "Price1-2"
    assert strip_file_extensions("Price1-2") == "Price1-2"


@pytest.mark.parametrize(
    ("name", "kind", "chain", "sub", "store", "ts"),
    [
        (
            "PriceFull7290027600007-001-036-20261129-030000.xml",
            FileKind.PRICE_FULL,
            "7290027600007",
            "001",
            "036",
            (2026, 11, 29, 3, 0, 0),
        ),
        (
            "PriceFull7290058140886-001-001-20261129-001017.xml",
            FileKind.PRICE_FULL,
            "7290058140886",
            "001",
            "001",
            (2026, 11, 29, 0, 10, 17),
        ),
        (
            "Stores7290027600007-000-20261129-020.xml",
            FileKind.STORES,
            "7290027600007",
            None,
            None,
            (2026, 11, 29, 2, 0, 0),
        ),
        (
            "Stores7290696200003-000-20261129060100-060100.xml",
            FileKind.STORES,
            "7290696200003",
            None,
            None,
            (2026, 11, 29, 6, 1, 0),
        ),
        (
            "Stores7290058140886-000-20261127-050500.xml",
            FileKind.STORES,
            "7290058140886",
            None,
            None,
            (2026, 11, 27, 5, 5, 0),
        ),
        (
            "PromoFull0000000000000-00-1-202411010501.xml",
            FileKind.PROMO_FULL,
            None,
            "000",
            "001",
            (2024, 11, 1, 5, 1, 0),
        ),
        (
            "StoresFull7290875100001-000-202502250510",
            FileKind.STORES,
            "7290875100001",
            None,
            None,
            (2025, 2, 25, 5, 10, 0),
        ),
        (
            "Price7290875100001-009-202601121522",
            FileKind.PRICE,
            "7290875100001",
            None,
            "009",
            (2026, 1, 12, 15, 22, 0),
        ),
        (
            "Promo7290700100008-000-207-20250224-103225.gz",
            FileKind.PROMO,
            "7290700100008",
            "000",
            "207",
            (2025, 2, 24, 10, 32, 25),
        ),
        (
            "PromoFull7290803800003-000-001-20261129-004032.xml.gz",
            FileKind.PROMO_FULL,
            "7290803800003",
            "000",
            "001",
            (2026, 11, 29, 0, 40, 32),
        ),
    ],
)
def test_parse_file_name(name, kind, chain, sub, store, ts) -> None:
    info = parse_file_name(name)
    assert info.file_name == name
    assert info.kind is kind
    assert info.chain_code == chain
    assert info.sub_chain_code == sub
    assert info.store_code == store
    assert info.file_ts == datetime(*ts, tzinfo=ISRAEL_TZ)
    assert info.file_ts.utcoffset() is not None


def test_parse_file_name_without_date_or_chain() -> None:
    info = parse_file_name("PriceFull-weird.xml")
    assert info.kind is FileKind.PRICE_FULL
    assert info.chain_code is None and info.file_ts is None and info.store_code is None
    assert parse_file_name("PriceFull7290027600007-001-036-20261399-030000.xml").file_ts is None


def test_file_name_matches_header_for_fixtures() -> None:
    for chain in CHAINS:
        for prefix in ("PriceFull", "PromoFull"):
            for path in fixture_files(chain, prefix):
                info = parse_file_name(path.name)
                if info.chain_code is None:  # Yohananof legacy placeholder name
                    continue
                header = read_header(load_xml(path))
                assert info.chain_code == header.chain_code
                assert info.store_code == header.store_code
                assert info.sub_chain_code == header.sub_chain_code


# --------------------------------------------------------------------------------------
# product_key
# --------------------------------------------------------------------------------------


def test_product_key_global_and_internal() -> None:
    assert product_key("1", " 7290017023212 ", "7290027600007") == "7290017023212"
    assert product_key(1, "0012345", "x") == "0012345"
    assert product_key("0", "121", "7290661400001") == "int:7290661400001:121"
    assert product_key(0, "007", " 7290661400001 ") == "int:7290661400001:007"
    # Shufersal publishes 13-digit codes as ItemType 0: still chain-internal.
    assert product_key("0", "7290003444009", "7290027600007") == "int:7290027600007:7290003444009"


def test_product_key_rejects_invalid() -> None:
    with pytest.raises(ValueError):
        product_key("", "0000000000000", "7290027600007")  # Shufersal coupon rows
    with pytest.raises(ValueError):
        product_key("2", "123", "7290027600007")
    with pytest.raises(ValueError):
        product_key("1", "  ", "7290027600007")
    with pytest.raises(ValueError):
        product_key("0", "121", "0000000000000")
    with pytest.raises(ValueError):
        product_key(True, "121", "7290027600007")


def test_product_key_on_fixture_items_and_split() -> None:
    for chain in CHAINS:
        for fields in _price_items(chain):
            key = product_key(fields["itemtype"], fields["itemcode"], CHAIN_CODES[chain])
            owner, code = split_product_key(key)
            assert code == fields["itemcode"]
            internal = fields["itemtype"] == "0" or is_chain_plu(fields["itemcode"])
            assert owner == (CHAIN_CODES[chain] if internal else None)


def test_chain_own_code_block_is_an_internal_key() -> None:
    # Shufersal 7290000000138 is white cabbage, Rami Levy's is sweet potato: one code,
    # two products, so each chain keeps its own key.
    shufersal, rami = "7290027600007", "7290058140886"
    assert product_key("1", "7290000000138", shufersal) == f"int:{shufersal}:7290000000138"
    assert product_key("1", "7290000000138", rami) == f"int:{rami}:7290000000138"
    assert product_key(1, "7290000000091", rami) == f"int:{rami}:7290000000091"
    assert product_key("0", "7290000000411", shufersal) == f"int:{shufersal}:7290000000411"
    # Just outside the block: real brand barcodes (Tnuva milk, Katif cabbage).
    assert product_key("1", "7290000056845", shufersal) == "7290000056845"
    assert product_key("1", "7290000001043", shufersal) == "7290000001043"
    assert product_key("1", "729000000013", shufersal) == "729000000013"
    assert is_chain_plu("7290000000999") and is_chain_plu(" 7290000000000 ")
    assert not is_chain_plu("72900000001380") and not is_chain_plu(None)
    assert effective_item_type(1, "7290000000138") == 0
    assert effective_item_type(1, "7290000056845") == 1
    assert effective_item_type(0, "121") == 0


# --------------------------------------------------------------------------------------
# Scalars
# --------------------------------------------------------------------------------------


def test_to_decimal() -> None:
    assert to_decimal("12.50") == Decimal("12.50")
    assert str(to_decimal(" 11.9 ")) == "11.9"
    assert to_decimal(".5") == Decimal("0.5")
    assert to_decimal("-3") == Decimal("-3")
    assert to_decimal(7) == Decimal(7)
    assert to_decimal(Decimal("1.10")) == Decimal("1.10")
    assert to_decimal("") is None
    assert to_decimal("  ") is None
    assert to_decimal(None) is None
    for bad in ("NaN", "Infinity", "1e3", "1,234.50", "abc", "12.5.1"):
        with pytest.raises(ValueError):
            to_decimal(bad)
    with pytest.raises(ValueError):
        to_decimal(Decimal("NaN"))
    for bad_type in (1.5, True):
        with pytest.raises(TypeError):
            to_decimal(bad_type)


def test_to_decimal_on_every_fixture_price() -> None:
    for chain in CHAINS:
        for fields in _price_items(chain):
            price = to_decimal(fields["itemprice"])
            assert isinstance(price, Decimal) and price >= 0


def test_to_int_and_to_bool() -> None:
    assert to_int("03") == 3
    assert to_int("2.0") == 2
    assert to_int("") is None
    with pytest.raises(ValueError):
        to_int("4.4")
    with pytest.raises(TypeError):
        to_int(2.0)
    assert to_bool("1") is True
    assert to_bool("0") is False
    assert to_bool("TRUE") is True
    assert to_bool("") is None
    assert to_bool(0) is False
    with pytest.raises(ValueError):
        to_bool("2")


def test_quantize() -> None:
    assert quantize_price(Decimal("12.345")) == Decimal("12.35")
    assert str(quantize_price(Decimal("12.5"))) == "12.50"
    assert quantize_unit_price(Decimal("9.46969")) == Decimal("9.4697")


def test_parse_datetime_shapes() -> None:
    tz = ISRAEL_TZ
    assert parse_datetime("2026-11-29T03:00:00.000") == datetime(2026, 11, 29, 3, tzinfo=tz)
    assert parse_datetime("2026-11-29T03:00:00") == datetime(2026, 11, 29, 3, tzinfo=tz)
    assert parse_datetime("2026-11-29 02:01") == datetime(2026, 11, 29, 2, 1, tzinfo=tz)
    assert parse_datetime("2026-11-27", "05:05:00.450") == datetime(
        2026, 11, 27, 5, 5, 0, 450000, tzinfo=tz
    )
    assert parse_datetime("2026-11-29") == datetime(2026, 11, 29, tzinfo=tz)
    # A datetime that already has a time ignores the separate hour element.
    assert parse_datetime("2026-12-31T08:17:00.000", "23:59:00") == datetime(
        2026, 12, 31, 8, 17, tzinfo=tz
    )
    assert parse_datetime("") is None
    assert parse_datetime(None) is None
    for bad in ("29/11/2026", "2026-11-29T25:00:00", "2026-02-30"):
        with pytest.raises(ValueError):
            parse_datetime(bad)


def test_parse_datetime_on_fixture_fields() -> None:
    for chain in CHAINS:
        for fields in _price_items(chain):
            value = parse_datetime(fields["priceupdatetime"])
            assert value is not None and value.tzinfo is ISRAEL_TZ
        stores = load_xml(fixture_file(chain, "Stores"))
        updated = parse_datetime(
            child_text(stores, "LastUpdateDate"), child_text(stores, "LastUpdateTime")
        )
        assert updated is not None and updated.year >= 2026
        for promo_path in fixture_files(chain, "PromoFull"):
            for promo in iter_named(load_xml(promo_path), "Promotion"):
                f = record_fields(promo)
                start = parse_datetime(
                    first_value(f, "PromotionStartDateTime", "PromotionStartDate"),
                    first_value(f, "PromotionStartHour"),
                )
                end = parse_datetime(
                    first_value(f, "PromotionEndDateTime", "PromotionEndDate"),
                    first_value(f, "PromotionEndHour"),
                )
                assert start is not None and end is not None and start <= end


# --------------------------------------------------------------------------------------
# Units
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "unit"),
    [
        ("גרם", Unit.GRAM),
        ("100 גרם", Unit.GRAM),
        ("גרם 100", Unit.GRAM),
        ("קילוגרם ", Unit.KILOGRAM),
        ("1קילוגרם", Unit.KILOGRAM),
        ("1\u200e קילוגרם", Unit.KILOGRAM),
        ("קילוגרמים", Unit.KILOGRAM),
        ("100 קילוגרם", Unit.KILOGRAM),
        ('ק"ג', Unit.KILOGRAM),
        ("ק״ג", Unit.KILOGRAM),
        ("מיליליטר", Unit.MILLILITER),
        ("100 מיליליטר", Unit.MILLILITER),
        ('מ"ל', Unit.MILLILITER),
        ("ליטר", Unit.LITER),
        ("1ליטר", Unit.LITER),
        ("ליטר 1  ", Unit.LITER),
        ("יחידות", Unit.UNIT),
        ("2   יחידות", Unit.UNIT),
        ("יחידה", Unit.UNIT),
        ("מטרים", Unit.METER),
        ("100 מטרים", Unit.METER),
        ('100 ס"מ', Unit.CENTIMETER),
        ("לא ידוע", None),
        ("1", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_unit_word(raw, unit) -> None:
    assert parse_unit_word(raw) is unit


def test_every_fixture_unit_value_is_recognised() -> None:
    unknown_ok = {None, "לא ידוע", "1"}
    for chain in CHAINS:
        for fields in _price_items(chain):
            for name in ("unitqty", "unitofmeasure"):
                value = fields.get(name)
                if parse_unit_word(value) is None:
                    assert clean_text(value) in unknown_ok, (chain, name, value)


def test_resolve_unit() -> None:
    info = resolve_unit("200.00", "גרם", "100 גרם")
    assert (info.unit, info.base_unit, info.base_quantity) == (
        Unit.GRAM,
        Unit.KILOGRAM,
        Decimal("0.20000"),
    )
    assert info.label_he == "גרם"
    # UnitQty unknown: the unit word comes from UnitOfMeasure (Rami Levy Schweppes 4 x 330 ml).
    info = resolve_unit("1.32", "לא ידוע", "ליטר")
    assert (info.unit, info.base_quantity) == (Unit.LITER, Decimal("1.32"))
    # The 100 in "100 קילוגרם" is the reference amount, never part of Quantity.
    assert resolve_unit("1.00", "לא ידוע", "100 קילוגרם").base_quantity == Decimal("1.00")
    assert resolve_unit("1", "יחידות", "יחידות").base_unit is None
    assert resolve_unit("", "", "100 גרם").base_quantity is None
    assert resolve_unit("0.00", "לא ידוע", "לא ידוע").unit is None
    assert resolve_unit(Decimal("0"), "גרם", "100 גרם").base_quantity is None
    assert resolve_unit("1.00", "לא ידוע", "לא ידוע").label_he is None


@pytest.mark.parametrize(
    ("price", "quantity", "unit_qty", "unit_of_measure", "expected"),
    [
        ("15.10", "200.00", "גרם", "100 גרם", "75.5000"),  # Rami Levy almonds
        ("12.50", "1.32", "לא ידוע", "ליטר", "9.4697"),  # Rami Levy Schweppes
        ("5.90", "200.00", "מיליליטר", "100 מיליליטר", "29.5000"),
        ("118.00", "1.00", "קילוגרם", "קילוגרם ", "118.0000"),  # weighted
        ("12.90", "1.00", "לא ידוע", "100 קילוגרם", "12.9000"),  # Rami Levy 1 kg bag
        ("22.90", "1.50", "קילוגרמים", "100 קילוגרם", "15.2667"),  # Carrefour
        ("48", "1000", "גרם", "גרם 100", "48.0000"),  # Victory weighted in grams
        ("7.9", "1", "קילוגרם", "1\u200e קילוגרם", "7.9000"),  # Mahsani with LRM
        ("11.90", "1.00", "ליטר", "1ליטר", "11.9000"),  # Shufersal
        ("10.20", "1.00", "יחידות", "יחידות  ", None),
        ("25.50", "129.96", "מטרים", "מטרים   ", None),
        ("8.00", "7.00", "לא ידוע", '100 ס"מ', None),
        ("4.90", "0.00", "לא ידוע", "לא ידוע", None),
        ("15.6", "", "", "", None),
        ("6.9", "", "", "100 גרם", None),
    ],
)
def test_unit_price_real_values(price, quantity, unit_qty, unit_of_measure, expected) -> None:
    result = unit_price(Decimal(price), quantity, unit_qty, unit_of_measure)
    assert result == (Decimal(expected) if expected else None)
    if result is not None:
        assert result.as_tuple().exponent == -4


def test_unit_price_none_price_and_overflow() -> None:
    assert unit_price(None, "100", "גרם", "100 גרם") is None
    assert unit_price(Decimal("99999"), "0.001", "גרם", "100 גרם") is None


@pytest.mark.parametrize(
    ("price", "quantity", "unit_qty", "unit_of_measure", "weighted", "ump", "expected"),
    [
        # Victory 009 "נייר טואלט קלינקס לבן": placeholder 1 kg, chain says 0.14.
        ("36.9", "1", "קילוגרם", "1 קילוגרם", False, "0.14", None),
        # Mahsani 001 "עוגיות מיני קוקיס בטעם חמאה": 19.90 "per kg" vs the chain's 3.32.
        ("19.9", "1", "קילוגרם", "1 קילוגרם", False, "3.32", None),
        # Agreeing chain price keeps the value (Shufersal 1 l, Rami Levy 1 kg bag whose
        # "100 קילוגרם" reference cannot be normalised).
        ("11.90", "1.00", "ליטר", "1ליטר", False, "11.90", "11.9000"),
        ("12.90", "1.00", "לא ידוע", "100 קילוגרם", False, "12.90", "12.9000"),
        # Weighted rows are never second-guessed (Victory cheese per 100 g).
        ("48", "1000", "גרם", "גרם 100", True, "4.8", "48.0000"),
        ("118.00", "1.00", "קילוגרם", "קילוגרם ", True, "1.00", "118.0000"),
        # Victory "חלב 3% מהדרין בקבוק": Quantity 1 מיליליטר -> 7,200 per liter.
        ("7.2", "1", "מיליליטר", "מיליליטר 100", False, "720", None),
        # Carrefour "לחם אחיד פרוס מאפיית": 900.00 ליטר -> 0.0112 per liter.
        ("10.05", "900.00", "ליטר", "ליטר 1", False, "0.01", None),
        # Victory "חלב 3% בד"צ 1.5 ליטר": 1500 ליטר.
        ("11.03", "1500", "ליטר", "ליטר 1", False, "0.01", None),
        # 2 g and 50 kg are still shown.
        ("3.90", "2", "גרם", "100 גרם", False, None, "1950.0000"),
        ("99.90", "50", "קילוגרם", "1 קילוגרם", False, None, "1.9980"),
    ],
)
def test_unit_price_rejects_implausible_source_data(
    price, quantity, unit_qty, unit_of_measure, weighted, ump, expected
) -> None:
    result = unit_price(
        Decimal(price),
        quantity,
        unit_qty,
        unit_of_measure,
        is_weighted=weighted,
        unit_of_measure_price=Decimal(ump) if ump else None,
    )
    assert result == (Decimal(expected) if expected else None)


def test_chain_price_per_base() -> None:
    assert chain_price_per_base(Decimal("4.8"), "גרם 100") == Decimal("48.0")
    assert chain_price_per_base(Decimal("2.95"), "100 גרם") == Decimal("29.50")
    assert chain_price_per_base(Decimal("11.90"), "1ליטר") == Decimal("11.90")
    assert chain_price_per_base(Decimal("7.9"), "1‎ קילוגרם") == Decimal("7.9")
    assert chain_price_per_base(Decimal("12.90"), "100 קילוגרם") is None
    assert chain_price_per_base(Decimal("1.00"), "יחידות") is None
    assert chain_price_per_base(None, "100 גרם") is None
    assert chain_price_per_base(Decimal(0), "100 גרם") is None


@pytest.mark.parametrize("chain", ["RamiLevy", "Shufersal", "YaynotBitanAndCarrefour", "Yohananof"])
def test_gram_unit_price_matches_chain_per_100g(chain) -> None:
    """For grams the chain's own UnitOfMeasurePrice (per 100 g) agrees with ours."""
    checked = 0
    for f in _price_items(chain):
        measure = f.get("unitofmeasure") or ""
        if f.get("unitqty") != "גרם" or measure.replace("גרם", "").strip() != "100":
            continue
        ours = unit_price(
            to_decimal(f["itemprice"]), f["quantity"], f["unitqty"], f["unitofmeasure"]
        )
        theirs = to_decimal(f["unitofmeasureprice"]) * 10
        assert ours is not None
        assert abs(ours - theirs) <= Decimal("0.06"), (f["itemname"], ours, theirs)
        checked += 1
    assert checked >= 5


# --------------------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------------------


def _price_rec(**overrides) -> PriceRec:
    values = dict(
        chain_code="7290058140886",
        store_code="001",
        barcode="7290000000001",
        item_type=1,
        item_code="7290000000001",
        name="רביעיית פחיות שוופס",
        manufacturer=None,
        raw_unit_qty="לא ידוע",
        raw_unit_of_measure="ליטר",
        quantity=Decimal("1.32"),
        unit_type="ליטר",
        is_weighted=False,
        price=Decimal("12.50"),
        unit_price=Decimal("9.4697"),
        unit_price_unit=Unit.LITER,
        price_updated_at=datetime(2026, 11, 29, tzinfo=ISRAEL_TZ),
    )
    values.update(overrides)
    return PriceRec(**values)


def test_records_are_frozen_kw_only_and_documented() -> None:
    rec = _price_rec()
    with pytest.raises(dataclasses.FrozenInstanceError):
        rec.price = Decimal("1")  # type: ignore[misc]
    with pytest.raises(TypeError):
        ChainRec("7290027600007", "שופרסל")  # type: ignore[misc]
    for cls in (ChainRec, StoreRec, ProductRec, PriceRec, PromoRec):
        assert dataclasses.is_dataclass(cls)
        assert cls.__dataclass_params__.frozen


def test_price_rec_rejects_float_and_builds_product() -> None:
    with pytest.raises(TypeError):
        _price_rec(price=12.5)
    with pytest.raises(TypeError):
        _price_rec(unit_price=9.47)
    product = _price_rec().product()
    assert product == ProductRec(
        barcode="7290000000001",
        item_type=1,
        item_code="7290000000001",
        chain_code=None,
        name="רביעיית פחיות שוופס",
        manufacturer=None,
        unit_qty=Decimal("1.32"),
        unit_type="ליטר",
        is_weighted=False,
    )
    internal = _price_rec(barcode="int:7290058140886:121", item_type=0, item_code="121").product()
    assert internal.chain_code == "7290058140886"


def test_store_rec_channel_and_defaults() -> None:
    store = StoreRec(
        chain_code="7290027600007",
        sub_chain_code="001",
        sub_chain_name="שופרסל דיל",
        store_code="036",
        name="שופרסל דיל",
        address="הרצל 1",
        city_raw="3000",
        zip_code=None,
        store_type="1",
    )
    assert store.channel == "store"
    with pytest.raises(ValueError):
        dataclasses.replace(store, channel="web")
    assert dataclasses.replace(store, channel="online").channel == "online"


def test_promo_rec_validation() -> None:
    base = dict(
        chain_code="7290027600007",
        store_code="117",
        promo_code="123",
        description="2 ב-24",
        starts_at=None,
        ends_at=None,
        min_qty=Decimal("2"),
        max_qty=None,
        discounted_price_per_unit=Decimal("12.00"),
        discount_rate=None,
        reward_type=1,
        club_only=False,
        is_gift=False,
        barcodes=("7290000000001",),
    )
    promo = PromoRec(**base)
    assert promo.updated_at is None and promo.raw_club_id is None
    with pytest.raises(TypeError):
        PromoRec(**{**base, "barcodes": ["7290000000001"]})
    with pytest.raises(TypeError):
        PromoRec(**{**base, "min_qty": 2.0})


def test_unit_labels_cover_every_unit() -> None:
    assert set(UNIT_LABELS_HE) == set(Unit)
