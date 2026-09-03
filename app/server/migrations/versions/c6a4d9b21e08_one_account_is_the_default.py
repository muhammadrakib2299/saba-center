"""the account the app speaks through when nothing else is named

There has always been a default. It was never a choice.

`sellers_for` orders by `created_at` and every caller takes `candidates[0]`, so the **oldest**
connected account was the one prices were read through, books were mirrored through and offers
were sent from — decided by the order the operator happened to connect them in. §127 found the
sharp end of this: with two accounts connected, the newer one would never have sold anything,
and no screen said so. That session made the sell dialog *name* the account it had resolved.
This makes it something the operator sets.

`is_default` sorts first and changes nothing else. An account that is paused, unauthorised or
in a flood wait is excluded by exactly the same rules as before, and the rest still follow it
as failover — a default that cannot answer must never stop the app working.

**The existing implicit default is written down rather than reset**, so no behaviour changes on
upgrade: whichever account `sellers_for` would have picked a minute before this migration ran
is the one that comes out of it marked. Only if there is no obvious answer — no account able to
sell at all — is nothing marked, and the old ordering is then still exactly what happens.

Revision ID: c6a4d9b21e08
Revises: a2c5e81b4d90
Create Date: 2026-09-03 11:20:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c6a4d9b21e08"
down_revision = "a2c5e81b4d90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("seller_accounts") as batch:
        batch.add_column(
            sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    # The account `sellers_for` would have returned first: authorized, active, oldest. Same
    # predicate, same order — so the default this writes is the default that was already in
    # force, and the first run after the upgrade behaves identically to the last one before it.
    op.execute(
        """
        UPDATE seller_accounts
           SET is_default = 1
         WHERE id = (
                 SELECT id FROM seller_accounts
                  WHERE authorized = 1 AND active = 1
                  ORDER BY created_at
                  LIMIT 1
               )
        """
    )


def downgrade() -> None:
    with op.batch_alter_table("seller_accounts") as batch:
        batch.drop_column("is_default")
