"""Persist 2FA recovery previews and confirmed batch progress.

Revision ID: 19c7a4e2b6d8
Revises: b3d9e2f47a61
Create Date: 2026-10-24
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "19c7a4e2b6d8"
down_revision: str | None = "b3d9e2f47a61"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "twofa_recovery_batches",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("account_ids", sa.JSON(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("expires_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("confirmed_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_twofa_recovery_batches_created_by",
        "twofa_recovery_batches",
        ["created_by"],
        unique=False,
    )
    op.create_index(
        "ix_twofa_recovery_batches_state",
        "twofa_recovery_batches",
        ["state"],
        unique=False,
    )
    op.create_index(
        "ix_twofa_recovery_batches_created_at",
        "twofa_recovery_batches",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_twofa_batches_state_created",
        "twofa_recovery_batches",
        ["state", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_twofa_batches_state_created", table_name="twofa_recovery_batches")
    op.drop_index("ix_twofa_recovery_batches_created_at", table_name="twofa_recovery_batches")
    op.drop_index("ix_twofa_recovery_batches_state", table_name="twofa_recovery_batches")
    op.drop_index("ix_twofa_recovery_batches_created_by", table_name="twofa_recovery_batches")
    op.drop_table("twofa_recovery_batches")
