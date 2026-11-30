"""Unit tests for API schemas (serialization/validation), shared deps and the geo query builder.

No database needed. Run from backend/: ``python -m pytest tests/test_schemas.py``.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated
from uuid import UUID

import pytest
from fastapi import Depends, FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.api.deps import (
    LocationFilter,
    Pagination,
    location_filter,
    pagination,
    parse_channels,
    parse_club_chains,
)
from app.schemas import (
    BasketLine,
    BasketRequest,
    BasketResponse,
    BasketStore,
    DeviceAuthResponse,
    Favorite,
    FavoritePut,
    HealthResponse,
    HistoryPoint,
    HistoryResponse,
    HistorySeries,
    ListBasketRequest,
    ListDetail,
    ListItem,
    ListItemPut,
    Me,
    MeUpdate,
    ProductDetail,
    ProductInfo,
    Promo,
    SearchItem,
    SearchResponse,
    Store,
    StorePrice,
    YearlyMin,
    money_str,
    quantity_str,
    unit_price_str,
)
from app.services import geo

# --------------------------------------------------------------------------- formatters


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("12.5"), "12.50"),
        (Decimal(12), "12.00"),
        (Decimal(0), "0.00"),
        (Decimal("12.005"), "12.01"),
        (Decimal("12.004"), "12.00"),
        (Decimal(100), "100.00"),
        (Decimal("1E+2"), "100.00"),
        (Decimal("143.2"), "143.20"),
    ],
)
def test_money_str(value: Decimal, expected: str) -> None:
    assert money_str(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("9.47"), "9.4700"),
        (Decimal("9.47005"), "9.4701"),
        (Decimal(10), "10.0000"),
        (Decimal("0.12345"), "0.1235"),
    ],
)
def test_unit_price_str(value: Decimal, expected: str) -> None:
    assert unit_price_str(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal(2), "2"),
        (Decimal("2.000"), "2"),
        (Decimal(20), "20"),
        (Decimal(100), "100"),
        (Decimal("1E+1"), "10"),
        (Decimal("0.5"), "0.5"),
        (Decimal("1.320"), "1.32"),
        (Decimal("0.001"), "0.001"),
    ],
)
def test_quantity_str(value: Decimal, expected: str) -> None:
    assert quantity_str(value) == expected


# --------------------------------------------------------------------------- serialization

NOW = datetime(2026, 11, 29, 13, 7, 15, tzinfo=UTC)


def _store(**kw) -> Store:
    data = {
        "id": 12,
        "chain_id": 1,
        "chain_name": "שופרסל",
        "store_code": "036",
        "name": "שופרסל דיל תלפיות",
        "city": "ירושלים",
        "address": "האומן 5",
        "channel": "store",
        "lat": 31.7,
        "lon": 35.2,
        "distance_km": 2.4123,
    }
    data.update(kw)
    return Store(**data)


def _promo() -> Promo:
    return Promo(
        id=5,
        description="2 ב-24",
        min_qty=Decimal("2.00"),
        discounted_price=Decimal(12),
        club_only=False,
        starts_at=NOW,
        ends_at=NOW + timedelta(days=7),
    )


def test_health_datetime_has_z_suffix() -> None:
    body = json.loads(
        HealthResponse(status="ok", db=True, last_ingest_at=NOW).model_dump_json()
    )
    assert body == {
        "status": "ok",
        "db": True,
        "last_ingest_at": "2026-11-29T13:07:15Z",
    }
    empty = json.loads(HealthResponse(status="ok", db=True).model_dump_json())
    assert empty["last_ingest_at"] is None


def test_datetime_other_offset_kept_iso() -> None:
    local = datetime(2026, 11, 29, 15, 7, 15, tzinfo=timezone(timedelta(hours=2)))
    body = json.loads(
        _promo().model_copy(update={"starts_at": local}).model_dump_json()
    )
    assert body["starts_at"] == "2026-11-29T15:07:15+02:00"


def test_store_json_and_distance_rounding() -> None:
    body = json.loads(_store().model_dump_json())
    assert body["distance_km"] == 2.41
    assert body["chain_name"] == "שופרסל"
    assert (
        json.loads(_store(distance_km=None, channel="online").model_dump_json())[
            "distance_km"
        ]
        is None
    )


def test_search_item_prices_are_strings() -> None:
    item = SearchItem(
        barcode="7290017023212",
        name_he="חלב 3%",
        manufacturer="תנובה",
        item_type=1,
        chain_id=None,
        unit_qty=Decimal("1.320"),
        unit_type="ליטר",
        min_price=Decimal("11.9"),
        max_price=Decimal("14.5"),
        store_count=37,
    )
    body = json.loads(SearchResponse(total=134, items=[item]).model_dump_json())
    assert body["total"] == 134
    assert body["items"][0] == {
        "barcode": "7290017023212",
        "name_he": "חלב 3%",
        "manufacturer": "תנובה",
        "item_type": 1,
        "chain_id": None,
        "unit_qty": "1.32",
        "unit_type": "ליטר",
        "min_price": "11.90",
        "max_price": "14.50",
        "store_count": 37,
    }


def test_null_prices_serialize_as_null() -> None:
    body = json.loads(
        SearchItem(barcode="x", min_price=None, max_price=None).model_dump_json()
    )
    assert body["min_price"] is None and body["max_price"] is None
    assert body["unit_qty"] is None


def test_jsonable_encoder_keeps_decimal_strings() -> None:
    """FastAPI's non-fast path goes through jsonable_encoder; prices must stay strings."""
    encoded = jsonable_encoder(
        SearchItem(barcode="x", min_price=Decimal(3), store_count=1)
    )
    assert encoded["min_price"] == "3.00"
    assert isinstance(encoded["min_price"], str)
    python_dump = SearchItem(barcode="x", min_price=Decimal(3)).model_dump()
    assert python_dump["min_price"] == "3.00"


