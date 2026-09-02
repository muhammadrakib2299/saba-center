"""a notice with no exit gets one

`services/notifications` opens with the rule the whole feed is built on:

    Every item names the screen that fixes it. A notification you cannot act on is a worry
    with no exit, and the operator learns to ignore the bell.

Two of its own notices broke that rule, and the operator hit both on 2026-09-02 while asking
how to make the bell quieter.

**"Background work gave up"** counts `tasks` in state `dead`. A task lands there after its
last attempt and stays there for ever. The only exit the app offered was *retry*, which is no
exit at all for work that will fail again — the dead row on this machine is a conversation
scan against an account Telegram will not finish signing in to, and it failed all three
attempts the same way. `acknowledged_at` lets a person say they have seen it, without
pretending it succeeded: the row, its error and its attempt count all stay exactly as they
are.

**"Files that could not become accounts"** counts `quarantine_items` with no `resolved_at`.
That column was only ever written by one path — a later import supplying an orphan's missing
half — so 144 numbers Telegram had refused could never stop being reported. There is nothing
to fix about them; they are dead sessions, correctly kept. Nothing here changes that table's
shape: it already had `resolved_at`, and the new service function simply writes it.

So this migration adds one column, and it is deliberately inert on its own: no existing task
is acknowledged by it, because acknowledging is a thing a person does.

Revision ID: c9e4b1f83d70
Revises: b3f7d2a19c84
Create Date: 2026-09-02 07:05:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision = "c9e4b1f83d70"
down_revision = "b3f7d2a19c84"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(
            sa.Column("acknowledged_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("acknowledged_at")
