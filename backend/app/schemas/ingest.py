from __future__ import annotations

from typing import Literal

from app.schemas.common import APIModel


class IngestResponse(APIModel):
    file_name: str
    status: Literal["queued", "skipped"]
