"""Tests for scraper.parsers.promos and the chain adapters, on real data.

Two sources:

* the trimmed fixtures in ``scraper/tests/fixtures``, joined with the same store's
  PriceFull fixture (every chain's PromoFull fixture has a PriceFull of the same store);
* small XML documents built from real ``<Promotion>`` rows copied verbatim from the
  full 2026-11-29 samples (source file named on each), for the price-dependent rules
  whose rows are not in the trimmed fixtures.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from scraper.parsers.chains import (
    ADAPTERS,
    GENERIC,
    RateFormula,
    adapter_for_slug,
    get_adapter,
)
from scraper.parsers.common import (
    ISRAEL_TZ,
    PromoRec,
    iter_named,
    load_xml,
    product_key,
    read_header,
    record_fields,
    to_decimal,
)
from scraper.parsers.promos import (
    InfoReason,
    ItemTerms,
    PricingKind,
    PromosFile,
    bundle_size,
    classify_item,
    club_codes,
    describes_bundle,
    effective_unit_price,
    parse_promos,
)
from scraper.tests.conftest import CHAINS, fixture_files

D = Decimal


def list_prices_for(chain: str, store_code: str) -> dict[str, Decimal] | None:
    """``product_key -> ItemPrice`` from the chain's PriceFull fixture of ``store_code``."""
    for path in fixture_files(chain, "PriceFull"):
        root = load_xml(path)
        header = read_header(root)
        if header.store_code != store_code:
            continue
        prices: dict[str, Decimal] = {}
        for item in iter_named(root, "Item"):
            f = record_fields(item)
            key = product_key(f.get("itemtype"), f.get("itemcode"), header.chain_code or "")
            price = to_decimal(f.get("itemprice"))
            if price is not None:
                prices[key] = price
        return prices
    return None


def parse_fixture(chain: str, name_part: str, *, with_prices: bool = True) -> PromosFile:
    """Parse the PromoFull fixture of ``chain`` whose name contains ``name_part``."""
    (path,) = [p for p in fixture_files(chain, "PromoFull") if name_part in p.name]
    if not with_prices:
        return parse_promos(path)
    header = parse_promos(path).header
    return parse_promos(path, list_prices=list_prices_for(chain, header.store_code or ""))


def by_code(result: PromosFile) -> dict[str, PromoRec]:
    return {p.promo_code: p for p in result.promotions}


def with_id(result: PromosFile, promo_id: str) -> list[PromoRec]:
    return [p for p in result.promotions if p.promo_code.split("~")[0] == promo_id]


def promo_doc(chain_code: str, store_code: str, *promotions: str) -> bytes:
    """A current-layout PromoFull around verbatim ``<Promotion>`` elements."""
    body = "".join(promotions)
    return (
        "<Root>"
        f"<ChainID>{chain_code}</ChainID><SubChainID>001</SubChainID>"
        f"<StoreID>{store_code}</StoreID><BikoretNo>0</BikoretNo>"
        f"<Promotions>{body}</Promotions></Root>"
    ).encode()


def item_xml(
    code: str,
    *,
    item_type: str = "1",
    reward_type: str = "3",
    min_qty: str = "1",
    max_qty: str = "",
    rate: str = "",
    price: str = "",
    weighted: str = "0",
) -> str:
    return (
        "<PromotionItem>"
        f"<ItemCode>{code}</ItemCode><ItemType>{item_type}</ItemType>"
        f"<RewardType>{reward_type}</RewardType><MinQty>{min_qty}</MinQty>"
        f"<MaxQty>{max_qty}</MaxQty><DiscountRate>{rate}</DiscountRate>"
        f"<DiscountedPrice>{price}</DiscountedPrice><bIsWeighted>{weighted}</bIsWeighted>"
        "</PromotionItem>"
    )


def promotion_xml(
    promo_id: str,
    description: str,
    *items: str,
    club: str = "0",
    coupon: str = "0",
    start: str = "2026-11-01T00:00:00.000",
    end: str = "2026-11-30T23:59:00.000",
) -> str:
    return (
        "<Promotion>"
        "<PromotionUpdateTime>2026-11-01T00:00:00.000</PromotionUpdateTime>"
        f"<PromotionID>{promo_id}</PromotionID>"
        f"<PromotionDescription>{description}</PromotionDescription>"
        f"<PromotionStartDateTime>{start}</PromotionStartDateTime>"
        f"<PromotionEndDateTime>{end}</PromotionEndDateTime>"
        "<PromotionStartHour/><PromotionEndHour/>"
        f"<ClubID>{club}</ClubID><AdditionalIsCoupon>{coupon}</AdditionalIsCoupon>"
        "<Groups><Group><GroupID>1</GroupID><DiscountType/>"
        f"<PromotionItems>{''.join(items)}</PromotionItems>"
        "</Group></Groups></Promotion>"
    )


SHUFERSAL = "7290027600007"
RAMI = "7290058140886"
YOHANANOF = "7290803800003"
MAHSANI = "7290661400001"
CARREFOUR = "7290055700007"


# --------------------------------------------------------------------------------------
# Adapters
# --------------------------------------------------------------------------------------


def test_every_phase1_chain_has_an_adapter() -> None:
    assert sorted(a.scraper_class for a in ADAPTERS.values()) == sorted(CHAINS)
    assert {a.slug for a in ADAPTERS.values()} == {
        "SHUFERSAL",
        "RAMI_LEVY",
        "YOHANANOF",
        "YAYNO_BITAN_AND_CARREFOUR",
        "VICTORY_NEW_SOURCE",
        "MAHSANI_ASHUK_NEW_SOURCE",
    }
    for code, adapter in ADAPTERS.items():
        assert len(code) == 13 and code.isdigit()
        assert adapter.name_he


def test_adapter_names_match_the_stores_files() -> None:
    for adapter in ADAPTERS.values():
        (stores,) = fixture_files(adapter.scraper_class or "", "Stores")
        root = load_xml(stores)
        fields_ = record_fields(root)
        assert fields_.get("chainid") == adapter.chain_code
        assert fields_.get("chainname") == adapter.name_he


def test_adapter_lookup() -> None:
    assert get_adapter("7290027600007").slug == "SHUFERSAL"
    assert get_adapter(" 7290661400001 ").slug == "MAHSANI_ASHUK_NEW_SOURCE"
    assert get_adapter("0000000000000") is GENERIC
    assert get_adapter("7290000000000") is GENERIC
    assert get_adapter(None) is GENERIC
    assert adapter_for_slug("yohananof").chain_code == YOHANANOF
    with pytest.raises(KeyError):
        adapter_for_slug("NOPE")


def test_laibcatalog_rate_is_trusted_only_at_min_qty_one() -> None:
    victory = adapter_for_slug("VICTORY_NEW_SOURCE")
    assert victory.rate_formula is RateFormula.LAIBCATALOG
    assert victory.rate_trusted(D(1)) and not victory.rate_trusted(D(2))
    shufersal = adapter_for_slug("SHUFERSAL")
    assert shufersal.rate_trusted(D(2)) and shufersal.rate_trusted(D("0.2"))


