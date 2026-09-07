"""buyer_messages.buttons: the offer a bot states on an inline button

BOT - STAR never puts an amount in message text. Its receipt is ``Account +66… received!``
and the offer is the *label of the inline button* underneath — ``You will get 0.32$``; its
credit names no figure at all. The gateway has always read those labels (``_to_message``
fills ``Message.buttons`` from ``reply_markup``), and ``store_buyer_messages`` dropped them,
because this table had ``text`` and nowhere to put a button. So the one place that buyer ever
states a price was the one thing the record did not keep, and all 144 of its sales read
``price_source = "unstated"``, $0.00 (SESSION §188).

One nullable JSON column, holding the labels in the order they were drawn. Nullable and with
no backfill on purpose, and the distinction matters when reading a row:

* ``NULL``  — stored before this column existed. **Not known**, and a re-read may yet fill it.
* ``[]``    — read since, and the message genuinely carried no buttons.

That is what lets ``store_buyer_messages`` tell "never looked" from "looked, found none" and
re-annotate only the rows that actually gain something. Rows already on record fill in as
their receipts come back through the five-minute top-up; the older ones need the full re-read
that Phase 1.4 describes.

Revision ID: a7c3e5b91d24
Revises: f3a8b2c9d4e1
Create Date: 2026-09-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e5b91d24"
down_revision: str | None = "f3a8b2c9d4e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("buyer_messages", schema=None) as batch:
        batch.add_column(sa.Column("buttons", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("buyer_messages", schema=None) as batch:
        batch.drop_column("buttons")
