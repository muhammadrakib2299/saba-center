"""A program asks, and a person answers.

``approvals`` (review §7 item 6): what a key asked for that needs a person's yes — a live run
— with who asked, exactly which accounts, and what became of it.

A new table; nothing existing changes.

Revision ID: b9d5f2a40e63
Revises: a8c4e1f39d52
Create Date: 2026-11-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "b9d5f2a40e63"
down_revision: str | None = "a8c4e1f39d52"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "approvals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("requested_by", sa.String(length=120), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("set_hash", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=12), nullable=False),
        sa.Column("decided_by", sa.String(length=120), nullable=True),
        sa.Column("decided_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("expires_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("approvals", schema=None) as batch:
        batch.create_index(batch.f("ix_approvals_created_at"), ["created_at"], unique=False)
        batch.create_index(batch.f("ix_approvals_state"), ["state"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("approvals", schema=None) as batch:
        batch.drop_index(batch.f("ix_approvals_state"))
        batch.drop_index(batch.f("ix_approvals_created_at"))
    op.drop_table("approvals")
