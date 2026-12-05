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
from app.services.basket import QueryItem, compute_basket, merge_items, merge_slots
from app.services.basket_match import query_patterns, word_forms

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
    empty: int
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
        empty=empty.id,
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


# --- Free-text items (``q``) -------------------------------------------------------------

BAMBA80 = "7290000066318"
BAMBA60 = "7290000066325"
BAMBA200 = "7290000066332"
BAMBA_NOUGAT60 = "7290000066349"
PROTEIN = "7290000000031"
SPICE = "7290000000048"
CHOCOLATE = "7290000000055"


@dataclass
class QWorld:
    base: World
    online_bamba_promo: int


@pytest.fixture
def q_world(db_session: Session, world: World) -> QWorld:
    """Adds snacks and look-alike names to ``world``.

    * BAMBA80 (global barcode) at A1 and B1: the reference for "במבה".
    * The online store has no BAMBA80, only other packs: 60 g (5.00, promo 3.00),
      60 g nougat (4.50) and 200 g (3.00).
    * Look-alikes: "חלבון..." at the otherwise empty store, "תבלין לפרגיות" and
      "שוקולד מריר" at A1.
    """
    s = db_session
    gram = {"unit_type": "גרם", "item_type": 1}
    s.add_all(
        [
            Product(barcode=BAMBA80, name_he="במבה 80 גרם", unit_qty=D("80"), **gram),
            Product(barcode=BAMBA60, name_he="במבה 60 גרם", unit_qty=D("60"), **gram),
            Product(
                barcode=BAMBA_NOUGAT60,
                name_he="במבה נוגט 60 גרם",
                unit_qty=D("60"),
                **gram,
            ),
            Product(
                barcode=BAMBA200, name_he="במבה 200 גרם", unit_qty=D("200"), **gram
            ),
            Product(barcode=PROTEIN, name_he="חלבון מי גבינה", **gram),
            Product(barcode=SPICE, name_he="תבלין לפרגיות", **gram),
            Product(barcode=CHOCOLATE, name_he="שוקולד מריר", **gram),
        ]
    )
    s.flush()
    b = world
    s.add_all(
        [
            _price(b.a1, BAMBA80, "5.00"),
            _price(b.b1, BAMBA80, "4.50"),
            _price(b.b_online, BAMBA60, "5.00"),
            _price(b.b_online, BAMBA_NOUGAT60, "4.50"),
            _price(b.b_online, BAMBA200, "3.00"),
            _price(b.empty, PROTEIN, "30.00"),
            _price(b.a1, SPICE, "8.00"),
            _price(b.a1, CHOCOLATE, "6.00"),
        ]
    )
    s.flush()
    promo = _promo(
        b.b_online,
        "P-BAMBA60",
        [BAMBA60],
        description="במבה 60 ב-3",
        min_qty=D("1"),
        discounted_price=D("3.00"),
        reward_type=10,
    )
    s.add(promo)
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return QWorld(base=world, online_bamba_promo=promo.id)


def _q(q: str, qty: str = "1", unit: str | None = None) -> QueryItem:
    return QueryItem(q=q, qty=D(qty), unit=unit)


def _by_store(result) -> dict:
    return {s.store.id: s for s in result.stores}


def test_word_forms_and_patterns() -> None:
    import re

    # Plene spelling "עגבנייה" (Victory) and the construct "ביצי" ("12 ביצי משק L").
    assert word_forms("עגבניות") == ("עגבניות", "עגבניה", "עגבנית", "עגבנייה")
    assert word_forms("עגבנייה")[-1] == "עגבניה"
    assert word_forms("מלפפון") == ("מלפפון", "מלפפונים")
    assert word_forms("סטייקים") == ("סטייקים", "סטייק", "סטייקי")
    assert word_forms("ביצים") == ("ביצים", "ביץ", "ביצי")
    assert word_forms("חלב") == ("חלב",)  # too short to inflect
    assert word_forms("עלים") == ("עלים",)  # the stem "על" is a preposition
    assert word_forms("3%") == ("3%",)

    def buckets(q: str, name: str) -> list[bool]:
        pat = query_patterns(q)
        assert pat is not None
        hits = [
            all(re.search(t, name) for t in pat.tokens),
            bool(re.search(pat.exact, name)),
            bool(re.search(pat.prefix, name)),
            bool(re.search(pat.phrase, name)),
        ]
        return hits

    # match, exact name, starts with, phrase
    assert buckets("חלב", "חלב 3% 1 ליטר") == [True, False, True, True]
    assert buckets("חלב", "שוקולד חלב") == [True, False, False, True]
    assert buckets("חלב", "חלבון מי גבינה")[0] is False
    assert buckets("פרגיות", "תבלין לפרגיות")[0] is False
    assert buckets("עגבניות", "עגבניה.") == [True, True, True, True]
    assert buckets("חלב 3%", "חלב תנובה 3% 1 ליטר") == [True, False, False, False]
    assert buckets("חלב 3%", "חלב  3% 1 ליטר")[2] is True
    # Regex and LIKE metacharacters in q are literal.
    pat = query_patterns("a.b (x)")
    assert pat is not None
    assert pat.case_insensitive
    assert re.search(pat.phrase, "a.b (x)")
    assert not re.search(pat.phrase, "aXb (x)")
    assert query_patterns("חלב 3%").likes == ("%חלב%", "%3\\%%")
    assert query_patterns("   ") is None


def test_merge_slots() -> None:
    slots = merge_slots(
        [(MILK, D("1")), _q(" במבה  80 "), (MILK, D("1")), _q("במבה 80", "2"), _q(" ")]
    )
    assert [(s.barcode, s.query, s.qty) for s in slots] == [
        (MILK, None, D("2")),
        (None, "במבה 80", D("3")),
    ]
    # A query never merges with a barcode of the same text.
    assert len(merge_slots([("1234567", D(1)), _q("1234567")])) == 2


def test_q_branded_matches_same_barcode_in_two_chains(
    db_session: Session, q_world: QWorld
) -> None:
    w = q_world.base
    result = compute_basket(db_session, [_q("במבה")], _loc(), [], penalty=D("25"))
    stores = _by_store(result)
    for store_id, price in ((w.a1, "5.00"), (w.b1, "4.50")):
        (line,) = stores[store_id].lines
        assert (line.barcode, line.match, line.query) == (BAMBA80, "exact", "במבה")
        assert line.name_he == "במבה 80 גרם"
        assert line.unit_price == D(price)
        assert stores[store_id].missing == []


def test_q_substitute_closest_size_then_effective_price(
    db_session: Session, q_world: QWorld
) -> None:
    w = q_world.base
    result = compute_basket(db_session, [_q("במבה")], _loc(), [])
    (line,) = _by_store(result)[w.b_online].lines
    # 60 g beats 200 g on size (closer to the 80 g reference) although 200 g is cheaper;
    # of the two 60 g packs the promo makes "במבה 60 גרם" cheaper than the nougat 4.50.
    assert (line.barcode, line.match) == (BAMBA60, "similar")
    assert line.unit_price == D("5.00")
    assert line.line_total == D("3.00")
    assert line.promo_applied is not None
    assert line.promo_applied.id == q_world.online_bamba_promo


def test_q_fresh_item_by_internal_codes(db_session: Session, world: World) -> None:
    result = compute_basket(
        db_session, [_q("עגבניות", "2")], _loc(), [], penalty=D("25")
    )
    stores = _by_store(result)
    # INT_A and INT_B tie on store count (the stray INT_A row at chain B never counts):
    # the reference is the lower barcode, INT_B.
    (b1_line,) = stores[world.b1].lines
    assert (b1_line.barcode, b1_line.match) == (INT_B, "exact")
    assert (b1_line.unit_price, b1_line.line_total) == (D("4.00"), D("8.00"))
    (a1_line,) = stores[world.a1].lines
    assert (a1_line.barcode, a1_line.match) == (INT_A, "similar")
    assert a1_line.line_total == D("10.00")
    assert world.b_online not in stores
    # Singular finds the plural name.
    single = compute_basket(db_session, [_q("עגבניה")], _loc(), [])
    assert {s.store.id for s in single.stores} == {world.a1, world.b1}


def test_q_without_match_is_missing(db_session: Session, q_world: QWorld) -> None:
    w = q_world.base
    nothing = compute_basket(db_session, [_q("קוויאר")], _loc(), [])
    assert nothing.stores == []
    assert nothing.items_count == 1
    result = compute_basket(
        db_session, [(BREAD, D("1")), _q("קוויאר")], _loc(), [], penalty=D("25")
    )
    stores = _by_store(result)
    assert stores[w.b1].missing == ["קוויאר"]
    assert stores[w.b1].score == D("34.00")


def test_q_never_matches_part_of_a_longer_word(
    db_session: Session, q_world: QWorld
) -> None:
    w = q_world.base
    # "חלבון" at the otherwise empty store is not milk; it is listed only because of the
    # PROTEIN barcode, with "חלב" missing.
    result = compute_basket(
        db_session, [_q("חלב"), (PROTEIN, D("1"))], _loc(), [], penalty=D("25")
    )
    empty = _by_store(result)[w.empty]
    assert empty.missing == ["חלב"]
    assert [line.barcode for line in empty.lines] == [PROTEIN]
    assert _by_store(result)[w.a1].lines[0].barcode == MILK
    # "לפרגיות" is not "פרגיות"; "שוקולד" is not "שוקו"; no fuzzy arm ("במבא").
    for q in ("פרגיות", "שוקו", "במבא"):
        assert compute_basket(db_session, [_q(q)], _loc(), []).stores == [], q


def test_q_mixed_with_barcodes(db_session: Session, q_world: QWorld) -> None:
    w = q_world.base
    result = compute_basket(
        db_session,
        [(MILK, D("2")), _q("במבה"), (INT_A, D("1")), _q("עגבניות")],
        _loc(),
        [],
        penalty=D("25"),
    )
    assert result.items_count == 4
    a1 = _by_store(result)[w.a1]
    assert [(x.barcode, x.query, x.match) for x in a1.lines] == [
        (MILK, None, None),
        (BAMBA80, "במבה", "exact"),
        (INT_A, None, None),
        (INT_A, "עגבניות", "similar"),
    ]
    # milk 2 ב-10 + bamba 5 + tomatoes 5 + 5
    assert a1.total == D("25.00")
    assert a1.missing == []
    b1 = _by_store(result)[w.b1]
    assert b1.missing == [INT_A]
    assert [x.barcode for x in b1.lines] == [MILK, BAMBA80, INT_B]