def test_employee_pattern() -> None:
    adapter = adapter_for_slug("MAHSANI_ASHUK_NEW_SOURCE")
    assert adapter.is_employee_text("****שטראוס 15% הנחה עובדים")
    assert adapter.is_employee_text("1 - מועדון עובדים")
    # "מעובד" / "מעובדים" = processed (meat), not employees.
    assert not adapter.is_employee_text("בשר ראש מעובד מופשר ב79.90ש")
    assert not adapter.is_employee_text("נקניקים מעובדים")
    assert not adapter.is_employee_text(None)


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "codes"),
    [
        ("0", (0,)),
        ("0 - כלל הלקוחות", (0,)),
        ("2 - מועדון אשראי של הקמעונאי", (2,)),
        ("1 - מועדון עובדים", (1,)),
        ("2=מועדון קרפור אשראי", (2,)),
        ("(2=מועדון קרפור אשראי|2=מועדון אפליקציה)", (2, 2)),
        ("(0=מועדון קרפור אשראי|0=מועדון אפליקציה)", (0, 0)),
        (
            "(1=מועדון חברתי|1=מועדון שיווק השקמה|1=מועדון לקוחות אשראי|1=מועדון נטען"
            "|1=לקוחות ארנק)",
            (1, 1, 1, 1, 1),
        ),
        (
            "((2=מועדון לקוחות אשראי))&(3=תווי זיכוי מימוש|3=מולטיפס תו רמי לוי|3=עיגול אגורות)",
            (2, 3, 3, 3),
        ),
        ("0|5", (0, 5)),
        ("", ()),
        (None, ()),
    ],
)
def test_club_codes(raw: str | None, codes: tuple[int, ...]) -> None:
    assert club_codes(raw) == codes


def test_bundle_size_and_describes_bundle() -> None:
    assert bundle_size(None) == 1
    assert bundle_size(D("0.010")) == 1
    assert bundle_size(D("0.10")) == D("0.10")
    assert bundle_size(D("3")) == 3
    assert describes_bundle("מיונז 2ב17.80", D(2), D("17.80"))
    assert describes_bundle("אוכמניות 2ב  -24-רמי לוי רגיל", D(2), D(24))
    assert describes_bundle("ב2-ב 120 שח טחון בקר טרי", D(2), D(120))
    assert not describes_bundle("מיונז 2ב17.80", D(2), D("8.90"))
    assert not describes_bundle(None, D(2), D(1))


def _rec(**kw: object) -> PromoRec:
    base: dict[str, object] = {
        "chain_code": RAMI,
        "store_code": "001",
        "promo_code": "1",
        "description": None,
        "starts_at": None,
        "ends_at": None,
        "min_qty": D(1),
        "max_qty": None,
        "discounted_price_per_unit": None,
        "discount_rate": None,
        "reward_type": 3,
        "club_only": False,
        "is_gift": False,
        "barcodes": ("1",),
    }
    base.update(kw)
    return PromoRec(**base)  # type: ignore[arg-type]


def test_effective_unit_price() -> None:
    assert effective_unit_price(_rec(discounted_price_per_unit=D("12.0000")), D("14.90")) == D(
        "12.0000"
    )
    assert effective_unit_price(_rec(discount_rate=D(5)), D("12.90")) == D("12.2550")
    assert effective_unit_price(_rec(discount_rate=D(5)), None) is None
    assert effective_unit_price(_rec(discount_rate=D(100)), D("12.90")) is None
    assert effective_unit_price(_rec(), D("12.90")) is None


def _terms(**kw: object) -> ItemTerms:
    base: dict[str, object] = {
        "barcode": "7290000000236",
        "reward_type": 10,
        "min_qty": D(2),
        "max_qty": None,
        "discounted_price": D("24.00"),
        "discount_rate": D("19.46"),
    }
    base.update(kw)
    return ItemTerms(**base)  # type: ignore[arg-type]


def test_classify_item_rules() -> None:
    rami = adapter_for_slug("RAMI_LEVY")

    def kind(terms: ItemTerms, *, desc: str | None = None, coupon: bool = False, lp="14.90"):
        return classify_item(
            terms,
            description=desc,
            coupon=coupon,
            list_price=D(lp) if lp is not None else None,
            adapter=rami,
        )

    fixed = kind(_terms(), desc="אוכמניות 2ב  -24-רמי לוי רגיל")
    assert fixed.kind is PricingKind.FIXED and fixed.per_unit == D(12)
    assert kind(_terms(), coupon=True).reason is InfoReason.COUPON
    assert kind(_terms(reward_type=0)).reason is InfoReason.NO_PROMOTION
    assert kind(_terms(reward_type=12)).reason is InfoReason.UNKNOWN_REWARD_TYPE
    assert kind(_terms(min_qty=D(5990))).reason is InfoReason.BASKET_THRESHOLD
    gift = kind(_terms(min_qty=D(1), discounted_price=D(0), discount_rate=D(100)))
    assert gift.reason is InfoReason.GIFT and gift.is_gift
    no_price = kind(_terms(discounted_price=None, discount_rate=None))
    assert no_price.reason is InfoReason.NO_PRICE
    percent = kind(_terms(min_qty=D(1), discounted_price=None, discount_rate=D("4.57")))
    assert percent.kind is PricingKind.PERCENT and percent.rate == D("4.57")
    # DP above MinQty x ItemPrice: Mahsani "2ב16טבלאות קליק" at ItemPrice 7.90.
    above = kind(_terms(discounted_price=D(16), discount_rate=D("-0.63")), lp="7.90")
    assert above.reason is InfoReason.ABOVE_LIST_PRICE
    # MinQty > 1 with DP == ItemPrice: unconfirmed unless the description or rate says so.
    assert (
        kind(_terms(discounted_price=D("16.90"), discount_rate=None), lp="16.90").reason
        is InfoReason.UNCONFIRMED_LIST_PRICE
    )
    confirmed = kind(
        _terms(discounted_price=D("17.80"), discount_rate=None), desc="מיונז 2ב17.80", lp="17.80"
    )
    assert confirmed.kind is PricingKind.FIXED and confirmed.per_unit == D("8.90")
    by_rate = kind(_terms(discounted_price=D("5.90"), discount_rate=D("50.00")), lp="5.90")
    assert by_rate.kind is PricingKind.FIXED
    # Without a list price only the structural rules apply.
    assert kind(_terms(discounted_price=D(16)), lp=None).kind is PricingKind.FIXED


# --------------------------------------------------------------------------------------
# Fixtures, one real example per chain
# --------------------------------------------------------------------------------------


def test_rami_levy_bundle_total() -> None:
    result = parse_fixture("RamiLevy", "PromoFull")
    promos = by_code(result)
    # "וופל קראנץ בטעם שוקןלד רמי לוי 4ב10": MinQty 4, DP 10.00, ItemPrice 3.90.
    waffle = promos["0001397856"]
    assert waffle.min_qty == 4
    assert waffle.discounted_price_per_unit == D("2.5000")
    assert waffle.barcodes == ("7290019428220",)
    assert waffle.club_only is False
    assert waffle.starts_at == datetime(2026, 2, 8, tzinfo=ISRAEL_TZ)
    assert waffle.ends_at == datetime(2026, 11, 30, 23, 59, tzinfo=ISRAEL_TZ)
    # "עוף שלם טרי מחפוד ב25.90 מעל 75 מו3": MinQty 0.010 sentinel, but group 1 has
    # MinPurchaseAmount 75.00 (a basket threshold), so it is stored and not priced.
    chicken = promos["0001417455"]
    assert chicken.min_qty == D("0.010")
    assert chicken.discounted_price_per_unit is None and chicken.discount_rate is None
    assert result.stats.info_reasons[InfoReason.BASKET_THRESHOLD.value] >= 1
    # Compound club expression -> club only.
    vacuum = promos["0001430043"]
    assert vacuum.club_only is True
    assert vacuum.raw_club_id is not None and "&" in vacuum.raw_club_id
    # Coupon rows are stored but not priced.
    coupon = promos["0001352174"]
    assert coupon.discounted_price_per_unit is None and coupon.discount_rate is None
    assert result.header.store_code == "001" and result.header.chain_code == RAMI


