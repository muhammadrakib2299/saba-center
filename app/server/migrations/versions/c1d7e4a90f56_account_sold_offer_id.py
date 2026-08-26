"""accounts.sold_offer_id — the column two services were already writing

`settlement.settle()` and `reconciliation._apply()` have both assigned
``account.sold_offer_id`` since P3. It was documented in DATABASE.md and never migrated, so
every assignment was silently discarded: SQLAlchemy lets you set an attribute that is not a
column, and drops it on flush.

Backfilled from the offers that actually signed each account out, so the history that was
lost is recovered where the evidence still exists.

Revision ID: c1d7e4a90f56
Revises: f1c9a4e7b382
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c1d7e4a90f56"
down_revision = "f1c9a4e7b382"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("sold_offer_id", sa.Integer(), nullable=True))

    # Recover what was dropped. The signed-out offer is the authoritative one; fall back to
    # the offer a sale points at for accounts reconciled from a buyer's own history.
    op.execute(
        """
        UPDATE accounts SET sold_offer_id = (
            SELECT o.id FROM offers o
            WHERE o.account_phone = accounts.phone AND o.signed_out = 1
            ORDER BY o.settled_at DESC, o.id DESC LIMIT 1
        )
        WHERE availability = 'sold' AND sold_offer_id IS NULL
        """
    )
    op.execute(
        """
        UPDATE accounts SET sold_offer_id = (
            SELECT s.offer_id FROM sales s
            WHERE s.account_phone = accounts.phone AND s.offer_id IS NOT NULL
            ORDER BY s.sold_at DESC, s.id DESC LIMIT 1
        )
        WHERE availability = 'sold' AND sold_offer_id IS NULL
        """
    )


def downgrade() -> None:
    op.drop_column("accounts", "sold_offer_id")
