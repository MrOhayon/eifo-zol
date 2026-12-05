"""Integration tests for scraper.parsers.load / pipeline and scraper.runner.worker.

They need a PostgreSQL with TimescaleDB, PostGIS and pg_trgm. Set ``TEST_DATABASE_URL``
(e.g. ``postgresql+psycopg://eifozol:eifozol-dev@127.0.0.1:5433/eifozol_t_loader``); the
tests are skipped when it is unset. The database is dropped, recreated and migrated with
the backend's Alembic migrations once per session, so its name must contain ``test`` or
start with ``eifozol_t`` (same guard as ``backend/tests/conftest.py``). Between tests the
data tables are truncated; the seeded ``cities`` / ``city_aliases`` are kept.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import fakeredis
import psycopg
import pytest
from lxml import etree

from scraper.parsers.common import ISRAEL_TZ, PriceRec, PromoRec, Unit, local_name
from scraper.parsers.load import Loader, connect, libpq_dsn
from scraper.parsers.pipeline import (
    MissingPrices,
    batch_order_key,
    canonical_file_name,
    content_sha256,
    is_placeholder_chain_name,
    process_batch,
    process_file,
    refresh_views,
    vacuum_views,
)
from scraper.tests.conftest import FIXTURES_DIR, fixture_file

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"

SLUGS = {
    "MahsaniAShukNewSource": "MAHSANI_ASHUK_NEW_SOURCE",
    "RamiLevy": "RAMI_LEVY",
    "Shufersal": "SHUFERSAL",
    "VictoryNewSource": "VICTORY_NEW_SOURCE",
    "YaynotBitanAndCarrefour": "YAYNO_BITAN_AND_CARREFOUR",
    "Yohananof": "YOHANANOF",
}
RAMI = "7290058140886"
DATA_TABLES = (
    "promotion_items, promotions, prices, products, stores, chains, ingested_files, "
    "favorites, list_items, lists, receipts, users"
)


# --------------------------------------------------------------------------------------
# Database fixtures
# --------------------------------------------------------------------------------------


@pytest.fixture(scope="session")
def db_url() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    dsn = libpq_dsn(url)
    info = psycopg.conninfo.conninfo_to_dict(dsn)
    name = str(info.get("dbname") or "")
    if "test" not in name.lower() and not name.startswith("eifozol_t"):
        pytest.fail(
            f"refusing to drop database {name!r}: "
            "name must contain 'test' or start with 'eifozol_t'"
        )
    admin = psycopg.conninfo.make_conninfo(dsn, dbname="postgres")
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{name}"')
    migrate = subprocess.run(
        [sys.executable, "-m", "alembic", "-x", f"db_url={url}", "upgrade", "head"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if migrate.returncode != 0:
        pytest.fail(f"alembic upgrade failed:\n{migrate.stdout}\n{migrate.stderr}")
    yield url


@pytest.fixture()
def conn(db_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[psycopg.Connection]:
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.delenv("PRICE_HEARTBEAT_DAYS", raising=False)
    connection = connect(db_url)
    connection.execute(f"TRUNCATE {DATA_TABLES} RESTART IDENTITY CASCADE")
    connection.execute("REFRESH MATERIALIZED VIEW current_prices")
    connection.execute("REFRESH MATERIALIZED VIEW yearly_min")
    connection.commit()
    yield connection
    connection.rollback()
    connection.close()


def scalar(conn: psycopg.Connection, query: str, params: object = None) -> object:
    row = conn.execute(query, params).fetchone()  # type: ignore[arg-type]
    conn.commit()
    return row[0] if row else None


def fixture_entries() -> list[tuple[Path, str]]:
    return [
        (path, slug)
        for chain, slug in SLUGS.items()
        for path in sorted((FIXTURES_DIR / chain).iterdir())
        if path.is_file()
    ]


# --------------------------------------------------------------------------------------
# Record builders and file rewriting
# --------------------------------------------------------------------------------------


def price_rec(
    barcode: str,
    price: str,
    *,
    store: str = "001",
    item_type: int = 1,
    name: str | None = "חלב 3%",
    chain: str = RAMI,
) -> PriceRec:
    return PriceRec(
        chain_code=chain,
        store_code=store,
        barcode=barcode if item_type == 1 else f"int:{chain}:{barcode}",
        item_type=item_type,
        item_code=barcode,
        name=name,
        manufacturer="תנובה",
        raw_unit_qty="ליטר",
        raw_unit_of_measure="1 ליטר",
        quantity=Decimal("1.00"),
        unit_type="ליטר",
        is_weighted=False,
        price=Decimal(price),
        unit_price=Decimal(price).quantize(Decimal("0.0001")),
        unit_price_unit=Unit.LITER,
        price_updated_at=None,
    )


def promo_rec(
    code: str,
    barcodes: tuple[str, ...],
    *,
    store: str = "001",
    per_unit: str | None = "5.00",
    rate: str | None = None,
    max_qty: str | None = None,
) -> PromoRec:
    return PromoRec(
        chain_code=RAMI,
        store_code=store,
        promo_code=code,
        description=f"מבצע {code}",
        starts_at=datetime(2026, 11, 1, tzinfo=ISRAEL_TZ),
        ends_at=datetime(2026, 12, 31, tzinfo=ISRAEL_TZ),
        min_qty=Decimal("2"),
        max_qty=Decimal(max_qty) if max_qty else None,
        discounted_price_per_unit=Decimal(per_unit) if per_unit else None,
        discount_rate=Decimal(rate) if rate else None,
        reward_type=10,
        club_only=False,
        is_gift=False,
        barcodes=barcodes,
    )


def rewrite(src: Path, dest_dir: Path, new_name: str, edit=None) -> Path:  # noqa: ANN001
    """Copy ``src`` to ``dest_dir/new_name`` (gzip), applying ``edit(root)`` to its XML."""
    root = etree.fromstring(src.read_bytes())
    if edit is not None:
        edit(root)
    dest = dest_dir / new_name
    dest.write_bytes(gzip.compress(etree.tostring(root, xml_declaration=True, encoding="UTF-8")))
    return dest


def first_items(root: etree._Element, n: int) -> list[etree._Element]:
    items = [e for e in root.iter() if isinstance(e.tag, str) and local_name(e) == "item"]
    return items[:n]


def set_child(item: etree._Element, name: str, value: str) -> str:
    for child in item:
        if isinstance(child.tag, str) and local_name(child) == name.lower():
            old = child.text or ""
            child.text = value
            return old
    raise KeyError(name)


def get_child(item: etree._Element, name: str) -> str:
    for child in item:
        if isinstance(child.tag, str) and local_name(child) == name.lower():
            return (child.text or "").strip()
    raise KeyError(name)


# --------------------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------------------


def test_naming_helpers() -> None:
    assert canonical_file_name("x/PriceFull7290027600007-001-036-20261129-030000.gz") == (
        "PriceFull7290027600007-001-036-20261129-030000.xml"
    )
    assert canonical_file_name("Stores7290055700007-000-20261129-000100") == (
        "Stores7290055700007-000-20261129-000100.xml"
    )
    assert is_placeholder_chain_name("PromoFull0000000000000-00-1-202411010501.xml")
    assert not is_placeholder_chain_name("PromoFull7290803800003-000-001-20261129-004032.xml")
    plain = b"<Root><a>1</a></Root>"
    assert content_sha256(plain) == content_sha256(gzip.compress(plain))
    names = [
        "PromoFull7290058140886-001-001-20261129-001129.xml",
        "Price7290058140886-001-001-20261129-090000.xml",
        "PriceFull7290058140886-001-001-20261129-001017.xml",
        "Stores7290058140886-000-20261127-050500.xml",
    ]
    assert sorted(names, key=batch_order_key) == [
        "Stores7290058140886-000-20261127-050500.xml",
        "PriceFull7290058140886-001-001-20261129-001017.xml",
        "Price7290058140886-001-001-20261129-090000.xml",
        "PromoFull7290058140886-001-001-20261129-001129.xml",
    ]


# --------------------------------------------------------------------------------------
# Whole fixture set through the pipeline
# --------------------------------------------------------------------------------------


def test_fixture_batch_loads_every_chain(conn: psycopg.Connection) -> None:
    entries = fixture_entries()
    results = {r.file_name: r for r in process_batch(entries, conn=conn)}

    statuses = {name: r.status for name, r in results.items()}
    assert statuses["PromoFull0000000000000-00-1-202411010501.xml"] == "skipped"
    # Every chain's PromoFull fixture has a PriceFull of the same store (Shufersal 036).
    assert statuses["PromoFull7290027600007-001-036-20261129-030000.xml"] == "done"
    others = {n: s for n, s in statuses.items() if not n.startswith("PromoFull0000")}
    assert set(others.values()) == {"done"}, others

    assert scalar(conn, "SELECT count(*) FROM chains") == 6
    slugs = {row[0] for row in conn.execute("SELECT slug FROM chains").fetchall()}
    assert slugs == set(SLUGS.values())
    assert scalar(conn, "SELECT count(*) FROM stores") == 51 + 99 + 147 + 418 + 72 + 70

    price_counts = sum(
        r.counts["records"]
        for r in results.values()
        if r.kind == "pricefull" and r.status == "done"
    )
    assert scalar(conn, "SELECT count(*) FROM prices") == price_counts
    assert scalar(conn, "SELECT count(*) FROM current_prices") == price_counts
    assert scalar(conn, "SELECT count(*) FROM yearly_min") == scalar(
        conn, "SELECT count(DISTINCT barcode) FROM prices"
    )
    # Every promotion item is priced at its store (data-notes 5.2 rule 7).
    assert scalar(conn, "SELECT count(*) FROM promotion_items") > 0
    assert (
        scalar(
            conn,
            """
        SELECT count(*) FROM promotion_items pi JOIN promotions p ON p.id = pi.promotion_id
        WHERE NOT EXISTS (SELECT 1 FROM current_prices c
                          WHERE c.store_id = p.store_id AND c.barcode = pi.barcode)
        """,
        )
        == 0
    )
    assert (
        scalar(
            conn,
            "SELECT count(*) FROM promotions p WHERE NOT EXISTS "
            "(SELECT 1 FROM promotion_items pi WHERE pi.promotion_id = p.id)",
        )
        == 0
    )

    ingest = dict(conn.execute("SELECT file_name, status FROM ingested_files").fetchall())
    conn.commit()
    assert ingest["PromoFull0000000000000-00-1-202411010501.xml"] == "skipped"
    assert ingest["PromoFull7290027600007-001-036-20261129-030000.xml"] == "done"
    assert sum(1 for s in ingest.values() if s == "done") == len(others)
    # Shufersal promotions reach the DB, and the SBOX credit-card promotion (basket
    # threshold 100.00) is stored without a price.
    shufersal = """
        SELECT count(*) FROM promotions p JOIN stores s ON s.id = p.store_id
        JOIN chains c ON c.id = s.chain_id WHERE c.slug = 'SHUFERSAL'
    """
    assert scalar(conn, shufersal) > 0
    assert (
        scalar(
            conn,
            shufersal + " AND p.promo_code LIKE '4715013%' AND p.discounted_price IS NULL"
            " AND p.discount_rate IS NULL AND p.club_only",
        )
        == 1
    )


def test_store_cities_channels_and_geom(conn: psycopg.Connection) -> None:
    stores = [(p, s) for p, s in fixture_entries() if p.name.startswith("Stores")]
    results = process_batch(stores, conn=conn)
    assert all(r.status == "done" for r in results)
    # Yohananof publishes City=0 for every store; the city comes from the store name.
    row = conn.execute(
        """
        SELECT s.city, s.city_raw, s.geom_source, s.geom IS NOT NULL, s.channel
        FROM stores s JOIN chains c ON c.id = s.chain_id
        WHERE c.chain_code = '7290803800003' AND s.store_code = '005'
        """
    ).fetchone()
    conn.commit()
    assert row == ("אשדוד", "0", "city", True, "store")
    # Online stores: channel online, no geom (their Address is a website).
    online = conn.execute(
        """
        SELECT s.channel, s.geom, s.geom_source FROM stores s JOIN chains c ON c.id = s.chain_id
        WHERE c.chain_code = '7290027600007' AND s.store_code = '413'
        """
    ).fetchone()
    conn.commit()
    assert online == ("online", None, None)
    # Shufersal's Stores file writes StoreID 36; the code is normalised to 036.
    assert (
        scalar(
            conn,
            "SELECT count(*) FROM stores s JOIN chains c ON c.id = s.chain_id "
            "WHERE c.chain_code = '7290027600007' AND s.store_code = '036'",
        )
        == 1
    )
    # Loading the same Stores files again changes nothing.
    again = process_batch(stores, conn=conn, force=True)
    assert all(r.counts["inserted"] == 0 and r.counts["updated"] == 0 for r in again)


def test_changed_stores_file_updates_store_rows(conn: psycopg.Connection) -> None:
    from dataclasses import replace

    from scraper.parsers.stores import parse_stores

    parsed = parse_stores(fixture_file("Yohananof", "Stores"))
    loader = Loader(conn)
    first = loader.load_stores(parsed.chain, parsed.stores, slug="YOHANANOF")
    conn.commit()
    assert first.inserted == len(parsed.stores) and first.updated == 0
    by_code = {s.store_code: s for s in parsed.stores}
    # Store 005 (Ashdod, city from the store name) moves to Jerusalem by CBS code and
    # becomes the online store; store 033 had its location geocoded from the address.
    conn.execute(
        """
        UPDATE stores SET geom = ST_SetSRID(ST_MakePoint(34.78, 32.08), 4326)::geography,
                          geom_source = 'address'
        WHERE store_code = '033'
          AND chain_id = (SELECT id FROM chains WHERE chain_code = '7290803800003')
        """
    )
    conn.commit()
    moved = replace(by_code["005"], city_raw="3000", name="ירושלים תלפיות", address="הפועלים 1")
    online = replace(by_code["033"], city_raw="3000", address="רחוב חדש 5")
    stores = [
        moved if s.store_code == "005" else online if s.store_code == "033" else s
        for s in parsed.stores
    ]
    again = loader.load_stores(parsed.chain, stores, slug="YOHANANOF")
    conn.commit()
    assert (again.inserted, again.updated) == (0, 2)
    row = conn.execute(
        """
        SELECT s.city, s.city_code, s.city_raw, s.address, s.geom_source,
               ST_Equals(s.geom::geometry, c.geom::geometry)
        FROM stores s JOIN chains ch ON ch.id = s.chain_id
        JOIN cities c ON c.code = 3000
        WHERE ch.chain_code = '7290803800003' AND s.store_code = '005'
        """
    ).fetchone()
    conn.commit()
    assert row == ("ירושלים", 3000, "3000", "הפועלים 1", "city", True)
    # An address-geocoded location is kept when the file changes.
    kept = conn.execute(
        """
        SELECT s.address, s.city, s.geom_source, round(ST_X(s.geom::geometry)::numeric, 2)
        FROM stores s JOIN chains ch ON ch.id = s.chain_id
        WHERE ch.chain_code = '7290803800003' AND s.store_code = '033'
        """
    ).fetchone()
    conn.commit()
    assert kept == ("רחוב חדש 5", "ירושלים", "address", Decimal("34.78"))
    # A channel change is an update as well.
    to_online = [replace(s, channel="online") if s.store_code == "005" else s for s in stores]
    third = loader.load_stores(parsed.chain, to_online, slug="YOHANANOF")
    conn.commit()
    assert third.updated == 1
    assert conn.execute(
        """
        SELECT s.channel, s.geom, s.geom_source FROM stores s JOIN chains ch ON ch.id = s.chain_id
        WHERE ch.chain_code = '7290803800003' AND s.store_code = '005'
        """
    ).fetchone() == ("online", None, None)
    conn.commit()


def test_same_file_is_skipped_and_forced_reload_inserts_nothing(conn: psycopg.Connection) -> None:
    path = fixture_file("RamiLevy", "PriceFull")
    first = process_file(path, "RAMI_LEVY", conn=conn)
    assert first.status == "done"
    assert first.counts["store_created"] is True
    rows = scalar(conn, "SELECT count(*) FROM prices")
    assert rows == first.counts["records"]

    second = process_file(path, "RAMI_LEVY", conn=conn)
    assert second.status == "skipped"

    forced = process_file(path, "RAMI_LEVY", conn=conn, force=True)
    assert forced.status == "done"
    assert forced.counts["prices_inserted"] == 0
    assert forced.counts["products_written"] == 0
    assert scalar(conn, "SELECT count(*) FROM prices") == rows


def test_changed_price_inserts_one_row_and_older_file_is_ignored(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    src = fixture_file("RamiLevy", "PriceFull")
    base = process_file(src, "RAMI_LEVY", conn=conn)
    total = scalar(conn, "SELECT count(*) FROM prices")

    changed: dict[str, str] = {}

    def bump(root: etree._Element) -> None:
        item = first_items(root, 1)[0]
        old = Decimal(get_child(item, "ItemPrice"))
        changed["code"] = get_child(item, "ItemCode")
        changed["price"] = str(old + Decimal("1.00"))
        set_child(item, "ItemPrice", changed["price"])

    later = rewrite(src, tmp_path, "PriceFull7290058140886-001-001-20261129-101017.gz", bump)
    res = process_file(later, "RAMI_LEVY", conn=conn)
    assert res.status == "done"
    assert res.counts["prices_inserted"] == 1
    assert res.counts["unchanged"] == base.counts["records"] - 1
    assert scalar(conn, "SELECT count(*) FROM prices") == total + 1
    current = scalar(
        conn, "SELECT price FROM current_prices WHERE barcode = %s", (changed["code"],)
    )
    assert current == Decimal(changed["price"])

    # An older file (published before the latest row) never overrides newer data.
    def drop(root: etree._Element) -> None:
        set_child(first_items(root, 1)[0], "ItemPrice", "0.10")

    older = rewrite(src, tmp_path, "PriceFull7290058140886-001-001-20261128-231017.gz", drop)
    res_old = process_file(older, "RAMI_LEVY", conn=conn)
    assert res_old.status == "done"
    assert res_old.counts["prices_inserted"] == 0
    assert res_old.counts["stale"] == base.counts["records"]
    assert scalar(conn, "SELECT count(*) FROM prices") == total + 1


def test_price_heartbeat_reinserts_stable_prices(conn: psycopg.Connection) -> None:
    loader = Loader(conn, price_heartbeat=timedelta(days=28))
    t0 = datetime(2026, 10, 1, 8, 0, tzinfo=ISRAEL_TZ)
    loader.load_prices(RAMI, "001", [price_rec("7290000000001", "6.90")], observed_at=t0)
    conn.commit()
    week = loader.load_prices(
        RAMI, "001", [price_rec("7290000000001", "6.90")], observed_at=t0 + timedelta(days=7)
    )
    conn.commit()
    assert (week.prices_inserted, week.unchanged, week.heartbeats) == (0, 1, 0)
    later = loader.load_prices(
        RAMI, "001", [price_rec("7290000000001", "6.90")], observed_at=t0 + timedelta(days=30)
    )
    conn.commit()
    assert (later.prices_inserted, later.heartbeats) == (1, 1)
    assert scalar(conn, "SELECT count(*) FROM prices") == 2

    # Off (the default, locked rule): unchanged prices are never re-inserted.
    plain = Loader(conn)
    off = plain.load_prices(
        RAMI, "001", [price_rec("7290000000001", "6.90")], observed_at=t0 + timedelta(days=90)
    )
    conn.commit()
    assert (off.prices_inserted, off.unchanged) == (0, 1)


def test_unknown_store_gets_minimal_row_and_products_merge(conn: psycopg.Connection) -> None:
    loader = Loader(conn)
    ts = datetime(2026, 11, 29, 9, 0, tzinfo=ISRAEL_TZ)
    res = loader.load_prices(
        RAMI,
        "777",
        [
            price_rec("7290000000002", "4.50", store="777", name="במבה 80 גרם"),
            price_rec("123", "9.90", store="777", item_type=0, name="עגבניות"),
            price_rec("7290000000002", "4.40", store="777", name="במבה 80 גרם"),
        ],
        observed_at=ts,
        slug="RAMI_LEVY",
    )
    conn.commit()
    assert res.store_created is True
    assert res.duplicate_barcodes == 1
    store = conn.execute(
        "SELECT s.store_code, s.channel, s.name, c.slug"
        " FROM stores s JOIN chains c ON c.id = s.chain_id"
    ).fetchone()
    conn.commit()
    assert store == ("777", "store", None, "RAMI_LEVY")
    assert scalar(conn, "SELECT price FROM prices WHERE barcode = '7290000000002'") == Decimal(
        "4.40"
    )
    assert (
        scalar(conn, f"SELECT chain_id IS NOT NULL FROM products WHERE barcode = 'int:{RAMI}:123'")
        is True
    )

    # The first real name stays (no flapping between chains or stores); a placeholder
    # name is replaced, and an unchanged product is not rewritten.
    loader.load_prices(
        RAMI,
        "777",
        [price_rec("7290000000003", "3.00", store="777", name="--")],
        observed_at=ts + timedelta(minutes=30),
    )
    conn.commit()
    later = loader.load_prices(
        RAMI,
        "777",
        [
            price_rec("7290000000002", "4.40", store="777", name="במבה אסם"),
            price_rec("123", "9.90", store="777", item_type=0, name="עגבניות שרי"),
            price_rec("7290000000003", "3.00", store="777", name="ביסלי גריל"),
        ],
        observed_at=ts + timedelta(hours=1),
    )
    conn.commit()
    # 7290000000002 keeps its name; the other spelling's new word goes to alt_names.
    assert later.products_written == 2
    names = dict(conn.execute("SELECT barcode, name_he FROM products").fetchall())
    conn.commit()
    assert names["7290000000002"] == "במבה 80 גרם"
    assert (
        scalar(conn, "SELECT alt_names FROM products WHERE barcode = '7290000000002'") == "במבה אסם"
    )
    assert names[f"int:{RAMI}:123"] == "עגבניות"
    assert names["7290000000003"] == "ביסלי גריל"


def test_promofull_replaces_store_promotions(conn: psycopg.Connection) -> None:
    loader = Loader(conn)
    ts = datetime(2026, 11, 29, 9, 0, tzinfo=ISRAEL_TZ)
    loader.load_prices(
        RAMI, "001", [price_rec(b, "10.00") for b in ("A1", "A2", "A3")], observed_at=ts
    )
    conn.commit()

    first = loader.load_promos(
        RAMI,
        "001",
        [
            promo_rec("X", ("A1", "A2")),
            promo_rec("Y", ("A3", "NOT_SOLD")),
            promo_rec("Z", ("NOT_SOLD",)),
            promo_rec("P", ("A1",), per_unit=None, rate="20"),
        ],
        full=True,
    )
    conn.commit()
    assert first.promotions_written == 3
    assert first.promotions_without_priced_items == 1
    assert first.items_without_price == 2
    assert scalar(conn, "SELECT count(*) FROM promotion_items") == 4
    # Percent promos keep the raw rate; their price is computed against the list price
    # at query time.
    assert conn.execute(
        "SELECT discounted_price, discount_rate FROM promotions WHERE promo_code = 'P'"
    ).fetchone() == (None, Decimal("20"))
    conn.commit()
    x_id = scalar(conn, "SELECT id FROM promotions WHERE promo_code = 'X'")

    # Same file again: nothing is written.
    again = loader.load_promos(
        RAMI,
        "001",
        [
            promo_rec("X", ("A1", "A2")),
            promo_rec("Y", ("A3",)),
            promo_rec("P", ("A1",), per_unit=None, rate="20"),
        ],
        full=True,
    )
    conn.commit()
    assert (again.promotions_written, again.items_inserted, again.items_deleted) == (0, 0, 0)

    # A delta file only upserts.
    delta = loader.load_promos(
        RAMI, "001", [promo_rec("Y", ("A3", "A2"), per_unit="4.00")], full=False
    )
    conn.commit()
    assert (delta.promotions_written, delta.promotions_deleted, delta.items_inserted) == (1, 0, 1)
    assert scalar(conn, "SELECT count(*) FROM promotions") == 3

    # The next PromoFull without X and P deletes them and their items; X's id is not reused.
    full = loader.load_promos(RAMI, "001", [promo_rec("Y", ("A3",), per_unit="4.00")], full=True)
    conn.commit()
    assert full.promotions_deleted == 2
    assert full.items_deleted == 1
    assert scalar(conn, "SELECT count(*) FROM promotions") == 1
    assert (
        scalar(conn, "SELECT count(*) FROM promotion_items WHERE promotion_id = %s", (x_id,)) == 0
    )
    assert scalar(conn, "SELECT count(*) FROM promotion_items") == 1


def test_promofull_updates_changed_terms_of_an_existing_promotion(
    conn: psycopg.Connection,
) -> None:
    loader = Loader(conn)
    ts = datetime(2026, 11, 29, 9, 0, tzinfo=ISRAEL_TZ)
    loader.load_prices(RAMI, "001", [price_rec(b, "10.00") for b in ("U1", "U2")], observed_at=ts)
    conn.commit()
    loader.load_promos(RAMI, "001", [promo_rec("K", ("U1",)), promo_rec("L", ("U2",))], full=True)
    conn.commit()
    k_id = scalar(conn, "SELECT id FROM promotions WHERE promo_code = 'K'")

    # The next PromoFull reprices K (same PromotionID): new per-unit price, MinQty, end
    # and club flag. L is unchanged.
    changed = PromoRec(
        chain_code=RAMI,
        store_code="001",
        promo_code="K",
        description="מבצע K",
        starts_at=datetime(2026, 11, 1, tzinfo=ISRAEL_TZ),
        ends_at=datetime(2027, 1, 15, 23, 59, 59, tzinfo=ISRAEL_TZ),
        min_qty=Decimal("3"),
        max_qty=Decimal("6"),
        discounted_price_per_unit=Decimal("3.3333"),
        discount_rate=None,
        reward_type=10,
        club_only=True,
        is_gift=False,
        barcodes=("U1",),
    )
    result = loader.load_promos(RAMI, "001", [changed, promo_rec("L", ("U2",))], full=True)
    conn.commit()
    assert result.promotions_written == 1
    assert result.promotions_unchanged == 1
    assert result.promotions_deleted == 0
    row = conn.execute(
        "SELECT id, discounted_price, min_qty, max_qty, ends_at, club_only "
        "FROM promotions WHERE promo_code = 'K'"
    ).fetchone()
    conn.commit()
    assert row == (
        k_id,
        Decimal("3.3333"),
        Decimal("3"),
        Decimal("6"),
        datetime(2027, 1, 15, 23, 59, 59, tzinfo=ISRAEL_TZ),
        True,
    )
    assert scalar(conn, "SELECT discounted_price FROM promotions WHERE promo_code = 'L'") == (
        Decimal("5.0000")
    )


def test_promo_max_qty_and_four_decimal_unit_price(conn: psycopg.Connection) -> None:
    loader = Loader(conn)
    ts = datetime(2026, 11, 29, 9, 0, tzinfo=ISRAEL_TZ)
    loader.load_prices(RAMI, "001", [price_rec("B1", "4.50")], observed_at=ts)
    conn.commit()
    loader.load_promos(
        RAMI, "001", [promo_rec("M", ("B1",), per_unit="3.9750", max_qty="8")], full=True
    )
    conn.commit()
    assert conn.execute(
        "SELECT discounted_price, max_qty FROM promotions WHERE promo_code = 'M'"
    ).fetchone() == (Decimal("3.9750"), Decimal("8"))
    # A changed cap alone is an update.
    again = loader.load_promos(
        RAMI, "001", [promo_rec("M", ("B1",), per_unit="3.9750", max_qty="4")], full=True
    )
    conn.commit()
    assert again.promotions_written == 1
    assert scalar(conn, "SELECT max_qty FROM promotions WHERE promo_code = 'M'") == Decimal("4")


def test_refresh_views_vacuums_and_restores_autocommit(conn: psycopg.Connection) -> None:
    Loader(conn).load_prices(
        RAMI, "001", [price_rec("V1", "7.00")], observed_at=datetime(2026, 11, 29, tzinfo=ISRAEL_TZ)
    )
    conn.commit()
    assert conn.autocommit is False
    refresh_views(conn)
    assert conn.autocommit is False
    assert scalar(conn, "SELECT count(*) FROM current_prices WHERE barcode = 'V1'") == 1
    conn.commit()
    vacuumed = scalar(
        conn,
        "SELECT last_vacuum IS NOT NULL FROM pg_stat_user_tables WHERE relname = 'current_prices'",
    )
    assert vacuumed is True
    vacuum_views(conn)  # idempotent, never raises
    assert conn.autocommit is False


def test_view_refresh_runs_only_after_price_files(conn: psycopg.Connection) -> None:
    stores = process_file(fixture_file("RamiLevy", "Stores"), "RAMI_LEVY", conn=conn)
    assert stores.status == "done"
    prices = process_file(fixture_file("RamiLevy", "PriceFull"), "RAMI_LEVY", conn=conn)
    assert prices.status == "done" and "refresh_seconds" in prices.counts
    assert Loader(conn).views_stale() is False
    conn.commit()
    # A promo file reads prices but cannot change either view: no refresh.
    promo = process_file(fixture_file("RamiLevy", "PromoFull"), "RAMI_LEVY", conn=conn)
    assert promo.status == "done" and "refresh_seconds" not in promo.counts
    assert scalar(conn, "SELECT count(*) FROM promotions") > 0
    # New price rows make the views stale again, whoever inserted them.
    loader = Loader(conn)
    later = datetime(2026, 11, 30, 9, 0, tzinfo=ISRAEL_TZ)
    loader.load_prices(RAMI, "001", [price_rec("7290000000999", "3.30")], observed_at=later)
    conn.commit()
    assert loader.views_stale() is True
    assert Loader(conn).views_stale() is False  # no finished price file, other loader
    assert loader.refresh_views_if_stale() is True
    conn.commit()
    assert loader.views_stale() is False
    assert scalar(
        conn, "SELECT price FROM current_prices WHERE barcode = '7290000000999'"
    ) == Decimal("3.30")
    # A price file that finished after the last vacuum (another process, or a crash
    # before its refresh) is seen by any loader.
    conn.execute(
        "INSERT INTO ingested_files (file_name, chain_slug, kind, status, processed_at) "
        "VALUES ('PriceFull7290058140886-001-001-20261130-090000.xml', 'RAMI_LEVY', "
        "'pricefull', 'done', now() + interval '1 minute')"
    )
    conn.commit()
    assert Loader(conn).views_stale() is True


def test_forced_promo_load_without_prices_parses_every_item(conn: psycopg.Connection) -> None:
    """require_prices=False with no store prices passes list_prices=None, not {}.

    An empty mapping would make the parser treat every item as "not sold at this store"
    (``items_not_in_store``) and drop it; None applies the structural rules only.
    """
    promo = fixture_file("RamiLevy", "PromoFull")
    result = process_file(promo, "RAMI_LEVY", conn=conn, require_prices=False)
    assert result.status == "done"
    assert result.counts["list_prices"] == 0
    assert result.counts["parser_items_not_in_store"] == 0
    assert result.counts["records"] > 0


def test_promo_file_waits_for_store_prices(conn: psycopg.Connection) -> None:
    promo = fixture_file("RamiLevy", "PromoFull")
    with pytest.raises(MissingPrices):
        process_file(promo, "RAMI_LEVY", conn=conn)
    assert (
        scalar(
            conn,
            "SELECT status FROM ingested_files WHERE file_name = %s",
            (canonical_file_name(promo.name),),
        )
        == "queued"
    )
    assert (
        process_file(fixture_file("RamiLevy", "PriceFull"), "RAMI_LEVY", conn=conn).status == "done"
    )
    loaded = process_file(promo, "RAMI_LEVY", conn=conn)
    assert loaded.status == "done"
    assert loaded.counts["items_kept"] > 0
    assert loaded.counts["items_without_price"] == 0


def test_bad_file_is_marked_failed(conn: psycopg.Connection, tmp_path: Path) -> None:
    bad = tmp_path / "PriceFull7290058140886-001-001-20261129-001017.xml"
    bad.write_bytes(b"<Root><ChainID>7290058140886</ChainID><Items><Item>")
    result = process_file(bad, "RAMI_LEVY", conn=conn, raise_errors=False)
    assert result.status == "failed"
    row = conn.execute(
        "SELECT status, error IS NOT NULL FROM ingested_files WHERE file_name = %s", (bad.name,)
    ).fetchone()
    conn.commit()
    assert row == ("failed", True)
    assert scalar(conn, "SELECT count(*) FROM prices") == 0


# --------------------------------------------------------------------------------------
# Worker
# --------------------------------------------------------------------------------------


def _archive(root: Path, slug: str, src: Path) -> str:
    from scraper.runner.archive import archive_path

    name = canonical_file_name(src.name)
    dest = archive_path(root, slug, name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(gzip.compress(src.read_bytes()))
    return name


def test_worker_consumes_queue(conn: psycopg.Connection, tmp_path: Path, db_url: str) -> None:
    from scraper.runner.worker import DEFERRED_KEY, QUEUE_KEY, Worker, WorkerConfig

    archive = tmp_path / "raw"
    redis_client = fakeredis.FakeRedis()
    names = []
    for prefix in ("PromoFull", "Stores", "PriceFull"):  # deliberately out of order
        src = fixture_file("YaynotBitanAndCarrefour", prefix)
        name = _archive(archive, "YAYNO_BITAN_AND_CARREFOUR", src)
        conn.execute(
            "INSERT INTO ingested_files (file_name, chain_slug, status) VALUES (%s, %s, 'queued')",
            (name, "YAYNO_BITAN_AND_CARREFOUR"),
        )
        names.append(name)
    conn.commit()
    redis_client.rpush(QUEUE_KEY, *names)
    redis_client.rpush(QUEUE_KEY, "PriceFull7290055700007-001-999-20261129-130547.xml")
    # A promo of a store without prices is deferred, not failed.
    orphan = _archive(archive, "RAMI_LEVY", fixture_file("RamiLevy", "PromoFull"))
    redis_client.rpush(QUEUE_KEY, json.dumps({"file_name": orphan, "chain_slug": "RAMI_LEVY"}))

    config = WorkerConfig(database_url=db_url, raw_archive_dir=archive, block_timeout=1)
    worker = Worker(config, redis_client=redis_client, conn=conn)
    handled = worker.run(once=True)
    assert handled == 5

    statuses = dict(conn.execute("SELECT file_name, status FROM ingested_files").fetchall())
    conn.commit()
    assert all(statuses[n] == "done" for n in names), statuses
    assert statuses[orphan] == "queued"
    assert redis_client.llen(QUEUE_KEY) == 0
    assert redis_client.zcard(DEFERRED_KEY) == 1
    assert scalar(conn, "SELECT count(*) FROM promotion_items") > 0
    assert scalar(conn, "SELECT count(*) FROM current_prices") > 0
    # The unknown archive entry has no ingested_files row and no file: reported failed.
    assert "PriceFull7290055700007-001-999-20261129-130547.xml" not in statuses

    # Deferred entries come back to the queue once due.
    assert worker.release_deferred(now=10**12) == 1
    assert redis_client.llen(QUEUE_KEY) == 1


def test_worker_loads_promo_without_prices_after_max_defers(
    conn: psycopg.Connection, tmp_path: Path, db_url: str
) -> None:
    from scraper.runner.worker import DEFER_COUNT_KEY, QUEUE_KEY, Worker, WorkerConfig

    archive = tmp_path / "raw"
    redis_client = fakeredis.FakeRedis()
    promo = _archive(archive, "RAMI_LEVY", fixture_file("RamiLevy", "PromoFull"))
    conn.execute(
        "INSERT INTO ingested_files (file_name, chain_slug, status) VALUES (%s, %s, 'queued')",
        (promo, "RAMI_LEVY"),
    )
    conn.commit()
    config = WorkerConfig(
        database_url=db_url, raw_archive_dir=archive, block_timeout=1, max_defers=3
    )
    payload = json.dumps({"file_name": promo, "chain_slug": "RAMI_LEVY"})
    worker = Worker(config, redis_client=redis_client, conn=conn)

    # Below the limit the promo file is deferred again.
    redis_client.hset(DEFER_COUNT_KEY, promo, 2)
    (deferred,) = worker.process([payload.encode()])
    assert deferred.status == "deferred"
    assert int(redis_client.hget(DEFER_COUNT_KEY, promo)) == 3

    # At max_defers it is loaded without store prices (structural rules only) and its
    # defer counter is cleared.
    redis_client.rpush(QUEUE_KEY, payload)
    assert worker.run(once=True) == 1
    assert scalar(conn, "SELECT status FROM ingested_files WHERE file_name = %s", (promo,)) == (
        "done"
    )
    assert redis_client.hget(DEFER_COUNT_KEY, promo) is None
    assert redis_client.llen(QUEUE_KEY) == 0
    # No item is priced at the store, so no promotion can be linked to a product.
    assert scalar(conn, "SELECT count(*) FROM promotions") == 0


def test_worker_marks_missing_archive_failed(
    conn: psycopg.Connection, tmp_path: Path, db_url: str
) -> None:
    from scraper.runner.worker import DEFER_COUNT_KEY, QUEUE_KEY, Worker, WorkerConfig

    name = "PriceFull7290058140886-001-001-20261129-001017.xml"
    conn.execute(
        "INSERT INTO ingested_files (file_name, chain_slug, status) VALUES (%s, %s, 'queued')",
        (name, "RAMI_LEVY"),
    )
    conn.commit()
    redis_client = fakeredis.FakeRedis()
    redis_client.hset(DEFER_COUNT_KEY, name, 2)
    redis_client.rpush(QUEUE_KEY, name)
    config = WorkerConfig(database_url=db_url, raw_archive_dir=tmp_path / "empty", block_timeout=1)
    worker = Worker(config, redis_client=redis_client, conn=conn)
    (result,) = worker.process([name.encode()])
    assert result.status == "failed" and "not found" in (result.reason or "")
    row = conn.execute(
        "SELECT status, error FROM ingested_files WHERE file_name = %s", (name,)
    ).fetchone()
    conn.commit()
    assert row is not None and row[0] == "failed" and "archived file not found" in row[1]
    assert redis_client.hget(DEFER_COUNT_KEY, name) is None


def test_worker_requeues_on_database_outage(tmp_path: Path) -> None:
    from scraper.runner.worker import QUEUE_KEY, Worker, WorkerConfig

    redis_client = fakeredis.FakeRedis()
    redis_client.rpush(QUEUE_KEY, "a.xml", "b.xml")
    config = WorkerConfig(
        database_url="postgresql://nobody:nothing@127.0.0.1:1/none?connect_timeout=1",
        raw_archive_dir=tmp_path,
    )
    worker = Worker(config, redis_client=redis_client)
    with pytest.raises(psycopg.OperationalError):
        worker.run(once=True)
    assert [v.decode() for v in redis_client.lrange(QUEUE_KEY, 0, -1)] == ["a.xml", "b.xml"]


def test_resolve_archive_path_fallbacks(tmp_path: Path) -> None:
    from scraper.runner.worker import parse_payload, resolve_archive_path

    name = "PriceFull7290058140886-001-001-20261129-001017.xml"
    other_day = tmp_path / "RAMI_LEVY" / "2026-11-30" / (name + ".gz")
    other_day.parent.mkdir(parents=True)
    other_day.write_bytes(b"x")
    assert resolve_archive_path(tmp_path, "RAMI_LEVY", name) == other_day
    assert resolve_archive_path(tmp_path, None, name) == other_day
    assert resolve_archive_path(tmp_path, "SHUFERSAL", name) is None
    item = parse_payload(b'{"file_name": "x.xml", "chain_slug": "RAMI_LEVY"}')
    assert (item.file_name, item.chain_slug) == ("x.xml", "RAMI_LEVY")
    assert parse_payload(b" y.xml\n").file_name == "y.xml"
    assert re.fullmatch(r"[0-9a-f]{64}", content_sha256(b"<a/>"))


def test_older_file_after_unchanged_newer_file_is_stale(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    src = fixture_file("RamiLevy", "PriceFull")
    assert process_file(src, "RAMI_LEVY", conn=conn).status == "done"
    total = scalar(conn, "SELECT count(*) FROM prices")
    # A newer file with identical prices writes no prices row ...
    same = rewrite(src, tmp_path, "PriceFull7290058140886-001-001-20261129-201017.gz")
    newer = process_file(same, "RAMI_LEVY", conn=conn)
    assert (newer.counts["prices_inserted"], newer.counts["stale"]) == (0, 0)

    # ... yet a file published between the two is still recognised as stale.
    def bump(root: etree._Element) -> None:
        set_child(first_items(root, 1)[0], "ItemPrice", "99.90")

    between = rewrite(src, tmp_path, "PriceFull7290058140886-001-001-20261129-101017.gz", bump)
    res = process_file(between, "RAMI_LEVY", conn=conn)
    assert res.counts["prices_inserted"] == 0
    assert res.counts["stale"] == res.counts["records"]
    assert scalar(conn, "SELECT count(*) FROM prices") == total


def test_older_promofull_after_newer_is_skipped(conn: psycopg.Connection, tmp_path: Path) -> None:
    assert process_file(fixture_file("RamiLevy", "PriceFull"), "RAMI_LEVY", conn=conn).status == (
        "done"
    )
    src = fixture_file("RamiLevy", "PromoFull")
    newer = process_file(src, "RAMI_LEVY", conn=conn)
    assert newer.status == "done"
    promos = scalar(conn, "SELECT count(*) FROM promotions")

    def drop_one(root: etree._Element) -> None:
        promo = next(
            e for e in root.iter() if isinstance(e.tag, str) and local_name(e) == "promotion"
        )
        promo.getparent().remove(promo)

    older = rewrite(src, tmp_path, "PromoFull7290058140886-001-001-20261128-001129.gz", drop_one)
    res = process_file(older, "RAMI_LEVY", conn=conn)
    assert res.status == "skipped"
    assert "newer promotion file" in (res.reason or "")
    assert scalar(conn, "SELECT count(*) FROM promotions") == promos
    assert (
        scalar(
            conn,
            "SELECT status FROM ingested_files WHERE file_name = %s",
            (canonical_file_name(older.name),),
        )
        == "skipped"
    )


def test_worker_requeues_batch_when_connection_drops_mid_batch(
    conn: psycopg.Connection, tmp_path: Path, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scraper.runner.worker import QUEUE_KEY, Worker, WorkerConfig

    archive = tmp_path / "raw"
    names = [
        _archive(archive, "RAMI_LEVY", fixture_file("RamiLevy", prefix))
        for prefix in ("Stores", "PriceFull")
    ]
    for name in names:
        conn.execute(
            "INSERT INTO ingested_files (file_name, chain_slug, status) VALUES (%s, %s, 'queued')",
            (name, "RAMI_LEVY"),
        )
    conn.commit()
    redis_client = fakeredis.FakeRedis()
    redis_client.rpush(QUEUE_KEY, *names)

    original = Loader.load_prices

    def lose_connection(self: Loader, *args: object, **kwargs: object) -> object:
        self.conn.close()
        raise psycopg.OperationalError("server closed the connection unexpectedly")

    monkeypatch.setattr(Loader, "load_prices", lose_connection)
    worker_conn = connect(db_url)
    config = WorkerConfig(database_url=db_url, raw_archive_dir=archive, block_timeout=1)
    worker = Worker(config, redis_client=redis_client, conn=worker_conn)
    with pytest.raises(psycopg.OperationalError):
        worker.run(once=True)
    assert [v.decode() for v in redis_client.lrange(QUEUE_KEY, 0, -1)] == names

    monkeypatch.setattr(Loader, "load_prices", original)
    worker.run(once=True)
    worker.close()
    statuses = dict(conn.execute("SELECT file_name, status FROM ingested_files").fetchall())
    conn.commit()
    assert statuses == {names[0]: "done", names[1]: "done"}
    assert scalar(conn, "SELECT count(*) FROM prices") > 0


# --------------------------------------------------------------------------------------
# Store identity from the file name (Yayno Bitan / Carrefour)
# --------------------------------------------------------------------------------------


def set_header(root: etree._Element, name: str, value: str) -> None:
    for child in root:
        if isinstance(child.tag, str) and local_name(child) == name.lower():
            child.text = value
            return
    raise KeyError(name)


def test_price_and_promo_files_load_under_the_file_name_store(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    """Carrefour publishes PriceFull files for store 426 whose header says StoreID 232
    (the Stores file lists 426 as "... (2320)"); the rows belong to store 426."""
    yayno = "YaynotBitanAndCarrefour"
    assert process_file(fixture_file(yayno, "Stores"), conn=conn).status == "done"
    stores_before = scalar(conn, "SELECT count(*) FROM stores")

    price = rewrite(
        fixture_file(yayno, "PriceFull"),
        tmp_path,
        "PriceFull7290055700007-001-426-20261129-130547.gz",
        lambda root: set_header(root, "StoreID", "232"),
    )
    res = process_file(price, conn=conn)
    assert res.status == "done", res.reason
    assert res.store_code == "426"
    assert res.counts["store_created"] is False
    assert scalar(conn, "SELECT count(*) FROM stores") == stores_before
    on_426 = """
        SELECT count(*) FROM prices p JOIN stores s ON s.id = p.store_id
        WHERE s.store_code = %s
    """
    assert scalar(conn, on_426, ("426",)) == res.counts["records"]
    assert scalar(conn, "SELECT count(*) FROM stores WHERE store_code = '232'") == 0
    assert (
        scalar(
            conn,
            "SELECT store_code FROM ingested_files WHERE file_name = %s",
            (canonical_file_name(price.name),),
        )
        == "426"
    )

    promo = rewrite(
        fixture_file(yayno, "PromoFull"),
        tmp_path,
        "PromoFull7290055700007-001-426-20261129-130715.gz",
        lambda root: set_header(root, "StoreID", "232"),
    )
    res_promo = process_file(promo, conn=conn)
    assert res_promo.status == "done", res_promo.reason
    assert res_promo.store_code == "426"
    assert res_promo.counts["promotions_written"] > 0
    assert (
        scalar(
            conn,
            "SELECT count(DISTINCT s.store_code) FROM promotions p"
            " JOIN stores s ON s.id = p.store_id",
        )
        == 1
    )
    assert scalar(conn, "SELECT count(*) FROM stores") == stores_before


# --------------------------------------------------------------------------------------
# Product rows improve across chains (scraper.parsers.product_merge)
# --------------------------------------------------------------------------------------


def test_cut_name_takes_a_fuller_spelling_and_a_reload_writes_nothing(
    conn: psycopg.Connection,
) -> None:
    loader = Loader(conn)
    ts = datetime(2026, 11, 29, 9, 0, tzinfo=ISRAEL_TZ)
    cut = "דוריטוס בטעם חמוץ חר"
    assert len(cut) == 20
    loader.load_prices(
        RAMI,
        "001",
        [
            price_rec("7290100850916", "3.90", name=cut),
            price_rec("555", "9.90", item_type=0, name="עגבניות שרי מגש 25 ג"),
        ],
        observed_at=ts,
        slug="RAMI_LEVY",
    )
    conn.commit()
    full = "דוריטוס חמוץ חריף 70 גרם"
    later = [
        price_rec("7290100850916", "3.90", name=full),
        price_rec("555", "9.90", item_type=0, name="עגבניות שרי מגש 250 גרם ארוז"),
    ]
    res = loader.load_prices(RAMI, "001", later, observed_at=ts + timedelta(hours=1))
    conn.commit()
    names = dict(conn.execute("SELECT barcode, name_he FROM products").fetchall())
    conn.commit()
    assert names["7290100850916"] == full
    # An internal code keeps its first name: stores of one chain may reuse a code.
    assert names[f"int:{RAMI}:555"] == "עגבניות שרי מגש 25 ג"
    assert res.products_written == 1

    # The cut spelling arriving again does not undo it, and nothing is rewritten.
    again = loader.load_prices(
        RAMI,
        "001",
        [price_rec("7290100850916", "3.90", name=cut)],
        observed_at=ts + timedelta(hours=2),
    )
    conn.commit()
    assert again.products_written == 0
    assert scalar(conn, "SELECT name_he FROM products WHERE barcode = '7290100850916'") == full


def test_pack_size_that_contradicts_the_name_is_corrected(conn: psycopg.Connection) -> None:
    """Rami Levy publishes "סוכר חום שקית 1 ק"ג" as 1 ליטר (price_rec's unit)."""
    loader = Loader(conn)
    ts = datetime(2026, 11, 29, 9, 0, tzinfo=ISRAEL_TZ)
    loader.load_prices(
        RAMI,
        "001",
        [price_rec("7290019603221", "14.90", name='סוכר חום שקית 1 ק"ג')],
        observed_at=ts,
        slug="RAMI_LEVY",
    )
    conn.commit()
    row = conn.execute(
        "SELECT unit_qty, unit_type FROM products WHERE barcode = '7290019603221'"
    ).fetchone()
    conn.commit()
    assert row == (Decimal("1"), "קילוגרם")
    again = loader.load_prices(
        RAMI,
        "001",
        [price_rec("7290019603221", "14.90", name='סוכר חום שקית 1 ק"ג')],
        observed_at=ts + timedelta(hours=1),
    )
    conn.commit()
    assert again.products_written == 0


