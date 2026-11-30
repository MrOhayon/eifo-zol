"""Shared pytest fixtures.

Integration tests need PostgreSQL with TimescaleDB, PostGIS and pg_trgm. The test database
URL comes from ``--db-url`` or ``TEST_DATABASE_URL`` (never from ``DATABASE_URL``). Without
one, or when the server is unreachable, every test that uses a database fixture is skipped.

At session start the test database is dropped and recreated, then ``alembic upgrade head``
runs against it. It is dropped again at the end unless ``--keep-test-db`` is given. As a
guard, the database name must contain ``test`` or start with ``eifozol_t`` and must differ
from the database named in ``DATABASE_URL``.

Fixtures:
  db_url         str, the test database URL (session)
  db_engine      Engine bound to the migrated test database (session)
  db_session     Session inside an outer transaction that is rolled back after each test.
                 ``session.commit()`` in code under test only releases a savepoint.
  client         fastapi TestClient whose ``get_session`` dependency yields ``db_session``
  device_user    (user_id, token) of a user created in ``db_session``
  auth_headers   {"Authorization": "Bearer <device token>"} for ``device_user``
  ingest_headers {"Authorization": "Bearer <INGEST_TOKEN>"}
Every test runs with ``JWT_SECRET=TEST_JWT_SECRET`` and ``INGEST_TOKEN=TEST_INGEST_TOKEN``.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import normalize_database_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"

TEST_JWT_SECRET = "test-jwt-secret-not-for-production"
TEST_INGEST_TOKEN = "test-ingest-token-not-for-production"

DB_FIXTURES = {
    "db_url",
    "db_engine",
    "db_session",
    "client",
    "device_user",
    "auth_headers",
}
_SAFE_DB_NAME = re.compile(r"^[A-Za-z0-9_]+$")
CONNECT_TIMEOUT_S = 5


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("eifozol")
    group.addoption(
        "--db-url",
        default=None,
        help="Test database URL (overrides TEST_DATABASE_URL). It is dropped and recreated.",
    )
    group.addoption(
        "--keep-test-db",
        action="store_true",
        default=False,
        help="Do not drop the test database after the session.",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    for item in items:
        if DB_FIXTURES.intersection(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.integration)


def _configured_test_url(config: pytest.Config) -> URL | None:
    raw = config.getoption("--db-url") or os.environ.get("TEST_DATABASE_URL")
    if not raw:
        raw = settings.test_database_url
    if not raw:
        return None
    return normalize_database_url(raw)


def _check_safe(url: URL) -> None:
    name = url.database or ""
    if not _SAFE_DB_NAME.match(name):
        raise pytest.UsageError(f"test database name {name!r} must be [A-Za-z0-9_]+")
    if "test" not in name.lower() and not name.startswith("eifozol_t"):
        raise pytest.UsageError(
            f"refusing to recreate {name!r}: a test database name must contain 'test' "
            "or start with 'eifozol_t'"
        )
    main = normalize_database_url(settings.database_url)
    if (main.host, main.port, main.database) == (url.host, url.port, url.database):
        raise pytest.UsageError(f"refusing to recreate the main database {name!r}")


def _recreate_database(url: URL) -> None:
    admin = create_engine(
        url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": CONNECT_TIMEOUT_S},
    )
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        admin.dispose()


def _drop_database(url: URL) -> None:
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
    finally:
        admin.dispose()


def run_migrations(url: str | URL, revision: str = "head") -> None:
    """``alembic upgrade <revision>`` against ``url``."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    rendered = normalize_database_url(url).render_as_string(hide_password=False)
    # configparser interpolation: a literal % (URL-encoded password) must be doubled.
    cfg.set_main_option("sqlalchemy.url", rendered.replace("%", "%%"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, revision)


@pytest.fixture(scope="session")
def db_url(pytestconfig: pytest.Config) -> Iterator[str]:
    url = _configured_test_url(pytestconfig)
    if url is None:
        pytest.skip("no test database: set TEST_DATABASE_URL or pass --db-url")
    _check_safe(url)
    try:
        _recreate_database(url)
    except OperationalError as exc:
        pytest.skip(f"test database server unreachable: {exc.orig or exc}")
    run_migrations(url)
    rendered = url.render_as_string(hide_password=False)
    yield rendered
    if not pytestconfig.getoption("--keep-test-db"):
        _drop_database(url)


@pytest.fixture(scope="session")
def db_engine(db_url: str) -> Iterator[Engine]:
    from app.core.db import SessionLocal
    from app.core.db import engine as app_engine

    engine = create_engine(db_url, pool_pre_ping=True)
    # Code that opens SessionLocal() directly (instead of get_session) must still hit the
    # test database, never the main one.
    SessionLocal.configure(bind=engine)
    try:
        yield engine
    finally:
        SessionLocal.configure(bind=app_engine)
        engine.dispose()


@pytest.fixture
def db_session(db_engine: Engine) -> Iterator[Session]:
    connection = db_engine.connect()
    outer = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        if outer.is_active:
            outer.rollback()
        connection.close()


@pytest.fixture(autouse=True)
def _test_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "jwt_secret", TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "ingest_token", TEST_INGEST_TOKEN)


@pytest.fixture
def client(db_session: Session) -> Iterator[object]:
    from fastapi.testclient import TestClient

    from app.core.db import get_session
    from app.main import app

    def _override() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_session] = _override
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_session, None)


@pytest.fixture
def device_user(db_session: Session) -> tuple[uuid.UUID, str]:
    from app.core.auth import issue_token
    from app.models import User

    user = User(device_id=f"test-device-{uuid.uuid4()}")
    db_session.add(user)
    db_session.flush()
    return user.id, issue_token(user.id)


@pytest.fixture
def auth_headers(device_user: tuple[uuid.UUID, str]) -> dict[str, str]:
    return {"Authorization": f"Bearer {device_user[1]}"}


@pytest.fixture
def ingest_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TEST_INGEST_TOKEN}"}
