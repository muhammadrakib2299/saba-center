"""The live stream reads what changed, not the whole table.

Two indexes for the questions every open tab asks every two seconds (review W5):

* ``ix_accounts_updated_at`` — *which accounts changed since my last look?* had no index, so
  it read every account.
* ``ix_buyer_messages_to_apply`` — a **partial** index over the buyer messages that are
  classified and not yet applied. *Unapplied* alone is most of the table for ever (ordinary
  chat is never marked applied), so the count of work waiting was a count of everything.
  This holds only the handful that are work to do.

Both are additions; nothing is rebuilt and no row changes.

Revision ID: f7b3d0a28c45
Revises: e6a2c9f17b34
Create Date: 2026-11-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "f7b3d0a28c45"
down_revision: str | None = "e6a2c9f17b34"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_accounts_updated_at", "accounts", ["updated_at"], unique=False)
    op.create_index(
        "ix_buyer_messages_to_apply",
        "buyer_messages",
        ["buyer_id", "event_kind"],
        unique=False,
        sqlite_where=sa.text("reconciled_at IS NULL AND event_kind IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_buyer_messages_to_apply", table_name="buyer_messages")
    op.drop_index("ix_accounts_updated_at", table_name="accounts")
