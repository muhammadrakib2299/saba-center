"""a hand sale names the offer that ended the account

``accounts.sold_offer_id`` is which hand-over ended an account, and `notifications` reads it
to tell a stale offer from the one that actually sold the number — an offer the account does
not name is one the *"handed over, but still signed in"* alarm still has to shout about.

`settlement.settle` and `reconciliation._apply` have both written it since P3.
`inventory.record_manual_sale_state` — the third and last door to ``sold``, the one the
sell-by-hand drawer goes through — did not, so an account sold by hand pointed at nothing.

`c1d7e4a90f56` recovered this once, from the same evidence, on the day the column was added.
It is run again here because the door that keeps re-opening the gap has only just been closed:
every hand sale recorded between that migration and this one is missing it again. On the
machine that found this, that is one account — `+584244951134`, sold this morning.

Only ever fills a NULL, and only from a sale that already names an offer. Reversible: the
``downgrade`` clears only the rows this filled, identified the same way.

Revision ID: b7c5e91a04d2
Revises: a3f6d20b8c41
Create Date: 2026-09-10 17:20:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "b7c5e91a04d2"
down_revision: str | None = "a3f6d20b8c41"
branch_labels = None
depends_on = None

#: The offer the sale on this account was written from. One sale per (buyer, phone) is a
#: unique index, and the newest is the one that ended the account.
SOLD_BY = """
    SELECT s.offer_id FROM sales s
     WHERE s.account_phone = accounts.phone AND s.offer_id IS NOT NULL
     ORDER BY s.sold_at DESC, s.id DESC LIMIT 1
"""


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE accounts SET sold_offer_id = ({SOLD_BY})
         WHERE availability = 'sold' AND sold_offer_id IS NULL AND EXISTS ({SOLD_BY})
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE accounts SET sold_offer_id = NULL
         WHERE availability = 'sold'
           AND sold_offer_id IS NOT NULL
           AND sold_offer_id = ({SOLD_BY})
        """
    )
