"""an exit no account uses leaves service

Custody and admission are separate (**D41**): every readable pair is copied into the vault
and given its exit, and only then does Telegram decide whether the session is any good. A
number Telegram refuses leaves inventory. Its exit row stays, because nothing ever collected
them.

On the machine that found this, 97 accounts sat beside **254** exit rows. The hourly sweep
dialled all 254 — eight at a time, eight seconds each — and took **6 minutes 18 seconds**,
two thirds of it spent on exits carrying no traffic at all. The operator watched the app
answer a request in 7.9 seconds during one, and read the blank page as the app being broken.
The same 157 rows also inflated the denominator of *"an exit is not answering"*, which is why
that notice could never escalate: every exit in use could be dead and 14 of 254 still reads
as a warning.

This stamps `retired_at` on every exit no account we still hold dials through.

**Retired is not deleted**, and the distinction is the point. The row holds a sealed proxy
credential and is named by offers and by history, so it stays — dated, readable, and out of
the way. It is only out of service: not swept, not counted, not a reason to cry outage.
Attaching an account to it puts it back in service the same instant (`proxies.get_or_create`),
which is exactly what importing onto an old exit does.

Reversible: `downgrade` drops the column, and every row is in service again.

Revision ID: b3f7d2a19c84
Revises: f1a5b3c07e64
Create Date: 2026-09-02 06:35:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision = "b3f7d2a19c84"
down_revision = "f1a5b3c07e64"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("proxies") as batch:
        batch.add_column(
            sa.Column("retired_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )

    # The same test the sweep now applies, applied once to what is already here. A deleted
    # account does not count as holding its exit, which is why `deleted_at IS NULL` is part
    # of it — otherwise a swapped-out Telegram account would keep 90 exits in service.
    op.execute(
        """
        UPDATE proxies
           SET retired_at = strftime('%Y-%m-%dT%H:%M:%f', 'now') || 'Z'
         WHERE NOT EXISTS (
                   SELECT 1 FROM accounts
                    WHERE accounts.proxy_id = proxies.id
                      AND accounts.deleted_at IS NULL
               )
        """
    )


def downgrade() -> None:
    with op.batch_alter_table("proxies") as batch:
        batch.drop_column("retired_at")