def test_rami_levy_n_plus_m_listed_once_as_gift() -> None:
    # "ממתיק תחליף סוכר טרוביה 360 גרם 1+1": a RewardType 0 buy row and a DP 0 free row
    # for the same barcode.
    (sweetener,) = with_id(parse_fixture("RamiLevy", "PromoFull"), "0001432502")
    assert sweetener.is_gift is True
    assert sweetener.discounted_price_per_unit is None
    assert sweetener.barcodes == ("8121300208780",)


def test_carrefour_club_bundle_and_zero_club() -> None:
    promos = by_code(parse_fixture("YaynotBitanAndCarrefour", "PromoFull"))
    # "חומוס גדול 500 גרם": MinQty 3, DP 12.00, ItemPrice 13.90, rate 71.22.
    hummus = promos["0011453899"]
    assert hummus.min_qty == 3
    assert hummus.discounted_price_per_unit == D("4.0000")
    assert hummus.club_only is True
    assert hummus.raw_club_id == "(2=מועדון קרפור אשראי|2=מועדון אפליקציה)"
    # "(0=מועדון קרפור אשראי|0=מועדון אפליקציה)" is code 0: public.
    soup = promos["0011459117"]
    assert soup.club_only is False
    # MinQty empty + RewardType 12 "גימלאי 50 ש ח מתנה לחג": stored, not priced.
    gift_card = promos["0011442628"]
    assert gift_card.min_qty is None and gift_card.discounted_price_per_unit is None


def test_victory_bundle_and_merge() -> None:
    result = parse_fixture("VictoryNewSource", "PromoFull")
    promos = by_code(result)
    # "4ב20 מעדן דנונה בר שטראוס": MinQty 4, DP 20.
    danone = promos["266248"]
    assert danone.min_qty == 4 and danone.discounted_price_per_unit == D("5.0000")
    # Weighted row with a real minimum weight: MinQty 0.2 kg, DP 25 -> 125.00/kg.
    shoulder = promos["603677"]
    assert shoulder.min_qty == D("0.2") and shoulder.discounted_price_per_unit == D("125.0000")
    # Club code 2 ("מקס ויקטורי").
    assert promos["383439"].club_only is True
    assert result.stats.promotions_seen <= result.stats.promotion_elements_seen


def test_mahsani_bundle_and_employee_drop() -> None:
    result = parse_fixture("MahsaniAShukNewSource", "-097-")
    promos = by_code(result)
    # "מאפין אחווה 45 גרם 10ב13 ש"ח": MinQty 10, DP 13, ItemPrice 1.50.
    muffin = promos["11446325"]
    assert muffin.min_qty == 10 and muffin.discounted_price_per_unit == D("1.3000")
    assert result.stats.employee_promotions_skipped == 1
    assert not any("עובדים" in (p.description or "") for p in result.promotions)
    physical = parse_fixture("MahsaniAShukNewSource", "-001-001-")
    assert physical.stats.employee_promotions_skipped == 1
    # "W CARD/..." credit-card club (ClubId 2).
    assert by_code(physical)["4645667"].club_only is True


def test_yohananof_current_retypes_to_price_file_key() -> None:
    result = parse_fixture("Yohananof", "PromoFull7290803800003")
    promos = by_code(result)
    # "שוקיים מקוצר 2 קג ב60- רשתי": ItemType 1 in PromoFull, 0 in PriceFull.
    legs = promos["65892"]
    assert legs.barcodes == ("int:7290803800003:406169",)
    assert legs.min_qty == D("1.90") and legs.discounted_price_per_unit == D("30.0000")
    assert result.stats.items_retyped >= 1
    assert result.stats.employee_promotions_skipped == 1
    # "פיין דוג/פלקו חטיפים לבע"ח השני ב50%": second-item promo, not priced.
    (second,) = with_id(result, "372995")
    assert second.discounted_price_per_unit is None and second.discount_rate is None
    # Without list prices the promo file's own ItemType decides the key.
    raw = by_code(parse_fixture("Yohananof", "PromoFull7290803800003", with_prices=False))
    assert raw["65892"].barcodes == ("406169",)


def test_yohananof_legacy_layout() -> None:
    result = parse_fixture("Yohananof", "PromoFull0000000000000", with_prices=False)
    assert result.legacy_layout is True
    assert result.header.chain_code == YOHANANOF and result.header.store_code == "033"
    promos = by_code(result)
    # "מקלות תירס": MinQty 3.00, DP 12.00 (total) -> 4.00.
    corn = promos["1116159"]
    assert corn.discounted_price_per_unit == D("4.0000") and corn.min_qty == D("3.00")
    assert corn.starts_at == datetime(2022, 1, 2, tzinfo=ISRAEL_TZ)
    assert corn.ends_at == datetime(2024, 12, 31, 23, 59, tzinfo=ISRAEL_TZ)
    assert corn.updated_at == datetime(2023, 12, 26, tzinfo=ISRAEL_TZ)
    # "קיזוז אריזה ג.עופר": DiscountRate 333 hundredths, no DP -> 3.33% off (PERCENT).
    pack = promos["1308149"]
    assert pack.discounted_price_per_unit is None and pack.discount_rate == D("3.33")
    # "שמפו/מרכך לאחר החלקה השני ב50% הנחה": rate 50 without a price is not 50% off.
    shampoo = promos["1323516"]
    assert shampoo.discounted_price_per_unit is None and shampoo.discount_rate is None
    # Clubs/ClubId 5 ("קופון מועדון חרוזית") -> club only.
    assert promos["1324261"].club_only is True and promos["1324261"].raw_club_id == "5"


def test_shufersal_with_list_prices() -> None:
    # PromoFull and PriceFull fixtures are both store 036.
    result = parse_fixture("Shufersal", "PromoFull")
    assert result.header.store_code == "036"
    promos = by_code(result)
    # "200ב30 גבינת גאודה גוסטו": MinQty 0.20 kg, DP 30.00 -> 150.00/kg (ItemPrice 169.00).
    gouda = promos["4701009"]
    assert gouda.min_qty == D("0.20") and gouda.discounted_price_per_unit == D("150.0000")
    # "ב2-ב 120 שח טחון בקר טרי": MinQty 1.50, DP 90.00 -> 60.00/kg (ItemPrice 79.90).
    assert promos["4720421"].discounted_price_per_unit == D("60.0000")
    # Deposit promotion "2ב18.40 פקדון מים מינרלים מוגז פרייה1ל": DP 19.00 includes the
    # deposit; ItemPrice 11.90 -> 9.50 per unit.
    deposit = promos["4701608"]
    assert deposit.min_qty == 2 and deposit.discounted_price_per_unit == D("9.5000")
    # SBOX credit-card promotion (ClubID "2 - ..."): RewardType 12 rows, and both groups
    # carry MinPurchaseAmount 100.00, so none of its rows is priced (before the basket
    # threshold rule its RewardType 10 rows showed as a 10.00 club price for 8000380180745).
    sbox = with_id(result, "4715013")
    assert sbox and all(p.club_only for p in sbox)
    assert all(p.discounted_price_per_unit is None and p.discount_rate is None for p in sbox)
    assert result.stats.info_reasons[InfoReason.BASKET_THRESHOLD.value] >= 1
    # Items typed differently in the two files take the PriceFull key.
    assert result.stats.items_retyped == 3
    assert result.stats.items_not_in_store > 0