def test_product_detail_shape() -> None:
    detail = ProductDetail(
        product=ProductInfo(
            barcode="7290017023212",
            name_he="חלב",
            item_type=1,
            unit_qty=Decimal(1),
            brand="תנובה",
            category="חלב",
            is_weighted=False,
        ),
        prices=[
            StorePrice(
                store=_store(),
                price=Decimal("12.5"),
                unit_price=Decimal("9.47"),
                observed_at=NOW,
                promotions=[_promo()],
                best_public_price=Decimal(10),
                best_club_price=None,
            )
        ],
        yearly_min=YearlyMin(
            price=Decimal("9.9"),
            chain_name="רמי לוי",
            store_name="רמי לוי תלפיות",
            observed_at=NOW,
        ),
    )
    body = json.loads(detail.model_dump_json())
    assert set(body) == {"product", "prices", "yearly_min"}
    assert set(body["product"]) == {
        "barcode",
        "name_he",
        "manufacturer",
        "item_type",
        "chain_id",
        "unit_qty",
        "unit_type",
        "brand",
        "category",
        "is_weighted",
    }
    sp = body["prices"][0]
    assert sp["price"] == "12.50"
    assert sp["unit_price"] == "9.4700"
    assert sp["best_public_price"] == "10.00"
    assert sp["best_club_price"] is None
    assert sp["observed_at"] == "2026-11-29T13:07:15Z"
    promo = sp["promotions"][0]
    assert promo["min_qty"] == "2"
    assert promo["discounted_price"] == "12.00"
    assert promo["description"] == "2 ב-24"
    assert body["yearly_min"]["price"] == "9.90"


def test_history_shape() -> None:
    resp = HistoryResponse(
        barcode="729",
        series=[
            HistorySeries(
                chain_id=1,
                chain_name="שופרסל",
                points=[HistoryPoint(date=date(2026, 1, 1), min_price=Decimal("12.5"))],
            )
        ],
        yearly_min=None,
    )
    body = json.loads(resp.model_dump_json())
    assert body["series"][0]["points"][0] == {
        "date": "2026-01-01",
        "min_price": "12.50",
    }
    assert body["yearly_min"] is None


def test_basket_response_shape() -> None:
    line = BasketLine(
        barcode="729",
        name_he="במבה",
        qty=Decimal(2),
        unit_price=Decimal("12.5"),
        line_total=Decimal(24),
        promo_applied=_promo(),
    )
    bs = BasketStore(
        store=_store(),
        total=Decimal("143.2"),
        available_count=4,
        missing=["7290000000001"],
        penalty=Decimal(25),
        score=Decimal("168.2"),
        lines=[line],
    )
    body = json.loads(BasketResponse(stores=[bs], items_count=5).model_dump_json())
    s = body["stores"][0]
    assert (s["total"], s["penalty"], s["score"]) == ("143.20", "25.00", "168.20")
    assert s["lines"][0]["qty"] == "2"
    assert s["lines"][0]["line_total"] == "24.00"
    assert s["lines"][0]["promo_applied"]["id"] == 5
    assert body["items_count"] == 5


