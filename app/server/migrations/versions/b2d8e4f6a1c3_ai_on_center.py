"""AI on center.sabamobela.com (**D221**): a person's conversations with the assistant, and every
call to a provider, counted.

The owner, 2026-11-24: *"in center.sabamobela.com … AI features … only in web. I have Claude and
Gemini … an API key to integrate AI."* Two new tables; nothing existing changes. The providers'
keys are not here: each is sealed in its own ``settings`` row (``ai.provider.<name>``).

Reversible: :func:`downgrade` drops both tables, and with them every conversation and the
count of what was spent -- the providers' own consoles still have the bill.

Revision ID: b2d8e4f6a1c3
Revises: a7c3e9d15b48
Create Date: 2026-11-24 12:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "b2d8e4f6a1c3"
down_revision: str | None = "a7c3e9d15b48"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("thread", sa.String(length=32), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("tools", sa.JSON(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=True),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("ai_messages", schema=None) as batch:
        batch.create_index(batch.f("ix_ai_messages_created_at"), ["created_at"], unique=False)
        batch.create_index(batch.f("ix_ai_messages_thread"), ["thread"], unique=False)
        batch.create_index(batch.f("ix_ai_messages_user_id"), ["user_id"], unique=False)
    op.create_table(
        "ai_usage",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("feature", sa.String(length=16), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("ai_usage", schema=None) as batch:
        batch.create_index(batch.f("ix_ai_usage_created_at"), ["created_at"], unique=False)
        batch.create_index(batch.f("ix_ai_usage_user_id"), ["user_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("ai_usage", schema=None) as batch:
        batch.drop_index(batch.f("ix_ai_usage_user_id"))
        batch.drop_index(batch.f("ix_ai_usage_created_at"))
    op.drop_table("ai_usage")
    with op.batch_alter_table("ai_messages", schema=None) as batch:
        batch.drop_index(batch.f("ix_ai_messages_user_id"))
        batch.drop_index(batch.f("ix_ai_messages_thread"))
        batch.drop_index(batch.f("ix_ai_messages_created_at"))
    op.drop_table("ai_messages")
