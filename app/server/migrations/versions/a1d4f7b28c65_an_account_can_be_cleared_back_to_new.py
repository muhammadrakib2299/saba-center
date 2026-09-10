"""an account can be cleared back to what a fresh signup looks like

*Clear all data* — the one thing the operator did before a hand sale that this app could not
do, so it was done in the registrator's console instead, on the same files, behind this app's
back. The vault's own record then described a profile Telegram no longer had.

The pass deletes the photos, the last name, the bio, the username, the contacts, the chat
history and the block list **at Telegram**, signs the other devices out, and keeps the account
signed in. One column records when it last ran, because the profile columns beside it are
emptied by it and a cleared username is a different fact from a number that never had one.

Nothing else changes: ``account_events.kind`` is a plain VARCHAR here (``native_enum=False``
with no check constraint), so the new ``scrubbed`` kind needs no schema change.

Revision ID: a1d4f7b28c65
Revises: d2f8b6c41e93
Create Date: 2026-09-10 04:10:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a1d4f7b28c65"
down_revision: str | None = "d2f8b6c41e93"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as batch:
        batch.add_column(sa.Column("scrubbed_at", sa.String(32), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("accounts") as batch:
        batch.drop_column("scrubbed_at")
