"""SQLAlchemy 2 engine and sessions (psycopg 3 driver).

``DATABASE_URL`` may be written as ``postgresql://...`` (the libpq form). It is normalised to
``postgresql+psycopg://`` so SQLAlchemy never falls back to psycopg2.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

_LIBPQ_DRIVERS = ("postgres", "postgresql", "postgresql+psycopg2")


def normalize_database_url(url: str | URL) -> URL:
    """Force the psycopg 3 driver for any PostgreSQL URL."""
    parsed = make_url(url) if isinstance(url, str) else url
    if parsed.drivername in _LIBPQ_DRIVERS:
        parsed = parsed.set(drivername="postgresql+psycopg")
    return parsed


SERVER_PREPARE_THRESHOLD: int | None = None
"""psycopg ``prepare_threshold``: None never prepares statements server-side.

psycopg 3 prepares a statement after 5 executions, and PostgreSQL may then switch to a
generic plan that ignores the actual ``ANY(:ids)`` / ``ANY(:codes)`` arrays. For the offer
queries (app.services.offers) the generic plan nest-loops through every promotion item of
the barcode: measured 0.15 s -> 0.45-1.7 s on a 850-store database. Planning each statement
with its real parameters costs a few milliseconds.
"""


def make_engine(url: str | URL | None = None, **kwargs: object) -> Engine:
    """Create an engine for ``url`` (defaults to ``settings.database_url``)."""
    options: dict[str, object] = {
        "pool_pre_ping": True,
        "pool_size": 5,
        "max_overflow": 10,
        "pool_recycle": 1800,
        "connect_args": {"prepare_threshold": SERVER_PREPARE_THRESHOLD},
    }
    options.update(kwargs)
    return create_engine(
        normalize_database_url(url or settings.database_url), **options
    )


engine: Engine = make_engine()

SessionLocal: sessionmaker[Session] = sessionmaker(
    bind=engine, autoflush=False, expire_on_commit=False
)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, rolled back if the handler raises.

    Handlers commit explicitly (``session.commit()``); anything left uncommitted is rolled
    back when the session closes.
    """
    session = SessionLocal()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
