"""Price history (``GET /v1/products/{barcode}/history``) and the yearly minimum.

Series: one per chain, one point per Israel-local calendar day, the lowest price any of the
chain's stores charged during that day. ``prices`` holds a row only when a price changes,
so each store's price is carried forward from its last row, including the last row before
the window start (a price set 200 days ago still counts every day since). On a day with a
change, both the carried price (valid until the change) and every price observed that day
count toward the day's minimum.

Days are bucketed in ``Asia/Jerusalem`` by PostgreSQL, so no tz database is needed in Python.
History is not location-filtered: it describes the chain, not the user's neighbourhood.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Chain, Store
from app.models import YearlyMin as YearlyMinView
from app.schemas.products import (
    HistoryPoint,
    HistoryResponse,
    HistorySeries,
    YearlyMin,
)

LOCAL_TZ = "Asia/Jerusalem"
DEFAULT_DAYS = 365
# prune_prices keeps 13 months plus the price in force before them; asking for more adds nothing.
MAX_DAYS = 400

_TODAY_SQL = text("SELECT (now() AT TIME ZONE :tz)::date")

# Stores that have (had) a price for the barcode. Chunks older than 30 days are compressed
# with segmentby (store_id, barcode); their index leads with store_id, so filtering on
# barcode alone decompresses every segment of the chunk (seconds), while
# ``store_id = ANY(...) AND barcode = ...`` is an index lookup.
_SELLERS_SQL = text("SELECT store_id FROM current_prices WHERE barcode = :barcode")

# Rows inside the window plus, per store, the last row before it (carry-in). The carry-in
# rows are tagged so they are applied before the first day without counting as a change.
_HISTORY_SQL = text(
    """
    WITH bounds AS (
        SELECT (CAST(:start_day AS timestamp) AT TIME ZONE :tz) AS start_ts
    ),
    in_window AS (
        SELECT p.store_id, p.price, p.observed_at,
               (p.observed_at AT TIME ZONE :tz)::date AS day, false AS carried
        FROM prices p, bounds b
        WHERE p.barcode = :barcode AND p.store_id = ANY(:store_ids)
          AND p.observed_at >= b.start_ts
    ),
    carried AS (
        SELECT DISTINCT ON (p.store_id)
               p.store_id, p.price, p.observed_at,
               CAST(:start_day AS date) AS day, true AS carried
        FROM prices p, bounds b
        WHERE p.barcode = :barcode AND p.store_id = ANY(:store_ids)
          AND p.observed_at < b.start_ts
        ORDER BY p.store_id, p.observed_at DESC
    ),
    events AS (
        SELECT * FROM in_window
        UNION ALL
        SELECT * FROM carried
    )
    SELECT e.store_id, s.chain_id, c.name_he AS chain_name,
           e.day, e.price, e.observed_at, e.carried
    FROM events e
    JOIN stores s ON s.id = e.store_id
    JOIN chains c ON c.id = s.chain_id
    ORDER BY s.chain_id, e.observed_at, e.store_id
    """
)


@dataclass(slots=True)
class _ChainEvents:
    chain_name: str | None
    carried: dict[int, Decimal] = field(default_factory=dict)
    # day -> [(store_id, price)] in observation order
    by_day: dict[date, list[tuple[int, Decimal]]] = field(
        default_factory=lambda: defaultdict(list)
    )


def local_today(session: Session) -> date:
    return session.execute(_TODAY_SQL, {"tz": LOCAL_TZ}).scalar_one()


def daily_minimums(
    carried: dict[int, Decimal],
    by_day: dict[date, list[tuple[int, Decimal]]],
    start: date,
    end: date,
) -> list[tuple[date, Decimal]]:
    """Daily min over stores with carry-forward, from ``start`` to ``end`` inclusive.

    ``carried`` is each store's price entering ``start``; ``by_day`` lists the price changes
    per day in order. Days before the first known price are omitted.
    """
    current: dict[int, Decimal] = dict(carried)
    points: list[tuple[date, Decimal]] = []
    day = start
    one = timedelta(days=1)
    while day <= end:
        changes = by_day.get(day, ())
        candidates: list[Decimal] = list(current.values())
        candidates.extend(price for _, price in changes)
        if candidates:
            points.append((day, min(candidates)))
        for store_id, price in changes:
            current[store_id] = price
        day += one
    return points


def price_history(
    session: Session, barcode: str, days: int = DEFAULT_DAYS
) -> HistoryResponse:
    """History of ``barcode`` over the last ``days`` local days (today included)."""
    today = local_today(session)
    start = today - timedelta(days=days - 1)
    store_ids = list(session.execute(_SELLERS_SQL, {"barcode": barcode}).scalars())
    rows = (
        session.execute(
            _HISTORY_SQL,
            {
                "barcode": barcode,
                "store_ids": store_ids,
                "start_day": start,
                "tz": LOCAL_TZ,
            },
        ).all()
        if store_ids
        else []
    )

    chains: dict[int, _ChainEvents] = {}
    for row in rows:
        events = chains.get(row.chain_id)
        if events is None:
            events = chains[row.chain_id] = _ChainEvents(chain_name=row.chain_name)
        price = Decimal(row.price)
        if row.carried:
            events.carried[row.store_id] = price
        else:
            events.by_day[row.day].append((row.store_id, price))

    series: list[HistorySeries] = []
    for chain_id, events in chains.items():
        points = daily_minimums(events.carried, events.by_day, start, today)
        if not points:
            continue
        series.append(
            HistorySeries(
                chain_id=chain_id,
                chain_name=events.chain_name,
                points=[HistoryPoint(date=d, min_price=p) for d, p in points],
            )
        )
    series.sort(key=lambda s: (s.chain_name or "", s.chain_id))
    return HistoryResponse(
        barcode=barcode, series=series, yearly_min=yearly_min(session, barcode)
    )


def yearly_min(session: Session, barcode: str) -> YearlyMin | None:
    """The cheapest price of ``barcode`` in the last year (``yearly_min`` view), any store."""
    row = session.execute(
        select(
            YearlyMinView.min_price,
            YearlyMinView.observed_at,
            Store.name.label("store_name"),
            Chain.name_he.label("chain_name"),
        )
        .join(Store, Store.id == YearlyMinView.store_id)
        .join(Chain, Chain.id == Store.chain_id)
        .where(YearlyMinView.barcode == barcode)
    ).first()
    if row is None:
        return None
    observed_at: datetime = row.observed_at
    return YearlyMin(
        price=Decimal(row.min_price),
        chain_name=row.chain_name,
        store_name=row.store_name,
        observed_at=observed_at,
    )
