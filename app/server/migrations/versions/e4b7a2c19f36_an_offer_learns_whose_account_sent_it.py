"""an offer learns whose account sent it

`offers.seller_account_id` was read by two features and written by almost nothing. On the
operator's machine every one of 856 offers had it NULL, so both features were a silent zero:

* `reconciliation.earned_here()` — the Sales page's **This account** scope. It selects sales
  whose offer names a seller this app still holds, so with no offer naming anyone it matched
  nothing. The page defaults to that scope, and therefore opened on *0 sales · $0.00* over a
  database holding 659 sales worth $374.54 — including one made through the currently
  connected account twenty minutes earlier.
* The Buyers page's `sales_count_here` / `revenue_cents_here` / `offers_count_here`, which
  exist to separate this account's trading from a deleted account's and reported 0 for both.

The run has always known. `SellRun.seller_account_id` is set from the resolved seller when the
run row is created; the offer beside it simply never copied the value. `services/selling.py`
now sets it at creation, and this fills in what the runs already recorded.

**Only from the run.** A hand sale has no seller to copy — the operator pastes the number into
the buyer's chat from their own Telegram, and the app is not part of that conversation — so
those rows stay NULL and are attributed later, by `reconcile_from_record`, which reads the
buyer's confirmation out of a *particular* connected account's history and already passes the
id it found. Guessing "there is one connected account, so it must have been that one" would
put a fact in the ledger that nobody observed.

Never overwrites: an offer that already names a seller keeps it.

Revision ID: e4b7a2c19f36
Revises: d1c8b47e6a92
Create Date: 2026-09-02 18:20:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "e4b7a2c19f36"
down_revision: str | None = "d1c8b47e6a92"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    # The seller must still exist: `earned_here()` means "an account this app still holds", and
    # copying a dangling id would claim trading for somebody who has been disconnected.
    bind.exec_driver_sql(
        """
        UPDATE offers
           SET seller_account_id = (
                 SELECT r.seller_account_id
                   FROM sell_runs r
                  WHERE r.id = offers.run_id
               )
         WHERE offers.seller_account_id IS NULL
           AND offers.run_id IS NOT NULL
           AND EXISTS (
                 SELECT 1
                   FROM sell_runs r
                   JOIN seller_accounts s ON s.id = r.seller_account_id
                  WHERE r.id = offers.run_id
               )
        """
    )


def downgrade() -> None:
    # Deliberately not reversible. The value is a recovered fact, and there is no record of
    # which rows were NULL before, so "undo" could only mean erasing attribution that is now
    # also being written by the live path.
    pass
