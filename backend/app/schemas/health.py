from __future__ import annotations

from datetime import datetime
from typing import Literal

from app.schemas.common import APIModel


class HealthResponse(APIModel):
    status: Literal["ok", "error"]
    db: bool
    last_ingest_at: datetime | None = None