def test_fix_store_codes_tool_clears_rows_loaded_under_the_header_code(
    conn: psycopg.Connection,
) -> None:
    from scraper.parsers.load import finish_file, start_file
    from scraper.tools import fix_store_codes

    yayno = "7290055700007"
    loader = Loader(conn)
    ts = datetime(2026, 11, 29, 9, 0, tzinfo=ISRAEL_TZ)
    # The former behaviour: file 426 loaded under its header code 232 (a minimal row).
    loader.load_prices(
        yayno,
        "232",
        [price_rec("7290000000002", "4.50", store="232", chain=yayno)],
        observed_at=ts,
        slug="YAYNO_BITAN_AND_CARREFOUR",
    )
    name = "PriceFull7290055700007-001-426-20261129-090000.xml"
    start_file(
        conn,
        name,
        chain_slug="YAYNO_BITAN_AND_CARREFOUR",
        kind="pricefull",
        store_code="426",
        file_ts=ts,
        sha256="x" * 64,
    )
    finish_file(conn, name, status="done", store_code="232")
    conn.commit()

    assert fix_store_codes.main([]) == 0  # dry run writes nothing
    assert scalar(conn, "SELECT count(*) FROM stores WHERE store_code = '232'") == 1
    assert fix_store_codes.main(["--apply"]) == 0
    assert scalar(conn, "SELECT count(*) FROM stores WHERE store_code = '232'") == 0
    assert scalar(conn, "SELECT count(*) FROM prices") == 0
    row = conn.execute(
        "SELECT store_code, sha256 FROM ingested_files WHERE file_name = %s", (name,)
    ).fetchone()
    conn.commit()
    assert row == ("426", None)
    assert fix_store_codes.find_mismatches(conn) == []
    conn.commit()


