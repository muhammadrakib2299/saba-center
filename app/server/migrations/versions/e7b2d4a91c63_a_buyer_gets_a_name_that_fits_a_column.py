"""a buyer gets a name that fits a column

`display_name` is the buyer as it introduces itself — *TG-LioN | API*, *NewOne Receiver*,
*BOT - STAR*. That is the right name for the Buyers page, a toast, an audit line and every
sentence that has room for it.

The Inventory table has a hundred-pixel column. *Best buyer* sits under a price, on every row,
and at that width the buyer's own name truncates to `TG-LioN | A…` — which is the one place an
operator reads it most often and the one place it does not fit.

So a second, shorter name. It is **not derived**: *BOT - STAR* → *Bot star* is a rule, but
*TG GET* → *Tg_gete* is a preference, and a preference belongs in a column an operator can edit
rather than in a function they cannot. Seeded from the four the operator asked for, editable on
the Buyers page, and `NULL` means *use the display name* — so a buyer added later reads
correctly without anyone remembering this field exists.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e7b2d4a91c63"
down_revision = "d3f81a6c05b7"
branch_labels = None
depends_on = None


#: What the operator asked for, keyed by the buyer key. Applied only where the column is still
#: empty, so re-running this can never overwrite an edit.
SHORT_NAMES = {
    "tglion": "TG_Lion",
    "tg_get2": "Tg_gete",
    "newone": "New one",
    "botstar": "Bot start",
}


def upgrade() -> None:
    op.add_column("buyers", sa.Column("short_name", sa.String(length=40), nullable=True))
    buyers = sa.table(
        "buyers",
        sa.column("key", sa.String),
        sa.column("short_name", sa.String),
    )
    for key, short in SHORT_NAMES.items():
        op.execute(
            buyers.update()
            .where(sa.and_(buyers.c.key == key, buyers.c.short_name.is_(None)))
            .values(short_name=short)
        )


def downgrade() -> None:
    op.drop_column("buyers", "short_name")
