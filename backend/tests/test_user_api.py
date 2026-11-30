"""Device auth, /me, favorites and lists (HTTP integration tests against PostgreSQL).

Needs TEST_DATABASE_URL (or --db-url); skipped without one (see conftest.py).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.auth import issue_token
from app.core.config import settings
from app.models import (
    Chain,
    ListItem,
    Price,
    Product,
    Promotion,
    PromotionItem,
    ShoppingList,
    Store,
    User,
)

NOW = datetime.now(UTC)
CHAIN_CODE = "7290058140886"
MILK = "7290000000017"
BREAD = "7290000000024"
INTERNAL = f"int:{CHAIN_CODE}:123"
UNKNOWN = "7299999999999"
JERUSALEM = (31.7800, 35.2200)


def _store(chain_id: int, code: str, lat: float | None, lon: float | None, **kw):
    geom = None if lat is None else f"SRID=4326;POINT({lon} {lat})"
    return Store(chain_id=chain_id, store_code=code, geom=geom, **kw)


@pytest.fixture
def catalog(db_session: Session) -> dict[str, int]:
    """One chain, a store in Jerusalem, one in Tel Aviv, an online store; three products."""
    s = db_session
    chain = Chain(chain_code=CHAIN_CODE, slug="RAMI_LEVY", name_he="רמי לוי")
    s.add(chain)
    s.flush()
    near = _store(chain.id, "001", *JERUSALEM, name="רמי לוי תלפיות", city="ירושלים")
    far = _store(
        chain.id, "002", 32.0700, 34.7800, name="רמי לוי ת״א", city="תל אביב - יפו"
    )
    online = _store(
        chain.id, "999", None, None, name="רמי לוי אונליין", channel="online"
    )
    s.add_all([near, far, online])
    s.flush()
    s.add_all(
        [
            Product(barcode=MILK, item_type=1, name_he="חלב 3% 1 ליטר"),
            Product(barcode=BREAD, item_type=1, name_he="לחם אחיד"),
            Product(
                barcode=INTERNAL, item_type=0, chain_id=chain.id, name_he="עגבניות"
            ),
        ]
    )
    s.flush()
    rows = [
        (near.id, MILK, "6.90"),
        (far.id, MILK, "5.90"),
        (online.id, MILK, "6.50"),
        (near.id, BREAD, "8.00"),
        (far.id, BREAD, "7.00"),
        (near.id, INTERNAL, "9.90"),
    ]
    s.add_all(
        Price(
            store_id=store_id,
            barcode=barcode,
            price=D(price),
            observed_at=NOW - timedelta(days=1),
        )
        for store_id, barcode, price in rows
    )
    s.flush()
    s.execute(text("REFRESH MATERIALIZED VIEW current_prices"))
    return {"chain": chain.id, "near": near.id, "far": far.id, "online": online.id}


@pytest.fixture
def other_headers(db_session: Session) -> dict[str, str]:
    user = User(device_id=f"other-device-{uuid.uuid4()}")
    db_session.add(user)
    db_session.flush()
    return {"Authorization": f"Bearer {issue_token(user.id)}"}


# --- device auth -------------------------------------------------------------------


def test_device_auth_creates_user_once(client, db_session: Session) -> None:
    device = f"device-{uuid.uuid4()}"
    first = client.post("/v1/auth/device", json={"device_id": device})
    assert first.status_code == 200, first.text
    body = first.json()
    assert set(body) == {"token", "user_id"}
    me = client.get("/v1/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.status_code == 200
    assert me.json()["id"] == body["user_id"]
    assert me.json()["radius_km"] == 10
    assert me.json()["channels"] == ["store", "online"]
    assert me.json()["club_chains"] == []

    second = client.post("/v1/auth/device", json={"device_id": device})
    assert second.status_code == 200
    assert second.json()["user_id"] == body["user_id"]
    count = db_session.execute(select(User.id).where(User.device_id == device)).all()
    assert len(count) == 1


def test_device_auth_validation_and_config(client, monkeypatch) -> None:
    assert (
        client.post("/v1/auth/device", json={"device_id": "short"}).status_code == 422
    )
    assert client.post("/v1/auth/device", json={}).status_code == 422
    monkeypatch.setattr(settings, "jwt_secret", "")
    resp = client.post("/v1/auth/device", json={"device_id": f"device-{uuid.uuid4()}"})
    assert resp.status_code == 503
    assert resp.json() == {"detail": "device auth is not configured"}


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer nonsense"},
        {"Authorization": f"Bearer {uuid.uuid4()}.1700000000.AAAA"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
    ],
)
def test_authenticated_routes_need_a_valid_token(client, headers) -> None:
    for method, path in [
        ("get", "/v1/me"),
        ("get", "/v1/favorites"),
        ("get", "/v1/lists"),
        ("post", "/v1/lists"),
    ]:
        resp = getattr(client, method)(path, headers=headers)
        assert resp.status_code == 401, (method, path, resp.text)


def test_token_of_deleted_user_is_rejected(client, db_session: Session) -> None:
    token = issue_token(uuid.uuid4())
    resp = client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


# --- /me ---------------------------------------------------------------------------


def test_patch_me_fields(client, auth_headers, catalog) -> None:
    resp = client.patch(
        "/v1/me",
        headers=auth_headers,
        json={
            "home_city": "תל-אביב",
            "home_lat": 31.78,
            "home_lon": 35.22,
            "radius_km": 25,
            "channels": ["online"],
            "club_chains": [catalog["chain"]],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["home_city"] == "תל אביב - יפו"  # alias resolved to the canonical name
    assert body["home_lat"] == pytest.approx(31.78)
    assert body["home_lon"] == pytest.approx(35.22)
    assert body["radius_km"] == 25
    assert body["channels"] == ["online"]
    assert body["club_chains"] == [catalog["chain"]]

    # Only sent fields change; null clears the home point and the city.
    resp = client.patch("/v1/me", headers=auth_headers, json={"radius_km": 5})
    assert resp.json()["home_city"] == "תל אביב - יפו"
    assert resp.json()["radius_km"] == 5
    resp = client.patch(
        "/v1/me",
        headers=auth_headers,
        json={"home_lat": None, "home_lon": None, "home_city": None},
    )
    body = resp.json()
    assert body["home_lat"] is None and body["home_lon"] is None
    assert body["home_city"] is None
    assert body["radius_km"] == 5

    # The full Me object can be sent back (unknown fields like id are ignored).
    full = client.get("/v1/me", headers=auth_headers).json()
    assert client.patch("/v1/me", headers=auth_headers, json=full).status_code == 200


@pytest.mark.parametrize(
    "payload",
    [
        {"home_city": "עיר שלא קיימת"},
        {"home_lat": 31.7},
        {"radius_km": 0},
        {"radius_km": 51},
        {"radius_km": None},
        {"channels": []},
        {"channels": ["shop"]},
        {"club_chains": [987654]},
        {"club_chains": None},
    ],
)
def test_patch_me_rejects_bad_input(client, auth_headers, payload) -> None:
    resp = client.patch("/v1/me", headers=auth_headers, json=payload)
    assert resp.status_code == 422, resp.text
    assert isinstance(resp.json()["detail"], str)


# --- favorites ---------------------------------------------------------------------


def test_favorites_flow(client, auth_headers, other_headers, catalog) -> None:
    assert client.get("/v1/favorites", headers=auth_headers).json() == []

    resp = client.put(
        f"/v1/favorites/{MILK}", headers=auth_headers, json={"target_price": "6.00"}
    )
    assert resp.status_code == 200, resp.text
    # No home location saved: every store counts, the cheapest is Tel Aviv 5.90.
    assert resp.json() == {
        "barcode": MILK,
        "name_he": "חלב 3% 1 ליטר",
        "target_price": "6.00",
        "current_min_price": "5.90",
        "below_target": True,
    }
    resp = client.put(
        f"/v1/favorites/{INTERNAL}", headers=auth_headers, json={"target_price": None}
    )
    assert resp.status_code == 200
    assert resp.json()["target_price"] is None
    assert resp.json()["below_target"] is False

    favs = client.get("/v1/favorites", headers=auth_headers).json()
    assert {f["barcode"] for f in favs} == {MILK, INTERNAL}

    # Query location overrides the profile: within 10 km of Jerusalem plus online.
    lat, lon = JERUSALEM
    near = client.get(
        f"/v1/favorites?lat={lat}&lon={lon}&radius_km=10", headers=auth_headers
    ).json()
    milk = next(f for f in near if f["barcode"] == MILK)
    assert milk["current_min_price"] == "6.50"  # online store; Tel Aviv is out of range
    assert milk["below_target"] is False
    stores_only = client.get(
        f"/v1/favorites?lat={lat}&lon={lon}&channels=store", headers=auth_headers
    ).json()
    assert (
        next(f for f in stores_only if f["barcode"] == MILK)["current_min_price"]
        == "6.90"
    )

    # The saved profile is used when the query has no location.
    client.patch(
        "/v1/me",
        headers=auth_headers,
        json={"home_lat": lat, "home_lon": lon, "radius_km": 10, "channels": ["store"]},
    )
    profile = client.get("/v1/favorites", headers=auth_headers).json()
    assert (
        next(f for f in profile if f["barcode"] == MILK)["current_min_price"] == "6.90"
    )

    # Updating the target keeps one row.
    client.put(
        f"/v1/favorites/{MILK}", headers=auth_headers, json={"target_price": "7"}
    )
    favs = client.get("/v1/favorites", headers=auth_headers).json()
    assert len(favs) == 2
    milk = next(f for f in favs if f["barcode"] == MILK)
    assert milk["target_price"] == "7.00"
    assert milk["below_target"] is True

    # Another user sees nothing and cannot delete this user's favorite.
    assert client.get("/v1/favorites", headers=other_headers).json() == []
    assert (
        client.delete(f"/v1/favorites/{MILK}", headers=other_headers).status_code == 404
    )

    assert (
        client.delete(f"/v1/favorites/{MILK}", headers=auth_headers).status_code == 204
    )
    assert (
        client.delete(f"/v1/favorites/{MILK}", headers=auth_headers).status_code == 404
    )
    favs = client.get("/v1/favorites", headers=auth_headers).json()
    assert [f["barcode"] for f in favs] == [INTERNAL]


def test_favorites_validation(client, auth_headers, catalog) -> None:
    resp = client.put(f"/v1/favorites/{UNKNOWN}", headers=auth_headers, json={})
    assert resp.status_code == 404
    assert resp.json() == {"detail": "product not found"}
    resp = client.put(
        f"/v1/favorites/{MILK}", headers=auth_headers, json={"target_price": "-1"}
    )
    assert resp.status_code == 422
    resp = client.put(
        f"/v1/favorites/{MILK}", headers=auth_headers, json={"target_price": "abc"}
    )
    assert resp.status_code == 422
    # A product without any price has a null minimum.
    resp = client.get(
        "/v1/favorites?lat=29.55&lon=34.95&channels=store", headers=auth_headers
    )
    assert resp.status_code == 200


# --- lists -------------------------------------------------------------------------


def test_lists_crud(client, auth_headers, catalog, db_session: Session) -> None:
    resp = client.post(
        "/v1/lists", headers=auth_headers, json={"name": " קניות שבועיות "}
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()
    assert created["name"] == "קניות שבועיות"
    assert created["items_count"] == 0
    list_id = created["id"]

    resp = client.put(
        f"/v1/lists/{list_id}/items/{MILK}", headers=auth_headers, json={"qty": "2"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"barcode": MILK, "name_he": "חלב 3% 1 ליטר", "qty": "2"}
    resp = client.put(
        f"/v1/lists/{list_id}/items/{INTERNAL}",
        headers=auth_headers,
        json={"qty": "0.75"},
    )
    assert resp.status_code == 200, resp.text
    # Setting the qty again updates in place.
    client.put(
        f"/v1/lists/{list_id}/items/{MILK}", headers=auth_headers, json={"qty": 3}
    )

    detail = client.get(f"/v1/lists/{list_id}", headers=auth_headers).json()
    assert detail["id"] == list_id
    assert detail["items"] == [
        {"barcode": MILK, "name_he": "חלב 3% 1 ליטר", "qty": "3"},
        {"barcode": INTERNAL, "name_he": "עגבניות", "qty": "0.75"},
    ]

    summaries = client.get("/v1/lists", headers=auth_headers).json()
    assert summaries == [{"id": list_id, "name": "קניות שבועיות", "items_count": 2}]

    resp = client.patch(
        f"/v1/lists/{list_id}", headers=auth_headers, json={"name": "חג"}
    )
    assert resp.status_code == 200
    assert resp.json() == {"id": list_id, "name": "חג", "items_count": 2}

    resp = client.delete(f"/v1/lists/{list_id}/items/{INTERNAL}", headers=auth_headers)
    assert resp.status_code == 204
    resp = client.delete(f"/v1/lists/{list_id}/items/{INTERNAL}", headers=auth_headers)
    assert resp.status_code == 404

    assert (
        client.delete(f"/v1/lists/{list_id}", headers=auth_headers).status_code == 204
    )
    assert client.get(f"/v1/lists/{list_id}", headers=auth_headers).status_code == 404
    assert client.get("/v1/lists", headers=auth_headers).json() == []
    # list_items rows went with the list.
    remaining = db_session.execute(
        select(ListItem).where(ListItem.list_id == uuid.UUID(list_id))
    ).all()
    assert remaining == []


def test_lists_validation(client, auth_headers, catalog) -> None:
    assert (
        client.post("/v1/lists", headers=auth_headers, json={"name": ""}).status_code
        == 422
    )
    assert (
        client.post("/v1/lists", headers=auth_headers, json={"name": "   "}).status_code
        == 422
    )
    assert client.post("/v1/lists", headers=auth_headers, json={}).status_code == 422
    list_id = client.post("/v1/lists", headers=auth_headers, json={"name": "א"}).json()[
        "id"
    ]
    for qty in ("0", "-1", "abc", None):
        resp = client.put(
            f"/v1/lists/{list_id}/items/{MILK}", headers=auth_headers, json={"qty": qty}
        )
        assert resp.status_code == 422, qty
    resp = client.put(
        f"/v1/lists/{list_id}/items/{UNKNOWN}", headers=auth_headers, json={"qty": "1"}
    )
    assert resp.status_code == 404
    assert resp.json() == {"detail": "product not found"}
    assert client.get("/v1/lists/not-a-uuid", headers=auth_headers).status_code == 422
    assert (
        client.get(f"/v1/lists/{uuid.uuid4()}", headers=auth_headers).status_code == 404
    )


def test_lists_are_private(client, auth_headers, other_headers, catalog) -> None:
    list_id = client.post(
        "/v1/lists", headers=auth_headers, json={"name": "שלי"}
    ).json()["id"]
    client.put(
        f"/v1/lists/{list_id}/items/{MILK}", headers=auth_headers, json={"qty": "1"}
    )

    assert client.get("/v1/lists", headers=other_headers).json() == []
    for method, path, body in [
        ("get", f"/v1/lists/{list_id}", None),
        ("patch", f"/v1/lists/{list_id}", {"name": "גנוב"}),
        ("delete", f"/v1/lists/{list_id}", None),
        ("put", f"/v1/lists/{list_id}/items/{BREAD}", {"qty": "1"}),
        ("delete", f"/v1/lists/{list_id}/items/{MILK}", None),
        ("post", f"/v1/lists/{list_id}/basket", {}),
    ]:
        kwargs = {"headers": other_headers}
        if body is not None:
            kwargs["json"] = body
        resp = client.request(method.upper(), path, **kwargs)
        assert resp.status_code == 404, (method, path, resp.text)
        assert resp.json() == {"detail": "list not found"}

    detail = client.get(f"/v1/lists/{list_id}", headers=auth_headers).json()
    assert detail["name"] == "שלי"
    assert [i["barcode"] for i in detail["items"]] == [MILK]


def test_list_item_limit(
    client, auth_headers, catalog, db_session: Session, monkeypatch
):
    from app.services import lists as svc

    monkeypatch.setattr(svc, "MAX_ITEMS_PER_LIST", 1)
    list_id = client.post(
        "/v1/lists", headers=auth_headers, json={"name": "קטנה"}
    ).json()["id"]
    assert (
        client.put(
            f"/v1/lists/{list_id}/items/{MILK}", headers=auth_headers, json={"qty": "1"}
        ).status_code
        == 200
    )
    # Changing an existing item is still allowed at the limit; a new one is not.
    assert (
        client.put(
            f"/v1/lists/{list_id}/items/{MILK}", headers=auth_headers, json={"qty": "2"}
        ).status_code
        == 200
    )
    resp = client.put(
        f"/v1/lists/{list_id}/items/{BREAD}", headers=auth_headers, json={"qty": "1"}
    )
    assert resp.status_code == 409


def test_list_basket(client, auth_headers, catalog) -> None:
    list_id = client.post(
        "/v1/lists", headers=auth_headers, json={"name": "סל"}
    ).json()["id"]

    empty = client.post(f"/v1/lists/{list_id}/basket", headers=auth_headers, json={})
    assert empty.status_code == 200, empty.text
    assert empty.json() == {"stores": [], "items_count": 0}

    client.put(
        f"/v1/lists/{list_id}/items/{MILK}", headers=auth_headers, json={"qty": "2"}
    )
    client.put(
        f"/v1/lists/{list_id}/items/{BREAD}", headers=auth_headers, json={"qty": "1"}
    )

    lat, lon = JERUSALEM
    resp = client.post(
        f"/v1/lists/{list_id}/basket",
        headers=auth_headers,
        json={"lat": lat, "lon": lon, "radius_km": 10, "channels": ["store"]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["items_count"] == 2
    assert [s["store"]["id"] for s in body["stores"]] == [catalog["near"]]
    best = body["stores"][0]
    assert best["total"] == "21.80"  # 2 x 6.90 + 8.00
    assert best["missing"] == []

    # Body without location: the saved profile decides (home in Tel Aviv, stores only).
    client.patch(
        "/v1/me",
        headers=auth_headers,
        json={
            "home_lat": 32.07,
            "home_lon": 34.78,
            "radius_km": 5,
            "channels": ["store"],
        },
    )
    resp = client.post(f"/v1/lists/{list_id}/basket", headers=auth_headers, json={})
    assert resp.status_code == 200, resp.text
    stores = resp.json()["stores"]
    assert [s["store"]["id"] for s in stores] == [catalog["far"]]
    assert stores[0]["total"] == "18.80"  # 2 x 5.90 + 7.00

    # No body at all behaves like an empty body.
    resp = client.post(f"/v1/lists/{list_id}/basket", headers=auth_headers)
    assert resp.status_code == 200
    assert [s["store"]["id"] for s in resp.json()["stores"]] == [catalog["far"]]

    # Explicit channels in the body win over the profile.
    resp = client.post(
        f"/v1/lists/{list_id}/basket",
        headers=auth_headers,
        json={"channels": ["online"]},
    )
    stores = resp.json()["stores"]
    assert [s["store"]["id"] for s in stores] == [catalog["online"]]
    assert stores[0]["missing"] == [BREAD]


def test_list_basket_uses_profile_club_chains(
    client, auth_headers, catalog, db_session: Session, monkeypatch
) -> None:
    import app.services.lists as svc

    seen: dict[str, object] = {}

    def fake_compute(session, items, loc, club_chains):
        seen.update(items=items, loc=loc, club_chains=tuple(club_chains))
        return {"stores": [], "items_count": len(items)}

    monkeypatch.setattr(svc, "compute_basket", fake_compute)
    client.patch(
        "/v1/me", headers=auth_headers, json={"club_chains": [catalog["chain"]]}
    )
    list_id = client.post(
        "/v1/lists", headers=auth_headers, json={"name": "מועדון"}
    ).json()["id"]
    client.put(
        f"/v1/lists/{list_id}/items/{MILK}", headers=auth_headers, json={"qty": "1.5"}
    )

    resp = client.post(f"/v1/lists/{list_id}/basket", headers=auth_headers, json={})
    assert resp.status_code == 200, resp.text
    assert seen["items"] == [(MILK, D("1.5"))]
    assert seen["club_chains"] == (catalog["chain"],)

    resp = client.post(
        f"/v1/lists/{list_id}/basket",
        headers=auth_headers,
        json={"club_chains": [], "city": "ירושלים"},
    )
    assert resp.status_code == 200
    assert seen["club_chains"] == ()
    assert seen["loc"].city == "ירושלים"


def test_user_delete_cascades(db_session: Session, device_user, catalog) -> None:
    user_id, _ = device_user
    shopping_list = ShoppingList(owner_id=user_id, name="x")
    db_session.add(shopping_list)
    db_session.flush()
    db_session.add(ListItem(list_id=shopping_list.id, barcode=MILK, qty=D("1")))
    db_session.flush()
    db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
    left = db_session.execute(
        text("SELECT count(*) FROM lists WHERE owner_id = :id"), {"id": user_id}
    ).scalar_one()
    assert left == 0


# --- review fixes ------------------------------------------------------------------

UPC_A = "11210000094"


def _promo(store_id: int, code: str, barcode: str, price: str, **kw) -> Promotion:
    promo = Promotion(
        store_id=store_id,
        promo_code=code,
        description=kw.pop("description", "מבצע"),
        reward_type=10,
        min_qty=D(kw.pop("min_qty", "1")),
        discounted_price=D(price),
        starts_at=NOW - timedelta(days=2),
        ends_at=NOW + timedelta(days=2),
        **kw,
    )
    promo.items = [PromotionItem(barcode=barcode)]
    return promo


def test_favorite_min_price_counts_public_promos(
    client, auth_headers, catalog, db_session: Session
) -> None:
    """current_min_price is the per-unit best public price, as product detail shows it."""
    db_session.add_all(
        [
            _promo(catalog["near"], "P-MILK", MILK, "5.50"),
            # Club and bundle-of-two promos: the club one never counts, the bundle counts
            # at its per-unit price (5.25).
            _promo(catalog["near"], "P-BREAD-CLUB", BREAD, "1.00", club_only=True),
            _promo(catalog["near"], "P-BREAD-2", BREAD, "5.25", min_qty="2"),
        ]
    )
    db_session.flush()
    lat, lon = JERUSALEM
    client.put(
        f"/v1/favorites/{MILK}", headers=auth_headers, json={"target_price": "5.60"}
    )
    resp = client.put(
        f"/v1/favorites/{BREAD}", headers=auth_headers, json={"target_price": "5.00"}
    )
    assert resp.json()["current_min_price"] == "5.25"  # no profile: every store
    favs = client.get(
        f"/v1/favorites?lat={lat}&lon={lon}&channels=store", headers=auth_headers
    ).json()
    by_code = {f["barcode"]: f for f in favs}
    # Near lists milk at 6.90; one unit costs 5.50 with the promo.
    assert by_code[MILK]["current_min_price"] == "5.50"
    assert by_code[MILK]["below_target"] is True
    assert by_code[BREAD]["current_min_price"] == "5.25"
    assert by_code[BREAD]["below_target"] is False


def test_scanned_upc_a_resolves_for_favorites_and_list_items(
    client, auth_headers, catalog, db_session: Session
) -> None:
    db_session.add(Product(barcode=UPC_A, item_type=1, name_he="רוטב טבסקו"))
    db_session.flush()
    db_session.add(
        Price(
            store_id=catalog["near"],
            barcode=UPC_A,
            price=D("18.90"),
            observed_at=NOW - timedelta(days=1),
        )
    )
    db_session.flush()
    db_session.execute(text("REFRESH MATERIALIZED VIEW current_prices"))

    resp = client.put(
        "/v1/favorites/0011210000094", headers=auth_headers, json={"target_price": None}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["barcode"] == UPC_A
    assert resp.json()["current_min_price"] == "18.90"
    assert [
        f["barcode"] for f in client.get("/v1/favorites", headers=auth_headers).json()
    ] == [UPC_A]

    list_id = client.post("/v1/lists", headers=auth_headers, json={"name": "x"}).json()[
        "id"
    ]
    resp = client.put(
        f"/v1/lists/{list_id}/items/0011210000094",
        headers=auth_headers,
        json={"qty": "1"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"barcode": UPC_A, "name_he": "רוטב טבסקו", "qty": "1"}
    # A numeric code is never mapped onto a chain's internal key (int:<chain>:123).
    resp = client.put(
        f"/v1/lists/{list_id}/items/123", headers=auth_headers, json={"qty": "1"}
    )
    assert resp.status_code == 404


def test_nul_in_user_bodies_is_422(client, auth_headers, catalog) -> None:
    nul = chr(0)
    resp = client.post("/v1/auth/device", json={"device_id": f"abcdefgh{nul}ij"})
    assert resp.status_code == 422
    assert "must not contain NUL characters" in resp.json()["detail"]
    resp = client.post("/v1/lists", headers=auth_headers, json={"name": f"a{nul}b"})
    assert resp.status_code == 422
    resp = client.patch("/v1/me", headers=auth_headers, json={"home_city": f"a{nul}b"})
    assert resp.status_code == 422
    resp = client.get("/v1/favorites?city=a%00b", headers=auth_headers)
    assert resp.status_code == 422
    assert resp.json() == {"detail": "request must not contain NUL characters"}