def test_favorites_lists_me_auth_shapes() -> None:
    uid = UUID("12345678-1234-5678-1234-567812345678")
    fav = json.loads(
        Favorite(
            barcode="729",
            name_he="קפה",
            target_price=Decimal(10),
            current_min_price=None,
        ).model_dump_json()
    )
    assert fav == {
        "barcode": "729",
        "name_he": "קפה",
        "target_price": "10.00",
        "current_min_price": None,
        "below_target": False,
    }
    detail = json.loads(
        ListDetail(
            id=uid,
            name="קניות שבועיות",
            items=[ListItem(barcode="1", qty=Decimal("1.0"))],
        ).model_dump_json()
    )
    assert detail["id"] == str(uid)
    assert detail["items"][0]["qty"] == "1"
    me = json.loads(Me(id=uid).model_dump_json())
    assert me == {
        "id": str(uid),
        "home_city": None,
        "home_lat": None,
        "home_lon": None,
        "radius_km": 10,
        "club_chains": [],
        "channels": ["store", "online"],
    }
    auth = json.loads(DeviceAuthResponse(token="t", user_id=str(uid)).model_dump_json())
    assert auth["user_id"] == str(uid)


def test_hebrew_not_escaped_in_json() -> None:
    raw = _store().model_dump_json()
    assert "שופרסל" in raw
    assert "\\u05" not in raw


# --------------------------------------------------------------------------- request validation


def test_basket_request_parses_string_quantities() -> None:
    req = BasketRequest.model_validate(
        {
            "items": [{"barcode": " 7290017023212 ", "qty": "2"}],
            "lat": 31.78,
            "lon": 35.22,
            "radius_km": 10,
            "channels": ["online", "store", "store"],
            "club_chains": [3, 1, 3],
        }
    )
    assert req.items[0].qty == Decimal(2)
    assert req.items[0].barcode == "7290017023212"
    assert req.channels == ["store", "online"]
    assert req.club_chains == [1, 3]


@pytest.mark.parametrize(
    "patch",
    [
        {"items": []},
        {"items": [{"barcode": "1", "qty": "0"}]},
        {"items": [{"barcode": "1", "qty": "-1"}]},
        {"items": [{"barcode": "", "qty": "1"}]},
        {"lat": 31.7},
        {"lon": 35.2},
        {"lat": 91, "lon": 35.2},
        {"radius_km": 51},
        {"radius_km": 0},
        {"channels": []},
        {"channels": ["store", "pickup"]},
    ],
)
def test_basket_request_rejects(patch: dict) -> None:
    body = {"items": [{"barcode": "1", "qty": "1"}]}
    body.update(patch)
    with pytest.raises(ValidationError):
        BasketRequest.model_validate(body)


def test_list_basket_request_defaults() -> None:
    req = ListBasketRequest.model_validate({})
    assert req.channels == ["store", "online"]
    assert req.radius_km is None
    loc = LocationFilter.from_body(req)
    assert loc.radius_km == 10.0
    assert loc.channels == ("store", "online")
    assert not loc.has_location


def test_location_filter_point_wins_over_city() -> None:
    req = ListBasketRequest.model_validate(
        {
            "lat": 32.08,
            "lon": 34.78,
            "city": "ירושלים",
            "channels": "online",
            "radius_km": 5,
        }
    )
    loc = LocationFilter.from_body(req)
    assert loc.has_point and loc.city is None
    assert loc.channels == ("online",)
    assert loc.include_online and not loc.include_store
    assert loc.radius_km == 5


def test_favorite_put_and_list_item_put() -> None:
    assert FavoritePut.model_validate(
        {"target_price": "10.00"}
    ).target_price == Decimal("10.00")
    assert FavoritePut.model_validate({"target_price": None}).target_price is None
    assert FavoritePut.model_validate({}).target_price is None
    with pytest.raises(ValidationError):
        FavoritePut.model_validate({"target_price": "-1"})
    assert ListItemPut.model_validate({"qty": "2.5"}).qty == Decimal("2.5")
    with pytest.raises(ValidationError):
        ListItemPut.model_validate({"qty": "0"})


