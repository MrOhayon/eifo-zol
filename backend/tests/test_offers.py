"""app.services.offers: the SQL ``best_public_price`` ranges must match app.services.pricing.

``best_public_ranges`` re-implements ``pricing.best_prices(..., club_allowed=False)`` in SQL
(search pages and favorites price many barcodes over every store in range). Every promotion
shape the pricing module distinguishes is seeded here, and the SQL result is compared with
the Python result for the same rows.

Needs TEST_DATABASE_URL (or --db-url); skipped without one (see conftest.py).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter
from app.models import Chain, Price, Product, Promotion, PromotionItem, Store
from app.services.offers import (
    best_public_ranges,
    current_offers,
    in_range_store_ids,
    promotions_by_offer,
)
from app.services.pricing import PromoTerms, best_prices

NOW = datetime.now(UTC)
CHAIN_CODE = "7290058140886"

# barcode suffix -> (list price, promo kwargs or None)
SHAPES: dict[str, tuple[str, dict | None]] = {
    "01": ("10.00", None),
    "02": ("10.00", {"min_qty": "1", "discounted_price": "8.50"}),
    "03": ("6.00", {"min_qty": "2", "discounted_price": "4.9950", "d": "2 ב-9.99"}),
    "04": ("4.00", {"min_qty": "3", "discounted_price": "3.3333", "d": "3 ב-10"}),
    "05": ("9.99", {"min_qty": "1", "discount_rate": "20"}),
    "06": ("9.99", {"min_qty": "0.01", "discount_rate": "15"}),
    "07": ("9.99", {"min_qty": "2", "discount_rate": "50"}),
    "08": ("10.00", {"min_qty": "1", "discounted_price": "5.00", "club_only": True}),
    "09": ("10.00", {"min_qty": "1", "discounted_price": "5.00", "reward_type": 0}),
    "10": ("10.00", {"min_qty": "1", "discounted_price": "5.00", "is_gift": True}),
    "11": ("10.00", {"min_qty": "1", "discounted_price": "0"}),
    "12": ("10.00", {"min_qty": "100", "discounted_price": "5.00"}),
    "13": ("10.00", {"min_qty": "1", "max_qty": "0", "discounted_price": "5.00"}),
    "14": ("10.00", {"min_qty": "1", "discounted_price": "5.00", "expired": True}),
    "15": ("10.00", {"min_qty": "1", "discounted_price": "12.00"}),
    "16": ("10.00", {"min_qty": "1", "max_qty": "1", "discounted_price": "7.25"}),
    "17": ("10.00", {"min_qty": None, "discounted_price": "6.66"}),
    "18": ("10.00", {"min_qty": "1", "discount_rate": "100"}),
    "19": ("10.00", {"min_qty": "1"}),
}


def _barcode(suffix: str) -> str:
    return f"72900000100{suffix}"


def _promotion(store_id: int, code: str, barcode: str, spec: dict) -> Promotion:
    expired = spec.get("expired", False)
    promo = Promotion(
        store_id=store_id,
        promo_code=code,
        description=spec.get("d", "מבצע"),
        reward_type=spec.get("reward_type", 1),
        min_qty=None if spec.get("min_qty") is None else D(spec["min_qty"]),
        max_qty=None if spec.get("max_qty") is None else D(spec["max_qty"]),
        discounted_price=None
        if spec.get("discounted_price") is None
        else D(spec["discounted_price"]),
        discount_rate=None
        if spec.get("discount_rate") is None
        else D(spec["discount_rate"]),
        club_only=spec.get("club_only", False),
        is_gift=spec.get("is_gift", False),
        starts_at=NOW - timedelta(days=3),
        ends_at=NOW - timedelta(days=1) if expired else NOW + timedelta(days=3),
    )
    promo.items = [PromotionItem(barcode=barcode)]
    return promo


@pytest.fixture
def shapes(db_session: Session) -> tuple[int, int]:
    s = db_session
    chain = Chain(chain_code=CHAIN_CODE, slug="RAMI_LEVY", name_he="רמי לוי")
    s.add(chain)
    s.flush()
    main = Store(chain_id=chain.id, store_code="001", name="ראשי", channel="store")
    plain = Store(chain_id=chain.id, store_code="002", name="בלי מבצעים")
    s.add_all([main, plain])
    s.flush()
    for suffix, (price, spec) in SHAPES.items():
        barcode = _barcode(suffix)
        s.add(Product(barcode=barcode, item_type=1, name_he=f"מוצר {suffix}"))
        s.flush()
        s.add(
            Price(
                store_id=main.id,
                barcode=barcode,
                price=D(price),
                observed_at=NOW - timedelta(days=1),
            )
        )
        # The plain store charges one shekel more than the main store's list price.
        s.add(
            Price(
                store_id=plain.id,
                barcode=barcode,
                price=D(price) + 1,
                observed_at=NOW - timedelta(days=1),
            )
        )
        if spec is not None:
            s.add(_promotion(main.id, f"P{suffix}", barcode, spec))
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return main.id, plain.id


def test_sql_best_public_price_matches_pricing(
    db_session: Session, shapes: tuple[int, int]
) -> None:
    main, plain = shapes
    codes = [_barcode(s) for s in SHAPES]
    loc = LocationFilter(channels=("store",))
    ranges = best_public_ranges(db_session, codes, loc, NOW, store_ids=[main])

    promos = db_session.execute(
        select(PromotionItem.barcode, Promotion)
        .join(Promotion, Promotion.id == PromotionItem.promotion_id)
        .where(Promotion.store_id == main)
    ).all()
    by_barcode = {barcode: [PromoTerms.from_row(p)] for barcode, p in promos}
    for suffix, (price, _) in SHAPES.items():
        barcode = _barcode(suffix)
        expected, _ = best_prices(D(price), by_barcode.get(barcode, []), False, at=NOW)
        got = ranges[barcode]
        assert (suffix, got.min_price) == (suffix, expected)
        assert got.max_price == expected
        assert got.store_count == 1

    # Spot checks of the shapes, so a shared mistake cannot hide.
    assert ranges[_barcode("02")].min_price == D("8.50")
    assert ranges[_barcode("03")].min_price == D("5.00")
    assert ranges[_barcode("04")].min_price == D("3.33")
    assert ranges[_barcode("05")].min_price == D("7.99")
    assert ranges[_barcode("06")].min_price == D("8.49")
    for ignored in ("07", "08", "09", "10", "11", "12", "13", "14", "15", "18", "19"):
        assert ranges[_barcode(ignored)].min_price == D(SHAPES[ignored][0]), ignored


def test_best_public_ranges_over_stores(
    db_session: Session, shapes: tuple[int, int]
) -> None:
    main, plain = shapes
    loc = LocationFilter(channels=("store",))
    assert sorted(in_range_store_ids(db_session, loc)) == sorted([main, plain])
    ranges = best_public_ranges(db_session, [_barcode("02"), _barcode("01")], loc, NOW)
    assert ranges[_barcode("02")].min_price == D("8.50")
    assert ranges[_barcode("02")].max_price == D("11.00")
    assert ranges[_barcode("02")].store_count == 2
    assert ranges[_barcode("01")].min_price == D("10.00")
    assert best_public_ranges(db_session, ["7299999999999"], loc, NOW) == {}
    assert best_public_ranges(db_session, [], loc, NOW) == {}


def test_offer_lookups(db_session: Session, shapes: tuple[int, int]) -> None:
    main, plain = shapes
    codes = [_barcode("16"), _barcode("01")]
    offers = current_offers(db_session, codes, [main, plain])
    assert offers[(main, _barcode("16"))] == D("10.00")
    assert offers[(plain, _barcode("01"))] == D("11.00")
    promos = promotions_by_offer(db_session, codes, [main, plain], NOW)
    assert list(promos) == [(main, _barcode("16"))]
    (promo,) = promos[(main, _barcode("16"))]
    assert promo.max_qty == D("1")
    assert promo.discounted_price == D("7.25")
    club = promotions_by_offer(db_session, [_barcode("08")], [main], NOW)
    assert club[(main, _barcode("08"))][0].club_only is True
    assert (
        promotions_by_offer(db_session, [_barcode("08")], [main], NOW, public_only=True)
        == {}
    )
