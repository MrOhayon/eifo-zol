"""Tests for catalog/extract.py against tiny fixtures trimmed from real PriceFull files
(2026-11-29: Shufersal, Rami Levy, Yohananof, Victory, Mahsani Ashuk, Carrefour)."""

import gzip
import io
import json
import shutil
import zipfile
from collections import Counter
from pathlib import Path

import pytest

import extract

SHUFERSAL = "7290027600007"
RAMI_LEVY = "7290058140886"
YOHANANOF = "7290803800003"
VICTORY = "7290696200003"
MAHSANI = "7290661400001"
CARREFOUR = "7290055700007"
OATLY = "7394376621451"  # Shufersal, Rami Levy (name cut at 20), Victory, Mahsani
JUICE = "7290016682342"  # all six chains


@pytest.fixture(scope="module")
def result(fixtures_dir):
    ex = extract.Extractor()
    files = extract.discover(fixtures_dir)
    for f in files:
        ex.add_file(f.path)
    records = {r["key"]: r for r in ex.records()}
    return ex, files, records


# --- files ---------------------------------------------------------------------------


def test_discover_reads_only_pricefull(result):
    _, files, _ = result
    names = [f.path.name for f in files]
    assert len(names) == 6
    assert all("PriceFull" in n for n in names)
    assert not any(n.startswith("PromoFull") for n in names)


def test_every_chain_format_parses(result):
    ex, _, _ = result
    assert ex.errors == []
    assert set(ex.chains) == {SHUFERSAL, RAMI_LEVY, YOHANANOF, VICTORY, MAHSANI, CARREFOUR}
    items = {chain: s.items for chain, s in ex.chains.items()}
    assert items == {SHUFERSAL: 4, RAMI_LEVY: 4, YOHANANOF: 3, VICTORY: 6, MAHSANI: 5, CARREFOUR: 3}
    for stats in ex.chains.values():
        assert stats.files == 1


def test_gzip_bom_and_plain_utf8(fixtures_dir):
    gz = next(fixtures_dir.glob("RamiLevy/*.gz"))
    assert gz.read_bytes()[:2] == b"\x1f\x8b"
    assert extract.read_bytes(gz).startswith(b"\xef\xbb\xbf<")  # gzip of a UTF-8 BOM file
    plain = next(fixtures_dir.glob("VictoryNewSource/PriceFull*.xml"))
    assert not plain.read_bytes().startswith(b"\xef\xbb\xbf")
    root = extract.parse_root(extract.read_bytes(plain))
    assert extract.fields(root)["chainid"] == VICTORY


def test_zip_input(tmp_path, fixtures_dir):
    src = next(fixtures_dir.glob("Shufersal/PriceFull*.xml"))
    target = tmp_path / ("PriceFull" + SHUFERSAL + "-001-036-20261129-030000.zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("inner.xml", src.read_bytes())
    target.write_bytes(buf.getvalue())
    ex = extract.Extractor()
    ex.add_file(target)
    assert ex.chains[SHUFERSAL].items == 4


def test_cp1255_without_declaration(tmp_path):
    xml = (
        "<Root><ChainID>7290000000001</ChainID><StoreID>1</StoreID><Items><Item>"
        "<ItemCode>7290000000123</ItemCode><ItemType>1</ItemType><ItemName>חלב טרי 3%</ItemName>"
        "<ManufactureName>תנובה</ManufactureName><ItemPrice>6.5</ItemPrice></Item></Items></Root>"
    )
    path = tmp_path / "PriceFull7290000000001-001-001-20261129-000000.xml"
    path.write_bytes(xml.encode("cp1255"))
    ex = extract.Extractor()
    ex.add_file(path)
    (record,) = list(ex.records())
    assert record["name"] == "חלב טרי 3%"
    assert record["brand"] == "תנובה"


def test_newest_file_per_store_wins(tmp_path, fixtures_dir):
    src = next(fixtures_dir.glob("VictoryNewSource/PriceFull*.xml"))
    older = tmp_path / "a" / "PriceFull7290696200003-001-009-20261128-080546.xml"
    newer = tmp_path / "b" / "PriceFull7290696200003-001-009-20261129-080546.xml"
    other_store = tmp_path / "a" / "PriceFull7290696200003-001-010-20261127-080546.xml"
    for p in (older, newer, other_store):
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, p)
    picked = sorted(f.path.name for f in extract.discover(tmp_path))
    assert picked == sorted([newer.name, other_store.name])


