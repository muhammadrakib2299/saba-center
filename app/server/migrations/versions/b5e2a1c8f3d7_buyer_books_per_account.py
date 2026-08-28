"""whose account the buyer's books belong to

The balance mirror kept the buyer's figures but not *which connected account they are for*. A
buyer identifies each of the operator's Telegram accounts separately — TG GET calls one of
them ``ID 8852742852`` and would call another something else — so a single mirror row read
through the oldest account made the newly connected one's books invisible: the card showed the
first account's balance no matter which account the operator picked from the "by account" menu.

Linking a mirror row to the ``seller_account`` it was read through lets the Buyers card show the
selected account's own books. Nullable with no backfill — an existing row was read before we
tracked this and simply has no owner until the next read, which is the honest state.

Revision ID: b5e2a1c8f3d7
Revises: a4f1c7e9d2b6
Create Date: 2026-08-28 05:10:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b5e2a1c8f3d7"
down_revision: str | None = "a4f1c7e9d2b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("buyer_balances") as batch:
        batch.add_column(sa.Column("seller_account_id", sa.Integer(), nullable=True))
        batch.create_index(
            "ix_buyer_balances_seller_account_id", ["seller_account_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("buyer_balances") as batch:
        batch.drop_index("ix_buyer_balances_seller_account_id")
        batch.drop_column("seller_account_id")
