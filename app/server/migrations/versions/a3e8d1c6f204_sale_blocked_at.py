"""sales.blocked_at: a sale the buyer will not verify while our session is live

One nullable timestamp. TG GET refuses to verify a number it can still see a live session on
("you have an active session you haven't logged out from. Please wait 24 hours"), so the sale
is pending on *our* sign-out rather than on the buyer's clock. Reconciliation sets this from
that message and clears it when the sale finally verifies; the Sales page reads it to say
"blocked — sign out" instead of counting down to a deadline that cannot arrive.

Nullable, no backfill.

Revision ID: a3e8d1c6f204
Revises: f4b9c2e7a1d8
Create Date: 2026-09-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "a3e8d1c6f204"
down_revision: str | None = "f4b9c2e7a1d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sales", schema=None) as batch:
        batch.add_column(
            sa.Column("blocked_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("sales", schema=None) as batch:
        batch.drop_column("blocked_at")