def test_shufersal_without_list_prices() -> None:
    result = parse_fixture("Shufersal", "PromoFull", with_prices=False)
    promos = by_code(result)
    assert promos["4701009"].discounted_price_per_unit == D("150.0000")
    assert result.stats.items_not_in_store == 0 and result.stats.items_retyped == 0
    # Coupon promotion "קופון דבש לחיץ 500 גרם - מתנה": stored, never priced.
    honey = promos["667573"]
    assert honey.discounted_price_per_unit is None and honey.discount_rate is None


# --------------------------------------------------------------------------------------
# Invariants over every fixture
# --------------------------------------------------------------------------------------


def _all_fixture_results() -> list[tuple[str, PromosFile]]:
    out = []
    for chain in CHAINS:
        for path in fixture_files(chain, "PromoFull"):
            header = parse_promos(path).header
            prices = list_prices_for(chain, header.store_code or "")
            out.append((path.name, parse_promos(path, list_prices=prices)))
    return out


def test_fixture_invariants() -> None:
    for name, result in _all_fixture_results():
        codes = [p.promo_code for p in result.promotions]
        assert len(codes) == len(set(codes)), name
        assert result.stats.promotions_emitted == len(result.promotions)
        for p in result.promotions:
            assert p.barcodes and len(p.barcodes) == len(set(p.barcodes)), name
            assert p.chain_code == result.header.chain_code
            assert p.store_code == result.header.store_code
            if p.discounted_price_per_unit is not None:
                assert p.discounted_price_per_unit > 0
                assert p.discounted_price_per_unit == p.discounted_price_per_unit.quantize(
                    D("0.0001")
                )
            elif p.discount_rate is not None:
                assert D(0) < p.discount_rate < D(100), (name, p.promo_code)
            if p.starts_at is not None:
                assert p.starts_at.tzinfo is not None


def test_parsing_is_deterministic() -> None:
    first = _all_fixture_results()
    second = _all_fixture_results()
    assert [r.promotions for _, r in first] == [r.promotions for _, r in second]


def test_gzip_input(tmp_path) -> None:
    import gzip

    (path,) = [p for p in fixture_files("RamiLevy", "PromoFull")]
    packed = tmp_path / (path.name + ".gz")
    packed.write_bytes(gzip.compress(path.read_bytes()))
    assert parse_promos(packed).promotions == parse_promos(path).promotions
    assert parse_promos(packed).file_name == path.name + ".gz"


def test_missing_header_raises() -> None:
    with pytest.raises(ValueError):
        parse_promos(b"<Root><Promotions/></Root>")
    with pytest.raises(ValueError):
        parse_promos(b"<Root><ChainID>7290058140886</ChainID><Promotions/></Root>")


# --------------------------------------------------------------------------------------
# Real rows from the full samples (price-dependent rules)
# --------------------------------------------------------------------------------------


def test_shufersal_percent_promotion_collapses() -> None:
    # PromoFull7290027600007-001-036-20261129-030000, PromotionID 3246581
    # "תו זהב 5% הנחה מותג שופרסל": per-item DP = ItemPrice * 0.95 rounded half up.
    # Store 036 ItemPrice: 6935325410118 6.90, 7290000000633 7.90, 7290000000916 12.90.
    doc = promo_doc(
        SHUFERSAL,
        "036",
        promotion_xml(
            "3246581",
            "תו זהב 5% הנחה מותג שופרסל",
            item_xml("6935325410118", reward_type="2", min_qty="1.00", rate="5", price="6.56"),
            item_xml("7290000000633", reward_type="2", min_qty="1.00", rate="5", price="7.51"),
            item_xml("7290000000916", reward_type="2", min_qty="1.00", rate="5", price="12.26"),
            club="0 - כלל הלקוחות",
            end="2031-01-01T02:59:00.000",
        ),
    )
    # 7290000000633 / 7290000000916 are Shufersal's own produce codes: internal keys.
    own_633, own_916 = f"int:{SHUFERSAL}:7290000000633", f"int:{SHUFERSAL}:7290000000916"
    prices = {"6935325410118": D("6.90"), own_633: D("7.90"), own_916: D("12.90")}
    (promo,) = parse_promos(doc, list_prices=prices).promotions
    assert promo.promo_code == "3246581"
    assert promo.discounted_price_per_unit is None
    assert promo.discount_rate == D(5)
    assert promo.barcodes == ("6935325410118", own_633, own_916)
    for barcode, published in (("6935325410118", "6.56"), (own_633, "7.51")):
        unit = effective_unit_price(promo, prices[barcode])
        assert unit is not None and abs(unit - D(published)) <= D("0.01")
    # Without list prices the same rows stay FIXED, one variant per price.
    fixed = parse_promos(doc).promotions
    assert sorted(p.discounted_price_per_unit for p in fixed) == [  # type: ignore[type-var]
        D("6.5600"),
        D("7.5100"),
        D("12.2600"),
    ]
    assert all(p.promo_code.startswith("3246581~") for p in fixed)


def test_shufersal_per_kg_price_with_min_weight() -> None:
    # PromoFull7290027600007-001-036-20261129-030000, PromotionID 4708876
    # "קטיף 4.90 פלפל אדום": MinQty 0.10, DP 4.90, rate 55; ItemPrice 10.90/kg.
    doc = promo_doc(
        SHUFERSAL,
        "036",
        promotion_xml(
            "4708876",
            "קטיף 4.90 פלפל אדום",
            item_xml(
                "7290000000091", min_qty="0.10", max_qty="2", rate="55", price="4.90", weighted="1"
            ),
            club="0 - כלל הלקוחות",
            start="2026-11-23T00:00:00.000",
            end="2026-11-30T02:59:00.000",
        ),
    )
    own = {f"int:{SHUFERSAL}:7290000000091": D("10.90")}  # Shufersal's own red pepper code
    (promo,) = parse_promos(doc, list_prices=own).promotions
    assert promo.discounted_price_per_unit == D("4.9000")
    assert promo.min_qty == D("0.10") and promo.max_qty == D(2)
    assert promo.ends_at == datetime(2026, 11, 30, 2, 59, tzinfo=ISRAEL_TZ)


def test_rami_levy_rows() -> None:
    # PromoFull7290058140886-001-001-20261129-001129:
    # 0001432821 "אוכמניות 2ב  -24-רמי לוי רגיל": MinQty 2, DP 24.00, rate 19.46,
    #   ItemPrice 14.90 -> 12.00 per unit.
    # 0001424319 "גולון טווינס לל ס 210גר השני בחצי": DP 8.95 is the second unit's price.
    doc = promo_doc(
        RAMI,
        "001",
        promotion_xml(
            "0001432821",
            "אוכמניות 2ב  -24-רמי לוי רגיל",
            item_xml("7290000000236", reward_type="10", min_qty="2", rate="19.46", price="24.00"),
        ),
        promotion_xml(
            "0001424319",
            "גולון טווינס לל ס 210גר השני בחצי",
            item_xml("8410376044393", reward_type="2", min_qty="2", rate="50.00", price="8.95"),
        ),
    )
    prices = {f"int:{RAMI}:7290000000236": D("14.90"), "8410376044393": D("17.90")}
    result = parse_promos(doc, list_prices=prices)
    promos = by_code(result)
    assert promos["0001432821"].discounted_price_per_unit == D("12.0000")
    assert promos["0001432821"].discount_rate == D("19.46")
    golon = promos["0001424319"]
    assert golon.discounted_price_per_unit is None and golon.discount_rate is None
    assert result.stats.info_reasons[InfoReason.SECOND_ITEM.value] == 1


