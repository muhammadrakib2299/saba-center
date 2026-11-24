"""The hub's daily anchors, kept on center too (**H-41**, D192).

``hub_anchors``: one row per day the hub anchored its event log, copied here once and never
changed; what the hub says later for the same day, if different, is written beside it. One new
table; nothing existing changes.

Revision ID: d5f2a8b3c1e7
Revises: c4e1f7a2b9d3
Create Date: 2026-11-25 02:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "d5f2a8b3c1e7"
down_revision: str | None = "c4e1f7a2b9d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hub_anchors",
        sa.Column("day", sa.String(length=10), nullable=False),
        sa.Column("chain_seq", sa.Integer(), nullable=False),
        sa.Column("chain_hash", sa.String(length=64), nullable=False),
        sa.Column("copied_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("sent_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("changed_hash", sa.String(length=64), nullable=True),
        sa.Column("changed_seq", sa.Integer(), nullable=True),
        sa.Column("changed_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.PrimaryKeyConstraint("day"),
    )


def downgrade() -> None:
    op.drop_table("hub_anchors")
