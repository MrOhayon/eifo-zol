"""products.alt_names: the other chains' spellings of a product, for matching.

``products`` holds one name per barcode. Chains spell the same barcode differently, and
the stored spelling can lack words only another chain writes: Rami Levy names Nutrilon
stage 1 "תרכובת מזון לתינוקות" while Shufersal writes "נוטרילון שלב 1 800 גרם", so a
query for "נוטרילון שלב 1" never found it.

``alt_names`` keeps those spellings, separated by " | " (spaces around a non-word mark,
so a phrase written with whitespace between its words never spans two spellings). The
loader (``scraper.parsers.product_merge.merge_alt_names``) adds a spelling only when it
has a word the name and the stored spellings lack, shares a word with the name or the
manufacturer (or writes the stored pack size), and fits in 300 characters; the value
only grows. NULL for internal codes and for products with one spelling. The displayed
name stays ``name_he``.

The trigram GIN index serves ``LIKE '%word%'`` on the column, as ``products_name_trgm``
does for ``name_he``.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("alt_names", sa.Text(), nullable=True))
    op.execute(
        "CREATE INDEX products_alt_names_trgm ON products USING gin (alt_names gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS products_alt_names_trgm")
    op.drop_column("products", "alt_names")