def test_yohananof_ambiguous_per_kg_row_is_not_priced() -> None:
    # PromoFull7290803800003-000-001-20261129-004032, PromotionID 361795
    # "טחון בקר טרי פרימיום 2ק ב110עד4ק מעל99מפ": MinQty 1.90, DP 55.00, rate 15;
    # PriceFull store 001 types 407326 as 0 with ItemPrice 64.90. DP is the per-kg price
    # (rate 15 = 1 - 55/64.90), so neither reading is safe.
    doc = promo_doc(
        YOHANANOF,
        "001",
        promotion_xml(
            "361795",
            "טחון בקר טרי פרימיום 2ק ב110עד4ק מעל99מפ",
            item_xml(
                "407326", reward_type="10", min_qty="1.90", rate="15", price="55.00", weighted="1"
            ),
            club="0 - כלל הלקוחות",
        ),
    )
    key = "int:7290803800003:407326"
    result = parse_promos(doc, list_prices={key: D("64.90")})
    (promo,) = result.promotions
    assert promo.barcodes == (key,)
    assert promo.discounted_price_per_unit is None and promo.discount_rate is None
    # The real row also needs a basket above 99 ("מעל99", MinPurchaseAmount 99.00),
    # which is checked first.
    assert result.stats.info_reasons[InfoReason.BASKET_THRESHOLD.value] == 1
    # The per-unit rule on its own (same row without the threshold wording).
    unconditional = parse_promos(
        doc.replace(" מעל99מפ".encode(), b""), list_prices={key: D("64.90")}
    )
    (promo,) = unconditional.promotions
    assert promo.discounted_price_per_unit is None and promo.discount_rate is None
    assert unconditional.stats.info_reasons[InfoReason.AMBIGUOUS_PER_UNIT.value] == 1


def test_laibcatalog_elements_merge_by_promotion_id() -> None:
    # PromoFull7290661400001-001-001-20261129-042058, PromotionID 11446325
    # "מאפין אחווה 45 גרם 10ב13 ש"ח": one <Promotion> element per barcode.
    element = promotion_xml(
        "11446325",
        'מאפין אחווה 45 גרם 10ב13 ש"ח',
        item_xml("{code}", reward_type="10", min_qty="10", rate="1.52", price="13"),
        start="2026-10-04T00:00:00.000",
        end="2028-01-01T00:00:00.000",
    )
    codes = ("7290006775191", "7290006775306", "7290006775405")
    doc = promo_doc(MAHSANI, "001", *(element.replace("{code}", c) for c in codes))
    result = parse_promos(doc, list_prices=dict.fromkeys(codes, D("1.50")))
    (promo,) = result.promotions
    assert promo.promo_code == "11446325"
    assert promo.barcodes == codes
    assert promo.discounted_price_per_unit == D("1.3000")
    assert result.stats.promotion_elements_seen == 3 and result.stats.promotions_seen == 1


def test_employee_promotion_is_dropped() -> None:
    # PromoFull7290661400001-001-001-20261129-042058, PromotionID 67508: ClubId 1,
    # AdditionalIsCoupon 1, "****שטראוס 15% הנחה עובדים"; item 453231 (ItemType 0,
    # "שמרים יבשים שמרית", ItemPrice 5.90) at DP 5.02.
    doc = promo_doc(
        MAHSANI,
        "001",
        promotion_xml(
            "67508",
            "****שטראוס 15% הנחה עובדים",
            item_xml(
                "453231", item_type="0", reward_type="2", min_qty="1", rate="15", price="5.02"
            ),
            club="1",
            coupon="1",
        ),
    )
    result = parse_promos(doc, list_prices={"int:7290661400001:453231": D("5.9")})
    assert result.promotions == ()
    assert result.stats.employee_promotions_skipped == 1


def test_items_not_in_store_are_dropped() -> None:
    doc = promo_doc(
        RAMI,
        "001",
        promotion_xml(
            "0001432821",
            "אוכמניות 2ב  -24-רמי לוי רגיל",
            item_xml("7290000000236", reward_type="10", min_qty="2", rate="19.46", price="24.00"),
        ),
    )
    result = parse_promos(doc, list_prices={})
    assert result.promotions == ()
    assert result.stats.items_not_in_store == 1
    assert result.stats.promotions_without_items == 1


def test_coupon_rows_without_item_type_are_skipped() -> None:
    # PromoFull7290027600007-001-036-20261129-030000 "קופון חד ערכי - טסט": ItemType
    # empty, ItemCode 0000000000000 (263 such items in the store-036 file).
    doc = promo_doc(
        SHUFERSAL,
        "036",
        promotion_xml(
            "2553848",
            "קופון חד ערכי - טסט",
            item_xml("0000000000000", item_type="", reward_type="0", min_qty="1"),
            club="0 - כלל הלקוחות",
            coupon="1",
        ),
    )
    result = parse_promos(doc)
    assert result.promotions == ()
    assert result.stats.items_invalid == 1


# --------------------------------------------------------------------------------------
# Basket thresholds, purchase limits, Remarks, Mahsani dates and clubs (review fixes).
# Every <Promotion> below is copied verbatim from the full 2026-11-29 sample named.
# --------------------------------------------------------------------------------------

# PromoFull7290055700007-001-002-20261129-130715: "סוגת אורז פרסי" 8.90 (list 11.90),
# Group/MinPurchaseAmount 99.00 and nothing in the description.
CARREFOUR_RICE = (
    "<Promotion><PromotionUpdateTime>2015-01-01T00:00:00.000</PromotionUpdateTime>"
    "<AllowMultipleDiscounts>0</AllowMultipleDiscounts><PromotionID>0011460865</PromotionID>"
    "<PromotionDescription>סוגת אורז פרסי קלאסי שקית 1 ק ג**</PromotionDescription>"
    "<PromotionStartDateTime>2026-11-22T00:00:00.000</PromotionStartDateTime>"
    "<PromotionEndDateTime>2026-11-30T23:59:00.000</PromotionEndDateTime>"
    "<PromotionStartHour/><PromotionEndHour/><PromotionDays/><RedemptionLimit>6</RedemptionLimit>"
    "<MinNoOfItemOffered>10</MinNoOfItemOffered><ClubID>0</ClubID><IsGiftItem>1</IsGiftItem>"
    "<AdditionalIsCoupon>0</AdditionalIsCoupon><AdditionalRestrictions/><Remarks/><Groups>"
    "<Group><GroupID>1</GroupID><MinPurchaseAmount>99.00</MinPurchaseAmount><DiscountType/>"
    "<PromotionItems><PromotionItem><ItemCode>7290000211442</ItemCode><ItemType>1</ItemType>"
    "<RewardType>3</RewardType><MinQty>1</MinQty><MaxQty/><DiscountRate>25.21</DiscountRate>"
    "<DiscountedPrice>8.90</DiscountedPrice><DiscountedPricePerMida>8.900</DiscountedPricePerMida>"
    "<bIsWeighted>0</bIsWeighted></PromotionItem></PromotionItems></Group></Groups></Promotion>"
)

