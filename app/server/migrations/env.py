"""Alembic environment.

Migrations from the first commit; never ``create_all`` outside tests. The schema will
change while holding data that cannot be recreated, so every change is a reviewable file.
"""

from __future__ import annotations

import contextlib
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.server.config import get_settings
from app.server.infra.models import Base
from app.server.schema import compare_column_type, foreign_keys_off_for_migrations

config = context.config

if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    with contextlib.suppress(Exception):  # logging config is optional
        fileConfig(config.config_file_name)

settings = get_settings()
settings.ensure_dirs()
config.set_main_option("sqlalchemy.url", settings.database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = config.attributes.get("connection", None)
    if connectable is None:
        connectable = engine_from_config(
            config.get_section(config.config_ini_section, {}),
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
        )
        with connectable.connect() as connection:
            _run(connection)
    else:
        _run(connectable)


def _run(connection) -> None:
    # Batch mode rebuilds a table by copying it into a new one and dropping the old. SQLite
    # with ``PRAGMA foreign_keys=ON`` — which every connection of the app's engine has —
    # runs an implicit ``DELETE FROM`` before that drop, and the delete fires every child
    # table's ``ON DELETE CASCADE``: rebuilding ``accounts`` would empty its offers, tasks and
    # conversations. Enforcement is switched off for the migration run (``schema.py`` turns
    # it back on before the connection returns to the pool). A PRAGMA inside a transaction
    # is a no-op, so this has to come before anything that opens one.
    foreign_keys_off_for_migrations(connection)
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,  # SQLite needs batch mode for ALTER
        compare_type=compare_column_type,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
