"""Shared FastAPI dependencies: location filter and pagination.

Location query params (all optional, docs/contracts.md section 5):
``lat`` + ``lon`` (WGS84, must be given together) or ``city`` (Hebrew name) -- lat/lon wins;
``radius_km`` (default from settings, max 50); ``channels`` = comma list of ``store,online``.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Query, status

from app.schemas.common import ALL_CHANNELS, Channel
from app.schemas.location import MAX_RADIUS_KM, LocationBody, normalize_channels

FALLBACK_RADIUS_KM = 10.0
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def default_radius_km() -> float:
    """Server default radius (``DEFAULT_RADIUS_KM``), read lazily from settings."""
    try:
        from app.core.config import settings
    except (ImportError, ValueError):  # core missing or settings invalid
        return FALLBACK_RADIUS_KM
    value = getattr(settings, "default_radius_km", None)
    if value is None:
        return FALLBACK_RADIUS_KM
    return min(float(value), MAX_RADIUS_KM)


@dataclass(frozen=True, slots=True)
class LocationFilter:
    lat: float | None = None
    lon: float | None = None
    city: str | None = None
    radius_km: float = FALLBACK_RADIUS_KM
    channels: tuple[Channel, ...] = ALL_CHANNELS
    club_chains: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        # lat/lon wins over city: drop the city so downstream code has one origin.
        if self.has_point and self.city is not None:
            object.__setattr__(self, "city", None)

    @property
    def has_point(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def has_location(self) -> bool:
        return self.has_point or self.city is not None

    @property
    def include_store(self) -> bool:
        return "store" in self.channels

    @property
    def include_online(self) -> bool:
        return "online" in self.channels

    @classmethod
    def from_body(cls, body: LocationBody) -> LocationFilter:
        """Build from a validated JSON body (basket, list basket)."""
        return cls(
            lat=body.lat,
            lon=body.lon,
            city=body.city,
            radius_km=body.radius_km
            if body.radius_km is not None
            else default_radius_km(),
            channels=tuple(body.channels),
            club_chains=tuple(body.club_chains),
        )


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=message
    )


def parse_channels(raw: str | None) -> tuple[Channel, ...]:
    """Parse ``channels=store,online``; None/absent means both."""
    if raw is None:
        return ALL_CHANNELS
    try:
        return tuple(normalize_channels(raw.split(",")))
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc


def parse_club_chains(raw: str | None) -> tuple[int, ...]:
    """Parse ``club_chains=1,3`` into sorted unique chain ids."""
    if raw is None or not raw.strip():
        return ()
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError as exc:
            raise _unprocessable(
                "club_chains must be a comma separated list of chain ids"
            ) from exc
    return tuple(sorted(ids))


def location_filter(
    lat: float | None = Query(None, ge=-90, le=90, description="Latitude (WGS84)"),
    lon: float | None = Query(None, ge=-180, le=180, description="Longitude (WGS84)"),
    city: str | None = Query(None, max_length=100, description="Hebrew city name"),
    radius_km: float | None = Query(
        None, gt=0, le=MAX_RADIUS_KM, description="Search radius"
    ),
    channels: str | None = Query(None, description="Comma list of store,online"),
    club_chains: str | None = Query(
        None, description="Comma list of chain ids with club membership"
    ),
) -> LocationFilter:
    """FastAPI dependency: ``loc: LocationFilter = Depends(location_filter)``."""
    if (lat is None) != (lon is None):
        raise _unprocessable("lat and lon must be given together")
    city_clean = city.strip() if city is not None else None
    return LocationFilter(
        lat=lat,
        lon=lon,
        city=city_clean or None,
        radius_km=radius_km if radius_km is not None else default_radius_km(),
        channels=parse_channels(channels),
        club_chains=parse_club_chains(club_chains),
    )


@dataclass(frozen=True, slots=True)
class Pagination:
    limit: int = DEFAULT_LIMIT
    offset: int = 0


def pagination(
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    offset: int = Query(0, ge=0),
) -> Pagination:
    """FastAPI dependency: ``page: Pagination = Depends(pagination)``."""
    return Pagination(limit=limit, offset=offset)
