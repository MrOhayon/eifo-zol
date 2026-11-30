"""Store selection by location.

``in_range_stores(loc)`` returns a CTE with columns ``store_id`` and ``distance_km``
(double precision, NULL when there is no origin or for online stores). Join it to
``stores`` on ``stores.id = in_range.c.store_id``.

Rules (docs/contracts.md section 5):

* ``lat``/``lon`` given: physical stores with a geom within ``radius_km`` of the point,
  distance measured on the geography (metres / 1000).
* only ``city`` given: origin is ``cities.geom`` of the city with that ``name_he`` (or
  that ``city_aliases.alias``, e.g. "תל-אביב"). Stores
  within the radius of the centroid are included, plus every physical store whose
  ``stores.city`` equals the name or its canonical name (covers stores without a geom). Unknown city or a city
  without coordinates -> only the stores whose ``stores.city`` matches.
* no location at all: every physical store, ``distance_km`` NULL.
* ``online`` in channels: every ``channel='online'`` store, always, ``distance_km`` NULL.
* Physical stores without a geom are dropped when a point is given.

The query uses lightweight ``table()`` constructs bound to the contract table names so
it does not depend on the ORM models.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    CTE,
    ColumnElement,
    CompoundSelect,
    Float,
    Select,
    String,
    cast,
    column,
    false,
    func,
    literal,
    null,
    or_,
    select,
    table,
    union_all,
)

if TYPE_CHECKING:
    from app.api.deps import LocationFilter

stores_t = table(
    "stores",
    column("id"),
    column("chain_id"),
    column("channel", String),
    column("city", String),
    column("geom"),
)
cities_t = table(
    "cities",
    column("code"),
    column("name_he", String),
    column("geom"),
)
city_aliases_t = table(
    "city_aliases",
    column("alias", String),
    column("code"),
)


def _city_match(city: str) -> ColumnElement:
    """``cities`` row named ``city``, directly or through ``city_aliases``."""
    return or_(
        cities_t.c.name_he == city,
        cities_t.c.code.in_(
            select(city_aliases_t.c.code).where(city_aliases_t.c.alias == city)
        ),
    )


def city_name(city: str) -> ColumnElement:
    """Scalar subquery: the canonical ``cities.name_he`` for ``city`` (NULL if unknown)."""
    return (
        select(cities_t.c.name_he)
        .where(_city_match(city))
        .order_by((cities_t.c.name_he == city).desc())
        .limit(1)
        .scalar_subquery()
    )


def point_geography(lat: float, lon: float) -> ColumnElement:
    """``geography(ST_SetSRID(ST_MakePoint(lon, lat), 4326))`` -- note lon first."""
    return func.geography(
        func.ST_SetSRID(
            func.ST_MakePoint(literal(float(lon), Float), literal(float(lat), Float)),
            4326,
        )
    )


def city_geography(city: str) -> ColumnElement:
    """Scalar subquery: the centroid of the city named ``city`` (NULL if unknown).

    ``city`` may be the canonical ``name_he`` or any ``city_aliases.alias``.
    """
    return (
        select(cities_t.c.geom)
        .where(_city_match(city))
        .order_by((cities_t.c.name_he == city).desc())
        .limit(1)
        .scalar_subquery()
    )


def geog_lat(geom: ColumnElement) -> ColumnElement:
    """Latitude of a geography(POINT) column as double precision."""
    return func.ST_Y(func.geometry(geom))


def geog_lon(geom: ColumnElement) -> ColumnElement:
    """Longitude of a geography(POINT) column as double precision."""
    return func.ST_X(func.geometry(geom))


def _distance_km(origin: ColumnElement) -> ColumnElement:
    return cast(func.ST_Distance(stores_t.c.geom, origin) / 1000.0, Float)


def _physical_stores(loc: LocationFilter) -> Select:
    radius_m = float(loc.radius_km) * 1000.0
    base = stores_t.c.channel == "store"
    if loc.has_point:
        origin = point_geography(loc.lat, loc.lon)  # type: ignore[arg-type]
        return select(
            stores_t.c.id.label("store_id"), _distance_km(origin).label("distance_km")
        ).where(
            base,
            stores_t.c.geom.is_not(None),
            func.ST_DWithin(stores_t.c.geom, origin, radius_m),
        )
    if loc.city is not None:
        origin = city_geography(loc.city)
        within = func.coalesce(
            func.ST_DWithin(stores_t.c.geom, origin, radius_m), false()
        )
        return select(
            stores_t.c.id.label("store_id"), _distance_km(origin).label("distance_km")
        ).where(
            base,
            or_(
                within,
                stores_t.c.city == loc.city,
                stores_t.c.city == city_name(loc.city),
            ),
        )
    return select(
        stores_t.c.id.label("store_id"), cast(null(), Float).label("distance_km")
    ).where(base)


def _online_stores() -> Select:
    return select(
        stores_t.c.id.label("store_id"), cast(null(), Float).label("distance_km")
    ).where(stores_t.c.channel == "online")


def in_range_stores_select(loc: LocationFilter) -> Select | CompoundSelect:
    """SELECT store_id, distance_km for the stores matching ``loc``."""
    parts: list[Select] = []
    if loc.include_store:
        parts.append(_physical_stores(loc))
    if loc.include_online:
        parts.append(_online_stores())
    if not parts:
        # Not reachable through validated input (channels is never empty); keep it total.
        return select(
            stores_t.c.id.label("store_id"), cast(null(), Float).label("distance_km")
        ).where(false())
    if len(parts) == 1:
        return parts[0]
    return union_all(*parts)


def in_range_stores(loc: LocationFilter, name: str = "in_range_stores") -> CTE:
    """CTE (``store_id``, ``distance_km``) of stores inside the location filter."""
    return in_range_stores_select(loc).cte(name)
