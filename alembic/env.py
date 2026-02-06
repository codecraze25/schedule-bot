"""
Alembic environment configuration.

Reads DATABASE_URL from src.config (which loads .env) so the connection
string is defined in one place.
"""

import logging

from sqlalchemy import pool, engine_from_config

from alembic import context

from src.config import DATABASE_URL
from src.database import Base

# Import all models so Base.metadata is fully populated
from src import models  # noqa: F401

logger = logging.getLogger("alembic.env")

# ── Alembic Config object ────────────────────────────────────────────────────
config = context.config

# Override the ini-file sqlalchemy.url with the value from our app config
config.set_main_option("sqlalchemy.url", DATABASE_URL)

# NOTE: We intentionally skip the default ``fileConfig(config.config_file_name)``
# call here.  Logging is managed centrally by ``src.logging_config``.  Calling
# fileConfig would replace our handlers with alembic.ini's basic config.

# MetaData for autogenerate support
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    Emits SQL to stdout instead of executing against the database.
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    Creates an engine and runs migrations within a transaction.
    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
