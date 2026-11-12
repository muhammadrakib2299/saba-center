"""A wait Telegram asks of a stock account is written on the account.

``accounts.flood_until`` — *do not dial this account before this* (review T3). The operator's
own accounts have had ``cooldown_until`` since 2026-09-08. A stock account had no such column,
so a flood wait was filed as *unreachable* by a verify and as *"could not connect through its
exit"* by a run, the number went back to sellable, and the next dial met the same wait.

Nullable and added in place: no row has a wait on record yet, and ``ALTER TABLE … ADD COLUMN``
does not rebuild ``accounts``.

Revision ID: d5f1b8e42a70
Revises: c3e7a1f45b92
Create Date: 2026-11-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "d5f1b8e42a70"
down_revision: str | None = "c3e7a1f45b92"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("flood_until", app.server.infra.db.UtcDateTime(length=32), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch:
        batch.drop_column("flood_until")
