"""Tests for scraper.parsers.stores against the real Stores files of all six chains."""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from scraper.parsers.common import StoreRec
from scraper.parsers.prices import parse_prices
from scraper.parsers.stores import (
    CityResolver,
    StoresFile,
    is_web_address,
    parse_stores,
    store_channel,
)
from scraper.tests.conftest import CHAINS, REPO_ROOT, fixture_file, fixture_files

SAMPLES_DIR = REPO_ROOT / "data" / "samples"
CITIES_CSV = REPO_ROOT / "backend" / "app" / "data" / "cities.csv"
ALIASES_CSV = REPO_ROOT / "backend" / "app" / "data" / "city_aliases.csv"

# Counted from the 2026-11-29 Stores files (docs/data-notes.md section 3).
EXPECTED = {
    "Shufersal": dict(chain="7290027600007", name="שופרסל", count=418, online={"413"}),
    "RamiLevy": dict(chain="7290058140886", name="רמי לוי שיווק השקמה", count=99, online={"039"}),
    "YaynotBitanAndCarrefour": dict(
        chain="7290055700007", name="קרפור", count=147, online={"471", "472", "473"}
    ),
    "VictoryNewSource": dict(chain="7290696200003", name="ויקטורי", count=70, online={"097"}),
    "Yohananof": dict(chain="7290803800003", name="מ. יוחננוף ובניו", count=51, online={"150"}),
    "MahsaniAShukNewSource": dict(
        chain="7290661400001", name="מחסני השוק", count=72, online={"096", "097"}
    ),
}


@pytest.fixture(scope="module")
def parsed() -> dict[str, StoresFile]:
    return {chain: parse_stores(fixture_file(chain, "Stores")) for chain in CHAINS}


def _by_code(stores_file: StoresFile) -> dict[str, StoreRec]:
    return {s.store_code: s for s in stores_file.stores}


def test_every_chain_has_an_expectation() -> None:
    assert set(EXPECTED) == set(CHAINS)


@pytest.mark.parametrize("chain", CHAINS)
def test_chain_header_and_counts(parsed: dict[str, StoresFile], chain: str) -> None:
    exp = EXPECTED[chain]
    sf = parsed[chain]
    assert sf.chain.chain_code == exp["chain"]
    assert sf.chain.name == exp["name"]
    assert sf.chain.slug is None
    assert len(sf.stores) == exp["count"]
    assert sf.duplicate_store_codes == ()
    assert sf.skipped == ()
    assert sf.last_update is not None and sf.last_update.tzinfo is not None


@pytest.mark.parametrize("chain", CHAINS)
def test_online_stores_exactly(parsed: dict[str, StoresFile], chain: str) -> None:
    online = {s.store_code for s in parsed[chain].stores if s.channel == "online"}
    assert online == EXPECTED[chain]["online"]
    assert {s.channel for s in parsed[chain].stores} <= {"store", "online"}


@pytest.mark.parametrize("chain", CHAINS)
def test_codes_are_normalised_and_unique(parsed: dict[str, StoresFile], chain: str) -> None:
    stores = parsed[chain].stores
    codes = [s.store_code for s in stores]
    assert len(codes) == len(set(codes))
    for s in stores:
        assert s.chain_code == EXPECTED[chain]["chain"]
        assert s.store_code.isdigit() and len(s.store_code) >= 3
        assert s.sub_chain_code is not None and len(s.sub_chain_code) >= 3
        assert s.zip_code is None or int(s.zip_code) != 0


def test_shufersal_unpadded_codes_are_padded(parsed: dict[str, StoresFile]) -> None:
    # The Stores file writes StoreID 36 / SubChainID 1; PriceFull uses 036 / 001.
    store = _by_code(parsed["Shufersal"])["036"]
    assert store.sub_chain_code == "001"
    assert store.sub_chain_name == "שופרסל שלי"
    assert store.city_raw == "6900"
    assert store.zip_code == "4420131"
    sub_chains = {s.sub_chain_code for s in parsed["Shufersal"].stores}
    assert {"001", "002", "005", "015", "036"} <= sub_chains
    online = _by_code(parsed["Shufersal"])["413"]
    assert online.address == "WWW.SHUFERSAL.CO.IL"
    assert online.zip_code is None  # published as 0000000


