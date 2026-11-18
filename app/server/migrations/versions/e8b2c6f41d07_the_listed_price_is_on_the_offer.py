"""The listed price is on the offer

**D141** (the owner, 2026-11-18). TG GET and TG-LioN ask for the login code before they quote
anything, and any positive receipt is accepted — so the price the operator was shown was
stored nowhere: ``sell_runs.expected_revenue_cents`` and ``routing_reason`` are never written,
a hand sale keeps the list price in ``quoted_price_cents`` and a run sale keeps the receipt's
there. ``offers.listed_price_cents`` is what the buyer listed for the number's country when the
offer began, written at pre-flight; a receipt far below it raises a price alert. Empty for
every offer made before.

Revision ID: e8b2c6f41d07
Revises: d4e7a1c90b35
Create Date: 2026-11-18 09:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "e8b2c6f41d07"
down_revision: str | None = "d4e7a1c90b35"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("offers") as batch:
        batch.add_column(sa.Column("listed_price_cents", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("offers") as batch:
        batch.drop_column("listed_price_cents")