def test_other_chains_spellings_land_in_alt_names_and_settle(conn: psycopg.Connection) -> None:
    shufersal = "7290027600007"
    loader = Loader(conn)
    ts = datetime(2026, 11, 29, 9, 0, tzinfo=ISRAEL_TZ)
    loader.load_prices(
        RAMI,
        "001",
        [price_rec("8712400802499", "59.90", name="תרכובת מזון לתינוקות")],
        observed_at=ts,
        slug="RAMI_LEVY",
    )
    conn.commit()
    loader.load_prices(
        shufersal,
        "001",
        [price_rec("8712400802499", "62.90", name="תנובה נוטרילון שלב 1 800 גרם", chain=shufersal)],
        observed_at=ts,
        slug="SHUFERSAL",
    )
    conn.commit()
    row = conn.execute(
        "SELECT name_he, alt_names FROM products WHERE barcode = '8712400802499'"
    ).fetchone()
    conn.commit()
    assert row == ("תרכובת מזון לתינוקות", "תנובה נוטרילון שלב 1 800 גרם")
    again = loader.load_prices(
        shufersal,
        "001",
        [price_rec("8712400802499", "62.90", name="תנובה נוטרילון שלב 1 800 גרם", chain=shufersal)],
        observed_at=ts + timedelta(hours=1),
    )
    conn.commit()
    assert again.products_written == 0


