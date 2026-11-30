from __future__ import annotations

from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.schemas.common import ALL_CHANNELS, APIModel, Channel, RequestModel
from app.schemas.location import MAX_RADIUS_KM, normalize_channels


class Me(APIModel):
    id: UUID
    home_city: str | None = None
    home_lat: float | None = None
    home_lon: float | None = None
    radius_km: int = 10
    club_chains: list[int] = Field(default_factory=list)
    channels: list[Channel] = Field(default_factory=lambda: list(ALL_CHANNELS))


class MeUpdate(RequestModel):
    """PATCH body. Only fields present in the request are changed (use ``model_fields_set``).

    Sending ``null`` for ``home_city`` or for both ``home_lat``/``home_lon`` clears them.
    """

    home_city: str | None = Field(default=None, max_length=100)
    home_lat: float | None = Field(default=None, ge=-90, le=90)
    home_lon: float | None = Field(default=None, ge=-180, le=180)
    radius_km: int | None = Field(default=None, ge=1, le=int(MAX_RADIUS_KM))
    club_chains: list[int] | None = None
    channels: list[Channel] | None = None

    @field_validator("channels", mode="before")
    @classmethod
    def _channels(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.split(",")
        if isinstance(value, (list, tuple)):
            return normalize_channels(list(value))
        return value

    @field_validator("club_chains")
    @classmethod
    def _club_chains(cls, value: list[int] | None) -> list[int] | None:
        return None if value is None else sorted(set(value))

    @field_validator("home_city")
    @classmethod
    def _city(cls, value: str | None) -> str | None:
        return value or None

    @model_validator(mode="after")
    def _check(self) -> MeUpdate:
        lat_set = "home_lat" in self.model_fields_set
        lon_set = "home_lon" in self.model_fields_set
        if lat_set != lon_set or (self.home_lat is None) != (self.home_lon is None):
            raise ValueError("home_lat and home_lon must be given together")
        for name in ("radius_km", "club_chains", "channels"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self