# PromoFull7290661400001-001-001-20261129-042058: "תרסיסים סנו זאוול ב1.90ש"ח מעל299ש"
# (list 17.90), MinPurchaseAmount 299, RedemptionLimit 1.
MAHSANI_SPRAY = (
    "<Promotion><PromotionUpdateTime>2026-11-27T09:10:39.000</PromotionUpdateTime>"
    "<AllowMultipleDiscounts>0</AllowMultipleDiscounts><PromotionID>3672633</PromotionID>"
    '<PromotionDescription>תרסיסים סנו זאוול ב1.90ש"ח מעל299ש מוגבל 1יח*</PromotionDescription>'
    "<PromotionStartDateTime>2026-11-26T00:00:00.000</PromotionStartDateTime>"
    "<PromotionEndDateTime>2027-01-01T00:00:00.000</PromotionEndDateTime>"
    "<PromotionStartHour/><PromotionEndHour/><PromotionDays/><RedemptionLimit>1</RedemptionLimit>"
    "<MinNoOfItemOffered>10</MinNoOfItemOffered><ClubID>0</ClubID><IsGiftItem>1</IsGiftItem>"
    "<AdditionalIsCoupon>0</AdditionalIsCoupon><AdditionalRestrictions/><Remarks></Remarks>"
    "<Groups><Group><GroupID>1</GroupID><MinPurchaseAmount>299</MinPurchaseAmount><DiscountType/>"
    "<PromotionItems><PromotionItem><ItemCode>7290000288048</ItemCode><ItemType>1</ItemType>"
    "<RewardType>3</RewardType><MinQty>1</MinQty><MaxQty/><DiscountRate>89.39</DiscountRate>"
    "<DiscountedPrice>1.9</DiscountedPrice><DiscountedPricePerMida>1.9</DiscountedPricePerMida>"
    "<bIsWeighted>0</bIsWeighted></PromotionItem></PromotionItems></Group></Groups></Promotion>"
)


def _rami_item(code: str, *, price: str = "4.90", rate: str = "67.11") -> str:
    return (
        f"<PromotionItem><ItemCode>{code}</ItemCode><ItemType>1</ItemType>"
        f"<RewardType>3</RewardType><MinQty>1</MinQty><MaxQty/><DiscountRate>{rate}</DiscountRate>"
        f"<DiscountedPrice>{price}</DiscountedPrice><DiscountedPricePerMida>3.267"
        "</DiscountedPricePerMida><bIsWeighted>0</bIsWeighted></PromotionItem>"
    )


# PromoFull7290058140886-001-001-20261129-001129, "דאו אקס 150-200 מל 4.90מעל 99מ2"
# (two of its 13 items): the threshold sits on group 1 (an all-zero RewardType 0 row);
# the priced group 2 has an empty MinPurchaseAmount. 8717163647196 lists at 14.90.
RAMI_DOVE = (
    "<Promotion><PromotionUpdateTime>2026-11-11T00:00:00.000</PromotionUpdateTime>"
    "<AllowMultipleDiscounts>0</AllowMultipleDiscounts><PromotionID>0001427903</PromotionID>"
    "<PromotionDescription>דאו אקס 150-200 מל 4.90מעל 99מ2</PromotionDescription>"
    "<PromotionStartDateTime>2026-10-08T00:00:00.000</PromotionStartDateTime>"
    "<PromotionEndDateTime>2026-12-05T10:21:00.000</PromotionEndDateTime>"
    "<PromotionStartHour>00:00:00.000</PromotionStartHour>"
    "<PromotionEndHour>10:21:00.000</PromotionEndHour><PromotionDays/>"
    "<RedemptionLimit>2</RedemptionLimit><MinNoOfItemOffered>10</MinNoOfItemOffered>"
    "<ClubID>0</ClubID><IsGiftItem>1</IsGiftItem><AdditionalIsCoupon>0</AdditionalIsCoupon>"
    "<AdditionalRestrictions/><Remarks/><Groups>"
    "<Group><GroupID>1</GroupID><MinPurchaseAmount>99.00</MinPurchaseAmount><DiscountType/>"
    "<PromotionItems><PromotionItem><ItemCode>0000000000000</ItemCode><ItemType>0</ItemType>"
    "<RewardType>0</RewardType><MinQty>1</MinQty><MaxQty/><DiscountRate/><DiscountedPrice/>"
    "<DiscountedPricePerMida/><bIsWeighted>0</bIsWeighted></PromotionItem></PromotionItems>"
    "</Group><Group><GroupID>2</GroupID><MinPurchaseAmount/><DiscountType/><PromotionItems>"
    + _rami_item("7290116531946")
    + _rami_item("8717163647196")
    + "</PromotionItems></Group></Groups></Promotion>"
)

# PromoFull7290058140886-001-001-20261129-001129, "קולגייט מקס פרש ב5.90 מעל 99 מו2": the
# threshold is only in the description (MinPurchaseAmount 0.00). List 17.90.
RAMI_COLGATE = (
    "<Promotion><PromotionUpdateTime>2026-11-11T00:00:00.000</PromotionUpdateTime>"
    "<AllowMultipleDiscounts>0</AllowMultipleDiscounts><PromotionID>0001432284</PromotionID>"
    "<PromotionDescription>קולגייט מקס פרש ב5.90 מעל 99 מו2</PromotionDescription>"
    "<PromotionStartDateTime>2026-11-11T00:00:00.000</PromotionStartDateTime>"
    "<PromotionEndDateTime>2026-12-05T23:59:00.000</PromotionEndDateTime>"
    "<PromotionStartHour/><PromotionEndHour/><PromotionDays/><RedemptionLimit>2</RedemptionLimit>"
    "<MinNoOfItemOffered>10</MinNoOfItemOffered><ClubID>0</ClubID><IsGiftItem>1</IsGiftItem>"
    "<AdditionalIsCoupon>0</AdditionalIsCoupon><AdditionalRestrictions/><Remarks/><Groups>"
    "<Group><GroupID>1</GroupID><MinPurchaseAmount>0.00</MinPurchaseAmount><DiscountType/>"
    "<PromotionItems>"
    + _rami_item("8718951626164", price="5.90", rate="67.04")
    + "</PromotionItems></Group></Groups></Promotion>"
)


def _sano_item(code: str) -> str:
    return (
        f"<PromotionItem><ItemCode>{code}</ItemCode><ItemType>1</ItemType>"
        "<RewardType>3</RewardType><MinQty>1</MinQty><MaxQty/><DiscountRate>9.17</DiscountRate>"
        "<DiscountedPrice>9.90</DiscountedPrice><DiscountedPricePerMida>2.829"
        "</DiscountedPricePerMida><bIsWeighted>0</bIsWeighted></PromotionItem>"
    )


# PromoFull7290058140886-001-001-20261129-001129, "סנו פרש מבשם ב9.90 מו2" (two of its four
# items): MaxQty empty, RedemptionLimit 2, MinQty 1. 7290108351590 lists at 10.90.
RAMI_SANO = (
    "<Promotion><PromotionUpdateTime>2026-11-11T00:00:00.000</PromotionUpdateTime>"
    "<AllowMultipleDiscounts>0</AllowMultipleDiscounts><PromotionID>0001422172</PromotionID>"
    "<PromotionDescription>סנו פרש מבשם ב9.90 מו2</PromotionDescription>"
    "<PromotionStartDateTime>2026-08-09T00:00:00.000</PromotionStartDateTime>"
    "<PromotionEndDateTime>2026-12-05T23:59:00.000</PromotionEndDateTime>"
    "<PromotionStartHour/><PromotionEndHour/><PromotionDays/><RedemptionLimit>2</RedemptionLimit>"
    "<MinNoOfItemOffered>10</MinNoOfItemOffered><ClubID>0</ClubID><IsGiftItem>1</IsGiftItem>"
    "<AdditionalIsCoupon>0</AdditionalIsCoupon><AdditionalRestrictions/><Remarks/><Groups>"
    "<Group><GroupID>1</GroupID><MinPurchaseAmount>0.00</MinPurchaseAmount><DiscountType/>"
    "<PromotionItems>"
    + _sano_item("7290014397538")
    + _sano_item("7290108351590")
    + "</PromotionItems></Group></Groups></Promotion>"
)

