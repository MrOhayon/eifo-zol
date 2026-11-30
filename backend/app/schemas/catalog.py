"""Chains, cities and stores."""

from __future__ import annotations

from pydantic import field_serializer

from app.schemas.common import APIModel, Channel


class Chain(APIModel):
    id: int
    slug: str | None = None
    chain_code: str | None = None
    name_he: str | None = None
    store_count: int = 0


class City(APIModel):
    code: int
    name_he: str
    lat: float | None = None
    lon: float | None = None
    store_count: int = 0


class Store(APIModel):
    id: int
    chain_id: int | None = None
    chain_name: str | None = None
    store_code: str | None = None
    name: str | None = None
    city: str | None = None
    address: str | None = None
    channel: Channel = "store"
    lat: float | None = None
    lon: float | None = None
    distance_km: float | None = None

    @field_serializer("distance_km")
    def _round_distance(self, value: float | None) -> float | None:
        return None if value is None else round(float(value), 2)
