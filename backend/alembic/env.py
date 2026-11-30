"""Alembic environment for the eifo-zol backend.

URL precedence (first non-empty wins):
  1. ``sqlalchemy.url`` set on the Config by the caller (tests set it programmatically)
  2. ``alembic -x db_url=...``
  3. ``DATABASE_URL`` via app.core.config.settings
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import Engine, create_engine, pool

from app.core.config import settings
from app.core.db import normalize_database_url
from app.models import MATERIALIZED_VIEWS, Base

config = context.config

if config.config_file_name is not None and config.attributes.get(
    "configure_logger", True
):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

# Objects owned by extensions or by TimescaleDB internals, never by our migrations.
EXTENSION_SCHEMAS = {
    "_timescaledb_cache",
    "_timescaledb_catalog",
    "_timescaledb_config",
    "_timescaledb_debug",
    "_timescaledb_functions",
    "_timescaledb_internal",
    "timescaledb_experimental",
    "timescaledb_information",
    "tiger",
    "tiger_data",
    "topology",
}
EXTENSION_TABLES = {"spatial_ref_sys", "layer", "topology"}


def include_name(name: str | None, type_: str, parent_names: dict) -> bool:
    if type_ == "schema":
        return name not in EXTENSION_SCHEMAS
    return True


def include_object(
    obj, name: str | None, type_: str, reflected: bool, compare_to
) -> bool:
    if type_ == "table" and (name in EXTENSION_TABLES or name in MATERIALIZED_VIEWS):
        return False
    return True


def database_url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    if not url:
        url = context.get_x_argument(as_dictionary=True).get("db_url")
    if not url:
        url = settings.database_url
    return normalize_database_url(url).render_as_string(hide_password=False)


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_name=include_name,
        include_object=include_object,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _run_with_connection(connection)
        return
    engine: Engine = create_engine(database_url(), poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            _run_with_connection(conn)
    finally:
        engine.dispose()


def _run_with_connection(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_name=include_name,
        include_object=include_object,
        compare_type=True,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
