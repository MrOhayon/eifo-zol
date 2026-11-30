"""yearly_min: count the price carried into the 1-year window.

``prices`` gets a row only when a price changes (``PRICE_HEARTBEAT_DAYS`` 0). The 0001 view
looked only at rows observed inside the last year, so a price unchanged for more than a year
had no row in the window: the "yearly minimum" could be above a current shelf price, or
NULL for a product that is on sale. ``app.services.history`` already carries the last row
before the window forward; the view now does the same.

Candidates per barcode:

* every row with ``observed_at > now() - 1 year``;
* per ``(store_id, barcode)``, the last row with ``observed_at <= now() - 1 year`` (the
  price in force when the window started).

The minimum is taken over both, cheapest first, then the most recent. For a carried row
``observed_at`` is the window start (``now() - 1 year`` at refresh time), not its original
observation time: the reported date is always inside the 12 months the chart shows, and it
means "this price was in force on that day". ``now()`` is the refresh transaction's time,
so both arms use the same cutoff.

The unique index on ``barcode`` is recreated so ``REFRESH ... CONCURRENTLY`` keeps working.

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

CARRY_IN_VIEW = """
CREATE MATERIALIZED VIEW yearly_min AS
    WITH carried AS (
        SELECT DISTINCT ON (store_id, barcode)
               store_id, barcode, price, now() - INTERVAL '1 year' AS observed_at
        FROM prices
        WHERE observed_at <= now() - INTERVAL '1 year'
        ORDER BY store_id, barcode, observed_at DESC
    ),
    candidates AS (
        SELECT store_id, barcode, price, observed_at
        FROM prices
        WHERE observed_at > now() - INTERVAL '1 year'
        UNION ALL
        SELECT store_id, barcode, price, observed_at
        FROM carried
    )
    SELECT DISTINCT ON (barcode) barcode, price AS min_price, store_id, observed_at
    FROM candidates
    ORDER BY barcode, price ASC, observed_at DESC;
CREATE UNIQUE INDEX yearly_min_pk ON yearly_min (barcode);
"""

WINDOW_ONLY_VIEW = """
CREATE MATERIALIZED VIEW yearly_min AS
    SELECT DISTINCT ON (barcode) barcode, price AS min_price, store_id, observed_at
    FROM prices
    WHERE observed_at > now() - INTERVAL '1 year'
    ORDER BY barcode, price ASC, observed_at DESC;
CREATE UNIQUE INDEX yearly_min_pk ON yearly_min (barcode);
"""


def upgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS yearly_min")
    op.execute(CARRY_IN_VIEW)


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS yearly_min")
    op.execute(WINDOW_ONLY_VIEW)