# PromoFull7290058140886-001-001-20261129-001129, "כוסות שתייה חמה 50/40 יח 4ב10 מו8" (one
# of its five items): MinQty 4, RedemptionLimit 2 -> 8 units.
RAMI_CUPS = (
    "<Promotion><PromotionUpdateTime>2026-06-14T00:00:00.000</PromotionUpdateTime>"
    "<AllowMultipleDiscounts>0</AllowMultipleDiscounts><PromotionID>0001392044</PromotionID>"
    "<PromotionDescription>כוסות שתייה חמה 50/40 יח 4ב10 מו8</PromotionDescription>"
    "<PromotionStartDateTime>2026-01-04T00:00:00.000</PromotionStartDateTime>"
    "<PromotionEndDateTime>2026-12-31T23:59:00.000</PromotionEndDateTime>"
    "<PromotionStartHour/><PromotionEndHour/><PromotionDays/><RedemptionLimit>2</RedemptionLimit>"
    "<MinNoOfItemOffered>10</MinNoOfItemOffered><ClubID>0</ClubID><IsGiftItem>4</IsGiftItem>"
    "<AdditionalIsCoupon>0</AdditionalIsCoupon><AdditionalRestrictions/><Remarks/><Groups>"
    "<Group><GroupID>1</GroupID><MinPurchaseAmount>0.00</MinPurchaseAmount><DiscountType/>"
    "<PromotionItems><PromotionItem><ItemCode>7290116055657</ItemCode><ItemType>1</ItemType>"
    "<RewardType>10</RewardType><MinQty>4</MinQty><MaxQty/><DiscountRate>48.98</DiscountRate>"
    "<DiscountedPrice>10.00</DiscountedPrice><DiscountedPricePerMida>2.500"
    "</DiscountedPricePerMida><bIsWeighted>0</bIsWeighted></PromotionItem></PromotionItems>"
    "</Group></Groups></Promotion>"
)


def _granola_item(code: str, *, reward_type: str, rate: str, price: str) -> str:
    return (
        f"<PromotionItem><ItemCode>{code}</ItemCode><ItemType>1</ItemType>"
        f"<RewardType>{reward_type}</RewardType><MinQty>1</MinQty><MaxQty/>"
        f"<DiscountRate>{rate}</DiscountRate><DiscountedPrice>{price}</DiscountedPrice>"
        "<DiscountedPricePerMida/><bIsWeighted>0</bIsWeighted></PromotionItem>"
    )


def _granola(remarks: str) -> str:
    # PromoFull7290803800003-000-001-20261129-004032, "גרנולה בטעמים  50% הנחה" (one of
    # its barcodes): Remarks "הזול מביניהם"; group 1 RewardType 0 at the list price 24.90,
    # group 2 RewardType 10 at 12.45 (50%).
    return (
        "<Promotion><PromotionUpdateTime>2026-11-25T11:15:00.000</PromotionUpdateTime>"
        "<AllowMultipleDiscounts>1</AllowMultipleDiscounts><PromotionID>376200</PromotionID>"
        "<PromotionDescription>גרנולה בטעמים  50% הנחה</PromotionDescription>"
        "<PromotionStartDateTime>2026-11-25T00:00:00.000</PromotionStartDateTime>"
        "<PromotionEndDateTime>2027-01-02T23:59:00.000</PromotionEndDateTime>"
        "<PromotionStartHour/><PromotionEndHour/><PromotionDays/>"
        "<RedemptionLimit>0</RedemptionLimit><MinNoOfItemOffered>10</MinNoOfItemOffered>"
        "<ClubID>0 - כלל הלקוחות</ClubID><IsGiftItem/><AdditionalIsCoupon>0</AdditionalIsCoupon>"
        f"<AdditionalRestrictions/><Remarks>{remarks}</Remarks><Groups>"
        "<Group><GroupID>1</GroupID><MinPurchaseAmount/><DiscountType/><PromotionItems>"
        + _granola_item("7290106771161", reward_type="0", rate="", price="24.90")
        + "</PromotionItems></Group><Group><GroupID>2</GroupID><MinPurchaseAmount/>"
        "<DiscountType/><PromotionItems>"
        + _granola_item("7290106771161", reward_type="10", rate="50", price="12.45")
        + "</PromotionItems></Group></Groups></Promotion>"
    )


# PromoFull7290661400001-001-001-20261129-042058: "א/שוקולד פרה/ביסקויט 100 גרם עלית 3ב20ש*"
# ends "2026-11-29T00:00:00.000" with PromotionEndHour 07:59:59 (file published 04:20).
MAHSANI_CHOCOLATE = (
    "<Promotion><PromotionUpdateTime>2026-11-24T09:13:44.000</PromotionUpdateTime>"
    "<AllowMultipleDiscounts>0</AllowMultipleDiscounts><PromotionID>3650545</PromotionID>"
    "<PromotionDescription>א/שוקולד פרה/ביסקויט 100 גרם עלית 3ב20ש*</PromotionDescription>"
    "<PromotionStartDateTime>2026-11-03T00:00:00.000</PromotionStartDateTime>"
    "<PromotionEndDateTime>2026-11-29T00:00:00.000</PromotionEndDateTime>"
    "<PromotionStartHour/><PromotionEndHour>07:59:59</PromotionEndHour><PromotionDays/>"
    "<RedemptionLimit/><MinNoOfItemOffered>10</MinNoOfItemOffered><ClubID>0</ClubID>"
    "<IsGiftItem>3</IsGiftItem><AdditionalIsCoupon>0</AdditionalIsCoupon>"
    "<AdditionalRestrictions/><Remarks></Remarks><Groups><Group><GroupID>1</GroupID>"
    "<MinPurchaseAmount/><DiscountType/><PromotionItems><PromotionItem>"
    "<ItemCode>7290000170053</ItemCode><ItemType>1</ItemType><RewardType>10</RewardType>"
    "<MinQty>3</MinQty><MaxQty/><DiscountRate>13.9</DiscountRate>"
    "<DiscountedPrice>20</DiscountedPrice><DiscountedPricePerMida>20</DiscountedPricePerMida>"
    "<bIsWeighted>0</bIsWeighted></PromotionItem></PromotionItems></Group></Groups></Promotion>"
)

