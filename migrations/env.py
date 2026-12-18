"""Alembic environment.

The database URL is resolved in this order: ``-x db_url=...``, the Alembic
config attributes (used by ``datapulse db upgrade``), ``DATAPULSE_ADMIN_URL``,
``DATAPULSE_IMPORTER_URL``, then ``sqlalchemy.url`` from ``alembic.ini``.
"""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from datapulse.models import Base  # noqa: E402

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url() -> str:
    url = context.get_x_argument(as_dictionary=True).get("db_url")
    if url:
        return url
    url = config.attributes.get("db_url")
    if url:
        return url
    for name in ("DATAPULSE_ADMIN_URL", "DATAPULSE_IMPORTER_URL"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    value = config.get_main_option("sqlalchemy.url", "").strip()
    if value:
        return value
    raise RuntimeError(
        "no database URL: pass -x db_url=... or set DATAPULSE_ADMIN_URL/DATAPULSE_IMPORTER_URL"
    )


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_database_url(), poolclass=pool.NullPool, future=True)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
