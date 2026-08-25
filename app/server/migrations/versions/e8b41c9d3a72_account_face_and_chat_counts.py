"""what an account looks like from the inside: its photo and its chat counts

Two facts an operator could previously only get by signing in to the account by hand:

* **The profile photo.** A number is not an abstraction — the drawer shows a face, or says
  plainly that there is none. The image is cached in the vault beside the session, not in
  the row, because it is a picture and the row is read on every list query.
* **How lived-in it is.** Private chats, bots, groups, channels, unread, archived. A blank
  account and a used one are worth different money and carry different risk, and the count
  is nearly free while verification already has the client connected.

Both are filled by verification, which is the only moment the account is legitimately open.
`has_photo = 0` with a `photo_at` set means we looked and there is none; both null means
nobody has looked yet, and the drawer says so rather than implying an empty account.

Revision ID: e8b41c9d3a72
Revises: d5e2b9a17c40
Create Date: 2026-08-25 19:20:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "e8b41c9d3a72"
down_revision: str | None = "d5e2b9a17c40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as batch:
        batch.add_column(sa.Column("photo_at", sa.String(32), nullable=True))
        batch.add_column(
            sa.Column("has_photo", sa.Boolean(), nullable=False, server_default=sa.text("0"))
        )
        batch.add_column(sa.Column("dialogs", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("dialogs_at", sa.String(32), nullable=True))
    # `dialogs` is a mapping everywhere in the code; an existing row should read as "nobody
    # has looked", which is `{}` plus a null `dialogs_at`, not SQL NULL.
    op.execute("UPDATE accounts SET dialogs = '{}' WHERE dialogs IS NULL")


def downgrade() -> None:
    with op.batch_alter_table("accounts") as batch:
        batch.drop_column("dialogs_at")
        batch.drop_column("dialogs")
        batch.drop_column("has_photo")
        batch.drop_column("photo_at")
