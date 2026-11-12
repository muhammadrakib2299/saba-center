"""Per-buyer, per-source price-feed health, so a dead /cap behind a live channel reaches the bell.

The stale-price notice reads the newest price of any source, and a price channel is stamped on
every pass, so a dead ``/cap`` or ``/list`` behind a live channel never trips it (review P2).
This table records, per buyer and asked source, the pass just run — how many prices it read and
when it last read any — so a feed that is being asked and has stopped answering can be told from
one that is simply quiet.

Revision ID: c3e7a1f45b92
Revises: a7d3e9c1f5b2
Create Date: 2026-11-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "c3e7a1f45b92"
down_revision: str | None = "a7d3e9c1f5b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "price_feed_health",
        sa.Column("buyer_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("last_checked_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("last_ok_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("last_parsed", sa.Integer(), nullable=False),
        sa.Column("best_count", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["buyer_id"], ["buyers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("buyer_id", "source"),
    )


def downgrade() -> None:
    op.drop_table("price_feed_health")
