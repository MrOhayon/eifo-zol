"""Location filter as it arrives in JSON bodies (basket, list basket, me)."""

from __future__ import annotations

from pydantic import Field, field_validator, model_validator

from app.schemas.common import ALL_CHANNELS, Channel, RequestModel

MAX_RADIUS_KM = 50.0


def normalize_channels(values: list[str] | tuple[str, ...]) -> list[Channel]:
    """Validate a channel list: non-empty subset of store/online, de-duplicated, stable order."""
    cleaned = {str(v).strip().lower() for v in values if str(v).strip()}
    if not cleaned:
        raise ValueError("channels must contain at least one of: store, online")
    unknown = cleaned - set(ALL_CHANNELS)
    if unknown:
        raise ValueError(
            f"unknown channel(s): {', '.join(sorted(unknown))}; allowed: store, online"
        )
    return [c for c in ALL_CHANNELS if c in cleaned]


class LocationBody(RequestModel):
    """``lat``/``lon`` win over ``city``. ``radius_km`` None means the server default."""

    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    city: str | None = Field(default=None, max_length=100)
    radius_km: float | None = Field(default=None, gt=0, le=MAX_RADIUS_KM)
    channels: list[Channel] = Field(default_factory=lambda: list(ALL_CHANNELS))
    club_chains: list[int] = Field(default_factory=list)

    @field_validator("channels", mode="before")
    @classmethod
    def _channels(cls, value: object) -> object:
        if value is None:
            return list(ALL_CHANNELS)
        if isinstance(value, str):
            value = value.split(",")
        if isinstance(value, (list, tuple)):
            return normalize_channels(list(value))
        return value

    @field_validator("city")
    @classmethod
    def _city(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("club_chains")
    @classmethod
    def _club_chains(cls, value: list[int]) -> list[int]:
        return sorted(set(value))

    @model_validator(mode="after")
    def _lat_lon_pair(self) -> LocationBody:
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat and lon must be given together")
        return self
