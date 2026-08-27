"""two numbers the scan always saw and never kept: members and unread

``account_conversations`` gains ``member_count`` and ``unread_count``, both nullable.
Telethon reports both on every dialog it iterates; the scan read them and threw them
away, so the conversations table could say what a chat *was* but not how big it is or
whether anything in it is waiting. Still metadata — a count, never what the messages say.

Nullable, and no backfill: rows from earlier scans simply have no number, and the next
rescan fills them in. Nothing downstream requires either column.

Revision ID: 7b2e4c9f1a35
Revises: 5f1a2c9d6e40
Create Date: 2026-08-28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "7b2e4c9f1a35"
down_revision: str | None = "5f1a2c9d6e40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("account_conversations", schema=None) as batch:
        batch.add_column(sa.Column("member_count", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("unread_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("account_conversations", schema=None) as batch:
        batch.drop_column("unread_count")
        batch.drop_column("member_count")
