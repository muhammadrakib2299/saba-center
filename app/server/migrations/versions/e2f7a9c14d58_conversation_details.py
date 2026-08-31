"""the rest of the dialog read: `account_conversations.details`

One nullable JSON column. The scan had been reading a dialog's names, standing flags
(verified, scam, fake, premium, restricted), shape (creator, admin, forum, linked chat,
protected content), presence and the dialog's own state (muted, mentions, reactions, draft,
whose the last message was) on the same ``iter_dialogs`` pass it already made — and keeping
only a title, a username and two counts. The export asked for the rest, so the scan keeps it.

Still metadata: every key is a name, a flag, a count or a date attached to the *chat*. No
message content, which the no-stored-content rule (P7) forbids and the adapter never reads.

Nullable, and no backfill: rows from earlier scans have no record, and the next rescan
fills them in. Nothing downstream requires the column.

Revision ID: e2f7a9c14d58
Revises: d9a4c2e7b1f3
Create Date: 2026-08-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "e2f7a9c14d58"
down_revision: str | None = "d9a4c2e7b1f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("account_conversations", schema=None) as batch:
        batch.add_column(sa.Column("details", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("account_conversations", schema=None) as batch:
        batch.drop_column("details")
