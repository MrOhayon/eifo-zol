"""Declarative base shared by every model.

The naming convention reproduces PostgreSQL's default constraint names, which is also how
alembic/versions/0001_initial.py names them, so metadata and database compare cleanly.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from geoalchemy2 import Geography
from sqlalchemy import DateTime, MetaData, Numeric
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "pk": "%(table_name)s_pkey",
    "uq": "%(table_name)s_%(column_0_N_name)s_key",
    "fk": "%(table_name)s_%(column_0_name)s_fkey",
    "ck": "%(table_name)s_%(constraint_name)s_check",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}


def point() -> Geography:
    """``geography(POINT, 4326)``. Spatial indexes are declared explicitly on each table."""
    return Geography(geometry_type="POINT", srid=4326, spatial_index=False)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        Decimal: Numeric(),
    }


class ViewBase(DeclarativeBase):
    """Base for the materialized views (current_prices, yearly_min).

    Separate metadata: ``Base.metadata.create_all`` and Alembic autogenerate never treat the
    views as tables. The mapped classes are read-only by convention; the parser refreshes the
    views with ``REFRESH MATERIALIZED VIEW CONCURRENTLY``.
    """

    metadata = MetaData()
    type_annotation_map = Base.type_annotation_map
