"""The indexes the models declare.

Commit b4a2f8b added `index=True` to seven columns and a composite index on `tasks`, in the
models only. This app builds every real database through these migrations — `create_all` is
for tests — so on the operator's machine none of the eight existed: the "optimize db indexing"
change optimised the test suite and nothing else. This is the half that reaches a database.

`if_not_exists`, because a database made by `create_all` from the newer models (a test, a
scratch copy) already has them.

Revision ID: b3d9e2f47a61
Revises: a8e4c1f92b70
Create Date: 2026-10-19
"""

from __future__ import annotations

from alembic import op

revision: str = "b3d9e2f47a61"
down_revision: str | None = "a8e4c1f92b70"
branch_labels = None
depends_on = None

INDEXES: tuple[tuple[str, str, list[str]], ...] = (
    ("ix_audit_events_actor", "audit_events", ["actor"]),
    ("ix_imports_started_at", "imports", ["started_at"]),
    ("ix_proxies_health", "proxies", ["health"]),
    ("ix_proxies_last_check_at", "proxies", ["last_check_at"]),
    ("ix_proxies_retired_at", "proxies", ["retired_at"]),
    ("ix_tasks_state_next_run", "tasks", ["state", "next_run_at"]),
    ("ix_accounts_import_id", "accounts", ["import_id"]),
    ("ix_accounts_proxy_id", "accounts", ["proxy_id"]),
)


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns, if_not_exists=True)


def downgrade() -> None:
    for name, table, _columns in reversed(INDEXES):
        op.drop_index(name, table_name=table, if_exists=True)
