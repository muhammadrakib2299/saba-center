"""the buyer's own account number for us

The balance mirror already keeps what a buyer says it owes us and how many accounts it has
taken; it did not keep the buyer's **account id** — TG GET's ``ID: 8852742852``, TG-Lion's
``Account ID: 8852742852``. That number is what the operator quotes in a support chat and
what proves two buyers are looking at the same account of ours, so it belongs on the mirror
next to the balance rather than only in the raw text.

Nullable with no backfill: an existing mirror row simply has no id until the next read, and
the card says so rather than inventing one.

Revision ID: a4f1c7e9d2b6
Revises: 7b2e4c9f1a35
Create Date: 2026-08-28 04:20:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a4f1c7e9d2b6"
down_revision: str | None = "7b2e4c9f1a35"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("buyer_balances") as batch:
        batch.add_column(sa.Column("account_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("buyer_balances") as batch:
        batch.drop_column("account_id")
