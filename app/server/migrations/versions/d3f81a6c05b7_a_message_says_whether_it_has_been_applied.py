"""reconciliation marks the message, instead of keeping a cursor that outlived the rows

`reconcile_from_record` read `buyer_messages` incrementally with a per-buyer cursor kept in
`settings` — the last `buyer_messages.id` it had applied. On 2026-09-03 that cursor turned the
whole feature off, silently, for every buyer:

    reconcile.watermark:tglion   = 9065     max(buyer_messages.id) = 2927
    reconcile.watermark:tg_get2  = 8926
    reconcile.watermark:botstar  = 8751

`WHERE id > 9065` against a table whose highest id is 2,927 matches nothing. It had matched
nothing since the previous Telegram account was deleted (§108): its messages cascaded away,
SQLite reused the id space, the new account's ninety-day history came back numbered from 1 —
and the cursor, which lives in `settings` and so survived the deletion, was left pointing six
thousand rows past the end of the table. Nothing raised, nothing was logged; the job ran every
six hours and reported *nothing new* for ever.

What was sitting on record unread when this was found:

* **11 credits** — sales the buyer had paid for, showing *pending · overdue* on the Sales page;
* **3 refusals** — two `Freeze … No Add` and one *frozen by the company*, still counted as
  pending revenue;
* **130 sales worth $85.28** that had never been booked at all, because the ninety days of
  history pulled in when the two accounts were connected were never once read.

**A cursor is a fact about our reading. `reconciled_at` is a fact about the message.** It cannot
point past the end of anything, it survives a re-sync, and a message that comes back after a
deletion is simply unapplied again — which is the behaviour the incremental read was always
meant to have. `ingest` is idempotent, so applying one twice costs a `sales_already_known` and
changes nothing.

**Everything on record is left unapplied on purpose.** `reconciled_at` starts NULL for every
row, so the first pass after this migration reads the whole backlog and applies it. That is not
a side effect, it is the repair: those 144 outstanding facts are exactly what the operator has
been unable to see. Marking them applied to keep the first run small would preserve the bug.

The three dead cursors are deleted — a derived reading position, not a ledger fact, and there
is now nothing that reads them.

Revision ID: d3f81a6c05b7
Revises: c6a4d9b21e08
Create Date: 2026-09-03 12:40:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # the UtcDateTime type

revision = "d3f81a6c05b7"
down_revision = "c6a4d9b21e08"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("buyer_messages") as batch:
        batch.add_column(
            sa.Column("reconciled_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )
    op.create_index(
        "ix_buyer_messages_unreconciled", "buyer_messages", ["buyer_id", "reconciled_at"]
    )
    op.execute("DELETE FROM settings WHERE key LIKE 'reconcile.watermark:%'")


def downgrade() -> None:
    op.drop_index("ix_buyer_messages_unreconciled", table_name="buyer_messages")
    with op.batch_alter_table("buyer_messages") as batch:
        batch.drop_column("reconciled_at")
