"""A task says when it started and when it ended.

``tasks.started_at`` and ``tasks.finished_at`` (review W6). A task row carried when it was
queued (``created_at``) and when it was last touched (``updated_at``), and a running task's
heartbeat touches it every few seconds — so neither *how long did it wait* nor *how long did
it take* could be read off it, for any task, by anyone.

Nullable and added in place: the tasks already on record ran before anything measured them,
and ``NULL`` is the true answer for those. ``ALTER TABLE … ADD COLUMN`` does not rebuild
``tasks``.

Revision ID: e6a2c9f17b34
Revises: d5f1b8e42a70
Create Date: 2026-11-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "e6a2c9f17b34"
down_revision: str | None = "d5f1b8e42a70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("started_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
    )
    op.add_column(
        "tasks",
        sa.Column("finished_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.drop_column("finished_at")
        batch.drop_column("started_at")
