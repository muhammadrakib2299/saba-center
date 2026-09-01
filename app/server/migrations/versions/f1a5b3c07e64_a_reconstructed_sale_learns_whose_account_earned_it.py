"""a reconstructed sale learns whose account earned it

`offers.seller_account_id` has existed since a run needed to know which connected account
sent the number. Reconciliation never filled it: `ingest` is handed the account whose history
it is reading, stamps it on the message and on the balance, and then called `_apply` without
it — so every offer rebuilt from a buyer's own messages was written anonymous.

That cost nothing until an operator swapped Telegram accounts. `sellers.delete_account`
keeps the sales of a deleted account deliberately — *"a run or an offer is the ledger's
fact"* — and with no attribution on them, the old account's takings became indistinguishable
from the new one's. On the machine that found this, the Buyers page reported **263 sales**
against TG-Lion while TG-Lion's own books said **31**: both numbers correct, about different
accounts, with nothing on the page or in the database able to separate them.

The code now records it going forward. This fills in what can still be recovered from the
record already held, and only that:

    an offer with no seller  +  a message read through some account, from the same buyer,
                                naming the same number, read as `sold`
    -> that account earned this sale

Deliberately conservative in three ways:

* **It only ever fills a NULL.** An offer made by a live run already knows whose account sent
  the number, and that is the better fact than whoever read the history afterwards.
* **It claims nothing it cannot show.** A sale whose originating messages are gone — because
  the account that read them was deleted, which is exactly the case that prompted this — stays
  NULL. NULL now means *"not traceable to an account this app still holds"*, which is a true
  and useful thing for a page to say, and much better than a guess.
* **It is reversible.** `downgrade` clears only the rows this filled, identified the same way.

Revision ID: f1a5b3c07e64
Revises: e8c3a51d97f4
Create Date: 2026-09-02 02:40:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "f1a5b3c07e64"
down_revision: str | None = "e8c3a51d97f4"
branch_labels = None
depends_on = None

#: The join that answers "whose history recorded this sale?". `event_kind = 'sold'` is the
#: credit itself — the message that made the sale — rather than a receipt or a price quote,
#: which several accounts may each have seen for the same number.
MATCH = """
    SELECT m.seller_account_id
      FROM buyer_messages m
     WHERE m.seller_account_id IS NOT NULL
       AND m.buyer_id      = offers.buyer_id
       AND m.event_phone   = offers.account_phone
       AND m.event_kind    = 'sold'
     ORDER BY m.sent_at
     LIMIT 1
"""


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE offers
           SET seller_account_id = ({MATCH})
         WHERE seller_account_id IS NULL
           AND EXISTS ({MATCH})
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE offers
           SET seller_account_id = NULL
         WHERE seller_account_id IS NOT NULL
           AND seller_account_id = ({MATCH})
        """
    )
