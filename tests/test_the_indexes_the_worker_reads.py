"""The four indexes `5d1c2e9f7a3b` adds exist in a migrated database and match the models.

The lesson of `b3d9e2f47a61` is that `index=True` on a model reaches only the test suite —
real databases are built by the migrations — so this asserts both halves at once: the migrated
schema has the index, and the model declares it, by name.
"""

from __future__ import annotations

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.server.config import get_settings
from app.server.infra.models import Account, SellRun, Task

EXPECTED = {
    "accounts": "ix_accounts_lease_until",
    "tasks": {"ix_tasks_account_state", "ix_tasks_state_updated"},
    "sell_runs": "ix_sell_runs_state",
}


def test_the_migration_creates_them_and_the_models_declare_them() -> None:
    settings = get_settings()
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, "head")

    engine = create_engine(settings.database_url)
    try:
        inspector = inspect(engine)
        by_table = {
            table: {index["name"] for index in inspector.get_indexes(table)}
            for table in ("accounts", "tasks", "sell_runs")
        }
    finally:
        engine.dispose()
    assert EXPECTED["accounts"] in by_table["accounts"]
    assert EXPECTED["tasks"] <= by_table["tasks"]
    assert EXPECTED["sell_runs"] in by_table["sell_runs"]

    declared = {
        "accounts": {index.name for index in Account.__table__.indexes},
        "tasks": {index.name for index in Task.__table__.indexes},
        "sell_runs": {index.name for index in SellRun.__table__.indexes},
    }
    assert EXPECTED["accounts"] in declared["accounts"]
    assert EXPECTED["tasks"] <= declared["tasks"]
    assert EXPECTED["sell_runs"] in declared["sell_runs"]
