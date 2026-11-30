"""Basket optimizer: service-level and HTTP integration tests against PostgreSQL.

Needs TEST_DATABASE_URL (or --db-url); skipped without one (see conftest.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter
from app.core.config import settings
from app.models import Chain, Price, Product, Promotion, PromotionItem, Store
from app.services.basket import compute_basket, merge_items

NOW = datetime.now(UTC)
A_CODE = "7290058140886"
B_CODE = "7290027600007"
MILK = "7290000000017"
BREAD = "7290000000024"
INT_A = f"int:{A_CODE}:123"
INT_B = f"int:{B_CODE}:123"
UNKNOWN = "7299999999999"

# Jerusalem-ish origin; B1 is about 1.5 km away, FAR is in Beit Shemesh (~22 km).
ORIGIN = (31.7800, 35.2200)


@dataclass
class World:
    chain_a: int
    chain_b: int
    a1: int
    b1: int
    b_online: int
    far: int
    milk_promo_a1: int
    bread_club_b1: int


def _store(
    chain_id: int, code: str, name: str, lat: float | None, lon: float | None, **kw
) -> Store:
    geom = None if lat is None else f"SRID=4326;POINT({lon} {lat})"
    return Store(chain_id=chain_id, store_code=code, name=name, geom=geom, **kw)


def _price(store_id: int, barcode: str, price: str, days_ago: float = 1) -> Price:
    return Price(
        store_id=store_id,
        barcode=barcode,
        price=D(price),
        observed_at=NOW - timedelta(days=days_ago),
    )


def _promo(store_id: int, code: str, barcodes: list[str], **kw) -> Promotion:
    promo = Promotion(
        store_id=store_id,
        promo_code=code,
        starts_at=kw.pop("starts_at", NOW - timedelta(days=3)),
        ends_at=kw.pop("ends_at", NOW + timedelta(days=3)),
        **kw,
    )
    promo.items = [PromotionItem(barcode=b) for b in barcodes]
    return promo


@pytest.fixture
def world(db_session: Session) -> World:
    s = db_session
    chain_a = Chain(chain_code=A_CODE, slug="RAMI_LEVY", name_he="רמי לוי")
    chain_b = Chain(chain_code=B_CODE, slug="SHUFERSAL", name_he="שופרסל")
    s.add_all([chain_a, chain_b])
    s.flush()

    a1 = _store(chain_a.id, "001", "רמי לוי תלפיות", *ORIGIN, city="ירושלים")
    b1 = _store(chain_b.id, "036", "שופרסל דיל", 31.7900, 35.2300, city="ירושלים")
    b_online = _store(chain_b.id, "999", "שופרסל אונליין", None, None, channel="online")
    far = _store(chain_a.id, "050", "רמי לוי בית שמש", 31.7500, 34.9900, city="בית שמש")
    empty = _store(chain_a.id, "060", "רמי לוי ריק", 31.7810, 35.2210)
    s.add_all([a1, b1, b_online, far, empty])
    s.flush()

    s.add_all(
        [
            Product(barcode=MILK, item_type=1, name_he="חלב 3% 1 ליטר"),
            Product(barcode=BREAD, item_type=1, name_he="לחם אחיד"),
            Product(barcode=INT_A, item_type=0, chain_id=chain_a.id, name_he="עגבניות"),
            Product(barcode=INT_B, item_type=0, chain_id=chain_b.id, name_he="עגבניות"),
        ]
    )
    s.flush()

    s.add_all(
        [
            # A1: the latest milk row wins (7.00 ten days ago -> 6.00 now).
            _price(a1.id, MILK, "7.00", days_ago=10),
            _price(a1.id, MILK, "6.00"),
            _price(a1.id, BREAD, "10.00"),
            _price(a1.id, INT_A, "5.00"),
            # B1: no INT_A of its own. A stray INT_A row at chain B must never match.
            _price(b1.id, MILK, "5.50"),
            _price(b1.id, BREAD, "9.00"),
            _price(b1.id, INT_A, "0.10"),
            _price(b1.id, INT_B, "4.00"),
            # Online store of chain B: milk only.
            _price(b_online.id, MILK, "5.00"),
            # Out of range.
            _price(far.id, MILK, "1.00"),
            _price(far.id, BREAD, "1.00"),
        ]
    )
    s.flush()

    milk_promo_a1 = _promo(
        a1.id,
        "P-MILK-2",
        [MILK],
        description="2 ב-10 חלב",
        min_qty=D("2"),
        discounted_price=D("5.00"),
        reward_type=10,
    )
    bread_club_b1 = _promo(
        b1.id,
        "P-BREAD-CLUB",
        [BREAD],
        description="מחיר מועדון לחם",
        min_qty=D("1"),
        discounted_price=D("7.00"),
        club_only=True,
        reward_type=3,
    )
    expired_b1 = _promo(
        b1.id,
        "P-MILK-OLD",
        [MILK],
        description="ישן",
        min_qty=D("1"),
        discounted_price=D("1.00"),
        ends_at=NOW - timedelta(days=1),
    )
    no_promo_b1 = _promo(
        b1.id,
        "P-RT0",
        [MILK],
        description="קנה 8 קבל מתנה",
        min_qty=D("1"),
        discounted_price=D("2.00"),
        reward_type=0,
    )
    s.add_all([milk_promo_a1, bread_club_b1, expired_b1, no_promo_b1])
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))

    return World(
        chain_a=chain_a.id,
        chain_b=chain_b.id,
        a1=a1.id,
        b1=b1.id,
        b_online=b_online.id,
        far=far.id,
        milk_promo_a1=milk_promo_a1.id,
        bread_club_b1=bread_club_b1.id,
    )


ITEMS = [(MILK, D("2")), (BREAD, D("1")), (INT_A, D("1")), (UNKNOWN, D("1"))]


def _loc(**kw) -> LocationFilter:
    base = {"lat": ORIGIN[0], "lon": ORIGIN[1], "radius_km": 10.0}
    base.update(kw)
    return LocationFilter(**base)


def test_merge_items() -> None:
    merged = merge_items(
        [(" 123 ", D("1")), ("456", D("2")), ("123", D("1.5")), ("", D(1))]
    )
    assert merged == {"123": D("2.5"), "456": D("2")}
    assert list(merged) == ["123", "456"]


def test_basket_ranking_and_lines(db_session: Session, world: World) -> None:
    result = compute_basket(db_session, ITEMS, _loc(), [], penalty=D("25.00"))
    assert result.items_count == 4
    ids = [s.store.id for s in result.stores]
    # FAR is out of range, the empty store sells nothing requested.
    assert ids == [world.a1, world.b1, world.b_online]

    a1, b1, online = result.stores
    # A1: milk 2 ב-10 -> 10.00, bread 10.00, INT_A 5.00; UNKNOWN missing.
    assert a1.total == D("25.00")
    assert a1.missing == [UNKNOWN]
    assert a1.available_count == 3
    assert a1.penalty == D("25.00")
    assert a1.score == D("50.00")
    milk = a1.lines[0]
    assert (milk.barcode, milk.qty, milk.unit_price, milk.line_total) == (
        MILK,
        D("2"),
        D("6.00"),
        D("10.00"),
    )
    assert milk.name_he == "חלב 3% 1 ליטר"
    assert milk.promo_applied is not None
    assert milk.promo_applied.id == world.milk_promo_a1
    assert milk.promo_applied.discounted_price == D("5.00")
    assert milk.promo_applied.min_qty == D("2")
    assert [line.barcode for line in a1.lines] == [MILK, BREAD, INT_A]
    assert a1.store.chain_name == "רמי לוי"
    assert a1.store.distance_km == pytest.approx(0.0, abs=0.01)
    assert a1.store.lat == pytest.approx(ORIGIN[0])
    assert a1.store.lon == pytest.approx(ORIGIN[1])

    # B1: the A1 milk promo, the expired promo and the RewardType 0 row do not apply;
    # the club promo is not allowed; the stray INT_A row of chain B is ignored.
    assert b1.total == D("20.00")
    assert b1.missing == [INT_A, UNKNOWN]
    assert b1.score == D("70.00")
    assert all(line.promo_applied is None for line in b1.lines)
    assert 1.0 < b1.store.distance_km < 2.0

    # Online: always included, no distance.
    assert online.store.channel == "online"
    assert online.store.distance_km is None
    assert online.total == D("10.00")
    assert online.missing == [BREAD, INT_A, UNKNOWN]
    assert online.score == D("85.00")


def test_basket_club_chain(db_session: Session, world: World) -> None:
    result = compute_basket(
        db_session, ITEMS, _loc(), [world.chain_b], penalty=D("25.00")
    )
    b1 = next(s for s in result.stores if s.store.id == world.b1)
    bread = next(line for line in b1.lines if line.barcode == BREAD)
    assert bread.line_total == D("7.00")
    assert bread.promo_applied is not None
    assert bread.promo_applied.id == world.bread_club_b1
    assert bread.promo_applied.club_only is True
    assert b1.total == D("18.00")


def test_basket_promo_respects_its_window(db_session: Session, world: World) -> None:
    later = NOW + timedelta(days=5)  # milk promo at A1 ended
    result = compute_basket(db_session, ITEMS, _loc(), [], at=later)
    a1 = next(s for s in result.stores if s.store.id == world.a1)
    assert a1.lines[0].line_total == D("12.00")
    assert a1.lines[0].promo_applied is None


def test_basket_channels(db_session: Session, world: World) -> None:
    stores_only = compute_basket(db_session, ITEMS, _loc(channels=("store",)), [])
    assert world.b_online not in {s.store.id for s in stores_only.stores}
    online_only = compute_basket(db_session, ITEMS, _loc(channels=("online",)), [])
    assert [s.store.id for s in online_only.stores] == [world.b_online]


def test_basket_radius_and_no_location(db_session: Session, world: World) -> None:
    wide = compute_basket(db_session, ITEMS, _loc(radius_km=50.0), [])
    assert world.far in {s.store.id for s in wide.stores}
    # FAR sells milk and bread for 1.00 each but misses 2 items:
    # 2.00 + 1.00 + 2 * 25 = 53.00 > A1 50.00.
    assert wide.stores[0].store.id == world.a1
    anywhere = compute_basket(db_session, ITEMS, LocationFilter(), [])
    far = next(s for s in anywhere.stores if s.store.id == world.far)
    assert far.store.distance_km is None


def test_basket_city_filter(db_session: Session, world: World) -> None:
    result = compute_basket(
        db_session, ITEMS, LocationFilter(city="ירושלים", channels=("store",)), []
    )
    assert {s.store.id for s in result.stores} == {world.a1, world.b1}


def test_basket_ranking_ties_break_on_distance(
    db_session: Session, world: World
) -> None:
    result = compute_basket(db_session, [(BREAD, D("1"))], _loc(radius_km=50.0), [])
    # FAR 1.00 first; then B1 9.00, A1 10.00.
    assert [s.store.id for s in result.stores] == [world.far, world.b1, world.a1]


def test_basket_limit(db_session: Session, world: World) -> None:
    result = compute_basket(db_session, ITEMS, _loc(), [], limit=1)
    assert [s.store.id for s in result.stores] == [world.a1]


def test_basket_nothing_found(db_session: Session, world: World) -> None:
    result = compute_basket(db_session, [(UNKNOWN, D("1"))], _loc(), [])
    assert result.stores == []
    assert result.items_count == 1


def test_basket_empty_items(db_session: Session) -> None:
    assert compute_basket(db_session, [], _loc(), []).items_count == 0


def test_post_basket_http(
    client, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "missing_item_penalty", D("25.00"))
    body = {
        "items": [
            {"barcode": MILK, "qty": "1"},
            {"barcode": MILK, "qty": "1"},
            {"barcode": BREAD, "qty": "1"},
        ],
        "lat": ORIGIN[0],
        "lon": ORIGIN[1],
        "radius_km": 10,
        "channels": ["store", "online"],
        "club_chains": [world.chain_b],
    }
    response = client.post("/v1/basket", json=body)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/json")
    data = response.json()
    assert data["items_count"] == 2
    first = data["stores"][0]
    # B1 with club: milk 11.00 + bread 7.00 = 18.00 beats A1 10.00 + 10.00.
    assert first["store"]["id"] == world.b1
    assert first["store"]["chain_name"] == "שופרסל"
    assert first["total"] == "18.00"
    assert first["penalty"] == "25.00"
    assert first["score"] == "18.00"
    assert first["missing"] == []
    assert first["available_count"] == 2
    milk, bread = first["lines"]
    assert milk == {
        "barcode": MILK,
        "name_he": "חלב 3% 1 ליטר",
        "qty": "2",
        "unit_price": "5.50",
        "line_total": "11.00",
        "promo_applied": None,
    }
    assert bread["promo_applied"]["discounted_price"] == "7.00"
    assert bread["promo_applied"]["min_qty"] == "1"
    assert bread["promo_applied"]["club_only"] is True
    second = data["stores"][1]
    assert second["store"]["id"] == world.a1
    assert second["lines"][0]["promo_applied"]["description"] == "2 ב-10 חלב"
    assert second["total"] == "20.00"


@pytest.mark.parametrize(
    "body",
    [
        {"items": []},
        {"items": [{"barcode": MILK, "qty": "0"}]},
        {"items": [{"barcode": MILK, "qty": "1"}], "lat": 31.7},
        {"items": [{"barcode": MILK, "qty": "1"}], "radius_km": 51},
        {"items": [{"barcode": MILK, "qty": "1"}], "channels": ["bus"]},
    ],
)
def test_post_basket_validation(client, body: dict) -> None:
    response = client.post("/v1/basket", json=body)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


def test_basket_enforces_promo_max_qty(db_session: Session, world: World) -> None:
    """A promo capped at one unit prices only that unit; the rest pay list price."""
    capped = _promo(
        world.b1,
        "P-BREAD-MAX1",
        [BREAD],
        description="דיל שלי",
        min_qty=D("1"),
        max_qty=D("1"),
        discounted_price=D("4.00"),
        reward_type=10,
    )
    db_session.add(capped)
    db_session.flush()
    result = compute_basket(db_session, [(BREAD, D("3"))], _loc(), [])
    b1 = next(s for s in result.stores if s.store.id == world.b1)
    bread = b1.lines[0]
    # One unit at 4.00, two at the 9.00 list price.
    assert bread.line_total == D("22.00")
    assert bread.promo_applied is not None
    assert bread.promo_applied.id == capped.id
    assert b1.total == D("22.00")


def test_basket_ranks_every_store_before_the_cut(
    db_session: Session, world: World
) -> None:
    """limit keeps the best stores of the whole range, not the first ones read."""
    full = compute_basket(db_session, ITEMS, _loc(), [], penalty=D("25.00"))
    top = compute_basket(db_session, ITEMS, _loc(), [], penalty=D("25.00"), limit=2)
    assert [s.store.id for s in top.stores] == [s.store.id for s in full.stores[:2]]
    assert top.stores[0].model_dump() == full.stores[0].model_dump()