def test_me_update_partial() -> None:
    upd = MeUpdate.model_validate({"radius_km": 20, "channels": "store"})
    assert upd.model_fields_set == {"radius_km", "channels"}
    assert upd.channels == ["store"]
    cleared = MeUpdate.model_validate(
        {"home_lat": None, "home_lon": None, "home_city": None}
    )
    assert cleared.model_fields_set == {"home_lat", "home_lon", "home_city"}
    for bad in (
        {"radius_km": None},
        {"radius_km": 51},
        {"channels": None},
        {"channels": []},
        {"home_lat": 31.7},
        {"home_lat": 31.7, "home_lon": None},
        {"club_chains": None},
    ):
        with pytest.raises(ValidationError):
            MeUpdate.model_validate(bad)


# --------------------------------------------------------------------------- query deps


def test_parse_helpers() -> None:
    assert parse_channels(None) == ("store", "online")
    assert parse_channels("online, store") == ("store", "online")
    assert parse_club_chains("3,1, 3,") == (1, 3)
    assert parse_club_chains(None) == ()


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()

    @app.get("/loc")
    def loc_endpoint(
        loc: Annotated[LocationFilter, Depends(location_filter)],
        page: Annotated[Pagination, Depends(pagination)],
    ) -> dict:
        return {
            "lat": loc.lat,
            "lon": loc.lon,
            "city": loc.city,
            "radius_km": loc.radius_km,
            "channels": list(loc.channels),
            "club_chains": list(loc.club_chains),
            "limit": page.limit,
            "offset": page.offset,
        }

    return TestClient(app)


def test_location_query_defaults(client: TestClient) -> None:
    r = client.get("/loc")
    assert r.status_code == 200
    assert r.json() == {
        "lat": None,
        "lon": None,
        "city": None,
        "radius_km": 10.0,
        "channels": ["store", "online"],
        "club_chains": [],
        "limit": 20,
        "offset": 0,
    }


def test_location_query_full(client: TestClient) -> None:
    r = client.get(
        "/loc",
        params={
            "lat": 31.78,
            "lon": 35.22,
            "city": "ירושלים",
            "radius_km": 50,
            "channels": "store",
            "club_chains": "1,3",
            "limit": 100,
            "offset": 40,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["city"] is None  # lat/lon wins
    assert (body["lat"], body["lon"], body["radius_km"]) == (31.78, 35.22, 50)
    assert body["channels"] == ["store"]
    assert body["club_chains"] == [1, 3]
    assert (body["limit"], body["offset"]) == (100, 40)


def test_location_query_city(client: TestClient) -> None:
    r = client.get("/loc", params={"city": "  תל אביב - יפו "})
    assert r.status_code == 200
    assert r.json()["city"] == "תל אביב - יפו"


@pytest.mark.parametrize(
    "params",
    [
        {"lat": 31.7},
        {"lon": 35.2},
        {"lat": 100, "lon": 35.2},
        {"radius_km": 51},
        {"radius_km": 0},
        {"channels": "store,pickup"},
        {"channels": ","},
        {"club_chains": "a,b"},
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ],
)
def test_location_query_rejects(client: TestClient, params: dict) -> None:
    assert client.get("/loc", params=params).status_code == 422


# --------------------------------------------------------------------------- geo query builder


def _sql(loc: LocationFilter) -> str:
    stmt = geo.in_range_stores_select(loc)
    return str(
        stmt.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


def test_geo_point_query_lon_first_and_online_union() -> None:
    sql = _sql(LocationFilter(lat=31.78, lon=35.22, radius_km=10))
    assert "ST_MakePoint(35.22, 31.78)" in sql
    assert "ST_DWithin" in sql and "10000.0" in sql
    assert "UNION ALL" in sql
    assert "'online'" in sql and "'store'" in sql


def test_geo_online_only_has_no_distance_filter() -> None:
    sql = _sql(LocationFilter(lat=31.78, lon=35.22, channels=("online",)))
    assert "ST_DWithin" not in sql
    assert "UNION" not in sql
    assert "'online'" in sql


def test_geo_city_and_no_location() -> None:
    city_sql = _sql(LocationFilter(city="ירושלים", channels=("store",)))
    assert "FROM cities" in city_sql and "ST_DWithin" in city_sql
    assert "stores.city = 'ירושלים'" in city_sql
    none_sql = _sql(LocationFilter(channels=("store",)))
    assert "ST_DWithin" not in none_sql and "cities" not in none_sql


def test_geo_cte_columns() -> None:
    cte = geo.in_range_stores(LocationFilter(lat=31.78, lon=35.22))
    assert [c.name for c in cte.c] == ["store_id", "distance_km"]
