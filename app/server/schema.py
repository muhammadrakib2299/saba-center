"""Bringing the database up to date, programmatically.

The app runs its own migrations at startup because it is a desktop tool: there is no
deploy step to hang them off, and an operator should never be asked to run a command
before the app will open.
"""

from __future__ import annotations

import traceback
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import DateTime
from sqlalchemy.engine import Connection

from .config import Settings, get_settings
from .infra.db import UtcDateTime, get_engine
from .infra.logging import get_logger

log = get_logger("schema")

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"


def alembic_config(settings: Settings | None = None) -> Config:
    settings = settings or get_settings()
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(REPO_ROOT / "app" / "server" / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    config.attributes["configure_logger"] = False
    return config


def current_revision() -> str | None:
    with get_engine().connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def foreign_keys_off_for_migrations(connection: Connection) -> None:
    """Switch SQLite's foreign-key enforcement off on this connection, for a migration.

    Called by ``migrations/env.py`` before anything else runs on the connection. Alembic's
    batch mode rebuilds a table by copying it and dropping the original, and with
    ``PRAGMA foreign_keys=ON`` SQLite performs an implicit ``DELETE FROM`` before the drop
    — which fires every ``ON DELETE CASCADE`` pointing at the table. Rebuilding ``accounts``
    on a live database would silently empty its offers, tasks, scans and conversations.
    The app's engine turns enforcement on for every connection (``infra/db.py``), so it has
    to be turned off here, before a transaction is open: a PRAGMA inside one is ignored.
    """
    if connection.dialect.name != "sqlite":
        return
    begun = connection.in_transaction()
    connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
    if not begun:
        # The statement autobegan a SQLAlchemy transaction on a bare connection (the
        # ``alembic`` command's path). Alembic sees an open transaction and joins it instead
        # of opening its own — and then nobody commits, so every migration rolls back on
        # close. End it here; the PRAGMA itself was issued outside any SQLite transaction
        # and stays in force. Inside ``run_upgrade``'s own transaction there is nothing to do.
        connection.commit()


def compare_column_type(context, inspected_column, metadata_column, inspected_type, metadata_type):
    """Alembic's ``compare_type`` hook: a ``DATETIME`` column holding ``UtcDateTime`` text is
    not drift.

    Five columns were created by their migrations as ``sa.DateTime`` while the models declare
    ``UtcDateTime`` (``String(32)`` underneath). SQLite stores the same ISO-8601 text in either
    — the only difference is the column's declared affinity, which an ISO string never
    satisfies — so autogenerate would propose rebuilding ``accounts`` and ``users`` to change
    nothing. Everything else is compared the default way (``None`` means "you decide").
    """
    if isinstance(inspected_type, DateTime) and isinstance(metadata_type, UtcDateTime):
        return False
    return None


def run_upgrade(config: Config, target: str = "head") -> None:
    """Run the migrations on the app's own engine.

    One connection for the whole run, so ``env.py`` can switch foreign-key enforcement off
    for it (see :func:`foreign_keys_off_for_migrations`) — and switched back **on** here,
    outside the transaction, before the connection goes back to the pool. A pooled connection
    left with enforcement off would serve the app's own requests without it.
    """
    with get_engine().connect() as connection:
        config.attributes["connection"] = connection
        with connection.begin():
            command.upgrade(config, target)
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()


def ensure_schema() -> str | None:
    """Upgrade to head if needed. Idempotent, and safe to call on every start."""
    current, head = current_revision(), head_revision()
    if current == head:
        return current

    log.info("schema.upgrading", from_revision=current, to_revision=head)
    try:
        run_upgrade(alembic_config())
    except Exception as exc:
        # The app does not start without its migrations, and the reason was said only on the
        # console, which the installed app's was nobody's (install review, startup A3). As a
        # string, as `api.unhandled` writes one, so the scrubber reads the trace too.
        log.error(
            "schema.upgrade_failed",
            from_revision=current,
            to_revision=head,
            error=type(exc).__name__,
            detail=str(exc),
            traceback="".join(traceback.format_exception(exc)).strip(),
        )
        raise
    log.info("schema.upgraded", revision=head)
    return head
