"""GET /v1/stores -- stores inside the location filter, nearest first.

Also exports the ``Store`` column set and row mapper reused by product detail.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import CTE, Select, select
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter, Pagination, location_filter, pagination
from app.core.db import get_session
from app.models import Chain as ChainModel
from app.models import Store as StoreModel
from app.schemas.catalog import Store
from app.services.geo import geog_lat, geog_lon, in_range_stores

router = APIRouter()


def store_columns(in_range: CTE) -> tuple[Any, ...]:
    """Columns of a ``Store`` JSON object; the query must join ``chains`` and ``in_range``.

    Labels are prefixed ``store_`` so they can sit next to price columns in one row.
    """
    return (
        StoreModel.id.label("store_id"),
        StoreModel.chain_id.label("store_chain_id"),
        ChainModel.name_he.label("store_chain_name"),
        StoreModel.store_code.label("store_store_code"),
        StoreModel.name.label("store_name"),
        StoreModel.city.label("store_city"),
        StoreModel.address.label("store_address"),
        StoreModel.channel.label("store_channel"),
        geog_lat(StoreModel.geom).label("store_lat"),
        geog_lon(StoreModel.geom).label("store_lon"),
        in_range.c.distance_km.label("store_distance_km"),
    )


def store_from_row(row: Any) -> Store:
    """Build a ``Store`` from a row selected with :func:`store_columns`."""
    return Store(
        id=row.store_id,
        chain_id=row.store_chain_id,
        chain_name=row.store_chain_name,
        store_code=row.store_store_code,
        name=row.store_name,
        city=row.store_city,
        address=row.store_address,
        channel=row.store_channel,
        lat=row.store_lat,
        lon=row.store_lon,
        distance_km=row.store_distance_km,
    )


def store_order(in_range: CTE) -> tuple[Any, ...]:
    """Nearest first; online and distance-less stores last, then chain, name, id."""
    return (
        in_range.c.distance_km.asc().nulls_last(),
        ChainModel.name_he.asc().nulls_last(),
        StoreModel.name.asc().nulls_last(),
        StoreModel.id.asc(),
    )


def stores_select(loc: LocationFilter) -> Select:
    in_range = in_range_stores(loc)
    return (
        select(*store_columns(in_range))
        .select_from(in_range)
        .join(StoreModel, StoreModel.id == in_range.c.store_id)
        .join(ChainModel, ChainModel.id == StoreModel.chain_id)
        .order_by(*store_order(in_range))
    )


@router.get("/stores", response_model=list[Store])
def list_stores(
    session: Annotated[Session, Depends(get_session)],
    loc: Annotated[LocationFilter, Depends(location_filter)],
    page: Annotated[Pagination, Depends(pagination)],
) -> list[Store]:
    stmt = stores_select(loc).limit(page.limit).offset(page.offset)
    return [store_from_row(row) for row in session.execute(stmt)]
