"""prune_prices_before keeps the price in force and every row inside the window."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

NOW = datetime(2026, 11, 30, tzinfo=UTC)
CUTOFF = NOW - timedelta(days=395)


def _seed(session: Session) -> int:
    chain_id = session.execute(
        text(
            "INSERT INTO chains (chain_code, name_he, slug) "
            "VALUES ('7290000000999', 'רשת בדיקה', 'TEST_PRUNE') RETURNING id"
        )
    ).scalar_one()
    store_id = session.execute(
        text(
            "INSERT INTO stores (chain_id, store_code, name) "
            "VALUES (:c, '001', 'סניף בדיקה') RETURNING id"
        ),
        {"c": chain_id},
    ).scalar_one()
    for barcode in ("prune-stable", "prune-changed", "prune-recent"):
        session.execute(
            text(
                "INSERT INTO products (barcode, item_type, name_he) VALUES (:b, 1, :b)"
            ),
            {"b": barcode},
        )
    rows = [
        # Unchanged for 2 years: its only row is older than the cutoff and must stay.
        ("prune-stable", "10.00", NOW - timedelta(days=730)),
        # Two old rows and one inside the window: the oldest goes, the carry-in stays.
        ("prune-changed", "8.00", NOW - timedelta(days=700)),
        ("prune-changed", "9.00", NOW - timedelta(days=500)),
        ("prune-changed", "9.50", NOW - timedelta(days=30)),
        # Only rows inside the window: untouched.
        ("prune-recent", "5.00", NOW - timedelta(days=200)),
        ("prune-recent", "5.50", NOW - timedelta(days=10)),
    ]
    for barcode, price, at in rows:
        session.execute(
            text(
                "INSERT INTO prices (store_id, barcode, price, observed_at) "
                "VALUES (:s, :b, :p, :t)"
            ),
            {"s": store_id, "b": barcode, "p": Decimal(price), "t": at},
        )
    return store_id


def _prices(session: Session, store_id: int) -> dict[str, list[Decimal]]:
    out: dict[str, list[Decimal]] = {}
    for barcode, price in session.execute(
        text(
            "SELECT barcode, price FROM prices WHERE store_id = :s ORDER BY barcode, observed_at"
        ),
        {"s": store_id},
    ):
        out.setdefault(barcode, []).append(price)
    return out


def test_prune_keeps_price_in_force(db_session: Session) -> None:
    store_id = _seed(db_session)
    deleted = db_session.execute(
        text("SELECT prune_prices_before(:c)"), {"c": CUTOFF}
    ).scalar_one()
    assert deleted == 1
    assert _prices(db_session, store_id) == {
        "prune-changed": [Decimal("9.00"), Decimal("9.50")],
        "prune-recent": [Decimal("5.00"), Decimal("5.50")],
        "prune-stable": [Decimal("10.00")],
    }
    # Idempotent: a second run deletes nothing.
    again = db_session.execute(
        text("SELECT prune_prices_before(:c)"), {"c": CUTOFF}
    ).scalar_one()
    assert again == 0


def test_prune_job_procedure_runs(db_session: Session) -> None:
    store_id = _seed(db_session)
    db_session.execute(text('CALL prune_prices(0, \'{"keep": "13 months"}\'::jsonb)'))
    remaining = _prices(db_session, store_id)
    assert remaining["prune-stable"] == [Decimal("10.00")]
    assert len(remaining["prune-changed"]) == 2
