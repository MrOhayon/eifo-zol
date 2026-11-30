from __future__ import annotations

from uuid import UUID

from pydantic import Field

from app.schemas.common import APIModel, RequestModel


class DeviceAuthRequest(RequestModel):
    device_id: str = Field(min_length=8, max_length=128)


class DeviceAuthResponse(APIModel):
    token: str
    user_id: UUID