def test_shufersal_stores_file_is_chain_rooted_utf8_bom() -> None:
    raw = fixture_file("Shufersal", "Stores").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf<?xml")
    assert b"<Chain>" in raw[:200]


@pytest.mark.parametrize("chain", ["RamiLevy", "YaynotBitanAndCarrefour", "Yohananof"])
def test_utf16_stores_files_parse(parsed: dict[str, StoresFile], chain: str) -> None:
    assert fixture_file(chain, "Stores").read_bytes().startswith(b"\xff\xfe")
    assert all(s.name for s in parsed[chain].stores)


def test_mahsani_duplicate_sub_chain_elements(parsed: dict[str, StoresFile]) -> None:
    # Two <SubChain> elements share SubChainId 003: one named, one with an empty name.
    stores = parsed["MahsaniAShukNewSource"].stores
    named = [s for s in stores if s.sub_chain_code == "003" and s.sub_chain_name]
    unnamed = [s for s in stores if s.sub_chain_code == "003" and s.sub_chain_name is None]
    assert len(named) == 28
    assert {s.sub_chain_name for s in named} == {"מחסני השוק בשבילך"}
    assert len(unnamed) == 2


def test_mahsani_type2_with_street_address_stays_store(parsed: dict[str, StoresFile]) -> None:
    by_code = _by_code(parsed["MahsaniAShukNewSource"])
    for code in ("020", "011"):
        assert by_code[code].store_type == "2"
        assert by_code[code].channel == "store"
    assert by_code["096"].address is None and by_code["096"].channel == "online"
    for code in ("077", "078", "045"):
        assert by_code[code].store_type == "3"
        assert by_code[code].channel == "store"
    assert by_code["045"].zip_code is None  # 0000000


def test_victory_type3_and_empty_type(parsed: dict[str, StoresFile]) -> None:
    by_code = _by_code(parsed["VictoryNewSource"])
    assert by_code["077"].store_type == "3" and by_code["077"].channel == "store"
    assert by_code["089"].store_type is None and by_code["089"].channel == "store"
    assert by_code["097"].address == "victoryonline.co."
    assert by_code["097"].channel == "online"


def test_yohananof_placeholders(parsed: dict[str, StoresFile]) -> None:
    by_code = _by_code(parsed["Yohananof"])
    assert by_code["002"].address is None  # published as "unknown"
    assert by_code["001"].zip_code is None  # 0000000
    assert {s.city_raw for s in parsed["Yohananof"].stores} == {"0"}
    pickup = by_code["150"]
    assert pickup.store_type == "2" and pickup.address is None and pickup.channel == "online"


def test_carrefour_three_online_brands(parsed: dict[str, StoresFile]) -> None:
    by_code = _by_code(parsed["YaynotBitanAndCarrefour"])
    assert by_code["471"].address == "https://www.carrefour.co.il"
    assert by_code["472"].address == "https://www.ybitan.co.il"
    assert by_code["473"].address == "https://www.quik.co.il"


def test_rami_levy_record(parsed: dict[str, StoresFile]) -> None:
    store = _by_code(parsed["RamiLevy"])["001"]
    assert store == StoreRec(
        chain_code="7290058140886",
        sub_chain_code="001",
        sub_chain_name="1",
        store_code="001",
        name="תלפיות",
        address="האומן,15",
        city_raw="3000",
        zip_code="9342110",
        store_type="1",
        bikoret_no="6",
        channel="store",
    )
    assert _by_code(parsed["RamiLevy"])["039"].zip_code is None  # empty ZIPCode


