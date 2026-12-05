"""Integration tests for the catalog endpoints: chains, cities, stores, search, product
detail and price history (docs/contracts.md section 5).

Every test seeds a small fixed world inside the rolled-back ``db_session`` and refreshes the
two materialized views in the same transaction. Times are relative to the database's
``now()`` so the tests do not depend on the wall clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.history import daily_minimums
from app.services.search import barcode_candidates, is_barcode_query, like_escape

# City centroids come from the 0002 seed (cities.csv).
JERUSALEM = (31.783812, 35.220469)
TEL_AVIV = (32.076390, 34.789318)

SHUFERSAL_CODE = "7290027600007"
RAMI_CODE = "7290058140886"

MILK = "7290000000017"
CHOCO = "7290000000024"
BAMBA = "7290000000031"
HALVA = "7290000000048"
COFFEE = "0012345678905"
TOMATO = f"int:{SHUFERSAL_CODE}:1234567"
COLA = "5449000000996"


@dataclass(frozen=True)
class World:
    shufersal: int
    rami: int
    victory: int
    s_jlm: int  # Shufersal Jerusalem, ~1 km from the centroid
    r_jlm: int  # Rami Levy Jerusalem, ~4 km
    s_tlv: int  # Shufersal Tel Aviv
    s_online: int  # Shufersal online
    r_nogeom: int  # Rami Levy, city Jerusalem but no coordinates
    promo_public: int
    promo_club: int
    promo_expired: int


def _id(session: Session, sql: str, **params: object) -> int:
    return int(session.execute(text(sql), params).scalar_one())


def _chain(session: Session, code: str, slug: str, name: str) -> int:
    return _id(
        session,
        "INSERT INTO chains (chain_code, slug, name_he) VALUES (:c, :s, :n) RETURNING id",
        c=code,
        s=slug,
        n=name,
    )


def _store(
    session: Session,
    chain_id: int,
    code: str,
    name: str,
    *,
    city: str | None,
    city_code: int | None,
    point: tuple[float, float] | None,
    channel: str = "store",
) -> int:
    geom = (
        "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography"
        if point is not None
        else "NULL"
    )
    lat, lon = point if point is not None else (None, None)
    return _id(
        session,
        f"""
        INSERT INTO stores (chain_id, store_code, channel, name, city, city_code,
                            address, geom, geom_source)
        VALUES (:chain_id, :code, :channel, :name, :city, :city_code, :address,
                {geom}, :geom_source)
        RETURNING id
        """,
        chain_id=chain_id,
        code=code,
        channel=channel,
        name=name,
        city=city,
        city_code=city_code,
        address="www.example.co.il" if channel == "online" else "רחוב הדוגמה 1",
        lat=lat,
        lon=lon,
        geom_source="address" if point is not None else None,
    )


def _product(
    session: Session,
    barcode: str,
    name: str,
    manufacturer: str | None,
    *,
    item_type: int = 1,
    chain_id: int | None = None,
    unit_qty: str | None = None,
    unit_type: str | None = None,
    is_weighted: bool = False,
) -> None:
    session.execute(
        text(
            """
            INSERT INTO products (barcode, item_type, chain_id, name_he, manufacturer,
                                  unit_qty, unit_type, is_weighted)
            VALUES (:b, :t, :c, :n, :m, :q, :u, :w)
            """
        ),
        {
            "b": barcode,
            "t": item_type,
            "c": chain_id,
            "n": name,
            "m": manufacturer,
            "q": None if unit_qty is None else Decimal(unit_qty),
            "u": unit_type,
            "w": is_weighted,
        },
    )


def _price(
    session: Session,
    store_id: int,
    barcode: str,
    price: str,
    days_ago: int,
    unit_price: str | None = None,
) -> None:
    """A price row at 12:00 Israel time, ``days_ago`` local days before today."""
    session.execute(
        text(
            """
            INSERT INTO prices (store_id, barcode, price, unit_price, observed_at)
            VALUES (:s, :b, :p, :u,
                    (((now() AT TIME ZONE 'Asia/Jerusalem')::date - :k) + time '12:00')
                    AT TIME ZONE 'Asia/Jerusalem')
            """
        ),
        {
            "s": store_id,
            "b": barcode,
            "p": Decimal(price),
            "u": None if unit_price is None else Decimal(unit_price),
            "k": days_ago,
        },
    )


def _promo(
    session: Session,
    store_id: int,
    code: str,
    barcodes: list[str],
    *,
    description: str,
    discounted_price: str,
    min_qty: str = "1",
    club_only: bool = False,
    starts: str = "-1 day",
    ends: str = "+7 days",
) -> int:
    promo_id = _id(
        session,
        """
        INSERT INTO promotions (store_id, promo_code, description, reward_type, min_qty,
                                discounted_price, club_only, starts_at, ends_at)
        VALUES (:s, :c, :d, 10, :q, :p, :club,
                now() + CAST(:starts AS interval), now() + CAST(:ends AS interval))
        RETURNING id
        """,
        s=store_id,
        c=code,
        d=description,
        q=Decimal(min_qty),
        p=Decimal(discounted_price),
        club=club_only,
        starts=starts,
        ends=ends,
    )
    for barcode in barcodes:
        session.execute(
            text("INSERT INTO promotion_items (promotion_id, barcode) VALUES (:p, :b)"),
            {"p": promo_id, "b": barcode},
        )
    return promo_id


def _local_today(session: Session) -> date:
    return session.execute(
        text("SELECT (now() AT TIME ZONE 'Asia/Jerusalem')::date")
    ).scalar_one()


@pytest.fixture
def world(db_session: Session) -> World:
    s = db_session
    shufersal = _chain(s, SHUFERSAL_CODE, "SHUFERSAL", "שופרסל")
    rami = _chain(s, RAMI_CODE, "RAMI_LEVY", "רמי לוי")
    victory = _chain(s, "7290696200003", "VICTORY_NEW_SOURCE", "ויקטורי")

    s_jlm = _store(
        s,
        shufersal,
        "001",
        "שופרסל דיל תלפיות",
        city="ירושלים",
        city_code=3000,
        point=(31.7900, 35.2100),
    )
    r_jlm = _store(
        s,
        rami,
        "002",
        "רמי לוי גבעת שאול",
        city="ירושלים",
        city_code=3000,
        point=(31.7500, 35.2000),
    )
    s_tlv = _store(
        s,
        shufersal,
        "003",
        "שופרסל שלי דיזנגוף",
        city="תל אביב - יפו",
        city_code=5000,
        point=(32.0800, 34.7800),
    )
    s_online = _store(
        s,
        shufersal,
        "097",
        "שופרסל אונליין",
        city=None,
        city_code=None,
        point=None,
        channel="online",
    )
    r_nogeom = _store(
        s,
        rami,
        "005",
        "רמי לוי ללא מיקום",
        city="ירושלים",
        city_code=3000,
        point=None,
    )

    _product(s, MILK, "חלב תנובה 3% 1 ליטר", "תנובה", unit_qty="1", unit_type="ליטר")
    _product(s, CHOCO, "שוקו בקרטון", "תנובה", unit_qty="1", unit_type="ליטר")
    _product(s, BAMBA, "במבה 80 גרם", "אסם", unit_qty="80", unit_type="גרם")
    _product(s, HALVA, "חלבה וניל", "אחווה")
    _product(s, COFFEE, "קפה טורקי", "עלית")
    _product(s, COLA, "Coca Cola זירו 1.5 ליטר", "קוקה קולה")
    _product(
        s,
        TOMATO,
        "עגבניות",
        None,
        item_type=0,
        chain_id=shufersal,
        unit_qty="1",
        unit_type="קילוגרם",
        is_weighted=True,
    )

    # Milk history: Shufersal Jerusalem changed twice in the last 10 days.
    _price(s, s_jlm, MILK, "7.00", 200, unit_price="7.0000")
    _price(s, s_jlm, MILK, "6.80", 10, unit_price="6.8000")
    _price(s, s_jlm, MILK, "6.50", 2, unit_price="6.5000")
    _price(s, r_jlm, MILK, "5.90", 5, unit_price="5.9000")
    _price(s, s_tlv, MILK, "6.20", 1)
    _price(s, s_online, MILK, "6.90", 3)
    _price(s, s_jlm, BAMBA, "4.90", 3)
    _price(s, s_tlv, BAMBA, "5.00", 3)
    _price(s, s_jlm, TOMATO, "7.90", 3)
    _price(s, r_nogeom, CHOCO, "8.00", 3)
    _price(s, s_jlm, COFFEE, "19.90", 3)

    promo_public = _promo(
        s,
        s_jlm,
        "P1",
        [MILK],
        description="2 ב-12",
        discounted_price="6.00",
        min_qty="2",
    )
    promo_club = _promo(
        s,
        s_jlm,
        "P2",
        [MILK],
        description="מחיר מועדון",
        discounted_price="5.00",
        club_only=True,
    )
    promo_expired = _promo(
        s,
        s_jlm,
        "P3",
        [MILK],
        description="מבצע שהסתיים",
        discounted_price="3.00",
        starts="-10 days",
        ends="-1 day",
    )

    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    s.execute(text("REFRESH MATERIALIZED VIEW yearly_min"))
    return World(
        shufersal=shufersal,
        rami=rami,
        victory=victory,
        s_jlm=s_jlm,
        r_jlm=r_jlm,
        s_tlv=s_tlv,
        s_online=s_online,
        r_nogeom=r_nogeom,
        promo_public=promo_public,
        promo_club=promo_club,
        promo_expired=promo_expired,
    )


def _jlm_point(**extra: object) -> dict[str, object]:
    return {"lat": JERUSALEM[0], "lon": JERUSALEM[1], **extra}


# --------------------------------------------------------------------------- unit


def test_like_escape() -> None:
    assert like_escape("50%_a\\b") == "50\\%\\_a\\\\b"


def test_barcode_query_detection() -> None:
    assert is_barcode_query("7290000000017")
    assert is_barcode_query("1234567")
    assert not is_barcode_query("123456")
    assert not is_barcode_query("729000000001a")


def test_barcode_candidates_variants() -> None:
    keys = barcode_candidates("012345678905", ["7290027600007"])
    assert keys[0] == "012345678905"
    assert "12345678905" in keys
    assert "0012345678905" in keys
    assert "int:7290027600007:012345678905" in keys
    assert "int:7290027600007:12345678905" in keys
    assert len(keys) == len(set(keys))


def test_daily_minimums_carry_forward() -> None:
    d0 = date(2026, 1, 1)
    points = daily_minimums(
        {1: Decimal("7.00")},
        {
            d0 + timedelta(days=1): [(2, Decimal("6.00"))],
            d0 + timedelta(days=2): [(1, Decimal("6.50")), (2, Decimal("8.00"))],
        },
        d0,
        d0 + timedelta(days=3),
    )
    assert points == [
        (d0, Decimal("7.00")),
        (d0 + timedelta(days=1), Decimal("6.00")),  # new store at 6.00
        (d0 + timedelta(days=2), Decimal("6.00")),  # store 2 was 6.00 until its change
        (d0 + timedelta(days=3), Decimal("6.50")),
    ]


def test_daily_minimums_starts_at_first_price() -> None:
    d0 = date(2026, 1, 1)
    points = daily_minimums(
        {}, {d0 + timedelta(days=2): [(1, Decimal("3.00"))]}, d0, d0 + timedelta(days=3)
    )
    assert [p[0] for p in points] == [d0 + timedelta(days=2), d0 + timedelta(days=3)]


# --------------------------------------------------------------------------- chains


def test_chains_with_store_counts(client, world: World) -> None:
    resp = client.get("/v1/chains")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    by_id = {c["id"]: c for c in resp.json()}
    assert by_id[world.shufersal] == {
        "id": world.shufersal,
        "slug": "SHUFERSAL",
        "chain_code": SHUFERSAL_CODE,
        "name_he": "שופרסל",
        "store_count": 3,
    }
    assert by_id[world.rami]["store_count"] == 2
    assert by_id[world.victory]["store_count"] == 0


# --------------------------------------------------------------------------- cities


def test_cities_only_with_stores(client, world: World) -> None:
    resp = client.get("/v1/cities")
    assert resp.status_code == 200
    body = resp.json()
    assert [c["code"] for c in body] == [3000, 5000]  # store_count desc
    jlm = body[0]
    assert jlm["name_he"] == "ירושלים"
    assert jlm["store_count"] == 3
    assert jlm["lat"] == pytest.approx(JERUSALEM[0], abs=1e-4)
    assert jlm["lon"] == pytest.approx(JERUSALEM[1], abs=1e-4)


def test_cities_prefix_query(client, world: World) -> None:
    body = client.get("/v1/cities", params={"q": "ירו"}).json()
    assert [c["code"] for c in body] == [3000]


def test_cities_alias_and_separators(client, world: World) -> None:
    for q in ("תל אביב", "תל-אביב", "תל אביב יפו"):
        body = client.get("/v1/cities", params={"q": q}).json()
        assert body and body[0]["code"] == 5000, q
        assert body[0]["name_he"] == "תל אביב - יפו"


def test_cities_all_includes_cities_without_stores(client, world: World) -> None:
    assert client.get("/v1/cities", params={"q": "חיפה"}).json() == []
    body = client.get("/v1/cities", params={"q": "חיפה", "all": "true"}).json()
    assert body[0]["name_he"] == "חיפה"
    assert body[0]["store_count"] == 0


def test_cities_limit(client, world: World) -> None:
    body = client.get("/v1/cities", params={"all": "true", "limit": 5}).json()
    assert len(body) == 5
    assert client.get("/v1/cities", params={"limit": 101}).status_code == 422


# --------------------------------------------------------------------------- stores


def test_stores_by_point_sorted_with_online_last(client, world: World) -> None:
    body = client.get("/v1/stores", params=_jlm_point()).json()
    assert [s["id"] for s in body] == [world.s_jlm, world.r_jlm, world.s_online]
    first = body[0]
    assert first["chain_id"] == world.shufersal
    assert first["chain_name"] == "שופרסל"
    assert first["store_code"] == "001"
    assert first["channel"] == "store"
    assert first["lat"] == pytest.approx(31.79)
    assert first["lon"] == pytest.approx(35.21)
    assert 0.5 < first["distance_km"] < 2.0
    assert round(first["distance_km"], 2) == first["distance_km"]
    assert body[2]["channel"] == "online"
    assert body[2]["distance_km"] is None
    assert body[2]["lat"] is None


def test_stores_by_city_includes_city_match_without_geom(client, world: World) -> None:
    body = client.get(
        "/v1/stores", params={"city": "ירושלים", "channels": "store"}
    ).json()
    ids = [s["id"] for s in body]
    assert ids == [world.s_jlm, world.r_jlm, world.r_nogeom]
    assert body[2]["distance_km"] is None


def test_stores_by_city_alias_matches_canonical_city(
    client, world: World, db_session: Session
) -> None:
    db_session.execute(
        text(
            "INSERT INTO city_aliases (alias, code) VALUES ('ירושלים עיר הקודש', 3000)"
        )
    )
    params = {"channels": "store"}
    canonical = client.get("/v1/stores", params={**params, "city": "ירושלים"}).json()
    alias = client.get(
        "/v1/stores", params={**params, "city": "ירושלים עיר הקודש"}
    ).json()
    assert [s["id"] for s in alias] == [s["id"] for s in canonical]
    assert [s["distance_km"] for s in alias] == [s["distance_km"] for s in canonical]


def test_stores_lat_lon_wins_over_city(client, world: World) -> None:
    params = {
        "lat": TEL_AVIV[0],
        "lon": TEL_AVIV[1],
        "city": "ירושלים",
        "channels": "store",
    }
    body = client.get("/v1/stores", params=params).json()
    assert [s["id"] for s in body] == [world.s_tlv]


def test_stores_online_only_and_pagination(client, world: World) -> None:
    body = client.get("/v1/stores", params={"channels": "online"}).json()
    assert [s["id"] for s in body] == [world.s_online]
    page = client.get(
        "/v1/stores", params={**_jlm_point(), "limit": 1, "offset": 1}
    ).json()
    assert [s["id"] for s in page] == [world.r_jlm]


def test_stores_bad_location(client, world: World) -> None:
    resp = client.get("/v1/stores", params={"lat": 31.7})
    assert resp.status_code == 422
    assert "lat and lon" in resp.json()["detail"]
    assert client.get("/v1/stores", params={"channels": "tv"}).status_code == 422
    assert client.get("/v1/stores", params={"radius_km": 51}).status_code == 422


# --------------------------------------------------------------------------- search


def test_search_text_with_aggregates_in_range(client, world: World) -> None:
    resp = client.get("/v1/search", params={"q": "חלב", **_jlm_point()})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    milk, halva = body["items"]
    assert milk == {
        "barcode": MILK,
        "name_he": "חלב תנובה 3% 1 ליטר",
        "manufacturer": "תנובה",
        "item_type": 1,
        "chain_id": None,
        "unit_qty": "1",
        "unit_type": "ליטר",
        "min_price": "5.90",
        "max_price": "6.90",
        "store_count": 3,  # Shufersal JLM, Rami JLM, online
    }
    # Sold nowhere: still listed, without prices.
    assert halva["barcode"] == HALVA
    assert halva["min_price"] is None
    assert halva["max_price"] is None
    assert halva["store_count"] == 0


def test_search_aggregates_follow_channels_and_radius(client, world: World) -> None:
    def milk(params: dict[str, object]) -> dict[str, object]:
        items = client.get("/v1/search", params={"q": "חלב", **params}).json()["items"]
        return next(i for i in items if i["barcode"] == MILK)

    store_only = milk(_jlm_point(channels="store"))
    assert (
        store_only["min_price"],
        store_only["max_price"],
        store_only["store_count"],
    ) == (
        "5.90",
        # Shufersal JLM lists 6.50 but its public "2 ב-12" promo is 6.00 per unit; the
        # club promo (5.00) does not count.
        "6.00",
        2,
    )
    everywhere = milk({})
    assert everywhere["store_count"] == 4
    assert everywhere["max_price"] == "6.90"
    wide = milk(_jlm_point(radius_km=50, channels="store"))
    assert wide["store_count"] == 2  # Tel Aviv is ~55 km away
    city = milk({"city": "ירושלים", "channels": "store"})
    assert city["store_count"] == 2


def test_search_manufacturer(client, world: World) -> None:
    body = client.get("/v1/search", params={"q": "תנובה"}).json()
    assert {i["barcode"] for i in body["items"]} == {MILK, CHOCO}


def test_search_short_hebrew_and_typo(client, world: World) -> None:
    short = client.get("/v1/search", params={"q": "במ"}).json()
    assert [i["barcode"] for i in short["items"]] == [BAMBA]
    typo = client.get("/v1/search", params={"q": "במבא"}).json()
    assert typo["items"] and typo["items"][0]["barcode"] == BAMBA


def test_search_latin_is_case_insensitive(client, world: World) -> None:
    for q in ("coca", "COLA", "Coca Cola"):
        body = client.get("/v1/search", params={"q": q}).json()
        assert [i["barcode"] for i in body["items"]] == [COLA], q


def test_search_multi_token_any_order(client, world: World) -> None:
    body = client.get("/v1/search", params={"q": "תנובה חלב"}).json()
    assert body["items"][0]["barcode"] == MILK


def test_search_barcode_first(client, world: World) -> None:
    body = client.get("/v1/search", params={"q": MILK}).json()
    assert body["total"] == 1
    assert body["items"][0]["barcode"] == MILK
    # Scanner dropped the leading zeros of an EAN-13.
    coffee = client.get("/v1/search", params={"q": "12345678905"}).json()
    assert [i["barcode"] for i in coffee["items"]] == [COFFEE]
    # Chain-internal code typed as digits.
    tomato = client.get("/v1/search", params={"q": "1234567"}).json()
    assert [i["barcode"] for i in tomato["items"]] == [TOMATO]
    assert tomato["items"][0]["item_type"] == 0
    assert tomato["items"][0]["chain_id"] == world.shufersal
    # Exact stored key, not digits-only.
    exact = client.get("/v1/search", params={"q": TOMATO}).json()
    assert exact["items"][0]["barcode"] == TOMATO


def test_search_unknown_barcode_falls_back_to_text(client, world: World) -> None:
    body = client.get("/v1/search", params={"q": "9999999999999"}).json()
    assert body == {"total": 0, "items": []}


def test_search_pagination_keeps_total(client, world: World) -> None:
    first = client.get("/v1/search", params={"q": "חלב", "limit": 1}).json()
    assert first["total"] == 2 and len(first["items"]) == 1
    second = client.get(
        "/v1/search", params={"q": "חלב", "limit": 1, "offset": 1}
    ).json()
    assert second["total"] == 2
    assert second["items"][0]["barcode"] != first["items"][0]["barcode"]
    beyond = client.get("/v1/search", params={"q": "חלב", "offset": 10}).json()
    assert beyond == {"total": 2, "items": []}


def test_search_like_wildcards_are_literal(client, world: World) -> None:
    assert client.get("/v1/search", params={"q": "3%"}).json()["total"] == 1
    assert client.get("/v1/search", params={"q": "__"}).json()["total"] == 0


def test_search_validation(client, world: World) -> None:
    assert client.get("/v1/search").status_code == 422
    resp = client.get("/v1/search", params={"q": "   "})
    assert resp.status_code == 422
    assert resp.json() == {"detail": "q must not be empty"}
    assert client.get("/v1/search", params={"q": "xy", "limit": 0}).status_code == 422
    # The iOS client searches from 2 characters; 1 character is rejected, also when it
    # only reaches 2 with whitespace.
    assert client.get("/v1/search", params={"q": "x"}).status_code == 422
    for q in ("ב ", " ב "):
        resp = client.get("/v1/search", params={"q": q})
        assert resp.status_code == 422, q
        assert resp.json() == {"detail": "q must be at least 2 characters"}


# --------------------------------------------------------------------------- product detail


def test_product_detail(client, world: World) -> None:
    resp = client.get(f"/v1/products/{MILK}", params=_jlm_point())
    assert resp.status_code == 200
    body = resp.json()
    assert body["product"] == {
        "barcode": MILK,
        "name_he": "חלב תנובה 3% 1 ליטר",
        "manufacturer": "תנובה",
        "item_type": 1,
        "chain_id": None,
        "unit_qty": "1",
        "unit_type": "ליטר",
        "brand": None,
        "category": None,
        "is_weighted": False,
    }
    prices = body["prices"]
    assert [p["store"]["id"] for p in prices] == [
        world.r_jlm,
        world.s_jlm,
        world.s_online,
    ]

    rami = prices[0]
    assert rami["price"] == "5.90"
    assert rami["unit_price"] == "5.9000"
    assert rami["promotions"] == []
    assert rami["best_public_price"] == "5.90"
    assert rami["best_club_price"] is None

    shuf = prices[1]
    assert shuf["price"] == "6.50"
    assert shuf["unit_price"] == "6.5000"
    assert shuf["best_public_price"] == "6.00"
    assert shuf["best_club_price"] == "5.00"
    promos = shuf["promotions"]
    assert [p["id"] for p in promos] == [world.promo_club, world.promo_public]
    club, public = promos
    assert club["club_only"] is True
    assert club["discounted_price"] == "5.00"
    assert public["description"] == "2 ב-12"
    assert public["min_qty"] == "2"
    assert public["discounted_price"] == "6.00"
    assert public["club_only"] is False
    assert public["starts_at"] and public["ends_at"]
    assert world.promo_expired not in {p["id"] for p in promos}

    online = prices[2]
    assert online["store"]["channel"] == "online"
    assert online["store"]["distance_km"] is None
    assert online["unit_price"] is None

    assert body["yearly_min"]["price"] == "5.90"
    assert body["yearly_min"]["chain_name"] == "רמי לוי"
    assert body["yearly_min"]["store_name"] == "רמי לוי גבעת שאול"
    assert body["yearly_min"]["observed_at"]


def test_product_detail_club_chains_do_not_reorder(client, world: World) -> None:
    # Contract: sorted by best_public_price; club prices are shown to everyone.
    plain = client.get(f"/v1/products/{MILK}", params=_jlm_point()).json()
    params = _jlm_point(club_chains=str(world.shufersal))
    member = client.get(f"/v1/products/{MILK}", params=params).json()
    assert member == plain
    assert [p["store"]["id"] for p in member["prices"]] == [
        world.r_jlm,
        world.s_jlm,
        world.s_online,
    ]


def test_product_detail_datetimes_are_utc(client, world: World) -> None:
    body = client.get(f"/v1/products/{MILK}", params=_jlm_point()).json()
    shuf = next(p for p in body["prices"] if p["store"]["id"] == world.s_jlm)
    stamps = [
        shuf["observed_at"],
        shuf["promotions"][0]["starts_at"],
        shuf["promotions"][0]["ends_at"],
        body["yearly_min"]["observed_at"],
    ]
    for stamp in stamps:
        assert stamp.endswith(("Z", "+00:00")), stamp


def test_product_detail_location_filter(client, world: World) -> None:
    tlv = {"lat": TEL_AVIV[0], "lon": TEL_AVIV[1], "channels": "store"}
    prices = client.get(f"/v1/products/{MILK}", params=tlv).json()["prices"]
    assert [p["store"]["id"] for p in prices] == [world.s_tlv]
    assert prices[0]["promotions"] == []
    assert prices[0]["unit_price"] is None


def test_product_detail_not_sold_in_range(client, world: World) -> None:
    body = client.get(f"/v1/products/{HALVA}", params=_jlm_point()).json()
    assert body["prices"] == []
    assert body["yearly_min"] is None


def test_product_detail_internal_code(client, world: World) -> None:
    resp = client.get(f"/v1/products/{TOMATO}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["product"]["item_type"] == 0
    assert body["product"]["is_weighted"] is True
    assert [p["store"]["id"] for p in body["prices"]] == [world.s_jlm]


def test_product_detail_unknown(client, world: World) -> None:
    resp = client.get("/v1/products/0000000000000")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "product not found"}


# --------------------------------------------------------------------------- history


def test_history_carry_forward(client, db_session: Session, world: World) -> None:
    today = _local_today(db_session)
    resp = client.get(f"/v1/products/{MILK}/history", params={"days": 30})
    assert resp.status_code == 200
    body = resp.json()
    assert body["barcode"] == MILK
    series = {s["chain_id"]: s for s in body["series"]}
    assert set(series) == {world.shufersal, world.rami}

    shuf = series[world.shufersal]
    assert shuf["chain_name"] == "שופרסל"
    points = {date.fromisoformat(p["date"]): p["min_price"] for p in shuf["points"]}
    assert len(points) == 30
    assert min(points) == today - timedelta(days=29)
    assert max(points) == today
    # 7.00 was set 200 days ago, before the window: carried in.
    assert points[today - timedelta(days=29)] == "7.00"
    assert points[today - timedelta(days=11)] == "7.00"
    assert points[today - timedelta(days=10)] == "6.80"
    assert points[today - timedelta(days=3)] == "6.80"
    assert points[today - timedelta(days=2)] == "6.50"
    # Tel Aviv (same chain) at 6.20 from yesterday; online 6.90 does not beat it.
    assert points[today - timedelta(days=1)] == "6.20"
    assert points[today] == "6.20"

    rami = series[world.rami]
    rami_points = [(p["date"], p["min_price"]) for p in rami["points"]]
    assert rami_points[0] == ((today - timedelta(days=5)).isoformat(), "5.90")
    assert len(rami_points) == 6

    assert body["yearly_min"]["price"] == "5.90"


def test_history_full_year_starts_at_first_price(
    client, db_session: Session, world: World
) -> None:
    today = _local_today(db_session)
    body = client.get(f"/v1/products/{MILK}/history").json()
    shuf = next(s for s in body["series"] if s["chain_id"] == world.shufersal)
    assert shuf["points"][0] == {
        "date": (today - timedelta(days=200)).isoformat(),
        "min_price": "7.00",
    }
    assert len(shuf["points"]) == 201


def test_history_no_prices_and_errors(client, world: World) -> None:
    body = client.get(f"/v1/products/{HALVA}/history").json()
    assert body == {"barcode": HALVA, "series": [], "yearly_min": None}
    assert client.get("/v1/products/nope/history").status_code == 404
    assert (
        client.get(f"/v1/products/{MILK}/history", params={"days": 0}).status_code
        == 422
    )
    assert (
        client.get(f"/v1/products/{MILK}/history", params={"days": 401}).status_code
        == 422
    )


# --------------------------------------------------------------------------- review fixes

UPC_A = (
    "11210000094"  # stored by the chain as 11 digits; scanned as EAN-13 0011210000094
)
PROMO_SORT = "7290000000055"
YEARLY_STABLE = "7290000000062"
YEARLY_DROP = "7290000000079"


def _refresh(session: Session) -> None:
    session.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    session.execute(text("REFRESH MATERIALIZED VIEW yearly_min"))


def test_yearly_min_carries_a_price_older_than_the_window(
    client, db_session: Session, world: World
) -> None:
    s = db_session
    _product(s, YEARLY_STABLE, "שמן זית", "יד מרדכי")
    _product(s, YEARLY_DROP, "אורז", "סוגת")
    # Unchanged for 370 days and still the shelf price: it is the yearly minimum.
    _price(s, world.s_jlm, YEARLY_STABLE, "15.00", 370)
    _price(s, world.s_tlv, YEARLY_STABLE, "22.70", 5)
    # 5.00 from 380 days ago until 30 days ago, then 9.00.
    _price(s, world.r_jlm, YEARLY_DROP, "5.00", 380)
    _price(s, world.r_jlm, YEARLY_DROP, "9.00", 30)
    _refresh(s)
    window_start = s.execute(text("SELECT now() - INTERVAL '1 year'")).scalar_one()

    stable = client.get(f"/v1/products/{YEARLY_STABLE}").json()
    assert {p["price"] for p in stable["prices"]} == {"15.00", "22.70"}
    assert stable["yearly_min"]["price"] == "15.00"
    assert stable["yearly_min"]["store_name"] == "שופרסל דיל תלפיות"
    # A carried row is reported at the window start, inside the 12 months shown.
    observed = datetime.fromisoformat(stable["yearly_min"]["observed_at"])
    assert abs((observed - window_start).total_seconds()) < 60

    history = client.get(f"/v1/products/{YEARLY_DROP}/history").json()
    (series,) = history["series"]
    assert min(Decimal(p["min_price"]) for p in series["points"]) == Decimal("5.00")
    assert history["yearly_min"]["price"] == "5.00"
    detail = client.get(f"/v1/products/{YEARLY_DROP}").json()
    assert detail["yearly_min"]["price"] == "5.00"


def test_product_lookup_resolves_upc_a_scanned_as_ean13(
    client, db_session: Session, world: World
) -> None:
    _product(db_session, UPC_A, "רוטב טבסקו", "McIlhenny")
    _price(db_session, world.s_jlm, UPC_A, "18.90", 3)
    _refresh(db_session)

    for code in ("0011210000094", "011210000094", UPC_A):
        resp = client.get(f"/v1/products/{code}", params=_jlm_point())
        assert resp.status_code == 200, code
        body = resp.json()
        assert body["product"]["barcode"] == UPC_A
        assert [p["price"] for p in body["prices"]] == ["18.90"]
        history = client.get(f"/v1/products/{code}/history").json()
        assert history["barcode"] == UPC_A
        assert history["series"][0]["points"][-1]["min_price"] == "18.90"

    # A numeric code never resolves to a chain's internal key (TOMATO is int:...:1234567).
    assert client.get("/v1/products/1234567").status_code == 404
    assert client.get("/v1/products/0001234567").status_code == 404


def test_product_detail_sorts_by_best_public_price(
    client, db_session: Session, world: World
) -> None:
    """The store whose public promo beats the other's list price comes first."""
    s = db_session
    _product(s, PROMO_SORT, "קפה נמס", "עלית")
    _price(s, world.s_jlm, PROMO_SORT, "7.00", 3)
    _price(s, world.r_jlm, PROMO_SORT, "6.00", 3)
    _promo(
        s,
        world.s_jlm,
        "P-SORT",
        [PROMO_SORT],
        description="מבצע קפה",
        discounted_price="5.00",
    )
    _refresh(s)
    body = client.get(f"/v1/products/{PROMO_SORT}", params=_jlm_point()).json()
    rows = [
        (p["store"]["id"], p["price"], p["best_public_price"]) for p in body["prices"]
    ]
    assert rows == [(world.s_jlm, "7.00", "5.00"), (world.r_jlm, "6.00", "6.00")]

    # Search reports the same per-unit best price, not the list price.
    params = {"q": PROMO_SORT, **_jlm_point()}
    item = client.get("/v1/search", params=params).json()["items"][0]
    assert (item["min_price"], item["max_price"], item["store_count"]) == (
        "5.00",
        "6.00",
        2,
    )
    # Club promos do not lower the public range.
    _promo(
        s,
        world.r_jlm,
        "P-SORT-CLUB",
        [PROMO_SORT],
        description="מועדון",
        discounted_price="1.00",
        club_only=True,
    )
    item = client.get("/v1/search", params=params).json()["items"][0]
    assert item["min_price"] == "5.00"


