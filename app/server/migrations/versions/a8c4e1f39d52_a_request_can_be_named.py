"""A request can be named, so that sending it twice does it once.

``idempotency_keys`` (review §7 item 3): one row per caller and ``Idempotency-Key`` for a day
— reserved before the route runs, marked done in the request's own transaction, and carrying
the answer so a repeat is answered and not carried out again.

A new table; nothing existing changes.

Revision ID: a8c4e1f39d52
Revises: f7b3d0a28c45
Create Date: 2026-11-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "a8c4e1f39d52"
down_revision: str | None = "f7b3d0a28c45"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("scope", sa.String(length=120), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("method", sa.String(length=8), nullable=False),
        sa.Column("path", sa.String(length=400), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=12), nullable=False),
        sa.Column("boot", sa.String(length=40), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("content_type", sa.String(length=120), nullable=True),
        sa.Column("response", sa.LargeBinary(), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("finished_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope", "key", name="uq_idempotency_keys_scope_key"),
    )
    with op.batch_alter_table("idempotency_keys", schema=None) as batch:
        batch.create_index(batch.f("ix_idempotency_keys_created_at"), ["created_at"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("idempotency_keys", schema=None) as batch:
        batch.drop_index(batch.f("ix_idempotency_keys_created_at"))
    op.drop_table("idempotency_keys")
