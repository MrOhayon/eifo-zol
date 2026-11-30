"""Anonymous device registration: ``POST /v1/auth/device``."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.auth import TokenError, issue_token
from app.core.config import settings
from app.core.db import get_session
from app.models import User
from app.schemas.auth import DeviceAuthRequest, DeviceAuthResponse
from app.schemas.location import MAX_RADIUS_KM

logger = logging.getLogger(__name__)

router = APIRouter()


def _default_radius() -> int:
    return max(1, min(int(MAX_RADIUS_KM), round(settings.default_radius_km)))


@router.post(
    "/auth/device",
    response_model=DeviceAuthResponse,
    summary="Register a device (creates the user on first call) and get a token",
)
def register_device(
    body: DeviceAuthRequest,
    session: Annotated[Session, Depends(get_session)],
) -> DeviceAuthResponse:
    if not settings.jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="device auth is not configured",
        )
    device_id = body.device_id
    # ON CONFLICT DO NOTHING keeps two concurrent first launches from racing into a
    # unique violation; the loser reads the row the winner inserted.
    user_id = session.execute(
        insert(User)
        .values(device_id=device_id, radius_km=_default_radius())
        .on_conflict_do_nothing(index_elements=[User.device_id])
        .returning(User.id)
    ).scalar_one_or_none()
    if user_id is None:
        user_id = session.execute(
            select(User.id).where(User.device_id == device_id)
        ).scalar_one()
    session.commit()
    try:
        token = issue_token(user_id)
    except TokenError as exc:
        logger.error("cannot issue device token: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="device auth is not configured",
        ) from exc
    return DeviceAuthResponse(token=token, user_id=user_id)
