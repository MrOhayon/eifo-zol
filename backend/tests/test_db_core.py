"""Schema, TimescaleDB policies, materialized views and auth for the db-core layer."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, func, select, text
from sqlalchemy.orm import Session

from app.core import auth
from app.core.auth import TokenError, issue_token, verify_token
from app.core.config import Settings, settings
from app.models import (
    Base,
    Chain,
    CurrentPrice,
    Favorite,
    ListItem,
    Price,
    Product,
    Promotion,
    PromotionItem,
    ShoppingList,
    Store,
    User,
    YearlyMin,
)


def _include_object(obj, name, type_, reflected, compare_to):
    return not (type_ == "table" and name in {"spatial_ref_sys", "alembic_version"})


def _include_name(name, type_, parent_names):
    return type_ != "schema" or name in (None, "public")


def test_models_match_migrated_schema(db_engine: Engine) -> None:
    with db_engine.connect() as conn:
        ctx = MigrationContext.configure(
            conn,
            opts={
                "compare_type": True,
                "include_object": _include_object,
                "include_name": _include_name,
            },
        )
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == []


def test_timescale_setup(db_session: Session) -> None:
    hyper = db_session.execute(
        text(
            "SELECT compression_enabled FROM timescaledb_information.hypertables "
            "WHERE hypertable_name = 'prices'"
        )
    ).scalar_one()
    assert hyper is True
    jobs = dict(
        db_session.execute(
            text(
                "SELECT proc_name, config->>(CASE proc_name WHEN 'policy_retention' "
                "THEN 'drop_after' ELSE 'compress_after' END) "
                "FROM timescaledb_information.jobs WHERE hypertable_name = 'prices'"
            )
        ).all()
    )
    # 0005 replaced the blanket retention policy with the prune_prices job (keeps the price
    # in force); a custom job has no hypertable_name, so only compression is listed here.
    assert set(jobs) == {"policy_compression"}
    assert jobs["policy_compression"] == "30 days"
    prune = db_session.execute(
        text(
            "SELECT config->>'keep', schedule_interval FROM timescaledb_information.jobs "
            "WHERE proc_name = 'prune_prices'"
        )
    ).one()
    assert prune[0] == "13 months"
    assert str(prune[1]) == "1 day, 0:00:00"
    seg = dict(
        db_session.execute(
            text(
                "SELECT attname, segmentby_column_index FROM "
                "timescaledb_information.compression_settings WHERE hypertable_name = 'prices' "
                "AND segmentby_column_index IS NOT NULL"
            )
        ).all()
    )
    assert seg == {"store_id": 1, "barcode": 2}


def _seed(session: Session) -> tuple[Store, Product]:
    chain = Chain(chain_code="7290000000001", slug="TEST_CHAIN", name_he="רשת בדיקה")
    session.add(chain)
    session.flush()
    store = Store(chain_id=chain.id, store_code="001", name="סניף", city="ירושלים")
    product = Product(barcode="7290000000017", item_type=1, name_he="חלב 3%")
    session.add_all([store, product])
    session.flush()
    return store, product


def test_prices_views_and_compression(db_session: Session) -> None:
    store, product = _seed(db_session)
    now = datetime.now(UTC)
    db_session.add_all(
        [
            Price(
                store_id=store.id,
                barcode=product.barcode,
                price=Decimal("5.90"),
                unit_price=Decimal("5.9000"),
                observed_at=now - timedelta(days=60),
            ),
            Price(
                store_id=store.id,
                barcode=product.barcode,
                price=Decimal("6.40"),
                observed_at=now - timedelta(hours=1),
            ),
        ]
    )
    db_session.flush()
    db_session.execute(text("REFRESH MATERIALIZED VIEW CONCURRENTLY current_prices"))
    db_session.execute(text("REFRESH MATERIALIZED VIEW CONCURRENTLY yearly_min"))

    current = db_session.execute(
        select(CurrentPrice).where(CurrentPrice.barcode == product.barcode)
    ).scalar_one()
    assert current.price == Decimal("6.40")
    assert current.unit_price is None
    ymin = db_session.get(YearlyMin, product.barcode)
    assert ymin is not None and ymin.min_price == Decimal("5.90")
    assert ymin.store_id == store.id

    compressed = db_session.execute(
        text(
            "SELECT count(compress_chunk(c, if_not_compressed => true)) "
            "FROM show_chunks('prices', older_than => INTERVAL '30 days') c"
        )
    ).scalar_one()
    assert compressed == 1
    total = db_session.execute(
        select(func.count()).select_from(Price).where(Price.barcode == product.barcode)
    ).scalar_one()
    assert total == 2


def test_cascades(db_session: Session) -> None:
    store, product = _seed(db_session)
    promo = Promotion(store_id=store.id, promo_code="P1", min_qty=Decimal("2"))
    promo.items.append(PromotionItem(barcode=product.barcode))
    user = User(device_id="dev-cascade")
    db_session.add_all([promo, user])
    db_session.flush()
    lst = ShoppingList(owner_id=user.id, name="קניות שבועיות")
    db_session.add(lst)
    db_session.flush()
    db_session.add_all(
        [
            ListItem(list_id=lst.id, barcode=product.barcode, qty=Decimal("2")),
            Favorite(
                user_id=user.id, barcode=product.barcode, target_price=Decimal("5.00")
            ),
        ]
    )
    db_session.flush()
    db_session.refresh(user)
    assert user.channels == ["store", "online"]
    assert user.club_chains == []
    assert user.radius_km == 10

    db_session.execute(delete(Promotion).where(Promotion.id == promo.id))
    db_session.execute(delete(User).where(User.id == user.id))
    db_session.expire_all()
    left = db_session.execute(
        text(
            "SELECT (SELECT count(*) FROM promotion_items WHERE barcode = :b), "
            "(SELECT count(*) FROM lists WHERE owner_id = :u), "
            "(SELECT count(*) FROM list_items WHERE barcode = :b), "
            "(SELECT count(*) FROM favorites WHERE user_id = :u)"
        ),
        {"b": product.barcode, "u": user.id},
    ).one()
    assert tuple(left) == (0, 0, 0, 0)


def test_trigram_search_uses_extension(db_session: Session) -> None:
    _seed(db_session)
    sim = db_session.execute(
        select(func.similarity(Product.name_he, "חלב")).where(
            Product.barcode == "7290000000017"
        )
    ).scalar_one()
    assert sim > 0.2


def test_token_roundtrip_and_tamper() -> None:
    uid = uuid.uuid4()
    token = issue_token(uid, issued_at=1_764_000_000)
    assert token.startswith(f"{uid}.1764000000.")
    assert verify_token(token) == uid
    head, sig = token.rsplit(".", 1)
    for bad in (
        "",
        "abc",
        f"{uuid.uuid4()}.1764000000.{sig}",
        f"{uid}.1764000001.{sig}",
        f"{head}.{sig[:-2]}AA",
        f"{head}.!!!",
        f"{str(uid).upper()}.1764000000.{sig}",
    ):
        with pytest.raises(TokenError):
            verify_token(bad)


def test_empty_secret_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    token = issue_token(uuid.uuid4())
    monkeypatch.setattr(settings, "jwt_secret", "")
    with pytest.raises(TokenError):
        issue_token(uuid.uuid4())
    with pytest.raises(TokenError):
        verify_token(token)


def _mini_app(db_session: Session) -> TestClient:
    from app.core.db import get_session

    app = FastAPI()

    @app.get("/me")
    def me(user_id: auth.CurrentUserId) -> dict[str, str]:
        return {"id": str(user_id)}

    @app.post("/ingest")
    def ingest(
        _: Annotated[None, Depends(auth.require_ingest_token)],
    ) -> dict[str, bool]:
        return {"ok": True}

    def _override():
        yield db_session

    app.dependency_overrides[get_session] = _override
    return TestClient(app)


def test_current_user_dependency(
    db_session: Session, device_user, auth_headers
) -> None:
    c = _mini_app(db_session)
    assert c.get("/me", headers=auth_headers).json() == {"id": str(device_user[0])}
    r = c.get("/me")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert c.get("/me", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/me", headers={"Authorization": "Basic abc"}).status_code == 401
    ghost = issue_token(uuid.uuid4())
    r = c.get("/me", headers={"Authorization": f"Bearer {ghost}"})
    assert r.status_code == 401 and r.json() == {"detail": "unknown user"}


def test_ingest_dependency(db_session: Session, ingest_headers, monkeypatch) -> None:
    c = _mini_app(db_session)
    assert c.post("/ingest", headers=ingest_headers).json() == {"ok": True}
    assert c.post("/ingest").status_code == 401
    assert (
        c.post("/ingest", headers={"Authorization": "Bearer wrong"}).status_code == 401
    )
    monkeypatch.setattr(settings, "ingest_token", "")
    assert c.post("/ingest", headers={"Authorization": "Bearer "}).status_code == 401
    assert c.post("/ingest", headers=ingest_headers).status_code == 401


def test_settings_parse_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLED_SCRAPERS", "shufersal, RAMI_LEVY")
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example,https://b.example")
    monkeypatch.setenv("MISSING_ITEM_PENALTY", "30.5")
    monkeypatch.setenv("SCRAPER_SINK", "UPLOAD")
    monkeypatch.setenv("TEST_DATABASE_URL", "")
    s = Settings(_env_file=None)
    assert s.enabled_scrapers == ["SHUFERSAL", "RAMI_LEVY"]
    assert s.cors_origins == ["https://a.example", "https://b.example"]
    assert s.missing_item_penalty == Decimal("30.5")
    assert s.scraper_sink == "upload"
    assert s.test_database_url is None
    assert s.default_radius_km == 10.0


def test_client_fixture_health(client) -> None:
    r = client.get("/v1/health")
    assert r.status_code == 200, r.text
    assert r.json()["db"] is True
