"""GET /v1/health -- liveness plus database check and the last processed ingest file."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.schemas.health import HealthResponse

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse, "description": "Database unreachable"}},
)
def health(
    response: Response, session: Annotated[Session, Depends(get_session)]
) -> HealthResponse:
    try:
        session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("health: database check failed: %s", exc)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="error", db=False, last_ingest_at=None)

    last_ingest_at: datetime | None
    try:
        last_ingest_at = session.execute(
            text("SELECT max(processed_at) FROM ingested_files")
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        # DB reachable but schema not migrated yet.
        logger.warning("health: reading ingested_files failed: %s", exc)
        session.rollback()
        last_ingest_at = None
    if last_ingest_at is not None and last_ingest_at.tzinfo is not None:
        last_ingest_at = last_ingest_at.astimezone(UTC)
    return HealthResponse(status="ok", db=True, last_ingest_at=last_ingest_at)