@pytest.mark.parametrize("chain", CHAINS)
def test_price_files_join_their_store(parsed: dict[str, StoresFile], chain: str) -> None:
    codes = {s.store_code for s in parsed[chain].stores}
    for path in fixture_files(chain, "PriceFull"):
        pf = parse_prices(path)
        assert pf.chain_code == parsed[chain].chain.chain_code
        assert pf.store_code in codes


def test_gzip_bytes_input() -> None:
    raw = fixture_file("RamiLevy", "Stores").read_bytes()
    sf = parse_stores(gzip.compress(raw))
    assert len(sf.stores) == 99
    assert sf.chain.chain_code == "7290058140886"


def test_store_level_sub_chain_and_missing_store_id() -> None:
    xml = (
        "<root><chainid>7290000000001</chainid><chainname>בדיקה</chainname>"
        "<stores><store><storeid>5</storeid><subchainid>2</subchainid>"
        "<storetype>1</storetype><storename>א</storename><city>3000</city></store>"
        "<store><storename>בלי קוד</storename></store>"
        "<store><storeid>005</storeid><storename>כפול</storename></store></stores></root>"
    ).encode()
    sf = parse_stores(xml)
    assert [s.store_code for s in sf.stores] == ["005"]
    assert sf.stores[0].sub_chain_code == "002"
    assert sf.duplicate_store_codes == ("005",)
    assert len(sf.skipped) == 1
    assert sf.last_update is None


def test_missing_or_zero_chain_code_is_rejected() -> None:
    body = (
        b"<SubChains><SubChain><Stores><Store><StoreID>1</StoreID></Store>"
        b"</Stores></SubChain></SubChains></Root>"
    )
    with pytest.raises(ValueError):
        parse_stores(b"<Root>" + body)
    with pytest.raises(ValueError):
        parse_stores(b"<Root><ChainID>0000000000000</ChainID>" + body)


@pytest.mark.parametrize(
    ("store_type", "address", "channel"),
    [
        ("2", "https://www.rami-levy.co.il/he", "online"),
        ("2", "WWW.SHUFERSAL.CO.IL", "online"),
        ("2", "victoryonline.co.", "online"),
        ("2", None, "online"),
        ("2", " ", "online"),
        ("2", "ד.נ.ערבה 86820", "store"),
        ("2", "מרכז מסחרי להבים 1", "store"),
        ("3", "https://example.co.il", "store"),
        ("1", "דרך הדרום http:// 1", "store"),
        (None, "אגודת הספורט 1", "store"),
        ("", None, "store"),
    ],
)
def test_store_channel_rule(store_type: str | None, address: str | None, channel: str) -> None:
    assert store_channel(store_type, address) == channel


def test_is_web_address() -> None:
    assert is_web_address("https://www.quik.co.il")
    assert not is_web_address("ד.נ.ערבה 86820")
    assert not is_web_address(None)


# --------------------------------------------------------------------------------------
# City resolution
# --------------------------------------------------------------------------------------


def _store(name: str | None, city: str | None, address: str | None = None) -> StoreRec:
    return StoreRec(
        chain_code="7290000000001",
        sub_chain_code="001",
        sub_chain_name=None,
        store_code="001",
        name=name,
        address=address,
        city_raw=city,
        zip_code=None,
        store_type="1",
    )


