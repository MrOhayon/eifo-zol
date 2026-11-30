"""Promotion max_qty, 4-decimal per-unit promo price, covering index on current_prices.

* ``promotions.max_qty``: the published MaxQty cap (Rami Levy, Victory, Shufersal).
  ``app.services.pricing`` enforces it when present.
* ``promotions.discounted_price`` NUMERIC(10,2) -> NUMERIC(12,4): the column holds the
  per-unit price (``PromoRec.discounted_price_per_unit``); "4 for 15.90" is 3.9750 per
  unit, which 2 decimals would round to 3.98 (15.92 for the bundle).
* ``current_prices``: ``(barcode) INCLUDE (store_id, price)`` replaces the plain barcode
  index, so the search aggregates and the basket ``barcode IN (...)`` lookup are
  index-only scans.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE promotions ADD COLUMN max_qty NUMERIC")
    op.execute(
        "ALTER TABLE promotions ALTER COLUMN discounted_price TYPE NUMERIC(12, 4)"
    )
    op.execute("DROP INDEX IF EXISTS ix_current_prices_barcode")
    op.execute(
        "CREATE INDEX ix_current_prices_barcode_cover"
        " ON current_prices (barcode) INCLUDE (store_id, price)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_current_prices_barcode_cover")
    op.execute("CREATE INDEX ix_current_prices_barcode ON current_prices (barcode)")
    op.execute(
        "ALTER TABLE promotions ALTER COLUMN discounted_price TYPE NUMERIC(10, 2)"
    )
    op.execute("ALTER TABLE promotions DROP COLUMN max_qty")
