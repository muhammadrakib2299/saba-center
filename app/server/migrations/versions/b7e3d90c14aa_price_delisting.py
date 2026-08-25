"""price delisting

A buyer that stops listing a country has stopped buying it — a different fact from paying
less, and from a stale price. Observed 2026-08-25 (SESSION.md §24): TG GET dropped CU, FJ and
GB, which is 13 of the operator's 31 accounts, while the old rows kept routing to it.

Revision ID: b7e3d90c14aa
Revises: a1f4c7d2e903
Create Date: 2026-08-25 15:05:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db

revision: str = "b7e3d90c14aa"
down_revision: str | None = "a1f4c7d2e903"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "buyer_country_prices",
        sa.Column("delisted_at", app.server.infra.db.UtcDateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("buyer_country_prices", "delisted_at")
