"""prices: replace blanket retention with a prune that keeps the price in force.

``prices`` gets a row only when a price changes (locked decision). The 0001 retention policy
dropped every chunk older than 13 months, so a price that had not changed for 13 months lost
its only row: the product vanished from ``current_prices`` and from search, and the yearly
chart lost its carry-in value.

The new daily job deletes a row older than the cutoff only when the same ``(store_id,
barcode)`` has a NEWER row that is also older than the cutoff. Per pair it therefore keeps
every row inside the window plus the last row before the window (the price in force when the
window starts, which is also the current price when nothing changed since). History beyond
12 months is still removed; no extra rows are ever inserted.

``prune_prices_before(cutoff)`` does the work and returns the number of deleted rows (tests
call it directly). ``prune_prices`` is the TimescaleDB job procedure; its config key
``keep`` is the window (default 13 months: 12 shown plus a margin). TimescaleDB allows
DELETE on compressed chunks, so compression after 30 days keeps working.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

PRUNE_FUNCTION = """
CREATE OR REPLACE FUNCTION prune_prices_before(cutoff TIMESTAMPTZ) RETURNS BIGINT
LANGUAGE plpgsql AS $$
DECLARE
    deleted BIGINT;
BEGIN
    DELETE FROM prices p
    WHERE p.observed_at < cutoff
      AND EXISTS (
          SELECT 1 FROM prices q
          WHERE q.store_id = p.store_id
            AND q.barcode = p.barcode
            AND q.observed_at > p.observed_at
            AND q.observed_at < cutoff
      );
    GET DIAGNOSTICS deleted = ROW_COUNT;
    RETURN deleted;
END
$$;
"""

PRUNE_PROCEDURE = """
CREATE OR REPLACE PROCEDURE prune_prices(job_id INT, config JSONB)
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM prune_prices_before(
        now() - COALESCE((config->>'keep')::INTERVAL, INTERVAL '13 months')
    );
END
$$;
"""


def upgrade() -> None:
    op.execute("SELECT remove_retention_policy('prices', if_exists => true)")
    op.execute(PRUNE_FUNCTION)
    op.execute(PRUNE_PROCEDURE)
    op.execute(
        "SELECT add_job('prune_prices', INTERVAL '1 day', "
        'config => \'{"keep": "13 months"}\'::jsonb)'
    )


def downgrade() -> None:
    op.execute(
        "SELECT delete_job(job_id) FROM timescaledb_information.jobs "
        "WHERE proc_name = 'prune_prices'"
    )
    op.execute("DROP PROCEDURE IF EXISTS prune_prices(INT, JSONB)")
    op.execute("DROP FUNCTION IF EXISTS prune_prices_before(TIMESTAMPTZ)")
    op.execute(
        "SELECT add_retention_policy('prices', INTERVAL '13 months', if_not_exists => true)"
    )
