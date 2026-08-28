"""The buyer record: bot conversations and price-channel posts, kept with their dates

Two tables and one column. ``buyer_messages`` keeps what a buyer's bot said to each connected
account; ``buyer_channel_posts`` keeps each post of a buyer's price channel, with the prices it
carried parsed alongside. ``seller_accounts.history_synced_at`` says when an account was last
brought up to date. Ninety days are read on connect and every six hours after (**D39**).

Both tables carry a natural key — ``(seller_account_id, peer_id, message_id)`` and
``(channel_id, message_id)`` — so a re-read stores nothing twice.

Revision ID: d9a4c2e7b1f3
Revises: c8f3a1d20b47
Create Date: 2026-08-29 09:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "d9a4c2e7b1f3"
down_revision: str | None = "c8f3a1d20b47"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "buyer_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("buyer_id", sa.Integer(), nullable=False),
        sa.Column("seller_account_id", sa.Integer(), nullable=False),
        sa.Column("peer_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("sent_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("outgoing", sa.Boolean(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("event_kind", sa.String(length=24), nullable=True),
        sa.Column("event_phone", sa.String(length=20), nullable=True),
        sa.Column("price_cents", sa.Integer(), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.ForeignKeyConstraint(["buyer_id"], ["buyers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["seller_account_id"], ["seller_accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "seller_account_id",
            "peer_id",
            "message_id",
            name="uq_buyer_messages_seller_peer_message",
        ),
    )
    with op.batch_alter_table("buyer_messages", schema=None) as batch_op:
        batch_op.create_index("ix_buyer_messages_buyer_id", ["buyer_id"], unique=False)
        batch_op.create_index(
            "ix_buyer_messages_seller_account_id", ["seller_account_id"], unique=False
        )
        batch_op.create_index("ix_buyer_messages_sent_at", ["sent_at"], unique=False)
        batch_op.create_index(
            "ix_buyer_messages_buyer_sent", ["buyer_id", "sent_at"], unique=False
        )

    op.create_table(
        "buyer_channel_posts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("channel_id", sa.Integer(), nullable=False),
        sa.Column("buyer_id", sa.Integer(), nullable=False),
        sa.Column("seller_account_id", sa.Integer(), nullable=True),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("posted_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("quotes", sa.JSON(), nullable=False),
        sa.Column("quote_count", sa.Integer(), nullable=False),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.ForeignKeyConstraint(["buyer_id"], ["buyers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["channel_id"], ["buyer_channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["seller_account_id"], ["seller_accounts.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "channel_id", "message_id", name="uq_buyer_channel_posts_channel_message"
        ),
    )
    with op.batch_alter_table("buyer_channel_posts", schema=None) as batch_op:
        batch_op.create_index("ix_buyer_channel_posts_buyer_id", ["buyer_id"], unique=False)
        batch_op.create_index("ix_buyer_channel_posts_channel_id", ["channel_id"], unique=False)
        batch_op.create_index(
            "ix_buyer_channel_posts_seller_account_id", ["seller_account_id"], unique=False
        )
        batch_op.create_index("ix_buyer_channel_posts_posted_at", ["posted_at"], unique=False)

    with op.batch_alter_table("seller_accounts") as batch:
        batch.add_column(
            sa.Column(
                "history_synced_at", app.server.infra.db.UtcDateTime(length=32), nullable=True
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("seller_accounts") as batch:
        batch.drop_column("history_synced_at")
    op.drop_table("buyer_channel_posts")
    op.drop_table("buyer_messages")