def test_post_basket_q_http(client, q_world: QWorld) -> None:
    w = q_world.base
    body = {
        "items": [
            {"barcode": BREAD, "qty": "1"},
            {"q": "  במבה ", "qty": "2"},
            {"q": "קוויאר", "qty": "1"},
        ],
        "lat": ORIGIN[0],
        "lon": ORIGIN[1],
        "radius_km": 10,
        "channels": ["store"],
    }
    response = client.post("/v1/basket", json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["items_count"] == 3
    assert data["stores_in_range"] >= len(data["stores"])
    b1 = next(s for s in data["stores"] if s["store"]["id"] == w.b1)
    assert b1["missing"] == ["קוויאר"]
    bread, bamba = b1["lines"]
    assert "query" not in bread and "match" not in bread
    assert bamba == {
        "barcode": BAMBA80,
        "name_he": "במבה 80 גרם",
        "qty": "2",
        "unit_price": "4.50",
        "line_total": "9.00",
        "promo_applied": None,
        "query": "במבה",
        "match": "exact",
        # names-4 / household-6: the priced pack's size.
        "unit_qty": "80",
        "unit_type": "גרם",
    }


@pytest.mark.parametrize(
    "item",
    [
        {"barcode": MILK, "q": "חלב", "qty": "1"},
        {"qty": "1"},
        {"q": "ח", "qty": "1"},
        {"q": "   ", "qty": "1"},
        {"q": "א" * 81, "qty": "1"},
        {"q": "חלב", "qty": "0"},
    ],
)
def test_post_basket_q_validation(client, item: dict) -> None:
    response = client.post("/v1/basket", json={"items": [item]})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


# --- Free-text matching on names taken from real chain files -------------------------------


@dataclass
class RWorld:
    base: World
    codes: dict[str, str]


# key: (name_he, unit_qty, unit_type, is_weighted, {store attr: price})
_REAL_ITEMS: dict[str, tuple[str, str | None, str | None, bool, dict[str, str]]] = {
    # "בשר טחון": the plant-based pack is the most widely sold match.
    "beyond": (
        "בשר טחון ביונד מיט 250",
        "250",
        "גרם",
        False,
        {"a1": "31.90", "b1": "30.90", "b_online": "34.90"},
    ),
    "beef_a": ('בשר טחון נקי 1 ק"ג', "1", "קילוגרם", False, {"a1": "57.90"}),
    "turkey_b": ("בשר הודו טחון", "500", "גרם", False, {"b1": "15.90"}),
    "beef_b": ("בשר בקר טחון קפוא", "500", "גרם", False, {"b1": "29.90"}),
    # "סטייקים": fries and fish share the word.
    "fries": (
        "סטייק צ'יפס קפוא 1.5",
        "1500",
        "גרם",
        False,
        {"a1": "24.90", "b1": "23.90", "b_online": "25.90"},
    ),
    "fish": ("סטייק דג טונה", "1", "קילוגרם", True, {"b1": "44.90"}),
    "entrecote": ("סטייק אנטריקוט טרי", "1", "קילוגרם", True, {"a1": "149.90"}),
    "chicken_steak": ("סטייק פרגיות עוף", "1", "קילוגרם", True, {"b1": "53.90"}),
    # "סוכר": golden sorts first by name, white is the plain (and cheaper) one.
    "golden": (
        "סוכר גולדן קלאסי",
        "1",
        "קילוגרם",
        False,
        {"a1": "14.90", "b1": "15.90"},
    ),
    "white": ('סוכר לבן 1 ק"ג', "1", "קילוגרם", False, {"a1": "4.90", "b1": "5.50"}),
    # "במבה": a filled variant sorts first; the family bag is cheapest per gram.
    "filled": ("במבה במילוי נוגט 60", "60", "גרם", False, {"a1": "4.50", "b1": "4.90"}),
    "plain80": (
        "במבה חטיף בוטנים 80",
        "80",
        "גרם",
        False,
        {"a1": "4.00", "b1": "4.90"},
    ),
    "plain200": (
        "במבה חטיף בוטנים 200",
        "200",
        "גרם",
        False,
        {"a1": "8.90", "b1": "8.90"},
    ),
    "plain300": (
        "במבה חטיף בוטנים 300",
        "300",
        "גרם",
        False,
        {"a1": "25.90", "b1": "27.90"},
    ),
    # "ביצים L": the reference names the size right after the noun; other chains don't.
    "eggs_ref": (
        "ביצים L 12 יח*",
        "12",
        "יחידות",
        False,
        {"a1": "14.54", "empty": "14.54"},
    ),
    "eggs_construct": (
        "12 ביצי משק טריות L לסר",
        "12",
        "יחידות",
        False,
        {"b1": "14.54"},
    ),
    "eggs_omega": ("30 ביצים L אומגה 3", "30", "יחידות", False, {"b1": "57.10"}),
    "eggs_18": ("ביצים 18 יח L פיקוח", "18", "יחידות", False, {"b_online": "21.80"}),
    "eggs_30": ("30 ביצים L", "30", "יחידות", False, {"b_online": "33.00"}),
    # "עגבניה" (plene spelling) at the online store, next to a pricier variety.
    "tomato_plene": ("עגבנייה ישראל", "1", "קילוגרם", True, {"b_online": "10.90"}),
    "tomato_maggi": ("עגבניות- מגי", "1", "קילוגרם", True, {"b_online": "15.00"}),
    # Zero-hit fallbacks.
    "doritos": ("דוריטוס חמוץ חריף 185", "185", "גרם", False, {"a1": "8.50"}),
    "mirinda_cans": ('מירינדה פחיות 6*330 מ"ל', "1.98", "ליטר", False, {"b1": "21.90"}),
    "mirinda_15": ("מירינדה 1.5 ליטר", "1.5", "ליטר", False, {"a1": "6.20"}),
    "sprite_15": ("ספרייט 1.5 ליטר", "1.5", "ליטר", False, {"a1": "6.00"}),
    "sprite_4pack": ("ספרייט 4*1.5 ליטר", "6", "ליטר", False, {"b1": "22.00"}),
}


@pytest.fixture
def r_world(db_session: Session, world: World) -> RWorld:
    s = db_session
    codes = {key: f"72900020{n:05d}" for n, key in enumerate(_REAL_ITEMS)}
    for key, (name, qty, unit, weighted, _) in _REAL_ITEMS.items():
        s.add(
            Product(
                barcode=codes[key],
                item_type=1,
                name_he=name,
                unit_qty=None if qty is None else D(qty),
                unit_type=unit,
                is_weighted=weighted,
            )
        )
    s.flush()
    for key, (*_, prices) in _REAL_ITEMS.items():
        for attr, price in prices.items():
            s.add(_price(getattr(world, attr), codes[key], price))
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return RWorld(base=world, codes=codes)


def _picked(db_session: Session, q: str, qty: str = "1") -> dict[int, tuple[str, str]]:
    """store id -> (picked key's barcode, match) for one ``q``."""
    result = compute_basket(db_session, [_q(q, qty)], _loc(), [], penalty=D("25"))
    return {
        s.store.id: (s.lines[0].barcode, s.lines[0].match)
        for s in result.stores
        if s.lines
    }


def test_q_never_picks_a_stand_in_and_minced_meat_means_beef(
    db_session: Session, r_world: RWorld
) -> None:
    w, c = r_world.base, r_world.codes
    picked = _picked(db_session, "בשר טחון")
    assert c["beyond"] not in {code for code, _ in picked.values()}
    assert picked[w.a1] == (c["beef_a"], "exact")
    # Beef beats the cheaper turkey; no plain-beef product online -> missing there.
    assert picked[w.b1] == (c["beef_b"], "similar")
    assert w.b_online not in picked
    # Asked for by name, the stand-in is fine.
    assert _picked(db_session, "בשר טחון ביונד")[w.a1] == (c["beyond"], "exact")


def test_q_steak_is_not_fries_or_fish(db_session: Session, r_world: RWorld) -> None:
    w, c = r_world.base, r_world.codes
    picked = _picked(db_session, "סטייקים", "2")
    assert picked[w.a1] == (c["entrecote"], "exact")
    # Only a chicken steak is left at B1: no beef steak, so the item is missing there
    # (round 4, P64: a chicken or fish "steak" is no steak).
    assert w.b1 not in picked
    assert w.b_online not in picked
    # Asked for by name, the chicken steak is found.
    assert _picked(db_session, "סטייק עוף")[w.b1][0] == c["chicken_steak"]
    assert _picked(db_session, "סטייק צ'יפס")[w.b1] == (c["fries"], "exact")


def test_q_reference_is_the_plain_item_in_a_regular_pack(
    db_session: Session, r_world: RWorld
) -> None:
    w, c = r_world.base, r_world.codes
    assert _picked(db_session, "סוכר")[w.a1] == (c["white"], "exact")
    # 200 g is cheapest per gram; 80 g is within the band and the cheapest pack; the
    # filled bamba is a variant and the 300 g bag is out of the band.
    assert _picked(db_session, "במבה")[w.b1] == (c["plain80"], "exact")
    assert _picked(db_session, "במבה במילוי")[w.a1] == (c["filled"], "exact")


def test_q_eggs_and_tomatoes_across_chain_spellings(
    db_session: Session, r_world: RWorld
) -> None:
    w, c = r_world.base, r_world.codes
    picked = _picked(db_session, "ביצים L")
    assert picked[w.a1] == (c["eggs_ref"], "exact")
    # "12 ביצי ... L": a leading count and the construct form; omega is a variant.
    assert picked[w.b1] == (c["eggs_construct"], "similar")
    # "ביצים 18 יח L" starts with the noun but not with the phrase: it still wins on
    # size over "30 ביצים L".
    assert picked[w.b_online] == (c["eggs_18"], "similar")
    online = _by_store(compute_basket(db_session, [_q("עגבניות")], _loc(), []))[
        w.b_online
    ]
    assert online.lines[0].barcode == c["tomato_plene"]


def test_q_zero_hit_falls_back_to_fewer_words(
    db_session: Session, r_world: RWorld
) -> None:
    w, c = r_world.base, r_world.codes
    result = compute_basket(
        db_session, [_q("דוריטוס סגול")], _loc(), [], penalty=D("25")
    )
    (line,) = _by_store(result)[w.a1].lines
    assert (line.barcode, line.match, line.query) == (
        c["doritos"],
        "similar",
        "דוריטוס סגול",
    )
    # A pack word also matches "6*330": the cans are the six-pack. A1 has no six-pack but
    # sells the single bottle: it gets six of them (qty-5), although B1 matched.
    picked = _picked(db_session, "שישית מירינדה")
    assert picked == {
        w.b1: (c["mirinda_cans"], "exact"),
        w.a1: (c["mirinda_15"], "similar"),
    }
    a1_line = _by_store(compute_basket(db_session, [_q("שישית מירינדה")], _loc(), []))[
        w.a1
    ].lines[0]
    assert (a1_line.qty, a1_line.line_total) == (D("6"), D("37.20"))
    # No six-pack anywhere: six single bottles, never another multi-pack times six.
    result = compute_basket(db_session, [_q("שישית ספרייט")], _loc(), [])
    stores = _by_store(result)
    assert w.b1 not in stores
    (line,) = stores[w.a1].lines
    assert (line.barcode, line.match, line.qty, line.line_total) == (
        c["sprite_15"],
        "similar",
        D("6"),
        D("36.00"),
    )


# --- Quantities, packs, ranking and matching fixes (family list, 2026-12) ------------------

from app.services.basket import BarcodeItem, priced_qty  # noqa: E402
from app.services.basket_match import (  # noqa: E402
    ProductShape,
    SizeHint,
    pack_count,
    product_shape,
    reduced_queries,
    split_size,
)
from app.services.names import display_manufacturer, display_name  # noqa: E402

# key: (name_he, unit_qty, unit_type, is_weighted, {store attr: price})
_FIX_ITEMS: dict[str, tuple[str, str | None, str | None, bool, dict[str, str]]] = {
    "eggs12": ("ביצים L 12 יח*", "12", "יחידות", False, {"a1": "14.54"}),
    # Rami Levy's row says 1 unit; the name says 12.
    "eggs_rami": ("ביצים 12 יח גדול L", "1", "יחידות", False, {"b1": "14.20"}),
    "bread900": ("לחם אחיד פרוס", "900", "גרם", False, {"a1": "8.30", "b1": "9.00"}),
    "steak": ("סטייק עין טרי", "1", "קילוגרם", True, {"a1": "89.90"}),
    "avocado": ("אבוקדו", "1", "קילוגרם", True, {"a1": "12.00"}),
    "potato": (
        "תפוח אדמה לבן ארוז",
        "1",
        "קילוגרם",
        True,
        {"a1": "4.90", "b1": "5.90"},
    ),
    "apple": ("תפוח עץ גאלה", "1", "קילוגרם", True, {"b1": "12.90"}),
    "beef_pack": ('בשר טחון נקי 1 ק"ג', "1", "קילוגרם", False, {"a1": "57.90"}),
    "beef_weighed": ("בשר טחון טרי", "1", "קילוגרם", True, {"b1": "79.90"}),
    "beef_500": ("בשר בקר טחון קפוא", "500", "גרם", False, {"b_online": "29.90"}),
    "beef_spiced": ("בשר בקר טחון מתובל", "500", "גרם", False, {"b_online": "25.00"}),
    "diaper3": ("טיטולים מידה3", "30", "יחידות", False, {"a1": "45.00"}),
    "diaper5": ("טיטולים פרימיום שלב 5", "30", "יחידות", False, {"b1": "40.00"}),
    "diaper6": ("חיתולים שלב 6 האגיס", "30", "יחידות", False, {"b1": "42.00"}),
    "chocolate_pack": (
        "מארז מילקי שוקולד",
        "4",
        "יחידות",
        False,
        {"a1": "10.00", "b1": "10.00", "b_online": "10.00"},
    ),
    "soap": ("סבון כלים אוקסי", "750", "מיליליטר", False, {"a1": "11.90"}),
    "dish_liquid": ("נוזל כלים פיירי לימון", "750", "מיליליטר", False, {"b1": "12.90"}),
    "coke15": ("קוקה קולה 1.5 ליטר", "1.5", "ליטר", False, {"a1": "7.50"}),
    "coke_diet6": ("קוקה קולה דייט 6*1.5", "9", "ליטר", False, {"b1": "45.90"}),
    "coke1": ("קוקה קולה 1 ליטר בודד", "1", "ליטר", False, {"b1": "6.50"}),
    "bamba80": (
        "במבה חטיף בוטנים אסם",
        "80",
        "גרם",
        False,
        {"a1": "4.00", "b1": "4.90"},
    ),
    "bamba_bbq": (
        "במבה מאנצ' ברביקיו 60",
        "60",
        "גרם",
        False,
        {"a1": "3.50", "b1": "3.90", "b_online": "4.20"},
    ),
    # One national shallot barcode at 2 stores vs dry onion under each chain's own code.
    "shallot": ("בצל שאלוט", "250", "גרם", False, {"a1": "6.90", "b1": "6.90"}),
    "onion_a": ("בצל יבש", "1", "קילוגרם", True, {"a1": "3.90"}),
    "onion_b": ("בצל יבש.", "1", "קילוגרם", True, {"b1": "2.90"}),
    "onion_c": ("בצל יבש", "1", "קילוגרם", True, {"b_online": "4.90"}),
}


@pytest.fixture
def x_world(db_session: Session, world: World) -> RWorld:
    s = db_session
    codes = {key: f"72900030{n:05d}" for n, key in enumerate(_FIX_ITEMS)}
    for key, (name, qty, unit, weighted, _) in _FIX_ITEMS.items():
        s.add(
            Product(
                barcode=codes[key],
                item_type=1,
                name_he=name,
                unit_qty=None if qty is None else D(qty),
                unit_type=unit,
                is_weighted=weighted,
            )
        )
    s.flush()
    for key, (*_, prices) in _FIX_ITEMS.items():
        for attr, price in prices.items():
            s.add(_price(getattr(world, attr), codes[key], price))
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return RWorld(base=world, codes=codes)


def _lines(db_session: Session, items: list, **kw) -> dict[int, list]:
    result = compute_basket(db_session, items, _loc(), [], penalty=D("25"), **kw)
    return {s.store.id: s.lines for s in result.stores}


def test_pack_count_and_shape() -> None:
    assert pack_count("ביצים L 12 יח*", D("12"), "יחידות") == 12
    assert pack_count("ביצים 12 יח גדול L", D("1"), "יחידות") == 12
    assert pack_count("12 ביצי משק טריות L", None, None) == 12
    assert pack_count("טונה בשמן 4*160ג", D("640"), "גרם") == 4
    assert pack_count("ספרייט 4*1.5 ליטר", D("6"), "ליטר") == 4
    assert pack_count("טונה סטארקיסט רביעיו", D("640"), "גרם") == 4
    assert pack_count("2 ליטר חלב", None, None) == 1
    assert pack_count("7 אפ 1.5 ליטר", D("1.5"), "ליטר") == 1
    assert pack_count("לחם אחיד פרוס", D("900"), "גרם") == 1
    assert product_shape("סטייק", D("1"), "קילוגרם", True) == ProductShape(
        True, "m", 1000.0, 1
    )
    assert product_shape("חלב", D("1"), "ליטר", False) == ProductShape(
        False, "v", 1000.0, 1
    )


def test_priced_qty_rules() -> None:
    eggs = ProductShape(False, "u", 12.0, 12)
    bread = ProductShape(False, "m", 900.0, 1)
    bottle = ProductShape(False, "v", 500.0, 1)
    weighed = ProductShape(True, "m", 1000.0, 1)
    four_pack = ProductShape(False, "m", 640.0, 4)
    eight_pack = ProductShape(False, "v", 1200.0, 8)
    half_kg = ProductShape(False, "m", 500.0, 1)

    def pq(qty: str, unit: str | None, shape: ProductShape, **kw) -> D:
        return priced_qty(D(qty), unit, shape, pieces=kw.pop("pieces", True), **kw)

    # qty-1 / branded-2: a count of pieces fills multi-packs.
    assert pq("12", None, eggs) == 1
    assert pq("2", None, eggs) == 2  # two cartons
    assert pq("30", "unit", eggs) == 3
    assert pq("4", None, four_pack) == 1
    assert pq("6", None, eight_pack) == 1
    # Barcode items keep "number of packs" unless they say pieces.
    assert pq("12", None, eggs, pieces=False) == 12
    assert pq("12", "unit", eggs, pieces=False) == 1
    # qty-2 / fresh-5 / promo-2: an amount buys whole packs; weighed goods take kg.
    assert pq("750", "g", bread) == 1
    assert pq("1500", "ml", bottle) == 3
    assert pq("0.5", "kg", weighed) == D("0.5")
    assert pq("500", "g", weighed) == D("0.5")
    assert pq("0.75", None, bread) == 1  # an older client's "750 גרם"
    assert pq("0.5", None, eggs) == 1
    assert pq("0.5", None, weighed) == D("0.5")
    # qty-4 / fresh-6: pieces of a weighed product use a typical piece weight.
    assert pq("2", "unit", weighed, piece_weight=D("0.3")) == D("0.6")
    assert pq("2", None, weighed) == 2  # unit-less: kg, as before
    # fresh-7: a substitute is bought for the reference's amount.
    assert pq("1", None, half_kg, exact=False, target_dim="m", target_size=1000.0) == 2
    assert pq("1", None, weighed, exact=False, target_dim="m", target_size=500.0) == D(
        "0.5"
    )
    assert pq("1", None, half_kg, exact=True, target_dim="m", target_size=1000.0) == 1
    # A small reference (a snack bag) is never bought as several smaller bags, and
    # 1.5 L is one 1 L bottle (branded-10 repro).
    bag = ProductShape(False, "m", 50.0, 1)
    assert pq("1", None, bag, exact=False, target_dim="m", target_size=210.0) == 1
    litre = ProductShape(False, "v", 1000.0, 1)
    assert pq("1", None, litre, exact=False, target_dim="v", target_size=1500.0) == 1
    # A size gap too big to bridge prices one pack (50 diapers vs a 1-unit row).
    one = ProductShape(False, "u", 1.0, 1)
    assert pq("1", None, one, exact=False, target_dim="u", target_size=42.0) == 1


def test_query_text_rules() -> None:
    import re

    # fresh-1: a construct plural before another word folds to the singular.
    assert {"תפוח", "תפוחים"} <= set(word_forms("תפוחי", construct=True))
    assert word_forms("ביסלי") == ("ביסלי", "ביסליים")
    # branded-5 / household-4: sizes leave the name tokens.
    assert split_size(["במבה", "80", "גרם"]) == (
        ["במבה"],
        ["80", "גרם"],
        SizeHint("m", 80),
    )
    assert split_size(["אקונומיקה", "4ל"])[2] == SizeHint("v", 4000)
    assert split_size(["קולה", "1.5"])[2] == SizeHint(None, 1.5)
    assert split_size(["טיטולים", "שלב", "3"])[2] is None
    # household-2/3: fallbacks keep the product noun and the size.
    assert reduced_queries("טיטולים שלב 3") == []
    assert reduced_queries("מארז טיטולים") == [("טיטולים", 1)]
    assert reduced_queries("סבון כלים 1 ליטר") == []
    assert reduced_queries("דוריטוס סגול") == [("דוריטוס", 1)]
    assert reduced_queries("שקיות סנדוויץ") == []  # never "סנדוויץ" alone
    assert product_shape("חיתולי במבינו 50יח מידה3", D("1"), "יחידות", False).size == 50
    assert reduced_queries("שלישיית משחת שיניים")[0] == ("משחת שיניים", 3)
    # fresh-2: apples are never potatoes; branded-3: diet and multi-packs are variants.
    pat = query_patterns("תפוחים")
    assert pat is not None and pat.exclude is not None
    assert re.search(pat.exclude, "תפוח אדמה לבן ארוז")
    assert not re.search(pat.exclude, "תפוח עץ גאלה")
    pat = query_patterns("קוקה קולה")
    assert pat is not None and pat.demote is not None
    assert re.search(pat.demote, "קוקה קולה דייט 1.5", re.I)
    assert re.search(pat.demote, "קוקה קולה 6*1.5")
    # household-2: an all-digit token only needs non-digits around it.
    pat = query_patterns("טיטולים שלב 3")
    assert pat is not None
    assert all(re.search(t, "טיטולים מידה3") for t in pat.tokens)
    assert not all(re.search(t, "טיטולים מידה 30") for t in pat.tokens)


def test_display_names() -> None:
    assert display_name("חלב טרי 3% 1 ליטר רמ") == "חלב טרי 3% 1 ליטר…"
    assert display_name("פסטה מסולסלים אסם 50", D("500")) == "פסטה מסולסלים אסם…"
    assert display_name("ביצים L 12 יח*") == "ביצים L 12 יח"
    assert display_name("פסטת ביצים 250 גרם -") == "פסטת ביצים 250 גרם"
    for kept in (
        'בשר טחון נקי 1 ק"ג מ',
        "גבינה צהובה 28% רמי",
        "סכינים חד פעמי 50 יח",
        "פרוטאין קולור 7.35 פ",
        "ביצים 18 יח L פיקוח מ.לסר",
    ):
        assert display_name(kept) == kept, kept
    assert display_manufacturer('א.ב. אברהם ביטון בע"') == "א.ב. אברהם ביטון"
    # Stored spellings: an escaped quote, a cut "בע", no quote at all.
    for stored in ('י.את.א.ברמן בע\\"מ', 'י.את.א.ברמן בע"\\מ', "י.את.א.ברמן בעמ"):
        assert display_manufacturer(stored) == "י.את.א.ברמן", stored
    assert display_manufacturer("מאפיית דוידוביץ ובניו בע") == "מאפיית דוידוביץ ובניו"
    assert display_manufacturer('המאפה של ד\\"ר מרק') == 'המאפה של ד"ר מרק'
    assert display_manufacturer("פירות בעמק") == "פירות בעמק"


def test_q_eggs_count_is_one_pack(db_session: Session, x_world: RWorld) -> None:
    """qty-1: "ביצים L" x 12 is one 12-pack, also when unit_qty says 1."""
    w, c = x_world.base, x_world.codes
    lines = _lines(db_session, [_q("ביצים L", "12")])
    (a1,) = lines[w.a1]
    assert (a1.barcode, a1.qty, a1.line_total) == (c["eggs12"], D("1"), D("14.54"))
    assert a1.name_he == "ביצים L 12 יח"  # names-5: the stray "*" is gone
    (b1,) = lines[w.b1]
    assert (b1.barcode, b1.qty, b1.line_total) == (c["eggs_rami"], D("1"), D("14.20"))
    # A barcode item stays "number of packs" unless it says it counts pieces.
    lines = _lines(db_session, [(c["eggs12"], D("2"))])
    assert lines[w.a1][0].qty == D("2")
    lines = _lines(db_session, [BarcodeItem(c["eggs12"], D("12"), "unit")])
    assert lines[w.a1][0].qty == D("1")


def test_q_amounts_buy_whole_packs(db_session: Session, x_world: RWorld) -> None:
    """qty-2 / fresh-5: 750 g of bread is one 900 g loaf; weighed goods take kg."""
    w, c = x_world.base, x_world.codes
    for items in ([_q("לחם פרוס", "750", "g")], [_q("לחם פרוס", "0.75")]):
        (line,) = _lines(db_session, items)[w.a1]
        assert (line.barcode, line.qty, line.line_total) == (
            c["bread900"],
            D("1"),
            D("8.30"),
        )
        assert line.is_weighted is None
    (line,) = _lines(db_session, [_q("אבוקדו", "500", "g")])[w.a1]
    assert (line.qty, line.line_total, line.is_weighted) == (D("0.5"), D("6.00"), True)


def test_q_weighed_pieces_and_unit_flag(db_session: Session, x_world: RWorld) -> None:
    """qty-4 / fresh-6: two steaks are about 0.6 kg, and the line says it is weighed."""
    w = x_world.base
    (line,) = _lines(db_session, [_q("סטייקים", "2", "unit")])[w.a1]
    assert (line.qty, line.line_total, line.is_weighted) == (D("0.6"), D("53.94"), True)
    (line,) = _lines(db_session, [_q("סטייקים", "2")])[w.a1]
    assert line.qty == D("2")


def test_q_unit_field_over_http(client, db_session: Session, x_world: RWorld) -> None:
    w = x_world.base
    # ranking-5: a city-centroid location is reported as such.
    db_session.execute(
        text("UPDATE stores SET geom_source = 'city' WHERE id = :id"), {"id": w.a1}
    )
    body = {
        "items": [
            {"q": "סטייקים", "qty": "2", "unit": "unit"},
            {"q": "לחם פרוס", "qty": "750", "unit": "g"},
        ],
        "lat": ORIGIN[0],
        "lon": ORIGIN[1],
        "radius_km": 10,
    }
    data = client.post("/v1/basket", json=body).json()
    a1 = next(s for s in data["stores"] if s["store"]["id"] == w.a1)
    steak, bread = a1["lines"]
    assert (steak["qty"], steak["is_weighted"]) == ("0.6", True)
    assert bread["qty"] == "1" and "is_weighted" not in bread
    assert a1["store"]["geom_source"] == "city"
    bad = client.post(
        "/v1/basket", json={"items": [{"q": "חלב", "qty": "1", "unit": "x"}]}
    )
    assert bad.status_code == 422


def test_q_size_in_text_is_a_size_hint(db_session: Session, x_world: RWorld) -> None:
    """branded-5 / branded-6: "במבה 80 גרם" finds the 80 g bag although its name lacks
    "80 גרם"; plain "במבה" is never the barbecue flavour."""
    w, c = x_world.base, x_world.codes
    for q in ("במבה 80 גרם", "במבה"):
        lines = _lines(db_session, [_q(q)])
        for store in (w.a1, w.b1):
            assert (lines[store][0].barcode, lines[store][0].match) == (
                c["bamba80"],
                "exact",
            ), (q, store)


def test_q_fresh_produce_words(db_session: Session, x_world: RWorld) -> None:
    """fresh-1, fresh-2, fresh-4."""
    w, c = x_world.base, x_world.codes
    lines = _lines(db_session, [_q("תפוחי אדמה")])
    assert lines[w.a1][0].barcode == c["potato"]
    assert lines[w.b1][0].barcode == c["potato"]
    lines = _lines(db_session, [_q("תפוחים")])
    assert w.a1 not in lines  # sells potatoes only
    assert lines[w.b1][0].barcode == c["apple"]
    # Dry onion under three chain codes beats one shallot barcode at two stores.
    lines = _lines(db_session, [_q("בצל")])
    assert lines[w.a1][0].barcode == c["onion_a"]
    assert (lines[w.b1][0].barcode, lines[w.b1][0].match) == (c["onion_b"], "exact")


def test_q_minced_meat_same_amount_and_plain(
    db_session: Session, x_world: RWorld
) -> None:
    """fresh-7 / fresh-8: a 1 kg reference is two 500 g packs or 1 kg weighed; seasoned
    meat is a variant."""
    w, c = x_world.base, x_world.codes
    lines = _lines(db_session, [_q("בשר טחון")])
    assert (lines[w.a1][0].barcode, lines[w.a1][0].match) == (c["beef_pack"], "exact")
    b1 = lines[w.b1][0]
    assert (b1.barcode, b1.qty, b1.line_total) == (
        c["beef_weighed"],
        D("1"),
        D("79.90"),
    )
    online = lines[w.b_online][0]
    assert (online.barcode, online.qty, online.line_total) == (
        c["beef_500"],
        D("2"),
        D("59.80"),
    )


def test_q_diaper_sizes_and_packs(db_session: Session, x_world: RWorld) -> None:
    """household-2 / household-3: a size is never swapped; "מארז" is not the product."""
    w, c = x_world.base, x_world.codes
    lines = _lines(db_session, [_q("טיטולים שלב 3")])
    assert lines[w.a1][0].barcode == c["diaper3"]
    assert w.b1 not in lines
    lines = _lines(db_session, [_q("חיתולים שלב 3")])
    assert set(lines) == {w.a1}
    lines = _lines(db_session, [_q("מארז טיטולים")])
    picked = {line[0].barcode for line in lines.values()}
    assert c["chocolate_pack"] not in picked
    assert c["diaper3"] in picked


def test_q_synonyms_fill_stores(db_session: Session, x_world: RWorld) -> None:
    """household-5: "סבון כלים" is "נוזל כלים" at a store that has no "סבון כלים"."""
    w, c = x_world.base, x_world.codes
    lines = _lines(db_session, [_q("סבון כלים")])
    assert (lines[w.a1][0].barcode, lines[w.a1][0].match) == (c["soap"], "exact")
    assert (lines[w.b1][0].barcode, lines[w.b1][0].match) == (
        c["dish_liquid"],
        "similar",
    )


def test_q_single_bottle_is_never_a_diet_six_pack(
    db_session: Session, x_world: RWorld
) -> None:
    """branded-3."""
    w, c = x_world.base, x_world.codes
    lines = _lines(db_session, [_q("קוקה קולה 1.5")])
    assert lines[w.a1][0].barcode == c["coke15"]
    assert lines[w.b1][0].barcode == c["coke1"]


def test_basket_coverage_ranks_before_price(db_session: Session, world: World) -> None:
    """ranking-2 / location-1: a store with fewer items never displaces a fuller one."""
    items = [(MILK, D("1")), (BREAD, D("1"))]
    # Without a penalty the online store (milk only, 5.00) has the lowest score.
    result = compute_basket(db_session, items, _loc(), [], penalty=D("0"), limit=2)
    assert {s.store.id for s in result.stores} == {world.a1, world.b1}
    assert [len(s.missing) for s in result.stores] == [0, 0]


# --- Round 2 fixes (family list, 2026-12-04) -----------------------------------------------

from app.services.basket import piece_kg  # noqa: E402

# key: (name_he, unit_qty, unit_type, is_weighted, {store attr: price})
_R2_ITEMS: dict[str, tuple[str, str | None, str | None, bool, dict[str, str]]] = {
    # "ביצים": chocolate eggs are sold everywhere, real eggs at A1 only.
    "choc_eggs": (
        "ביצי שוקולד חנוכיה ק",
        "1",
        "יחידות",
        False,
        {"a1": "19.90", "b1": "22.90", "b_online": "23.90"},
    ),
    "eggs12": ("ביצים 12 יח גדול L", "1", "יחידות", False, {"a1": "14.20"}),
    # "קוקה קולה": a 9 L six-pack named without its count, and the same name at 12 L.
    "coke9": (
        "קוקה קולה משקה קולה",
        "9",
        "ליטר",
        False,
        {"a1": "45.90", "b1": "45.90"},
    ),
    "coke12": ("קוקה קולה משקה קולה", "12", "ליטר", False, {"b_online": "53.90"}),
    "coke1": (
        "קוקה קולה 1ליטר בודד",
        "1",
        "ליטר",
        False,
        {"a1": "6.50", "b1": "7.50", "far": "6.50"},
    ),
    "coke15": (
        "קוקה-קולה בקבוק 1.5",
        "1.5",
        "ליטר",
        False,
        {"a1": "8.20", "b1": "8.30"},
    ),
    "coke150": ("קוקה קולה", "150", "מיליליטר", False, {"b_online": "8.90"}),
    # Six-packs: a single 1.5 L bottle at A1, a 500 ml six-pack filed as 3 L at B1.
    "water15": ("מים מינרליים 1.5 ליטר", "1.5", "ליטר", False, {"a1": "3.00"}),
    "water_pack": ('מים סן בנדטו 500 מ"ל', "3", "ליטר", False, {"b1": "18.70"}),
    "mirinda15": ("מירינדה 1.5 ליטר", "1.5", "ליטר", False, {"a1": "6.20"}),
    "mirinda500": ('מירינדה בקבוק 500 מ"ל', "500", "מיליליטר", False, {"b1": "7.20"}),
    "diapers": ("טיטולים פרימיום", "24", "יחידות", False, {"a1": "34.50"}),
    "breast": ("חזה עוף טרי ארוז", "1", "קילוגרם", True, {"a1": "34.90"}),
    "legs": ("כרעיים עוף ארוז", "1", "קילוגרם", True, {"a1": "21.90"}),
    # "שניצל" is meat; "פלפל אדום" is fresh; "מגבוני תינוק" are not floor wipes.
    "corn_schnitzel": (
        "שניצל תירס מרכיבים",
        "750",
        "גרם",
        False,
        {"a1": "29.90", "b1": "29.90", "b_online": "29.90"},
    ),
    "chicken_schnitzel": ("שניצל עוף מאמא", "700", "גרם", False, {"a1": "41.90"}),
    "roasted_pepper": (
        "פלפלים אדומים קלויים על האש",
        "650",
        "גרם",
        False,
        {"a1": "15.90", "b1": "15.90", "b_online": "15.90"},
    ),
    "pepper": ("פלפל אדום", "1", "קילוגרם", True, {"a1": "6.80"}),
    "floor_wipes": (
        "מגבוני רצפה פרחי בר",
        "30",
        "יחידות",
        False,
        {"a1": "9.90", "b1": "9.90"},
    ),
    "baby_wipes": ("מגבונים לתינוק", "72", "יחידות", False, {"a1": "12.90"}),
    # #41: a roll count only in the name of a pack filed in metres.
    "tp_metres": ("נייר טואלט לילי פסטל32גל", "552", "מטרים", False, {"a1": "39.90"}),
    "tp_48": ("נייר טואלט 48 גליל", "48", "יחידות", False, {"a1": "44.90"}),
    # #51: 500 g of yellow cheese is not the grated bag.
    "grated": (
        "גבינה צהובה מגורדת",
        "500",
        "גרם",
        False,
        {"a1": "37.50", "b1": "38.90"},
    ),
    "emek": (
        "גבינה צהובה עמק 28%",
        "400",
        "גרם",
        False,
        {"a1": "25.90", "b1": "26.90"},
    ),
    # 750 g of bread is the common loaf, not a rarer 750 g rye (weights never pick the
    # reference by amount; volumes do).
    "bread900": (
        "לחם אחיד פרוס",
        "900",
        "גרם",
        False,
        {"a1": "8.30", "b1": "9.00", "b_online": "9.50"},
    ),
    "rye750": ("לחם שיפון פרוס", "750", "גרם", False, {"a1": "13.90", "b1": "13.90"}),
    # location-6: A1 alone prefers the cheaper one; with B1 the other is widely sold.
    "safed_goat": ("גבינה צפתית עיזים", "250", "גרם", False, {"a1": "10.00"}),
    "safed_soft": (
        "גבינה צפתית מעודנת",
        "250",
        "גרם",
        False,
        {"a1": "12.00", "b1": "12.00"},
    ),
}


@pytest.fixture
def y_world(db_session: Session, world: World) -> RWorld:
    s = db_session
    codes = {key: f"72900040{n:05d}" for n, key in enumerate(_R2_ITEMS)}
    for key, (name, qty, unit, weighted, _) in _R2_ITEMS.items():
        s.add(
            Product(
                barcode=codes[key],
                item_type=1,
                name_he=name,
                unit_qty=None if qty is None else D(qty),
                unit_type=unit,
                is_weighted=weighted,
            )
        )
    s.flush()
    for key, (*_, prices) in _R2_ITEMS.items():
        for attr, price in prices.items():
            s.add(_price(getattr(world, attr), codes[key], price))
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return RWorld(base=world, codes=codes)


def test_r2_eggs_are_never_chocolate(db_session: Session, y_world: RWorld) -> None:
    """#50: plain "ביצים" never resolves to chocolate eggs; asked for, they match."""
    w, c = y_world.base, y_world.codes
    lines = _lines(db_session, [_q("ביצים")])
    assert lines[w.a1][0].barcode == c["eggs12"]
    assert w.b1 not in lines and w.b_online not in lines
    lines = _lines(db_session, [_q("ביצי שוקולד")])
    assert lines[w.b1][0].barcode == c["choc_eggs"]


def test_r2_cola_reference_is_a_single_bottle(
    db_session: Session, y_world: RWorld
) -> None:
    """#49 / #52: one name at two sizes does not pool its stores; a bare name sold at
    one store does not lead; an amount prefers a pack of that size."""
    w, c = y_world.base, y_world.codes
    (a1,) = _lines(db_session, [_q("קוקה קולה")])[w.a1]
    assert (a1.barcode, a1.match) == (c["coke1"], "exact")
    (a1,) = _lines(db_session, [_q("קוקה קולה", "1500", "ml")])[w.a1]
    assert (a1.barcode, a1.qty, a1.match) == (c["coke15"], D("1"), "exact")


def test_r2_pack_words_and_counts(db_session: Session, y_world: RWorld) -> None:
    """#44, #48, #15/#10/#30: a count of a pack word is packs; a dropped pack word
    never buys more than its count of small bottles; 2 diapers are two packs."""
    w, c = y_world.base, y_world.codes
    lines = _lines(db_session, [_q("שישיות מים", "2", "unit")])
    a1, b1 = lines[w.a1][0], lines[w.b1][0]
    assert (a1.barcode, a1.qty, a1.line_total) == (c["water15"], D("12"), D("36.00"))
    assert (b1.barcode, b1.qty, b1.line_total) == (c["water_pack"], D("2"), D("37.40"))
    lines = _lines(db_session, [_q("שישית מירינדה")])
    assert (lines[w.a1][0].barcode, lines[w.a1][0].qty) == (c["mirinda15"], D("6"))
    b1 = lines[w.b1][0]
    assert (b1.barcode, b1.qty, b1.line_total) == (c["mirinda500"], D("6"), D("43.20"))
    (line,) = _lines(db_session, [_q("טיטולים", "2", "unit")])[w.a1]
    assert (line.barcode, line.qty) == (c["diapers"], D("2"))
    (line,) = _lines(db_session, [_q("טיטולים", "24", "unit")])[w.a1]
    assert line.qty == D("1")


def test_r2_piece_weights_use_the_head_noun(
    db_session: Session, y_world: RWorld
) -> None:
    """#36 / #37: two breasts are 0.6 kg and four legs 1.4 kg, not whole chickens."""
    w = y_world.base
    lines = _lines(
        db_session, [_q("חזה עוף", "2", "unit"), _q("כרעיים עוף", "4", "unit")]
    )[w.a1]
    assert [(ln.qty, ln.is_weighted) for ln in lines] == [
        (D("0.6"), True),
        (D("1.4"), True),
    ]
    assert piece_kg("חזה עוף") == D("0.3")
    assert piece_kg("כרעיים") == D("0.35")
    assert piece_kg("שוקיים עוף") == D("0.25")
    assert piece_kg("תפוחי אדמה") == D("0.2")
    assert piece_kg("עוף שלם") == D("1.8")
    assert piece_kg("פיתות") is None


def test_r2_variants_meat_produce_and_baby(
    db_session: Session, y_world: RWorld
) -> None:
    """#38, #39, #45: vegetable schnitzel, roasted peppers and floor wipes are
    variants; "מגבוני תינוק" finds "מגבונים לתינוק"."""
    w, c = y_world.base, y_world.codes
    lines = _lines(db_session, [_q("שניצל"), _q("פלפל אדום"), _q("מגבוני תינוק")])
    assert [ln.barcode for ln in lines[w.a1]] == [
        c["chicken_schnitzel"],
        c["pepper"],
        c["baby_wipes"],
    ]
    assert [ln.match for ln in lines[w.a1]] == ["exact", "exact", "exact"]
    # B1 has only the variants: they still stand in, but never floor wipes for babies.
    assert {ln.query for ln in lines[w.b1]} == {"שניצל", "פלפל אדום"}


def test_r2_same_store_same_product_at_any_radius(
    db_session: Session, y_world: RWorld
) -> None:
    """location-6: the reference is chosen over a wider area, so A1 prices the same
    product whether the radius takes in B1 or not."""
    w, c = y_world.base, y_world.codes
    for radius in (1.0, 10.0):
        result = compute_basket(
            db_session, [_q("גבינה צפתית")], _loc(radius_km=radius), []
        )
        (line,) = _by_store(result)[w.a1].lines
        assert (line.barcode, line.match) == (c["safed_soft"], "exact"), radius


def test_r2_stores_in_range_and_line_sizes(
    db_session: Session, y_world: RWorld
) -> None:
    """location-5 / names-4: the response says how many stores are in range (0: no
    branch nearby), and each line carries its pack size."""
    w, c = y_world.base, y_world.codes
    nowhere = _loc(lat=29.55, lon=34.95, radius_km=1.0, channels=("store",))
    result = compute_basket(db_session, [_q("ביצים")], nowhere, [])
    assert (result.stores, result.stores_in_range) == ([], 0)
    result = compute_basket(db_session, [_q("קוויאר")], _loc(), [])
    assert result.stores == [] and result.stores_in_range > 0
    (line,) = _by_store(compute_basket(db_session, [_q("ביצים")], _loc(), []))[
        w.a1
    ].lines
    # A 12-pack filed as 1 unit reports the count from its name.
    assert (line.barcode, line.unit_qty, line.unit_type) == (
        c["eggs12"],
        D("12"),
        "יחידות",
    )


def test_r2_pack_count_and_priced_qty_rules() -> None:
    """#13 / #48b / #15: hidden multi-packs, pack words and the substitute cap."""
    assert pack_count('מים סן בנדטו 500 מ"ל', D("3"), "ליטר") == 6
    assert pack_count("מים מינרלים מי עדן 6", D("9"), "ליטר") == 6
    assert pack_count('קוקה קולה 150 מ"ל 12', D("1800"), "מיליליטר") == 12
    assert pack_count("מים מינרלים 2", D("2"), "ליטר") == 1
    assert pack_count('סוכר 1 ק"ג', D("1000"), "גרם") == 1
    bottle500 = ProductShape(False, "v", 500.0, 1)
    six = ProductShape(False, "v", 9000.0, 6)
    diapers = ProductShape(False, "u", 24.0, 24)

    def pq(qty: str, unit: str | None, shape: ProductShape, **kw) -> D:
        return priced_qty(D(qty), unit, shape, pieces=kw.pop("pieces", True), **kw)

    # "שישית מירינדה" at a store with 500 ml bottles: six, not eighteen.
    assert (
        pq(
            "1",
            None,
            bottle500,
            factor=6,
            exact=False,
            target_dim="v",
            target_size=1500.0,
        )
        == 6
    )
    # Six pieces of a hidden six-pack are one pack; 2 x "שישיות" are two packs.
    assert pq("6", "unit", six) == 1
    assert pq("2", "unit", six, packs=True) == 2
    assert pq("2", "unit", bottle500, factor=6, packs=True) == 12
    assert pq("2", None, six, factor=6) == 2
    # A small count of a big pack is packs.
    assert pq("2", "unit", diapers) == 2
    assert pq("30", "unit", diapers) == 2


def test_r2_display_name_nits() -> None:
    """#23-#26."""
    assert display_name("דוריטוס גריל 10 * 25", D("250")) == "דוריטוס גריל 10 * 25"
    assert display_name("דזיטול מחטא בגדים 1.", D("1.5")) == "דזיטול מחטא בגדים…"
    assert display_name("קרטון חלב 3% 2 ליטר *.") == "קרטון חלב 3% 2 ליטר"
    assert display_name("טונה סטארקיסט בשמן ק") == "טונה סטארקיסט בשמן…"
    assert display_name("שניצל קפוא.") == "שניצל קפוא"
    assert display_manufacturer("קאלוו קונסרבס ס.ל.יו. ,") == "קאלוו קונסרבס ס.ל.יו."
    assert display_manufacturer("פרימיום-חברה לדברי מ") == "פרימיום-חברה לדברי…"


def test_r2_query_rules() -> None:
    """#41, #45, #46: "גלילי" is a size unit; baby words are one word; a digit glued to
    a demoted word still bounds it."""
    import re

    assert split_size(["32", "גלילי", "נייר", "טואלט"])[2] == SizeHint("u", 32)
    pat = query_patterns("מגבוני תינוק")
    assert pat is not None
    assert all(re.search(t, "מגבונים לתינוק") for t in pat.tokens)
    pat = query_patterns("נוזל כביסה")
    assert pat is not None and pat.demote is not None
    assert re.search(pat.demote, "נוזל+מ.כביסה בייבי2ל XPO", re.I)
    pat = query_patterns("קוקה קולה")
    assert pat is not None and re.search(pat.prefix, "קוקה-קולה בקבוק 1.5")


def test_r2_counts_in_names_and_amounts(db_session: Session, y_world: RWorld) -> None:
    """#41 / #51: "32 גלילי נייר טואלט" finds the 32-roll pack filed in metres; 500 g of
    yellow cheese is the plain block, not the grated bag that weighs 500 g."""
    w, c = y_world.base, y_world.codes
    (line,) = _lines(db_session, [_q("32 גלילי נייר טואלט")])[w.a1]
    assert line.barcode == c["tp_metres"]
    lines = _lines(db_session, [_q("גבינה צהובה", "500", "g")])
    assert lines[w.a1][0].barcode == c["emek"]
    assert lines[w.b1][0].barcode == c["emek"]


def test_r2_amount_picks_bottles_not_loaves(
    db_session: Session, y_world: RWorld
) -> None:
    """A volume amount prefers a bottle of that size (cola 1.5 L); a weight does not
    pick the reference (750 g of bread is the common 900 g loaf); refined olive oil is a
    variant."""
    import re

    w, c = y_world.base, y_world.codes
    (line,) = _lines(db_session, [_q("לחם פרוס", "750", "g")])[w.a1]
    assert (line.barcode, line.qty) == (c["bread900"], D("1"))
    pat = query_patterns("שמן זית")
    assert pat is not None and pat.demote is not None
    assert re.search(pat.demote, "שמן זית מזוכך 750 מל")
    assert not re.search(pat.demote, "שמן זית כתית מעולה 750 מל")


# --- Cycle 2 fixes (family list, 2026-12-04) ---------------------------------------------

from app.services.basket import (  # noqa: E402
    hidden_pack_unit,
    same_pack,
    whole_packs,
)
from app.services.basket_match import (  # noqa: E402
    Candidate,
    synonym_alternatives,
)

# key: (name_he, unit_qty, unit_type, is_weighted, {store attr: price})
_R3_ITEMS: dict[str, tuple[str, str | None, str | None, bool, dict[str, str]]] = {
    # B1 sells a real six-pack SKU; A1 only single bottles.
    "togo": ("שישיה מים מינרליים TOGO", "9", "ליטר", False, {"b1": "16.90"}),
    "water15": ("מים מינרליים נביעות", "1.5", "ליטר", False, {"a1": "2.90"}),
    # A 6 x 1.5 L pack whose name hides its count, at the online store only.
    "water9": ("מים מינרליים עין גדי", "9", "ליטר", False, {"b_online": "15.90"}),
    # Lamp oil is the only 1 L "שמן זית"; the edible oil comes in 750 ml.
    "lamp": (
        "שמן זית למאור 1ליטר",
        "1",
        "ליטר",
        False,
        {"a1": "14.90", "b1": "19.90"},
    ),
    "olive750": (
        "שמן זית כתית מעולה 750 מל",
        "750",
        "מיליליטר",
        False,
        {"a1": "29.70", "b1": "39.90"},
    ),
    # A drugstore (B1) sells face milk and micellar water, no milk.
    "milk": ("חלב טרי 3% 1 ליטר", "1", "ליטר", False, {"a1": "6.70"}),
    "face_milk": (
        "חלב פנים גאלאטה קונפורט",
        "200",
        "מיליליטר",
        False,
        {"b1": "140.00"},
    ),
    "micellar": ("מים מיסלריים ויטמין700מל", "700", "מיליליטר", False, {"b1": "40.80"}),
    # names-2: B1 spells the tuna with its size glued to the last word.
    "tuna": ("טונה סטארקיסט במים", "640", "גרם", False, {"a1": "24.90"}),
    "tuna_glued": ("טונה סטארקיסט במים4*160ג", "640", "גרם", False, {"b1": "25.90"}),
    # "קולה": B1's only "קולה ..." name is the zero one; it sells Coca-Cola as well.
    "rc": ("קולה אר סי 1.5 ליטר", "1.5", "ליטר", False, {"a1": "4.90"}),
    "zero": ("קולה זירו 1ליטר בודד", "1", "ליטר", False, {"b1": "6.80"}),
    "coca": ("קוקה-קולה בקבוק 1.5", "1.5", "ליטר", False, {"b1": "8.30"}),
}


@pytest.fixture
def z_world(db_session: Session, world: World) -> RWorld:
    s = db_session
    codes = {key: f"72900050{n:05d}" for n, key in enumerate(_R3_ITEMS)}
    for key, (name, qty, unit, weighted, _) in _R3_ITEMS.items():
        s.add(
            Product(
                barcode=codes[key],
                item_type=1,
                name_he=name,
                unit_qty=None if qty is None else D(qty),
                unit_type=unit,
                is_weighted=weighted,
            )
        )
    s.flush()
    for key, (*_, prices) in _R3_ITEMS.items():
        for attr, price in prices.items():
            s.add(_price(getattr(world, attr), codes[key], price))
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return RWorld(base=world, codes=codes)


def test_r3_pack_word_count_is_packs_without_unit(
    db_session: Session, z_world: RWorld
) -> None:
    """#48: "3 שישיות מים" (qty 3, no unit, as the proxy sends it) is three six-packs
    where a store sells the six-pack, and 18 bottles where it sells single ones."""
    w, c = z_world.base, z_world.codes
    lines = _lines(db_session, [_q("שישיות מים", "3")])
    b1, a1 = lines[w.b1][0], lines[w.a1][0]
    assert (b1.barcode, b1.qty, b1.line_total) == (c["togo"], D("3"), D("50.70"))
    assert (a1.barcode, a1.qty) == (c["water15"], D("18"))
    # A 9 L drink is a six-pack whose name hides its count: 3 packs, not 18.
    (online,) = lines[w.b_online]
    assert (online.barcode, online.qty) == (c["water9"], D("3"))


def test_r3_olive_oil_is_never_lamp_oil(db_session: Session, z_world: RWorld) -> None:
    """Lamp / candle oil never stands in for olive oil, and 1 L is one 750 ml bottle
    (the closest whole number of packs), not two."""
    w, c = z_world.base, z_world.codes
    lines = _lines(db_session, [_q("שמן זית", "1000", "ml")])
    for store in (w.a1, w.b1):
        (line,) = lines[store]
        assert (line.barcode, line.qty) == (c["olive750"], D("1")), store
    (line,) = _lines(db_session, [_q("שמן זית למאור")])[w.a1]
    assert line.barcode == c["lamp"]


def test_r3_food_words_never_match_body_care(
    db_session: Session, z_world: RWorld
) -> None:
    """A drugstore never prices face milk for "חלב" or micellar water for "מים"; asked
    for, they still match."""
    w, c = z_world.base, z_world.codes
    lines = _lines(db_session, [_q("חלב")])
    assert c["face_milk"] not in {ln.barcode for ls in lines.values() for ln in ls}
    # B1's only "מים" product named like the item is micellar water: missing there.
    lines = _lines(db_session, [_q("מים")])
    assert lines[w.a1][0].barcode == c["water15"]
    assert w.b1 not in lines
    (line,) = _lines(db_session, [_q("חלב פנים")])[w.b1]
    assert line.barcode == c["face_milk"]


def test_r3_word_glued_to_its_size_matches(
    db_session: Session, z_world: RWorld
) -> None:
    """names-2: "טונה סטארקיסט במים" finds "...במים4*160ג" (a digit ends the word)."""
    import re

    w, c = z_world.base, z_world.codes
    (line,) = _lines(db_session, [_q("טונה סטארקיסט במים")])[w.b1]
    assert (line.barcode, line.match) == (c["tuna_glued"], "similar")
    pat = query_patterns("במים")
    assert pat is not None and re.search(pat.tokens[0], "טונה במים4*160ג")
    assert not re.search(pat.tokens[0], "טונה במימי")


def test_r3_whole_packs_and_same_size_pack() -> None:
    """Amounts buy the closest whole number of packs; a substitute of the reference's
    very size shares its hidden pack count ("מים מינרלים טבעיים" 9 L for "מי עדן 6")."""
    assert [whole_packs(r) for r in (0.4, 0.83, 1.33, 1.5, 2.0, 2.4)] == [
        1,
        1,
        1,
        2,
        2,
        2,
    ]
    ref = ProductShape(False, "v", 9000.0, 6)
    hidden = ProductShape(False, "v", 9000.0, 1)
    assert same_pack(hidden, ref) == ProductShape(False, "v", 9000.0, 6)
    assert same_pack(ProductShape(False, "v", 1500.0, 1), ref).pack == 1
    assert same_pack(hidden, ProductShape(False, "v", 9000.0, 1)).pack == 1
    shape = ProductShape(False, "v", 9000.0, 6)
    # Three of a six-pack SKU, with or without unit "unit"; 6 pieces of it are one.
    assert priced_qty(D("3"), None, shape, pieces=True, packs=True) == 3
    assert priced_qty(D("3"), "unit", shape, pieces=True, packs=True) == 3
    assert priced_qty(D("6"), None, same_pack(hidden, ref), pieces=True) == 1
    assert pack_count("מים מינרליים נביעות", D("9"), "ליטר") == 6
    jug = ProductShape(False, "v", 6000.0, 1)
    assert hidden_pack_unit(Candidate("x", D("9"), False, qty_factor=6), jug)
    assert not hidden_pack_unit(Candidate("x", D("9"), False, qty_factor=1), jug)


def test_r3_plain_cola_over_zero(db_session: Session, z_world: RWorld) -> None:
    """#16: "קולה" at a store whose only "קולה ..." name is zero gets its Coca-Cola.
    Round 3: "קולה" is Coca-Cola first; RC only fills a store without it (similar)."""
    w, c = z_world.base, z_world.codes
    lines = _lines(db_session, [_q("קולה")])
    assert (lines[w.a1][0].barcode, lines[w.a1][0].match) == (c["rc"], "similar")
    assert (lines[w.b1][0].barcode, lines[w.b1][0].match) == (c["coca"], "exact")
    assert synonym_alternatives("קוקה קולה") == []


# --- Round 3 fixes (family list, 2026-12-05) ---------------------------------------------

from app.services.basket import (  # noqa: E402
    Slot,
    city_found,
    priced_store_count,
    singular_head,
    sized_slot,
)
from app.services.basket_match import preferred_query  # noqa: E402
from app.services.offers import in_range_store_ids  # noqa: E402

_R4_ITEMS: dict[str, tuple[str, str | None, str | None, bool, dict[str, str]]] = {
    # (1) A six-pack filed at its bottle size; B1 sells single bottles of that size.
    "soda_six": ("שישיית סודה", "1.5", "ליטר", False, {"a1": "12.10"}),
    "soda15": ("סודה 1.5 ליטר", "1.5", "ליטר", False, {"b1": "3.00"}),
    # (2) A coupon at 0.10 and a stray 0.20 row are never the item.
    "coupon": ("קופון ספרייט שישייה ב19.99ש", None, None, False, {"b1": "0.10"}),
    "sprite_cheap": ("שישיית ספרייט מבצע", "9", "ליטר", False, {"a1": "0.20"}),
    "sprite15": ("ספרייט 1.5 ליטר", "1.5", "ליטר", False, {"a1": "8.20", "b1": "8.30"}),
    # (3) One egg is from a carton, never frozen poached eggs.
    "eggs12": ("ביצים 12 יח L", "12", "יחידות", False, {"a1": "13.10"}),
    "poached": ("ביצות עלומות קפואות", "200", "גרם", False, {"b1": "33.90"}),
    "tp32": ("נייר טואלט 32 גלילים", "32", "יחידות", False, {"a1": "39.90"}),
    # (4) Baby oil is body oil for babies; a brand-first name stands in.
    "baby_oil": ("שמן גוף לתינוק עם קמומיל", "500", "מיליליטר", False, {"a1": "16.90"}),
    "johnson": ("גונסון בייבי שמן 500 מל", "500", "מיליליטר", False, {"b1": "30.90"}),
    # (5) A count glued before the word.
    "diapers42": ("42טיטולים פרימיום שלב 3", "42", "יחידות", False, {"b1": "29.90"}),
    # (6) A premium jar far above the store's other tuna.
    "tuna_ref": (
        "טונה ריו מרה בשמן זית",
        "240",
        "גרם",
        False,
        {"a1": "28.80", "b_online": "29.90"},
    ),
    "tuna_jar": ("טונה לבנה בשמן זית", "220", "גרם", False, {"b1": "52.90"}),
    "tuna_can": ("טונה בשמן זית 160 גר", "160", "גרם", False, {"b1": "12.90"}),
    "tuna_light": ("טונה בהירה בשמן", "140", "גרם", False, {"b1": "6.90"}),
    "tuna_4": ("טונה בהירה רביעייה", "560", "גרם", False, {"b1": "14.90"}),
    "tuna_salad": ("סלט טונה", "160", "גרם", False, {"b1": "7.00"}),
    # (7) 500 g of salmon: a weighed fillet, not five 100 g smoked packs.
    "salmon_smoked": (
        "סלמון מעושן 100 גרם",
        "100",
        "גרם",
        False,
        {"a1": "21.90", "b1": "21.90"},
    ),
    "salmon_can": ("סלמון אטלנטי", "120", "גרם", False, {"a1": "9.90"}),
    "salmon_fillet": ("פילה סלמון טרי", "1", "קילוגרם", True, {"b1": "99.90"}),
    "cheese200": ("גבינה צהובה פרוסה", "200", "גרם", False, {"a1": "18.90"}),
    "cheese400": ("גבינה צהובה 400 גר", "400", "גרם", False, {"b1": "28.90"}),
    # (8) Plain "כרוב" is white cabbage.
    "cabbage_red": ("כרוב אדום", "1", "קילוגרם", True, {"a1": "6.90", "b1": "6.90"}),
    "cabbage_white": ("כרוב לבן", "1", "קילוגרם", True, {"a1": "4.90"}),
    "sprouts": (
        "כרוב ניצנים 800 גר סנפרוסט",
        "800",
        "גרם",
        False,
        {"a1": "23.90", "b1": "23.90", "b_online": "23.90"},
    ),
    # (8) "קולה" is Coca-Cola; Pepsi asked for stays Pepsi.
    "coke15": ("קוקה קולה 1.5 ליטר", "1.5", "ליטר", False, {"a1": "8.20"}),
    "coke1": ("קוקה קולה 1ליטר בודד", "1", "ליטר", False, {"b1": "7.50"}),
    "rc": ("קולה אר סי 1.5 ליטר", "1.5", "ליטר", False, {"a1": "4.90", "b1": "4.90"}),
    "pepsi": ("פפסי קולה 1.5 ליטר", "1.5", "ליטר", False, {"a1": "6.90"}),
    "coke_six": (
        "קוקה קולה 1.75 ליטר מארז שישייה",
        "10.5",
        "ליטר",
        False,
        {"b1": "45.90"},
    ),
    "rc_six": ("קולה אר סי שישייה", "9", "ליטר", False, {"a1": "19.90"}),
    # (8) Laundry gel for "נוזל כביסה"; "מגבות נייר" for "נייר מגבת".
    "gel": ("ג'ל כביסה מרוכז 1.5ל", "1.5", "ליטר", False, {"a1": "29.90"}),
    "towels": ("מגבות נייר 6 גלילים", "6", "יחידות", False, {"a1": "13.90"}),
}


@pytest.fixture
def r4_world(db_session: Session, world: World) -> RWorld:
    s = db_session
    codes = {key: f"72900060{n:05d}" for n, key in enumerate(_R4_ITEMS)}
    for key, (name, qty, unit, weighted, _) in _R4_ITEMS.items():
        s.add(
            Product(
                barcode=codes[key],
                item_type=1,
                name_he=name,
                unit_qty=None if qty is None else D(qty),
                unit_type=unit,
                is_weighted=weighted,
            )
        )
    s.flush()
    for key, (*_, prices) in _R4_ITEMS.items():
        for attr, price in prices.items():
            s.add(_price(getattr(world, attr), codes[key], price))
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return RWorld(base=world, codes=codes)


def test_r4_six_pack_at_bottle_size_is_six_bottles(
    db_session: Session, r4_world: RWorld
) -> None:
    """(1) Four "שישיות סודה" where the reference six-pack is filed at 1.5 L: 24 single
    1.5 L bottles at a store without the pack, not 4."""
    w, c = r4_world.base, r4_world.codes
    lines = _lines(db_session, [_q("שישיות סודה", "4")])
    (b1,) = lines[w.b1]
    assert (b1.barcode, b1.qty, b1.line_total) == (c["soda15"], D("24"), D("72.00"))
    (a1,) = lines[w.a1]
    assert (a1.barcode, a1.qty) == (c["soda_six"], D("4"))
    ref = ProductShape(False, "v", 1500.0, 6)
    bottle = ProductShape(False, "v", 1500.0, 1)
    assert same_pack(bottle, ref) == bottle


def test_r4_coupons_and_token_prices_are_never_items(
    db_session: Session, r4_world: RWorld
) -> None:
    """(2) "קופון ספרייט שישייה" at 0.10 and any row under 0.50 never stand in."""
    w, c = r4_world.base, r4_world.codes
    lines = _lines(db_session, [_q("שישית ספרייט")])
    for store in (w.a1, w.b1):
        (line,) = lines[store]
        assert (line.barcode, line.qty) == (c["sprite15"], D("6")), store


def test_r4_one_egg_is_from_a_carton(db_session: Session, r4_world: RWorld) -> None:
    """(3) "ביצה" finds "ביצים", never "ביצות עלומות"; two eggs are one carton."""
    w, c = r4_world.base, r4_world.codes
    assert word_forms("ביצה") == ("ביצה", "ביצים", "ביצי")
    lines = _lines(db_session, [_q("ביצה", "2", "unit")])
    (a1,) = lines[w.a1]
    assert (a1.barcode, a1.qty) == (c["eggs12"], D("1"))
    assert w.b1 not in lines
    assert singular_head("ביצה") and not singular_head("טיטולים")
    assert not singular_head("מגבוני תינוק")
    assert not singular_head("נייר טואלט")
    # A small count of another head stays packs: two 32-roll packs, not one.
    (tp,) = _lines(db_session, [_q("נייר טואלט", "2", "unit")])[w.a1]
    assert (tp.barcode, tp.qty) == (c["tp32"], D("2"))


def test_r4_baby_oil_is_body_oil(db_session: Session, r4_world: RWorld) -> None:
    """(4) "שמן תינוקות" keeps "שמן גוף לתינוק" (a care word that fits a baby product)
    and takes a brand-first name as a substitute; a fallback never keeps only a
    qualifier or a brand."""
    w, c = r4_world.base, r4_world.codes
    lines = _lines(db_session, [_q("שמן תינוקות")])
    assert (lines[w.a1][0].barcode, lines[w.a1][0].match) == (c["baby_oil"], "exact")
    assert (lines[w.b1][0].barcode, lines[w.b1][0].match) == (c["johnson"], "similar")
    assert reduced_queries("בייבי שמן") == []
    assert reduced_queries("ג'ונסון שמן") == []
    assert reduced_queries("תחליב כביסה") == []


def test_r4_count_glued_before_a_word(db_session: Session, r4_world: RWorld) -> None:
    """(5) "טיטולים שלב 3" finds "42טיטולים פרימיום שלב 3"."""
    import re

    w, c = r4_world.base, r4_world.codes
    (line,) = _lines(db_session, [_q("טיטולים שלב 3")])[w.b1]
    assert line.barcode == c["diapers42"]
    pat = query_patterns("טיטולים")
    assert pat is not None and re.search(pat.tokens[0], "42טיטולים פרימיום")
    assert re.search(pat.prefix, "42טיטולים פרימיום")
    assert not re.search(pat.tokens[0], "בטיטולים")


def test_r4_premium_jar_never_stands_in(db_session: Session, r4_world: RWorld) -> None:
    """(6) A store without the reference tuna gets a can at a normal price per gram, not
    the ₪52.90 jar whose size is closest."""
    w, c = r4_world.base, r4_world.codes
    lines = _lines(db_session, [_q("טונה")])
    assert lines[w.a1][0].barcode == c["tuna_ref"]
    (b1,) = lines[w.b1]
    assert (b1.barcode, b1.match) == (c["tuna_can"], "similar")


def test_r4_amounts_prefer_weighed_and_round_down(
    db_session: Session, r4_world: RWorld
) -> None:
    """(7) 500 g of salmon is half a kilo of fillet where it is weighed, never five
    smoked packs; 500 g of cheese is two 200 g packs (as the 400 g pack elsewhere);
    frozen produce is a variant."""
    import re

    w, c = r4_world.base, r4_world.codes
    lines = _lines(db_session, [_q("סלמון", "500", "g"), _q("גבינה צהובה", "500", "g")])
    salmon_b1, cheese_b1 = lines[w.b1]
    assert (salmon_b1.barcode, salmon_b1.qty) == (c["salmon_fillet"], D("0.5"))
    salmon_a1, cheese_a1 = lines[w.a1]
    assert salmon_a1.barcode == c["salmon_can"]
    assert (cheese_a1.barcode, cheese_a1.qty) == (c["cheese200"], D("2"))
    assert (cheese_b1.barcode, cheese_b1.qty) == (c["cheese400"], D("1"))
    assert [whole_packs(r) for r in (0.5, 1.5, 2.5, 3.5, 2.6)] == [1, 2, 2, 3, 3]
    pat = query_patterns("תותים")
    assert pat is not None and pat.demote is not None
    assert re.search(pat.demote, "תות שדה קפוא 500גר")
    assert re.search(pat.demote, "תות שדה מוקפא")
    frozen = query_patterns("תותים קפואים")
    assert frozen is not None
    assert not re.search(frozen.demote or "^$", "תות שדה קפוא 500גר")


def test_r4_synonyms_and_preferred_names(db_session: Session, r4_world: RWorld) -> None:
    """(8) Plain "כרוב" is white cabbage; "שישית קולה" is Coca-Cola (six bottles where
    no Coca-Cola six-pack is sold), "פפסי קולה" stays Pepsi; laundry gel and paper
    towels answer their other names."""
    w, c = r4_world.base, r4_world.codes
    (a1,) = _lines(db_session, [_q("כרוב")])[w.a1]
    assert a1.barcode == c["cabbage_white"]
    lines = _lines(db_session, [_q("שישית קולה")])
    assert (lines[w.b1][0].barcode, lines[w.b1][0].match) == (c["coke_six"], "exact")
    assert (lines[w.a1][0].barcode, lines[w.a1][0].qty) == (c["coke15"], D("6"))
    (a1,) = _lines(db_session, [_q("פפסי קולה")])[w.a1]
    assert (a1.barcode, a1.match) == (c["pepsi"], "exact")
    assert preferred_query("קולה") == "קוקה קולה"
    assert preferred_query("שישית קולה") == "שישית קוקה קולה"
    assert preferred_query("קולה 1.5 ליטר") == "קוקה קולה 1.5 ליטר"
    assert preferred_query("פפסי קולה") is None
    assert preferred_query("קוקה קולה") is None
    lines = _lines(db_session, [_q("נוזל כביסה"), _q("נייר מגבת")])
    assert [ln.barcode for ln in lines[w.a1]] == [c["gel"], c["towels"]]


def test_r4_size_in_the_name_is_an_amount(
    db_session: Session, r4_world: RWorld
) -> None:
    """(9) "קוקה קולה 1.5 ליטר" without a unit is priced like 1500 ml (two 1 L bottles
    where only those are sold), and six of them like 9 L."""
    w, c = r4_world.base, r4_world.codes
    for qty, a1_qty, b1_qty in (("1", "1", "2"), ("6", "6", "9")):
        lines = _lines(db_session, [_q("קוקה קולה 1.5 ליטר", qty)])
        assert (lines[w.a1][0].barcode, lines[w.a1][0].qty) == (c["coke15"], D(a1_qty))
        assert (lines[w.b1][0].barcode, lines[w.b1][0].qty) == (c["coke1"], D(b1_qty))
    slot = sized_slot(Slot(None, "קוקה קולה 1.5 ליטר", D("6")))
    assert (slot.qty, slot.unit) == (D("9000.0"), "ml")
    # A pack word, a bare number or an explicit unit is left alone.
    for q, unit in (
        ("שישיית מים 1.5 ליטר", None),
        ("קולה 1.5", None),
        ("חלב 1 ליטר", "unit"),
    ):
        slot = Slot(None, q, D("2"), unit)
        assert sized_slot(slot) == slot


def test_r4_stores_in_range_and_unknown_city(
    db_session: Session, r4_world: RWorld
) -> None:
    """(11) A branch without current prices is not counted; a city nobody knows says
    so (city_found False), a known one True, a point request leaves it out."""
    w = r4_world.base
    assert priced_store_count(db_session, [w.a1, w.b1, w.empty]) == 2
    result = compute_basket(db_session, [_q("ביצים")], _loc(), [])
    in_range = in_range_store_ids(db_session, _loc())
    assert w.empty in in_range
    # A1, B1 and the online store; the empty branch is in range but not counted.
    assert result.stores_in_range == len(in_range) - 1 == 3
    assert result.city_found is None
    unknown = LocationFilter(city="עיר שלא קיימת", channels=("store",))
    result = compute_basket(db_session, [_q("ביצים")], unknown, [])
    assert (result.stores, result.city_found) == ([], False)
    assert city_found(db_session, LocationFilter(city="ירושלים")) is True


# --- Round 3, cycle 2 (bread counts, sized water, other spellings) ----------------------

from app.services.basket import bag_of_pieces, piece_grams  # noqa: E402
from app.services.basket_match import token_forms, without_containers  # noqa: E402

_R5_ITEMS: dict[str, tuple[str, str | None, str | None, str | None, dict[str, str]]] = {
    # (name, unit_qty, unit_type, alt_names, prices)
    "rolls": (
        "לחמניות אנג'ל 6 יחיד",
        "450",
        "גרם",
        "6 לחמניות רכות אנגל | לחמניות בשקית 6*75 גרם",
        {"a1": "10.90"},
    ),
    "pita": (
        "פיתות 500גר פרו",
        "500",
        "גרם",
        "שמיניית פיתות פרו | 8פיתות פרו חלבון500 אנגל",
        {"a1": "19.90"},
    ),
    # A bag whose spellings give no count: about seven 70 g pitas.
    "pita_plain": ("פיתה לבנה", "500", "גרם", None, {"b1": "9.90"}),
    # Mineral water: both spellings; B1 sells no single 1.5 L plain bottle.
    "water15": ("מים מינרליים נביעות", "1.5", "ליטר", None, {"a1": "2.90"}),
    "water_mini6": ("מים מינרלים מי עדן 6", "1.98", "ליטר", None, {"a1": "14.90"}),
    "water_six": (
        "מים מינרלים מי עדן 6",
        "9",
        "ליטר",
        "מי עדן 6*1.5 ליטר",
        {"b1": "16.50"},
    ),
    "water_1l": ("מים מינרליים פרייה 1", "1", "ליטר", None, {"b1": "10.90"}),
    "water_flav": (
        "נביעות+ מים מינרליים",
        "1.5",
        "ליטר",
        "נביעות+טעם תפוח 1.5 ליטר",
        {"b1": "10.50"},
    ),
    "hot_bottle": ("בקבוק מים חמים", None, None, None, {"b1": "19.90"}),
    # Nutrilon stage 1 under a name without its words; only another chain spells them.
    "nutrilon": (
        "תרכובת מזון לתינוקות",
        "800",
        "גרם",
        "נוטרילון שלב 1 800 גרם",
        {"a1": "59.90", "b1": "64.90"},
    ),
    # An alt-only match never hides a synonym's name match ("סבון כלים").
    "dish_alt": (
        "פלמוליב כלים שקוף",
        "750",
        "מיליליטר",
        "פלמוליב סבון כלים",
        {"a1": "15.90"},
    ),
    "dish_liquid": ("נוזל כלים 750 מל", "750", "מיליליטר", None, {"a1": "6.90"}),
    "dish_soap": ("סבון כלים", "1", "ליטר", None, {"b1": "8.90"}),
    # The spelling with the words and nothing else is the item; a topping bar that only
    # shares them (sold more widely) is not.
    "slim": (
        "מרבה סלים דליס שוקול",
        "120",
        "גרם",
        "סלים דליס חטיף דגנים | שוקולד חלב סלים דליס",
        {"a1": "12.90"},
    ),
    "slim_topping": (
        "סלים דליס טופינג אגו",
        "90",
        "גרם",
        "חטיף דגנים סלים דליס שוקולד חלב ואגוזי לוז",
        {"a1": "12.90", "b1": "13.90", "b_online": "13.90"},
    ),
}


@pytest.fixture
def r5_world(db_session: Session, world: World) -> RWorld:
    s = db_session
    codes = {key: f"72900070{n:05d}" for n, key in enumerate(_R5_ITEMS)}
    for key, (name, qty, unit, alt, _) in _R5_ITEMS.items():
        s.add(
            Product(
                barcode=codes[key],
                item_type=1,
                name_he=name,
                unit_qty=None if qty is None else D(qty),
                unit_type=unit,
                is_weighted=False,
                alt_names=alt,
            )
        )
    s.flush()
    for key, (*_, prices) in _R5_ITEMS.items():
        for attr, price in prices.items():
            s.add(_price(getattr(world, attr), codes[key], price))
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return RWorld(base=world, codes=codes)


def test_r5_bread_counts_are_pieces(db_session: Session, r5_world: RWorld) -> None:
    """Six rolls are one bag of six, ten pitas two bags of eight, five pitas one bag:
    the count comes from another chain's spelling or, failing that, the bag's weight."""
    w, c = r5_world.base, r5_world.codes
    lines = _lines(
        db_session, [_q("לחמניות", "6"), _q("פיתות", "10"), _q("פיתה", "5", "unit")]
    )
    rolls, pitas, pita = lines[w.a1]
    assert (rolls.barcode, rolls.qty) == (c["rolls"], D("1"))
    assert (pitas.barcode, pitas.qty) == (c["pita"], D("2"))
    assert (pita.barcode, pita.qty) == (c["pita"], D("1"))
    pitas_b1, pita_b1 = lines[w.b1]
    assert (pitas_b1.barcode, pitas_b1.qty) == (c["pita_plain"], D("2"))
    assert (pita_b1.barcode, pita_b1.qty) == (c["pita_plain"], D("1"))
    # A small count of pitas or rolls is pieces too: one bag each.
    few = _lines(db_session, [_q("פיתות", "3"), _q("לחמניות", "2")])[w.a1]
    assert [(ln.barcode, ln.qty) for ln in few] == [
        (c["pita"], D("1")),
        (c["rolls"], D("1")),
    ]
    assert singular_head("פיתה") and singular_head("לחמניה")
    assert piece_grams("פיתות") == 70.0 and piece_grams("לחם") is None
    bag = ProductShape(False, "m", 500.0, 1)
    assert bag_of_pieces(bag, 70.0) == ProductShape(False, "m", 500.0, 7)
    assert bag_of_pieces(bag, None) == bag
    assert pack_count("לחמניות אנג'ל 6 יחיד", D("450"), "גרם") == 6
    assert pack_count("8פיתות פרו חלבון500 אנגל", D("500"), "גרם") == 8
    assert pack_count("שמיניית פיתות פרו", D("500"), "גרם") == 8
    # Another chain's count is read for goods sold by weight only.
    assert product_shape("פיתות פרו", D("500"), "גרם", False, "8פיתות פרו").pack == 8
    assert product_shape("סודה", D("1.5"), "ליטר", False, "סודה 6*1.5").pack == 1
    wipes = product_shape("מגבונים", D("224"), "יחידות", False, "מגבונים 56*4")
    assert wipes.pack == 1


def test_r5_sized_water_is_that_bottle(db_session: Session, r5_world: RWorld) -> None:
    """ "מים מינרלים 1.5 ליטר" x 6 is six 1.5 L bottles ("מינרלים" finds "מינרליים"),
    or one six-pack of them where no single bottle is sold; never five 6 x 330 ml packs,
    nine 1 L bottles, flavoured water or a hot-water bottle. "6 בקבוקי מים" is water."""
    w, c = r5_world.base, r5_world.codes
    for q in ("מים מינרלים 1.5 ליטר", "בקבוקי מים מינרלים 1.5 ליטר"):
        lines = _lines(db_session, [_q(q, "6")])
        (a1,) = lines[w.a1]
        assert (a1.barcode, a1.qty, a1.line_total) == (c["water15"], D("6"), D("17.40"))
        (b1,) = lines[w.b1]
        assert (b1.barcode, b1.qty) == (c["water_six"], D("1")), q
    # One bottle never buys a pack: B1 sells no plain 1.5 L bottle, so two 1 L ones
    # (not the six-pack, the flavoured bottle or the hot-water bottle); A1 its bottle,
    # never the 6 x 330 ml pack.
    lines = _lines(db_session, [_q("מים מינרליים 1.5 ליטר", "1")])
    (b1,) = lines[w.b1]
    assert (b1.barcode, b1.qty) == (c["water_1l"], D("2"))
    assert (lines[w.a1][0].barcode, lines[w.a1][0].qty) == (c["water15"], D("1"))
    assert without_containers("בקבוקי מים מינרלים 1.5 ליטר") == "מים מינרלים 1.5 ליטר"
    assert without_containers("בקבוק תינוק") == "בקבוק תינוק"
    assert token_forms("מינרלים")[:1] == ("מינרלים",)
    assert "מינרליים" in token_forms("מינרלים")


def test_r5_other_spellings_match(db_session: Session, r5_world: RWorld) -> None:
    """ "נוטרילון שלב 1" finds the product stored as "תרכובת מזון לתינוקות" through
    another chain's spelling; such a match never hides a synonym's name match."""
    w, c = r5_world.base, r5_world.codes
    lines = _lines(
        db_session,
        [_q("נוטרילון שלב 1"), _q("סבון כלים"), _q("סלים דליס שוקולד חלב")],
    )
    nutrilon, dish, slim = lines[w.a1]
    assert (slim.barcode, slim.match) == (c["slim"], "exact")
    assert (nutrilon.barcode, nutrilon.match) == (c["nutrilon"], "exact")
    assert lines[w.b1][0].barcode == c["nutrilon"]
    assert (dish.barcode, dish.match) == (c["dish_liquid"], "similar")
    assert lines[w.b1][1].barcode == c["dish_soap"]
    assert (lines[w.b1][2].barcode, lines[w.b1][2].match) == (
        c["slim_topping"],
        "similar",
    )


# --- Round 4, cycle 1 (piece counts, substitutes, brands, hidden packs, names) ---------

import re  # noqa: E402

from app.services.basket import (  # noqa: E402
    counts_pieces,
    reference_packs,
    substitute_packs,
)
from app.services.basket_match import alt_flavour_regex  # noqa: E402
from app.services.names import fuller_name  # noqa: E402

_R6_ITEMS: dict[
    str, tuple[str, str | None, str | None, bool, str | None, dict[str, str]]
] = {
    # (name, unit_qty, unit_type, weighed, alt_names, prices)
    # Packaged meat bought by the piece.
    "schnitzel": ("שניצל עוף מאמא", "700", "גרם", False, None, {"a1": "39.90"}),
    "sausages": ("נקניקיות עוף", "1.5", "קילוגרם", False, None, {"a1": "28.90"}),
    "steak_w": ("סטייק אנטריקוט", "1", "קילוגרם", True, None, {"a1": "99.90"}),
    "steak_800": ("סטייק בקר חלק 800 ג", "800", "גרם", False, None, {"b1": "59.90"}),
    # A 4-pack of tuna is the reference; B1 sells Mahsani's "1/4" pack only.
    "tuna_ref": (
        "טונה במים סטארקיסט",
        "640",
        "גרם",
        False,
        "סטארקיסט במים 4*160 גרם",
        {"a1": "24.90", "far": "24.90"},
    ),
    "tuna_quarter": ("טונה במים 140ג 1/4", "140", "גרם", False, None, {"b1": "17.90"}),
    # Shufersal's glued 4-pack of wipes; B1 sells a 9-bundle.
    "wipes4": (
        "4מגבוני.לתינוק98% במבינו",
        "1",
        "יחידות",
        False,
        None,
        {"a1": "19.90", "far": "19.90"},
    ),
    "wipes9": ("מגבוני לחים לתינוק ל", "9", "יחידות", False, None, {"b1": "34.90"}),
    # Cola: the 9 L six-pack is sold widely, the single bottle at A1 only.
    "cola9": (
        "קוקה קולה משקה קולה",
        "9",
        "ליטר",
        False,
        None,
        {"a1": "45.90", "b1": "45.90", "far": "45.90"},
    ),
    "cola1": ("קוקה קולה 1ליטר בודד", "1", "ליטר", False, None, {"a1": "7.90"}),
    # Plain "עוף" is a chicken, not the brand "עוף טוב" or ground chicken.
    "strips": ("עוף טוב צונגו רצועות", "600", "גרם", False, None, {"a1": "34.90"}),
    "ground": (
        "עוף טחון טיבון",
        "500",
        "גרם",
        False,
        None,
        {"a1": "12.90", "far": "12.90"},
    ),
    "chicken": ("עוף שלם טרי", "1", "קילוגרם", True, None, {"a1": "18.90"}),
    "pastrami": ("עוף טוב פסטרמה צרובה", "300", "גרם", False, None, {"b1": "24.90"}),
    # Jam in the construct form and as a confiture; never dulce de leche.
    "dulce": ("ריבת חלב קומידה 450ג", "450", "גרם", False, None, {"a1": "14.90"}),
    "confiture": ("קונפיטורת משמש 340 גרם", "340", "גרם", False, None, {"a1": "9.90"}),
    "jam": ("ריבת תות טרו 250 גר", "250", "גרם", False, None, {"b1": "12.90"}),
    # Nutella: the jar, never the brand's biscuits or snack pack.
    "nutella_biscuit": (
        "נוטלה ביסקוויט שקית",
        "276",
        "גרם",
        False,
        None,
        {"a1": "23.50", "b1": "23.50", "far": "23.50"},
    ),
    "nutella": ("נוטלה ממרח אגוזי לוז", "900", "גרם", False, None, {"a1": "32.90"}),
    "nutella_go": ("נוטלה & GO", "52", "גרם", False, None, {"b1": "6.70"}),
    # Salmon: a deli salmon weighed at 225 never stands in for a fillet at 69.90.
    "salmon_pack": (
        "סלמון 500 גרם",
        "500",
        "גרם",
        False,
        None,
        {"a1": "50.00", "far": "50.00"},
    ),
    "salmon_deli": ("סלמון הילטון", "1000", "גרם", True, None, {"b1": "225.00"}),
    "salmon_fillet": ("פילה סלמון טרי", "1", "קילוגרם", True, None, {"b1": "69.90"}),
    # location-6 in city mode: the wider area makes the second cheese the reference.
    "bulgarian_goat": (
        "גבינה בולגרית עיזים",
        "250",
        "גרם",
        False,
        None,
        {"far": "10.00"},
    ),
    "bulgarian_soft": (
        "גבינה בולגרית מעודנת",
        "250",
        "גרם",
        False,
        None,
        {"far": "12.00", "a1": "12.00", "b1": "12.00"},
    ),
    # Pads named by the brand, without "היגייניות".
    "pads": ("תחבושות היגייניות מקס", "12", "יחידות", False, None, {"a1": "24.20"}),
    "pads_brand": (
        "אולוויז תחבושות פלטינום 24",
        "24",
        "יחידות",
        False,
        None,
        {"b1": "19.90"},
    ),
}


@pytest.fixture
def r6_world(db_session: Session, world: World) -> RWorld:
    s = db_session
    codes = {key: f"72900080{n:05d}" for n, key in enumerate(_R6_ITEMS)}
    for key, (name, qty, unit, weighed, alt, _) in _R6_ITEMS.items():
        s.add(
            Product(
                barcode=codes[key],
                item_type=1,
                name_he=name,
                unit_qty=None if qty is None else D(qty),
                unit_type=unit,
                is_weighted=weighed,
                alt_names=alt,
            )
        )
    s.flush()
    for key, (*_, prices) in _R6_ITEMS.items():
        for attr, price in prices.items():
            s.add(_price(getattr(world, attr), codes[key], price))
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return RWorld(base=world, codes=codes)


def test_r6_piece_counts_of_packed_meat(db_session: Session, r6_world: RWorld) -> None:
    """P07 / P08: 6 schnitzels are one 700 g pack, 10 sausages one 1.5 kg pack, 2 steaks
    one 800 g pack (or 0.6 kg weighed); a small bare count stays packs."""
    w, c = r6_world.base, r6_world.codes
    lines = _lines(
        db_session,
        [
            _q("שניצל", "6", "unit"),
            _q("נקניקיות", "10"),
            _q("סטייקים", "2", "unit"),
        ],
    )
    assert [(ln.barcode, ln.qty) for ln in lines[w.a1]] == [
        (c["schnitzel"], D("1")),
        (c["sausages"], D("1")),
        (c["steak_w"], D("0.6")),
    ]
    assert [(ln.barcode, ln.qty) for ln in lines[w.b1]] == [(c["steak_800"], D("1"))]
    # Two packs of sausages without a unit are two packs.
    (two,) = _lines(db_session, [_q("נקניקיות", "2")])[w.a1]
    assert two.qty == D("2")
    pack = ProductShape(False, "m", 400.0, 1)
    pq = lambda n, **kw: priced_qty(D(n), "unit", pack, pieces=True, **kw)  # noqa: E731
    # 4 burgers of 125 g are two 400 g packs; never more packs than pieces.
    assert pq("4", piece_weight=D("0.125"), piece_count=True) == D("2")
    assert pq("1", piece_weight=D("2"), piece_count=True) == D("1")
    # A bare 3 of a weighed product stays 3 kg (an older client's "3 ק"ג").
    weighed = ProductShape(True, "m", 1000.0, 1)
    assert priced_qty(
        D("3"), None, weighed, pieces=True, piece_weight=D("0.15"), piece_count=True
    ) == D("3")
    assert counts_pieces(merge_slots([_q("נקניקיות", "10")])[0], D("0.06"))
    assert not counts_pieces(merge_slots([_q("נקניקיות", "2")])[0], D("0.06"))


def test_r6_substitute_follows_the_reference_packs(
    db_session: Session, r6_world: RWorld
) -> None:
    """P22 / P25: 4 cans of tuna are one 4-pack, so a substitute 4-pack is bought once
    (never 4 x 4); 4 packs of wipes are one 4-pack, or one 9-bundle elsewhere."""
    w, c = r6_world.base, r6_world.codes
    lines = _lines(db_session, [_q("טונה במים", "4"), _q("מגבוני תינוק", "4")])
    assert [(ln.barcode, ln.qty) for ln in lines[w.a1]] == [
        (c["tuna_ref"], D("1")),
        (c["wipes4"], D("1")),
    ]
    assert [(ln.barcode, ln.qty) for ln in lines[w.b1]] == [
        (c["tuna_quarter"], D("1")),
        (c["wipes9"], D("1")),
    ]
    ref = ProductShape(False, "m", 640.0, 4)
    slot = merge_slots([_q("טונה במים", "4")])[0]
    assert reference_packs(slot, ref) == D("1")
    assert reference_packs(merge_slots([_q("טונה במים", "1")])[0], ref) is None
    # One 4 x 160 g pack is two 392 g packs, or four 140 g cans: never more than 4.
    single = ProductShape(False, "m", 392.0, 1)
    assert substitute_packs(D("4"), single, ref, D("1")) == D("2")
    can = ProductShape(False, "m", 140.0, 1)
    assert substitute_packs(D("4"), can, ref, D("1")) == D("4")


def test_r6_pack_counts_in_names() -> None:
    """A grade is not a bottle count; "1/4", a cut "4י" and a glued "4מגבוני" are."""
    assert pack_count("שמן זית כתית מספר 2", D("750"), "מיליליטר") == 1
    assert pack_count("מים מינרלים מי עדן 6", D("9"), "ליטר") == 6
    assert pack_count("טונה במים 140ג 1/4", D("140"), "גרם") == 4
    assert pack_count('לף בראון בקבוק 330מ"ל 1/6', D("330"), "מיליליטר") == 6
    assert pack_count("גסטרונום נירוסטה 1/3", D("1"), "יחידות") == 1
    assert pack_count("טונה פוסידון במים 4י", D("392"), "גרם") == 4
    assert pack_count("4מגבוני.לתינוק98% במבינו", D("1"), "יחידות") == 4


def test_r6_few_colas_are_bottles_not_a_hidden_six_pack(
    db_session: Session, r6_world: RWorld
) -> None:
    """P27: one or two colas are bottles even where the 9 L six-pack is sold more
    widely; six may still be that pack."""
    w, c = r6_world.base, r6_world.codes
    for qty in ("1", "2"):
        (line,) = _lines(db_session, [_q("קוקה קולה", qty)])[w.a1]
        assert (line.barcode, line.qty) == (c["cola1"], D(qty)), qty
    (six,) = _lines(db_session, [_q("קוקה קולה", "6")])[w.a1]
    assert (six.barcode, six.qty) == (c["cola9"], D("1"))
    assert query_patterns("קוקה קולה", few=True).hidden_packs
    assert not query_patterns("שישית קוקה קולה", few=True).hidden_packs


def test_r6_plain_chicken_jam_and_spread(db_session: Session, r6_world: RWorld) -> None:
    """P65 / P45 / P32: "עוף" is a chicken (never "עוף טוב" deli or ground chicken
    first), "ריבה" finds "ריבת ..." and "קונפיטורת ..." but never "ריבת חלב", and
    "נוטלה" is the jar, never the brand's biscuits or "& GO"."""
    w, c = r6_world.base, r6_world.codes
    lines = _lines(db_session, [_q("עוף"), _q("ריבה"), _q("נוטלה")])
    assert [ln.barcode for ln in lines[w.a1]] == [
        c["chicken"],
        c["confiture"],
        c["nutella"],
    ]
    # B1 sells only the brand's pastrami, the jam and Nutella snacks.
    assert [ln.barcode for ln in lines[w.b1]] == [c["jam"]]
    pat = query_patterns("עוף")
    assert pat is not None
    assert not any(re.search(rx, "עוף טוב צונגו רצועות") for rx in pat.tokens[:1])
    assert re.search(pat.tokens[0], "חזה עוף טרי")
    assert query_patterns("עוף טוב") is not None
    assert re.search(query_patterns("עוף טוב").tokens[0], "עוף טוב צונגו רצועות")


def test_r6_steaks_peppers_and_flavour_spellings() -> None:
    """P64 / P63 / P73: a steak ``q`` never matches a fish or chicken steak, plain
    "פלפל" demotes snack and hot peppers, and another chain's "בטעם חמוץ" is no other
    flavour of "דוריטוס חמוץ חריף"."""
    steak = query_patterns("סטייקים")
    assert steak is not None and steak.exclude is not None
    for name in (
        "סטייק אלתית כסופה קפוא",
        "סטייק פרגיות עוף קפוא",
        "סטייק נסיכת הנילוס",
    ):
        assert re.search(steak.exclude, name), name
    assert not re.search(steak.exclude, "סטייק אנטריקוט")
    chicken = query_patterns("סטייק עוף")
    assert chicken is not None
    assert chicken.exclude is None or not re.search(chicken.exclude, "סטייק פרגיות עוף")
    pepper = query_patterns("פלפל")
    assert pepper is not None and pepper.demote is not None
    for name in ("פלפל צומה 250 גרם", "פלפל טינקרבל", "פלפלים חריפים 200 גר"):
        assert re.search(pepper.demote, name), name
    assert not re.search(pepper.demote, "פלפל אדום")
    flavour = alt_flavour_regex("דוריטוס חמוץ חריף")
    assert not re.search(flavour, "דוריטוס בטעם חמוץ")
    assert re.search(flavour, "דוריטוס בטעם גריל")


def test_r6_weighed_deli_never_stands_in(db_session: Session, r6_world: RWorld) -> None:
    """P61: 500 g of salmon is a fillet weighed at 69.90 where the store sells one, not
    a deli salmon weighed at 225 (over twice the reference's price per kg)."""
    w, c = r6_world.base, r6_world.codes
    (line,) = _lines(db_session, [_q("סלמון", "500", "g")])[w.b1]
    assert (line.barcode, line.qty) == (c["salmon_fillet"], D("0.5"))


def test_r6_city_mode_widens_the_reference_area(
    db_session: Session, r6_world: RWorld
) -> None:
    """location-6 (P52): a city search chooses the reference over the same wider area
    as a GPS search, so a store prices the same product either way."""
    w, c = r6_world.base, r6_world.codes
    by_city = compute_basket(
        db_session,
        [_q("גבינה בולגרית")],
        LocationFilter(city="בית שמש", radius_km=1.0),
        [],
    )
    (line,) = _by_store(by_city)[w.far].lines
    assert (line.barcode, line.match) == (c["bulgarian_soft"], "exact")
    by_gps = compute_basket(
        db_session,
        [_q("גבינה בולגרית")],
        LocationFilter(lat=31.7500, lon=34.9900, radius_km=1.0),
        [],
    )
    assert _by_store(by_gps)[w.far].lines[0].barcode == c["bulgarian_soft"]


def test_r6_pads_by_brand_and_fuller_names(
    db_session: Session, r6_world: RWorld
) -> None:
    """P23 / P40: pads named by the brand are found; a cut stored name shows another
    chain's spelling that names more of ``q``."""
    w, c = r6_world.base, r6_world.codes
    lines = _lines(db_session, [_q("תחבושות היגייניות")])
    assert lines[w.a1][0].barcode == c["pads"]
    assert lines[w.b1][0].barcode == c["pads_brand"]
    alt = "נוטרילון שלב 1 800 גרם | תחליף חלב שלב 1"
    assert fuller_name("תרכובת מזון לתינוקות", alt, "נוטרילון שלב 1") == (
        "נוטרילון שלב 1 800 גרם"
    )
    slim = "סלים דליס חטיף דגנים | שוקולד חלב סלים דליס"
    assert (
        fuller_name("מרבה סלים דליס שוקול", slim, "סלים דליס שוקולד חלב")
        == "שוקולד חלב סלים דליס"
    )
    # The stored name already names the query, or is not cut: kept.
    assert fuller_name("שוקו טרה מועשר בבקבו", "משקה שוקו", "שוקו") == (
        "שוקו טרה מועשר בבקבו"
    )
    assert fuller_name("תרכובת מזון", alt, "נוטרילון") == "תרכובת מזון"
