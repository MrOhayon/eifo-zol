"""Seed cities from backend/app/data/cities.csv and add city_aliases.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import csv
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

DATA_DIR = Path(__file__).resolve().parents[2] / "app" / "data"
CITIES_CSV = DATA_DIR / "cities.csv"
ALIASES_CSV = DATA_DIR / "city_aliases.csv"


def _read_csv(path: Path) -> list[dict[str, str]]:
    # Explicit UTF-8: the Windows default code page would corrupt the Hebrew names.
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _city_rows() -> list[dict[str, object]]:
    rows = []
    for r in _read_csv(CITIES_CSV):
        rows.append(
            {
                "code": int(r["code"]),
                "name_he": r["name_he"],
                "name_en": r["name_en"] or None,
                "lat": float(r["lat"]) if r["lat"] else None,
                "lon": float(r["lon"]) if r["lon"] else None,
            }
        )
    return rows


def _alias_rows() -> list[dict[str, object]]:
    return [
        {"alias": r["alias"], "code": int(r["code"])} for r in _read_csv(ALIASES_CSV)
    ]


def upgrade() -> None:
    op.create_table(
        "city_aliases",
        sa.Column("alias", sa.Text(), primary_key=True),
        sa.Column(
            "code",
            sa.Integer(),
            sa.ForeignKey("cities.code", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index("ix_city_aliases_code", "city_aliases", ["code"])

    conn = op.get_bind()
    # CASTs give psycopg 3 a type for NULL coordinates; geom stays NULL when lat/lon are NULL.
    conn.execute(
        sa.text(
            """
            INSERT INTO cities (code, name_he, name_en, geom)
            VALUES (
                :code, :name_he, :name_en,
                CASE WHEN CAST(:lat AS double precision) IS NULL THEN NULL
                     ELSE ST_SetSRID(ST_MakePoint(CAST(:lon AS double precision),
                                                  CAST(:lat AS double precision)), 4326)::geography
                END
            )
            ON CONFLICT (code) DO UPDATE
               SET name_he = EXCLUDED.name_he,
                   name_en = EXCLUDED.name_en,
                   geom = EXCLUDED.geom
            """
        ),
        _city_rows(),
    )
    conn.execute(
        sa.text("INSERT INTO city_aliases (alias, code) VALUES (:alias, :code)"),
        _alias_rows(),
    )


def downgrade() -> None:
    op.drop_index("ix_city_aliases_code", table_name="city_aliases")
    op.drop_table("city_aliases")
    conn = op.get_bind()
    conn.execute(
        sa.text("UPDATE stores SET city_code = NULL WHERE city_code IS NOT NULL")
    )
    conn.execute(sa.text("DELETE FROM cities"))
