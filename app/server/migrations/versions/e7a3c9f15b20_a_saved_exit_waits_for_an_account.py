"""a saved exit waits for an account

The operator asked on 2026-10-07 for a **Proxy** tab under *Connects*: an exit a provider
handed over is typed in — type, host, port, username, password — tested, and saved, to be
given to imported accounts from *Change proxy*.

Every exit until now arrived attached to an account, and `retire_unused` takes one out of
service the moment no account dials through it. A saved exit carries nothing by design — it is
waiting for an account — so it needs a mark the sweep can see: `saved_at`, when the operator
saved it. A saved exit is never retired for carrying nothing; it is still checked every hour,
and still listed. Removing it from the list clears the mark and retires it the usual way.

Nothing is backfilled: no exit was saved by hand before this column existed.

Reversible: `downgrade` drops the column, and every saved exit becomes an ordinary one — the
next sweep retires those that carry no account.

Revision ID: e7a3c9f15b20
Revises: d1a94e6c7b28
Create Date: 2026-10-07 14:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "e7a3c9f15b20"
down_revision: str | None = "d1a94e6c7b28"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("proxies") as batch:
        batch.add_column(
            sa.Column("saved_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("proxies") as batch:
        batch.drop_column("saved_at")
