"""Working from the hub (**H-32**, D227, D228): the leases this desktop holds, and its outbox.

``hub_leases`` keeps this PC's copy of each lease the hub granted it -- the fencing number, where
the files were put for the importer and the number they turned out to be -- and ``hub_outbox``
the events waiting for the hub's log, numbered in order. Two new tables; nothing existing changes.

Revision ID: c4e1f7a2b9d3
Revises: b2d8e4f6a1c3
Create Date: 2026-11-25 00:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "c4e1f7a2b9d3"
down_revision: str | None = "b2d8e4f6a1c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hub_leases",
        sa.Column("lease_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("fencing", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("expires_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("folder", sa.String(length=512), nullable=True),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("imported_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("ended_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.PrimaryKeyConstraint("lease_id"),
    )
    with op.batch_alter_table("hub_leases", schema=None) as batch:
        batch.create_index(batch.f("ix_hub_leases_account_id"), ["account_id"], unique=False)
        batch.create_index(batch.f("ix_hub_leases_phone"), ["phone"], unique=False)
        batch.create_index(batch.f("ix_hub_leases_state"), ["state"], unique=False)
    op.create_table(
        "hub_outbox",
        sa.Column("seq", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column("subject", sa.String(length=128), nullable=True),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.PrimaryKeyConstraint("seq"),
    )
    with op.batch_alter_table("hub_outbox", schema=None) as batch:
        batch.create_index(batch.f("ix_hub_outbox_created_at"), ["created_at"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("hub_outbox", schema=None) as batch:
        batch.drop_index(batch.f("ix_hub_outbox_created_at"))
    op.drop_table("hub_outbox")
    with op.batch_alter_table("hub_leases", schema=None) as batch:
        batch.drop_index(batch.f("ix_hub_leases_state"))
        batch.drop_index(batch.f("ix_hub_leases_phone"))
        batch.drop_index(batch.f("ix_hub_leases_account_id"))
    op.drop_table("hub_leases")