def test_search_aggregates_only_the_top_candidates(
    client, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import search as search_service

    monkeypatch.setattr(search_service, "AGGREGATE_TOP_K", 1)
    full = client.get("/v1/search", params={"q": "חלב", "limit": 5}).json()
    first = client.get("/v1/search", params={"q": "חלב", "limit": 1}).json()
    # total counts every match; offset + limit widens the bound, so later pages have rows.
    assert first["total"] == full["total"]
    assert len(full["items"]) == full["total"] > 1
    second = client.get(
        "/v1/search", params={"q": "חלב", "limit": 1, "offset": 1}
    ).json()
    assert second["items"][0]["barcode"] == full["items"][1]["barcode"]


@pytest.mark.parametrize(
    "path",
    [
        "/v1/search?q=a%00b",
        "/v1/stores?city=a%00b",
        "/v1/cities?q=a%00b",
        "/v1/products/12%0034",
        "/v1/products/12%0034/history",
    ],
)
def test_nul_in_query_or_path_is_422(client, world: World, path: str) -> None:
    resp = client.get(path)
    assert resp.status_code == 422
    assert resp.json() == {"detail": "request must not contain NUL characters"}


@pytest.mark.parametrize(
    "body",
    [
        {"items": [{"barcode": "12" + chr(0) + "34", "qty": "1"}]},
        {"items": [{"barcode": MILK, "qty": "1"}], "city": "a" + chr(0)},
    ],
)
def test_nul_in_basket_body_is_422(client, world: World, body: dict) -> None:
    resp = client.post("/v1/basket", json=body)
    assert resp.status_code == 422
    assert "must not contain NUL characters" in resp.json()["detail"]


def test_database_data_error_is_422(client, world: World) -> None:
    """Any other value PostgreSQL rejects is the client's input, not a 500."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.exc import DataError

    from app.main import _data_error_handler

    probe = FastAPI()
    probe.add_exception_handler(DataError, _data_error_handler)

    @probe.get("/boom")
    def boom() -> None:
        raise DataError("SELECT 1", {}, ValueError("numeric field overflow"))

    resp = TestClient(probe).get("/boom")
    assert resp.status_code == 422
    assert resp.json() == {"detail": "invalid value in request"}


# ------------------------------------------- search relevance (family list, 2026-12)


def test_search_link_picker_relevance(
    client, db_session: Session, world: World
) -> None:
    """search-1/2/4/5, fresh-9, branded-9, household-7, names-5, search-8."""
    s = db_session
    near, far = world.s_jlm, world.s_tlv
    rows = [
        # (barcode, name, manufacturer, stores, unit_qty, unit_type)
        (
            "7290000100001",
            "עגבניות מרוסקות 400",
            "יכין",
            [near, world.r_jlm],
            "400",
            "גרם",
        ),
        ("7290000100002", "עגבניה", None, [near], "1", "קילוגרם"),
        ("7290000100003", "עגבניות שרי מיובשות", None, [far], "200", "גרם"),
        ("7290000100004", "ענבים שחורים", "בננות החוף", [near], "1", "קילוגרם"),
        ("7290000100005", "בננה", None, [near], "1", "קילוגרם"),
        ("7290000100006", "פפריקה מתוקה", None, [near], "100", "גרם"),
        ("7290000100007", "שמנת מתוקה 38% 500 מל", "תנובה", [near], "500", "מיליליטר"),
        (
            f"int:{SHUFERSAL_CODE}:100007",
            "שמנת מתוקה 38% 500 מל",
            None,
            [near],
            "500.000",  # another scale: still the same size
            "מיליליטר",
        ),
        ("7290000100008", "ביצים L 12 יח*", None, [near], "1", "יחידות"),
        ("7290000100009", "סטייק צ'יפס קפוא", None, [near, world.r_jlm], "1500", "גרם"),
        ("7290000100010", "סטייק אנטריקוט", None, [near], "1", "קילוגרם"),
    ]
    for code, name, maker, stores, qty, unit in rows:
        chain = world.shufersal if code.startswith("int:") else None
        _product(
            s,
            code,
            name,
            maker,
            item_type=0 if chain else 1,
            chain_id=chain,
            unit_qty=qty,
            unit_type=unit,
        )
        for store in stores:
            _price(s, store, code, "5.00", 1)
    _refresh(s)

    def codes(q: str) -> list[str]:
        body = client.get("/v1/search", params={"q": q, **_jlm_point()}).json()
        return [i["barcode"] for i in body["items"]]

    # The singular fresh item ranks first; canned is next; unsold sorts last.
    tomatoes = codes("עגבניות")
    assert tomatoes.index("7290000100002") < tomatoes.index("7290000100001")
    assert tomatoes[-1] == "7290000100003"
    # A manufacturer-only match ("בננות החוף") ranks after the product itself.
    assert codes("בננות") == ["7290000100005", "7290000100004"]
    # One shared word never pulls in another product; the internal twin is folded.
    assert codes("שמנת מתוקה") == ["7290000100007"]
    # A stand-in ("צ'יפס") sorts after the real thing.
    assert codes("סטייק")[:2] == ["7290000100010", "7290000100009"]
    # Display: no stray "*", and the pack count from the name.
    body = client.get("/v1/search", params={"q": "ביצים L", **_jlm_point()}).json()
    eggs = body["items"][0]
    assert (eggs["name_he"], eggs["unit_qty"], eggs["unit_type"]) == (
        "ביצים L 12 יח",
        "12",
        "יחידות",
    )


def test_search_fewer_words_sizes_and_synonyms(
    client, db_session: Session, world: World
) -> None:
    """Round 2: a word in no name falls back to fewer words; a typed size ranks that
    size first; "סבון כלים" also finds "נוזל כלים"; a manufacturer matches only as a
    whole word ("כלים" is not "כימיכלים")."""
    s = db_session
    near = world.s_jlm
    rows = [
        ("7290000200001", "דוריטוס חמוץ חריף", None, "70", "גרם"),
        ("7290000200002", "במבה חטיף בוטנים", "אסם", "200", "גרם"),
        ("7290000200003", "במבה חטיף בוטנים", "אסם", "80", "גרם"),
        ("7290000200004", "נוזל כלים פיירי לימון", None, "750", "מיליליטר"),
        ("7290000200005", "סבון מוצק בניחוח", "גליל כימיכלים", "100", "גרם"),
    ]
    for code, name, maker, qty, unit in rows:
        _product(s, code, name, maker, unit_qty=qty, unit_type=unit)
        _price(s, near, code, "5.00", 1)
    _refresh(s)

    def codes(q: str) -> list[str]:
        body = client.get("/v1/search", params={"q": q, **_jlm_point()}).json()
        return [i["barcode"] for i in body["items"]]

    assert codes("דוריטוס סגול") == ["7290000200001"]
    assert {"7290000200002", "7290000200003"} <= set(codes("במבה גדולה"))
    sized = codes("במבה 80 גרם")
    assert sized.index("7290000200003") < sized.index("7290000200002")
    dish = codes("סבון כלים")
    assert "7290000200004" in dish
    assert "7290000200005" not in dish


def test_search_cycle2_twins_fallbacks_and_lamp_oil(
    client, db_session: Session, world: World
) -> None:
    """Cycle 2: rows that read alike carry the barcode's last digits (others do not);
    two unknown words fall back to the head noun; a pack word with few rows also lists
    the single units; lamp oil sorts after edible oil even at the typed size."""
    s = db_session
    near = world.s_jlm
    rows = [
        ("7290102398065", "חלב 3% טרה 2 ליטר", "טרה", "2", "ליטר"),
        ("7290010945306", "חלב 3% טרה 2 ליטר", "טרה", "2", "ליטר"),
        ("7290000300003", "חלב 3% תנובה 1 ליטר", "תנובה", "1", "ליטר"),
        ("7290000300004", "דוריטוס חמוץ חריף", None, "70", "גרם"),
        ("7290000300005", "שישית מירינדה", None, "9", "ליטר"),
        ("7290000300006", "מירינדה 1.5 ליטר", None, "1.5", "ליטר"),
        ("7290000300009", "מירינדה פחיות שישייה", None, "1.98", "ליטר"),
        ("7290000300007", "שמן זית למאור 1ליטר", None, "1", "ליטר"),
        ("7290000300008", "שמן זית כתית מעולה 750 מל", None, "750", "מיליליטר"),
    ]
    for code, name, maker, qty, unit in rows:
        _product(s, code, name, maker, unit_qty=qty, unit_type=unit)
        if code != "7290000300009":  # a six-pack sold nowhere near
            _price(s, near, code, "5.00", 1)
    _refresh(s)

    def items(q: str) -> list[dict]:
        return client.get("/v1/search", params={"q": q, **_jlm_point()}).json()["items"]

    hints = {i["barcode"]: i.get("barcode_hint") for i in items("חלב 3%")}
    assert hints["7290102398065"] == "8065"
    assert hints["7290010945306"] == "5306"
    assert hints["7290000300003"] is None
    assert "barcode_hint" not in items("חלב 3% תנובה")[0]
    assert [i["barcode"] for i in items("דוריטוס סגול גדול")] == ["7290000300004"]
    mirinda = [i["barcode"] for i in items("שישית מירינדה")]
    assert mirinda[:2] == ["7290000300005", "7290000300006"]
    assert mirinda[-1] == "7290000300009"  # unsold rows last, after the single units
    oil = [i["barcode"] for i in items("שמן זית 1 ליטר")]
    assert oil.index("7290000300008") < oil.index("7290000300007")


def test_search_round3_sizes_cola_words_and_coupons(
    client, db_session: Session, world: World
) -> None:
    """Round 3 (10): a typed size ranks the plain product of that size first, whatever
    word matched the manufacturer; "חלב" before another word must be a whole word
    ("משקה חלבון" is not milk); "קולה" lists Coca-Cola before RC and sweets; coupons
    are no product."""
    s = db_session
    near = world.s_jlm
    rows = [
        ("7290000400001", "חלב 3% טרה 2 ליטר", "טרה", "2", "ליטר"),
        ("7290000400002", "קרטון חלב 3% מועשר", "טרה", "1", "ליטר"),
        ("7290000400003", "מולר פרוטאין משקה חלבון", "טרה", "500", "מיליליטר"),
        ("7290000400004", "קולה אר סי 1.5 ליטר", None, "1.5", "ליטר"),
        ("7290000400005", "קוקה קולה 1.5 ליטר", "קוקה קולה", "1.5", "ליטר"),
        ("7290000400006", "לקקן פינפופ קולה", None, "10", "גרם"),
        ("7290000400007", "ספרייט 1.5 ליטר", None, "1.5", "ליטר"),
        ("7290000400008", "קופון ספרייט שישייה ב19.99ש", None, None, None),
    ]
    for code, name, maker, qty, unit in rows:
        _product(s, code, name, maker, unit_qty=qty, unit_type=unit)
        _price(s, near, code, "5.00", 1)
    _refresh(s)

    def codes(q: str) -> list[str]:
        body = client.get("/v1/search", params={"q": q, **_jlm_point()}).json()
        return [i["barcode"] for i in body["items"]]

    milk = codes("חלב טרה 1 ליטר")
    # With so few rows the typo-tolerant pass runs too; the protein drink comes only
    # from it, after every name with the whole word.
    assert milk == ["7290000400002", "7290000400001", "7290000400003"]
    from app.api.deps import LocationFilter
    from app.services.search import _run, _text_match

    total, _ = _run(s, _text_match("חלב טרה", fuzzy=False), LocationFilter(), 20, 0)
    assert total == 2  # the exact-word pass never takes "חלבון" for "חלב"
    cola = codes("קולה")
    assert cola[0] == "7290000400005"
    assert cola.index("7290000400004") < cola.index("7290000400006")
    assert "7290000400008" not in codes("ספרייט")
    assert "7290000400008" in codes("קופון ספרייט")


def test_search_cycle4_chain_produce_sizes_and_spellings(
    client, db_session: Session, world: World
) -> None:
    """Round 3, cycle 2: a global barcode no store in range sells never hides the
    chains' own produce codes of that name (one row per chain stays; a global twin sold
    as widely still folds an internal one); a typed size ranks first only names with a
    word of ``q`` (Fanta made by the Coca-Cola company is no "קוקה קולה 1.5 ליטר");
    another chain's spelling (``alt_names``) finds a product whose name lacks the
    words."""
    s = db_session
    near = world.s_jlm
    s_int = f"int:{SHUFERSAL_CODE}:7290000000046"
    r_int = f"int:{RAMI_CODE}:7290000000101"
    rows = [
        # (barcode, name, maker, chain, stores, qty, unit)
        ("7290000500001", "מלפפון", None, None, [], "1", "קילוגרם"),
        (s_int, "מלפפון", None, world.shufersal, [near], "1", "קילוגרם"),
        (r_int, "מלפפון", None, world.rami, [world.r_jlm], "1", "קילוגרם"),
        ("7290000500002", "מלפפונים חמוצים", None, None, [near], "500", "גרם"),
        ("7290000500003", "פנטה 1.5 ליטר", "קוקה קולה", None, [near], "1.5", "ליטר"),
        ("7290000500004", "קוקה קולה 1ליטר בודד", None, None, [near], "1", "ליטר"),
        ("7290000500005", "קוקה קולה 1.5 ליטר", None, None, [near], "1.5", "ליטר"),
    ]
    for code, name, maker, chain, stores, qty, unit in rows:
        _product(
            s,
            code,
            name,
            maker,
            item_type=0 if chain else 1,
            chain_id=chain,
            unit_qty=qty,
            unit_type=unit,
            is_weighted=unit == "קילוגרם",
        )
        for store in stores:
            _price(s, store, code, "5.00", 1)
    _product(s, "7290000500006", "תרכובת מזון לתינוקות", None, unit_qty="800")
    s.execute(
        text("UPDATE products SET alt_names = :a WHERE barcode = '7290000500006'"),
        {"a": "נוטרילון שלב 1 800 גרם | תחליף חלב שלב 1"},
    )
    _price(s, near, "7290000500006", "59.90", 1)
    _refresh(s)

    def codes(q: str) -> list[str]:
        body = client.get("/v1/search", params={"q": q, **_jlm_point()}).json()
        return [i["barcode"] for i in body["items"]]

    cucumbers = codes("מלפפונים")
    assert cucumbers[:2] == [s_int, r_int]
    assert cucumbers[-1] == "7290000500001"  # the unsold global twin sorts last
    cola = codes("קוקה קולה 1.5 ליטר")
    assert cola[0] == "7290000500005"
    assert cola.index("7290000500004") < cola.index("7290000500003")
    assert codes("נוטרילון שלב 1") == ["7290000500006"]