def test_rekey_chain_plu_tool_splits_a_shared_code_per_chain(conn: psycopg.Connection) -> None:
    from scraper.parsers.common import product_key
    from scraper.tools import rekey_chain_plu

    shufersal = "7290027600007"
    loader = Loader(conn)
    ts = datetime(2026, 11, 29, 9, 0, tzinfo=ISRAEL_TZ)
    # Rows loaded before product_key knew the block: one shared row for two products.
    loader.load_prices(
        RAMI,
        "001",
        [price_rec("7290000000138", "4.90", name="בטטה")],
        observed_at=ts,
        slug="RAMI_LEVY",
    )
    conn.commit()
    loader.load_prices(
        shufersal,
        "001",
        [price_rec("7290000000138", "2.90", name="כרוב לבן", chain=shufersal)],
        observed_at=ts,
        slug="SHUFERSAL",
    )
    conn.commit()
    refresh_views(conn)
    loader.load_promos(RAMI, "001", [promo_rec("P1", ("7290000000138",))], full=True)
    conn.commit()
    assert scalar(conn, "SELECT name_he FROM products WHERE barcode = '7290000000138'") == "בטטה"

    assert rekey_chain_plu.main([]) == 0  # dry run writes nothing
    assert scalar(conn, "SELECT count(*) FROM prices WHERE barcode = '7290000000138'") == 2
    assert rekey_chain_plu.main(["--apply"]) == 0
    rami_key = product_key(1, "7290000000138", RAMI)
    shufersal_key = product_key(1, "7290000000138", shufersal)
    assert scalar(conn, "SELECT count(*) FROM products WHERE barcode = '7290000000138'") == 0
    prices = dict(conn.execute("SELECT barcode, price FROM current_prices").fetchall())
    conn.commit()
    assert prices == {rami_key: Decimal("4.90"), shufersal_key: Decimal("2.90")}
    assert scalar(conn, "SELECT barcode FROM promotion_items") == rami_key
    # Placeholders: the chain's next file fills them whole.
    assert (
        scalar(conn, "SELECT count(*) FROM products WHERE name_he IS NULL AND item_type = 0") == 2
    )
    newer = PriceRec(
        **{
            **{
                f: getattr(price_rec("7290000000138", "2.90", chain=shufersal), f)
                for f in PriceRec.__dataclass_fields__
            },
            "barcode": shufersal_key,
            "item_type": 0,
            "name": "כרוב לבן",
            "is_weighted": True,
        }
    )
    loader.load_prices(shufersal, "001", [newer], observed_at=ts + timedelta(hours=1))
    conn.commit()
    row = conn.execute(
        "SELECT name_he, is_weighted, chain_id IS NOT NULL FROM products WHERE barcode = %s",
        (shufersal_key,),
    ).fetchone()
    conn.commit()
    assert row == ("כרוב לבן", True, True)
    assert rekey_chain_plu.main(["--apply"]) == 0  # nothing left to move