# --- products --------------------------------------------------------------------------


def test_global_barcode_merged_across_chains(result):
    _, _, records = result
    juice = records[JUICE]
    assert juice["barcode"] == JUICE
    assert juice["popularity"] == 6
    assert set(juice["chains"]) == {SHUFERSAL, RAMI_LEVY, YOHANANOF, VICTORY, MAHSANI, CARREFOUR}
    oatly = records[OATLY]
    assert oatly["popularity"] == 4
    assert set(oatly["chains"]) == {SHUFERSAL, RAMI_LEVY, VICTORY, MAHSANI}


def test_truncated_name_loses_to_full_name(result):
    _, _, records = result
    oatly = records[OATLY]
    assert "אוטלי משקה שיבולת שו" in oatly["names"]  # Rami Levy's 20-character cut
    assert oatly["name"] == "אוטלי משקה שיבולת שועל להקצפה"
    assert oatly["truncated"] is False
    assert (oatly["qty"], oatly["unit"]) == (1, "l")


def test_internal_codes_never_merge_across_chains(result):
    _, _, records = result
    victory = records[f"int:{VICTORY}:554921"]
    mahsani = records[f"int:{MAHSANI}:554921"]
    assert victory["barcode"] is None and mahsani["barcode"] is None
    assert victory["popularity"] == mahsani["popularity"] == 1
    assert victory["name"] == "ריקוטה מעדנייה גד"
    assert mahsani["name"] == "ריקוטה גד 5% מעדנייה"  # Mahsani "ריקוטה }גד  5%  מעדנייה"
    assert mahsani["weighted"] is True and mahsani["unit"] == "kg"


def test_vouchers_fees_and_donations_are_skipped(result):
    ex, _, records = result
    assert f"int:{VICTORY}:196" not in records  # "גודי פטור מעמ" at 0.01
    assert ex.chains[VICTORY].skipped["placeholder price"] == 1
    names = " | ".join(r["name"] for r in records.values())
    for word in ("משלוח", "עמלת", "תרומה"):
        assert word not in names
    assert ex.chains[MAHSANI].skipped["non-product"] == 2
    assert ex.chains[YOHANANOF].skipped["non-product"] == 1


def test_record_shape(result):
    _, _, records = result
    keys = {"key", "barcode", "name", "brand", "qty", "unit", "weighted", "truncated", "chains", "popularity", "stores", "names"}
    for record in records.values():
        assert set(record) == keys
        assert record["name"] and record["popularity"] == len(record["chains"])
        assert record["unit"] in {None, "g", "kg", "ml", "l", "unit"}


def test_cli_writes_sorted_utf8_jsonl(tmp_path, fixtures_dir):
    out = tmp_path / "out" / "products.jsonl"
    report_path = tmp_path / "report.json"
    assert extract.main(["--in-dir", str(fixtures_dir), "--out", str(out), "--json-report", str(report_path)]) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert "\\u05" not in lines[0]  # Hebrew is written as UTF-8, not escaped
    popularity = [r["popularity"] for r in records]
    assert popularity == sorted(popularity, reverse=True)
    assert records[0]["key"] == JUICE
    assert len({r["key"] for r in records}) == len(records)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["products"] == len(records)
    assert report["chains"][VICTORY]["files"] == 1


def test_empty_input_dir_returns_error_code(tmp_path):
    assert extract.main(["--in-dir", str(tmp_path), "--out", str(tmp_path / "p.jsonl")]) == 1


