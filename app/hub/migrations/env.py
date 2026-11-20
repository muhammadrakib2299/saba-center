"""The hub's Alembic environment (H-10): `alembic -n hub upgrade head`.

The hub's PostgreSQL is its own (D182) -- not the desktop app's SQLite, whose migrations live in
`app/server/migrations` -- so it has its own section in `alembic.ini` (`[hub]`), its own
metadata (`app/hub/models.py`) and its own history. The address is `SABA_HUB_DATABASE_URL`, read
here and never written into a file. A caller that already holds a connection (the tests) hands
it over as `config.attributes["connection"]`.
"""

from __future__ import annotations

import contextlib
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.hub.config import get_hub_settings
from app.hub.models import HubBase

config = context.config

if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    with contextlib.suppress(Exception):  # logging config is optional
        fileConfig(config.config_file_name)

target_metadata = HubBase.metadata


def run_migrations_online() -> None:
    given = config.attributes.get("connection")
    if given is not None:
        context.configure(connection=given, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        return
    url = get_hub_settings().database_url
    if url is None:
        raise SystemExit("SABA_HUB_DATABASE_URL is not set: there is no hub database to migrate.")
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("The hub's migrations run against a database, not to a script.")
run_migrations_online()
