"""Bookkeeping of every raw chain file received (scraper local sink or POST /v1/ingest/files)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, Index, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

INGEST_KINDS = ("stores", "price", "pricefull", "promo", "promofull")
INGEST_STATUSES = ("queued", "done", "failed", "skipped")


class IngestedFile(Base):
    __tablename__ = "ingested_files"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('stores', 'price', 'pricefull', 'promo', 'promofull')",
            name="kind",
        ),
        CheckConstraint(
            "status IN ('queued', 'done', 'failed', 'skipped')", name="status"
        ),
        Index("ix_ingested_files_status", "status"),
        Index("ix_ingested_files_processed_at", "processed_at"),
    )

    file_name: Mapped[str] = mapped_column(Text, primary_key=True)
    chain_slug: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str | None] = mapped_column(Text)
    store_code: Mapped[str | None] = mapped_column(Text)
    file_ts: Mapped[datetime | None]
    sha256: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))
    error: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    processed_at: Mapped[datetime | None]