# PromoFull7290661400001-001-001-20261129-042058: "W CARD/מלבי 5ב20ש" with ClubID 0, ends
# "2026-11-30T00:00:00.000" without an end hour.
MAHSANI_WCARD = (
    "<Promotion><PromotionUpdateTime>2026-11-24T09:29:01.000</PromotionUpdateTime>"
    "<AllowMultipleDiscounts>0</AllowMultipleDiscounts><PromotionID>4645739</PromotionID>"
    "<PromotionDescription>W CARD/מלבי 5ב20ש מוגבל 2מנות מוגבל 2מנות</PromotionDescription>"
    "<PromotionStartDateTime>2026-11-01T00:00:00.000</PromotionStartDateTime>"
    "<PromotionEndDateTime>2026-11-30T00:00:00.000</PromotionEndDateTime>"
    "<PromotionStartHour/><PromotionEndHour/><PromotionDays/><RedemptionLimit/>"
    "<MinNoOfItemOffered>10</MinNoOfItemOffered><ClubID>0</ClubID><IsGiftItem>8</IsGiftItem>"
    "<AdditionalIsCoupon>0</AdditionalIsCoupon><AdditionalRestrictions/><Remarks></Remarks>"
    "<Groups><Group><GroupID>2</GroupID><MinPurchaseAmount/><DiscountType/><PromotionItems>"
    "<PromotionItem><ItemCode>7290000554402</ItemCode><ItemType>1</ItemType>"
    "<RewardType>1</RewardType><MinQty>1</MinQty><MaxQty>8</MaxQty>"
    "<DiscountRate>42.03</DiscountRate><DiscountedPrice>4</DiscountedPrice>"
    "<DiscountedPricePerMida>2.5</DiscountedPricePerMida><bIsWeighted>0</bIsWeighted>"
    "</PromotionItem></PromotionItems></Group></Groups></Promotion>"
)


def test_min_purchase_amount_is_not_a_shelf_price() -> None:
    carrefour = parse_promos(
        promo_doc(CARREFOUR, "002", CARREFOUR_RICE), list_prices={"7290000211442": D("11.90")}
    )
    (rice,) = carrefour.promotions
    assert rice.discounted_price_per_unit is None and rice.discount_rate is None
    assert carrefour.stats.info_reasons[InfoReason.BASKET_THRESHOLD.value] == 1

    mahsani = parse_promos(
        promo_doc(MAHSANI, "001", MAHSANI_SPRAY), list_prices={"7290000288048": D("17.90")}
    )
    (spray,) = mahsani.promotions
    assert spray.discounted_price_per_unit is None and spray.discount_rate is None
    assert spray.barcodes == ("7290000288048",)

    # The threshold on group 1 covers the priced items of group 2.
    rami = parse_promos(
        promo_doc(RAMI, "001", RAMI_DOVE),
        list_prices={"7290116531946": D("14.90"), "8717163647196": D("14.90")},
    )
    (dove,) = rami.promotions
    assert dove.barcodes == ("7290116531946", "8717163647196")
    assert dove.discounted_price_per_unit is None and dove.discount_rate is None
    assert rami.stats.items_invalid == 1  # the all-zero group-1 row

    # Threshold only in the description ("מעל 99").
    colgate = parse_promos(
        promo_doc(RAMI, "001", RAMI_COLGATE), list_prices={"8718951626164": D("17.90")}
    )
    (row,) = colgate.promotions
    assert row.discounted_price_per_unit is None
    assert colgate.stats.info_reasons[InfoReason.BASKET_THRESHOLD.value] == 1

    # The same rows without the threshold are priced (the guard is what changed).
    unconditional = CARREFOUR_RICE.replace(
        "<MinPurchaseAmount>99.00</MinPurchaseAmount>",
        "<MinPurchaseAmount>0.00</MinPurchaseAmount>",
    )
    (plain,) = parse_promos(
        promo_doc(CARREFOUR, "002", unconditional), list_prices={"7290000211442": D("11.90")}
    ).promotions
    assert plain.discounted_price_per_unit == D("8.9000")


def test_classify_item_basket_threshold_and_buy_group() -> None:
    rami = adapter_for_slug("RAMI_LEVY")
    terms = _terms(min_qty=D(1), discounted_price=D("4.90"), discount_rate=D("67.11"))

    def classify(**kw: object):
        return classify_item(
            terms, description=None, coupon=False, list_price=D("14.90"), adapter=rami, **kw
        )

    assert classify().kind is PricingKind.FIXED
    assert classify(min_purchase=D(0)).kind is PricingKind.FIXED
    assert classify(min_purchase=D("75.00")).reason is InfoReason.BASKET_THRESHOLD
    assert classify(buy_group=True).reason is InfoReason.BUY_GROUP
    assert classify(remarks="הזול מביניהם").reason is InfoReason.SECOND_ITEM


def test_redemption_limit_caps_max_qty() -> None:
    sano = parse_promos(
        promo_doc(RAMI, "001", RAMI_SANO), list_prices={"7290108351590": D("10.90")}
    )
    (promo,) = sano.promotions
    assert promo.barcodes == ("7290108351590",)
    assert promo.discounted_price_per_unit == D("9.9000")
    assert promo.max_qty == D(2)  # 2 redemptions x MinQty 1
    # RedemptionLimit counts bundles: 2 x 4 = 8 units ("מו8").
    (cups,) = parse_promos(promo_doc(RAMI, "001", RAMI_CUPS)).promotions
    assert cups.min_qty == 4 and cups.max_qty == D(8)
    assert cups.discounted_price_per_unit == D("2.5000")
    # A published MaxQty wins over RedemptionLimit; RedemptionLimit 0 means no limit.
    (wcard,) = parse_promos(promo_doc(MAHSANI, "001", MAHSANI_WCARD)).promotions
    assert wcard.max_qty == D(8)
    (granola,) = parse_promos(promo_doc(YOHANANOF, "001", _granola(""))).promotions
    assert granola.max_qty is None


def test_second_item_in_remarks_and_buy_group() -> None:
    prices = {"7290106771161": D("24.90")}
    result = parse_promos(promo_doc(YOHANANOF, "001", _granola("הזול מביניהם")), list_prices=prices)
    (granola,) = result.promotions
    assert granola.discounted_price_per_unit is None and granola.discount_rate is None
    assert result.stats.info_reasons[InfoReason.SECOND_ITEM.value] == 1
    # Without the remark the RewardType 0 "buy" group alone keeps it unpriced.
    no_remark = parse_promos(promo_doc(YOHANANOF, "001", _granola("")), list_prices=prices)
    (granola,) = no_remark.promotions
    assert granola.discounted_price_per_unit is None and granola.discount_rate is None
    assert no_remark.stats.info_reasons[InfoReason.BUY_GROUP.value] == 1


def test_mahsani_midnight_dates_and_w_card_club() -> None:
    result = parse_promos(promo_doc(MAHSANI, "001", MAHSANI_CHOCOLATE, MAHSANI_WCARD))
    promos = by_code(result)
    chocolate = promos["3650545"]
    assert chocolate.starts_at == datetime(2026, 11, 3, tzinfo=ISRAEL_TZ)
    assert chocolate.ends_at == datetime(2026, 11, 29, 7, 59, 59, tzinfo=ISRAEL_TZ)
    wcard = promos["4645739"]
    assert wcard.ends_at == datetime(2026, 11, 30, 23, 59, 59, tzinfo=ISRAEL_TZ)
    # ClubID 0, but "W CARD" is the chain's credit-card club.
    assert wcard.raw_club_id == "0" and wcard.club_only is True
    # Other chains keep T00:00 literally (Rami Levy publishes real end times).
    (dove,) = parse_promos(promo_doc(RAMI, "001", RAMI_DOVE)).promotions
    assert dove.starts_at == datetime(2026, 10, 8, tzinfo=ISRAEL_TZ)
    assert dove.ends_at == datetime(2026, 12, 5, 10, 21, tzinfo=ISRAEL_TZ)
    assert get_adapter(RAMI).is_club_text("W CARD/מלבי") is False


def test_mahsani_fixture_has_no_promotion_ended_before_publication() -> None:
    for name_part in ("-001-001-", "-097-"):
        result = parse_fixture("MahsaniAShukNewSource", name_part)
        assert result.file_ts is not None
        ended = [p for p in result.promotions if p.ends_at and p.ends_at < result.file_ts]
        assert ended == [], name_part
