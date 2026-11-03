"""A batch-mode migration that rebuilds a table does not cascade-delete its children.

SQLite with ``PRAGMA foreign_keys=ON`` — which every connection of the app's engine has —
runs an implicit ``DELETE FROM`` before ``DROP TABLE``, and that delete fires every
``ON DELETE CASCADE`` pointing at the table. Alembic's batch mode rebuilds a table exactly
that way: copy, drop, rename. So an ``alter_column`` on ``accounts`` would have emptied its
offers, tasks, scans and conversations on the operator's own database, at startup, silently.
``migrations/env.py`` now switches enforcement off for the migration run, and
``schema.run_upgrade`` switches it back on before the connection returns to the pool. Both
halves, through the real ``env.py``, against a synthetic parent/child pair.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from alembic.config import Config

from app.server import schema
from app.server.infra.db import get_engine

MIGRATION = '''"""rebuild the parent"""
import sqlalchemy as sa
from alembic import op

revision = "deadbeef0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("parent") as batch:
        batch.alter_column("name", existing_type=sa.Text(), type_=sa.String(32))


def downgrade() -> None:
    pass
'''


def _config_with_one_migration(tmp_path: Path) -> Config:
    scripts = tmp_path / "scripts"
    (scripts / "versions").mkdir(parents=True)
    shutil.copy(schema.REPO_ROOT / "app" / "server" / "migrations" / "env.py", scripts / "env.py")
    (scripts / "versions" / "deadbeef0001_rebuild.py").write_text(MIGRATION, encoding="utf-8")
    config = schema.alembic_config()
    config.set_main_option("script_location", str(scripts))
    return config


def test_a_batch_rebuild_keeps_the_child_rows(tmp_path: Path) -> None:
    engine = get_engine()
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE parent (id INTEGER PRIMARY KEY, name TEXT)")
        connection.exec_driver_sql(
            "CREATE TABLE child (id INTEGER PRIMARY KEY, "
            "parent_id INTEGER REFERENCES parent(id) ON DELETE CASCADE)"
        )
        connection.exec_driver_sql("INSERT INTO parent VALUES (1, 'a')")
        connection.exec_driver_sql("INSERT INTO child VALUES (1, 1), (2, 1)")

    schema.run_upgrade(_config_with_one_migration(tmp_path))

    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM child").scalar() == 2
        assert connection.exec_driver_sql("SELECT count(*) FROM parent").scalar() == 1


def test_enforcement_is_back_on_for_the_app_afterwards(tmp_path: Path) -> None:
    engine = get_engine()
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE parent (id INTEGER PRIMARY KEY, name TEXT)")

    schema.run_upgrade(_config_with_one_migration(tmp_path))

    # The same pooled connection the migration ran on, and every other one.
    for _ in range(3):
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
