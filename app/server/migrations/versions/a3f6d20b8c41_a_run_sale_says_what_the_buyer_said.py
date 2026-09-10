"""a run sale says what the buyer said

``Sale.raw_price_line`` is the sentence behind the figure, and it is what the *Buyer said*
column reads on Sales and on Inventory's Sold view. Reconciliation has written it since P2,
off the credit it reads out of a chat. `settlement.settle` — the path **every automated sale**
goes through — passed ``raw_price_line=None`` while the buyer's own receipt sat in that
offer's transcript, one table away.

So a run sale read *nothing recorded* for ever. On the machine that found this, three of the
four numbers sold on 10 September said it, and the fourth spoke only because it was sold by
hand and the operator typed a note.

The code now writes it going forward. This fills in what the record already holds and only
that:

    a sale with no sentence  +  a transcript on its own offer carrying the buyer's reply
    -> that reply is what the buyer said

Deliberately conservative, the same three ways as `f1a5b3c07e64`:

* **It only ever fills a NULL.** A sale that already carries a sentence carries the better
  one — reconciliation wrote it from the buyer's own credit.
* **It claims nothing it cannot show.** A sale whose offer kept no transcript, or whose
  transcript holds an empty reply, stays NULL and goes on reading *nothing recorded*, which
  is true.
* **It is reversible.** ``downgrade`` clears only the rows this filled, identified the same
  way.

Revision ID: a3f6d20b8c41
Revises: c4e8a1f60b93
Create Date: 2026-09-10 17:10:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "a3f6d20b8c41"
down_revision: str | None = "c4e8a1f60b93"
branch_labels = None
depends_on = None

#: The reply this app stored for the offer the sale was written from. `transcripts.offer_id`
#: is unique, so there is at most one, and `substr` matches the 500 characters the two live
#: call sites already truncate to.
SAID = """
    SELECT substr(t.raw_reply, 1, 500)
      FROM transcripts t
     WHERE t.offer_id = sales.offer_id
       AND t.raw_reply IS NOT NULL
       AND trim(t.raw_reply) <> ''
"""


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE sales
           SET raw_price_line = ({SAID})
         WHERE raw_price_line IS NULL
           AND offer_id IS NOT NULL
           AND EXISTS ({SAID})
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE sales
           SET raw_price_line = NULL
         WHERE raw_price_line IS NOT NULL
           AND offer_id IS NOT NULL
           AND raw_price_line = ({SAID})
        """
    )
