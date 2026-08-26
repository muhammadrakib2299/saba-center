"""Conversation classification scan tables.

A separate background workflow from import: an import must never fail because a
conversation scan fails. These tables hold only counts and per-conversation metadata —
never message bodies or content.

Revision ID: 3c7e9f1a5b82
Revises: 2b6f9e8d4a71
Create Date: 2026-08-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "3c7e9f1a5b82"
down_revision: str | None = "2b6f9e8d4a71"
branch_labels: tuple = ()


def upgrade() -> None:
    op.create_table(
        "conversation_scans",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "running",
                "completed",
                "failed",
                "cancelled",
                name="conversation_scan_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("total_conversations", sa.Integer(), nullable=False),
        sa.Column("person_count", sa.Integer(), nullable=False),
        sa.Column("bot_count", sa.Integer(), nullable=False),
        sa.Column("group_count", sa.Integer(), nullable=False),
        sa.Column("supergroup_count", sa.Integer(), nullable=False),
        sa.Column("channel_count", sa.Integer(), nullable=False),
        sa.Column("unknown_count", sa.Integer(), nullable=False),
        sa.Column("started_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("finished_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("updated_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("conversation_scans", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_conversation_scans_account_id"), ["account_id"], unique=False
        )
        batch_op.create_index(
            "ix_conversation_scans_account_started", ["account_id", "started_at"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_conversation_scans_started_at"), ["started_at"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_conversation_scans_status"), ["status"], unique=False)

    op.create_table(
        "account_conversations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("scan_id", sa.Integer(), nullable=False),
        sa.Column("external_conversation_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "conversation_type",
            sa.Enum(
                "person",
                "bot",
                "group",
                "supergroup",
                "channel",
                "unknown",
                name="conversation_type",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("username", sa.String(length=255), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False),
        sa.Column("is_pinned", sa.Boolean(), nullable=False),
        sa.Column("last_activity_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("updated_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["scan_id"], ["conversation_scans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("account_conversations", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_account_conversations_account_id"), ["account_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_account_conversations_conversation_type"),
            ["conversation_type"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_account_conversations_scan_id"), ["scan_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("account_conversations", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_account_conversations_scan_id"))
        batch_op.drop_index(batch_op.f("ix_account_conversations_conversation_type"))
        batch_op.drop_index(batch_op.f("ix_account_conversations_account_id"))

    op.drop_table("account_conversations")
    with op.batch_alter_table("conversation_scans", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_conversation_scans_status"))
        batch_op.drop_index(batch_op.f("ix_conversation_scans_started_at"))
        batch_op.drop_index("ix_conversation_scans_account_started")
        batch_op.drop_index(batch_op.f("ix_conversation_scans_account_id"))

    op.drop_table("conversation_scans")
