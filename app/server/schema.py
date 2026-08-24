"""Bringing the database up to date, programmatically.

The app runs its own migrations at startup because it is a desktop tool: there is no
deploy step to hang them off, and an operator should never be asked to run a command
before the app will open.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from .config import Settings, get_settings
from .infra.db import get_engine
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


def ensure_schema() -> str | None:
    """Upgrade to head if needed. Idempotent, and safe to call on every start."""
    current, head = current_revision(), head_revision()
    if current == head:
        return current

    log.info("schema.upgrading", from_revision=current, to_revision=head)
    config = alembic_config()
    with get_engine().begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    log.info("schema.upgraded", revision=head)
    return head