# --- helpers ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("*מבצע* קרם קוקוס ווק", "קרם קוקוס ווק"),
        ("סלמי סרוולד{יחיעם}", "סלמי סרוולד יחיעם"),
        ("לשון  בקר חלק בדצ  טרי**", "לשון בקר חלק בדצ טרי"),
        (".ארטישוק", "ארטישוק"),
        ("צ&#039;יפס בטטה", "צ'יפס בטטה"),
        ("בולגרית 250 גר`", "בולגרית 250 גר'"),
        ("12345", None),
        ("  ", None),
    ],
)
def test_clean_name(raw, expected):
    assert extract.clean_name(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ('תנובה בע"מ', "תנובה"),
        ("יפאורה תבורי בעמ", "יפאורה תבורי"),
        ('סאסאטק אגש"ח בע"מ', "סאסאטק"),
        ("לא ידוע", None),
        ("Unknown", None),
        ("משתנה", None),
        ("---", None),
        (",", None),
        ("", None),
        ('יוניליוור ישראל טיפוח אישי וביתי בע"מ, ח.פ. 510516', "יוניליוור ישראל טיפוח אישי וביתי"),
        ("יוניליוור שפע ישראל בע\"מ. רח' התעשייה 12, ערד", "יוניליוור שפע ישראל"),
        ('יוניליוור ישראל מזון בע"מ דרך השוקולד 1, צפת 13404', "יוניליוור ישראל מזון"),
        ("היצרן: קוליוס אס. איי, גריק דיירי", "קוליוס אס. איי"),
        ("מיוצר ע\"י גלידת שטראוס בע\"מ, רח' החרושת 1, עכו, יש", "גלידת שטראוס"),
        ("מוצרי עוף טוב (2001", "מוצרי עוף טוב"),
        ("טיב טירת צבי 2000", "טיב טירת צבי"),
        ("יקב טפרברג 1870", "יקב טפרברג 1870"),
        ("תנובה, מחלבת אלון תבור", "תנובה"),
        ("יבוא ושיווק: הנמל אריזות ושיווק", "הנמל אריזות ושיווק"),
        ("דרך השוקולד 1, צפת 1340401, ישראל", None),
        ("דרך לחיות ד.י", "דרך לחיות ד.י"),
        ("שיוך למחסן 17", None),
        ("קוד יצרן JG", None),
        ("מיוצר בגרמניה", None),
        ("12345", None),
    ],
)
def test_clean_brand(raw, expected):
    assert extract.clean_brand(raw) == expected


@pytest.mark.parametrize(
    "unit_qty, unit_of_measure, expected",
    [
        ("גרם", "100 גרם", "g"),
        ("קילוגרם", "1 קילוגרם", "kg"),
        ("קילוגרם", "קילוגרם 1", "kg"),
        ("ליטר", "1ליטר", "l"),
        ("לא ידוע", "ליטר", "l"),
        ("מיליליטר", "100 מיליליטר", "ml"),
        ("יחידה", None, "unit"),
        (None, None, None),
    ],
)
def test_parse_unit(unit_qty, unit_of_measure, expected):
    assert extract.parse_unit(unit_qty, unit_of_measure) == expected


def test_choose_name_prefers_full_form_over_its_prefix():
    names = Counter({"חלב תנובה קרטון דל ל": 3, "חלב תנובה קרטון דל לקטוז 1%": 1, "חלב דל לקטוז": 1})
    assert extract.choose_name(names) == "חלב תנובה קרטון דל לקטוז 1%"


def test_finish_name_repairs_cut_names():
    assert extract.finish_name("אוראו וניל 176 גרם ב", True) == ("אוראו וניל 176 גרם", True)
    assert extract.finish_name("אוראו וניל 176 גרם ב", False) == ("אוראו וניל 176 גרם ב", False)
    descriptions = Counter({"שלווה חיטה מלאה תפוח 140 גרם": 1})
    assert extract.finish_name("שלווה חיטה מלאה תפוח", True, descriptions) == ("שלווה חיטה מלאה תפוח 140 גרם", False)


def test_fixtures_stay_small(fixtures_dir):
    total = sum(p.stat().st_size for p in Path(fixtures_dir).rglob("*") if p.is_file())
    assert total < 50 * 1024