def test_city_resolver_order_and_fallback() -> None:
    resolver = CityResolver(
        {
            3000: "ירושלים",
            5000: "תל אביב - יפו",
            8500: "רמלה",
            1031: "שדרות",
            573: "מבקיעים",
            7100: "אשקלון",
            2800: "קרית שמונה",
        },
        {"תל-אביב": 5000, "10044": 3000, 'ת"א': 5000},
    )
    assert resolver.resolve(_store("x", "3000")).source == "code"
    assert resolver.resolve(_store("x", " ירושלים ")).code == 3000
    assert resolver.resolve(_store("x", "תל-אביב")).code == 5000
    assert resolver.resolve(_store("x", "תל אביב")).source == "alias"  # hyphen == space
    assert resolver.resolve(_store("x", "10044")).code == 3000  # non-CBS digit alias
    assert resolver.resolve(_store("x", "9999")) is None
    # A known-but-unmatched City value never falls back to the store name.
    assert resolver.resolve(_store("ירושלים", "עיר לא קיימת")) is None
    # City unknown -> whole-word city name inside StoreName, never address substrings.
    assert resolver.resolve(_store("רמלה", "0", "שדרות ירושלים פינת נופי חמד")).code == 8500
    assert resolver.resolve(_store("קרית שמונה", "0", "שדרות תל חי 93")).code == 2800
    match = resolver.resolve(_store('ת"א - אחד העם', "0"))
    assert match is not None and match.code == 5000 and match.source == "store_name"
    assert resolver.resolve(_store("יוחננוף מפוח", "0", "רחוב המפוח 11")) is None
    assert resolver.resolve(_store("ירושלימי", "0")) is None  # whole words only
    # Address only when it is exactly a city name.
    address_match = resolver.resolve(_store("סניף", "", "אשקלון"))
    assert address_match is not None and address_match.source == "address"
    assert resolver.resolve(_store("סניף", "", "רחוב אשקלון 5")) is None


@pytest.mark.skipif(not CITIES_CSV.exists(), reason="cities seed CSV not present")
def test_city_resolver_on_real_stores(parsed: dict[str, StoresFile]) -> None:
    resolver = CityResolver.from_csv(CITIES_CSV, ALIASES_CSV)
    by_chain = {chain: _by_code(sf) for chain, sf in parsed.items()}
    expect = {
        ("RamiLevy", "001"): (3000, "code"),
        ("VictoryNewSource", "001"): (166, "name"),
        ("Yohananof", "020"): (3000, "store_name"),
        ("Yohananof", "012"): (8500, "store_name"),
        ("Yohananof", "039"): (2800, "store_name"),
        ("Yohananof", "017"): (1200, "store_name"),
        ("Shufersal", "550"): (2630, "store_name"),
    }
    for (chain, code), (city_code, source) in expect.items():
        match = resolver.resolve(by_chain[chain][code])
        assert match is not None, (chain, code)
        assert (match.code, match.source) == (city_code, source), (chain, code)
    assert resolver.resolve(by_chain["Yohananof"]["001"]) is None
    # Every Carrefour and Shufersal store with a City code resolves.
    for chain in ("YaynotBitanAndCarrefour", "Shufersal"):
        for store in parsed[chain].stores:
            if store.city_raw:
                assert resolver.resolve(store) is not None, (chain, store.store_code)


# --------------------------------------------------------------------------------------
# Smoke run over the full local samples (gitignored; skipped when absent)
# --------------------------------------------------------------------------------------


def _sample_stores_files() -> list[Path]:
    return sorted(SAMPLES_DIR.glob("*/Stores*")) if SAMPLES_DIR.is_dir() else []


@pytest.mark.skipif(not _sample_stores_files(), reason="data/samples not present")
def test_full_samples_smoke() -> None:
    counts: dict[str, int] = {}
    for path in _sample_stores_files():
        sf = parse_stores(path)
        chain = path.parent.name
        counts[chain] = len(sf.stores)
        assert sf.skipped == ()
        assert len({s.store_code for s in sf.stores}) == len(sf.stores)
        if chain in EXPECTED:
            assert sf.chain.chain_code == EXPECTED[chain]["chain"]
            online = {s.store_code for s in sf.stores if s.channel == "online"}
            assert online == EXPECTED[chain]["online"]
    for chain, exp in EXPECTED.items():
        if chain in counts:
            assert counts[chain] == exp["count"]
