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


def _q(q: str, qty: str = "1") -> QueryItem:
    return QueryItem(q=q, qty=D(qty))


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
    # Only a chicken steak is left at B1: demoted, still better than nothing.
    assert picked[w.b1] == (c["chicken_steak"], "similar")
    assert w.b_online not in picked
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
    # A pack word also matches "6*330": the cans are the six-pack, the single bottle at
    # A1 is not (no fallback, since B1 matches).
    picked = _picked(db_session, "שישית מירינדה")
    assert picked == {w.b1: (c["mirinda_cans"], "exact")}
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
