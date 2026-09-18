"""a run counts what its buyer said later

A run wrote its counters while it was alive and never again, while the buyer's own word about its
numbers arrives on the buyer's clock: TG-LioN credits eighteen hours after its receipt, TG GET can
refuse a minute after the run has moved on. Reconciliation writes that word onto the offer, and
from §257 on it also recounts the offer's run (``selling.follow_late_verdicts``). This is for the
rows written before that: every finished run recounted from its offers as they stand.

On the operator's laptop, 2026-09-18: **30 runs** (plus 5 hand-sale rows), **14** of whose rows
disagreed with their own offers — a stored ``sold`` totalling **3** where the buyers had since
credited **31** — in ``sold``, ``unknown``, ``failed`` and ``earned_cents``. ``offered`` agreed
everywhere, which is the check that every offer a run made is a row.

The arithmetic is ``selling.recount``'s, restated in SQL because a migration is frozen at the day
it was written and the service is not. ``tests/test_a_run_hears_what_the_buyer_said_later.py``
runs this file's own :data:`RECOUNT` beside the service and requires the two to agree.

* ``sold`` / ``duplicate`` / ``unknown`` — offers with that verdict.
* ``failed`` — ``failed`` and ``rejected`` together, as the run has always counted them.
* ``earned_cents`` — over the sold offers: the newest sale's price where there is a sale, zero
  where that sale was refused, and the offer's own price only where no sale was ever booked.

A run still going (queued · running · paused · stopping) is left to its own task, exactly as the
service leaves it: its closing block recounts from the offers when it ends.

Revision ID: 473c16eecb5b
Revises: c3f7a1e94b26
Create Date: 2026-09-18 08:30:00.000000
"""

from __future__ import annotations

from alembic import op

revision = "473c16eecb5b"
down_revision = "c3f7a1e94b26"
branch_labels = None
depends_on = None

#: One statement, so a test can run the very text the upgrade runs.
RECOUNT = """
UPDATE sell_runs SET
    offered = (SELECT count(*) FROM offers o WHERE o.run_id = sell_runs.id),
    sold = (
        SELECT count(*) FROM offers o WHERE o.run_id = sell_runs.id AND o.verdict = 'sold'
    ),
    duplicate = (
        SELECT count(*) FROM offers o WHERE o.run_id = sell_runs.id AND o.verdict = 'duplicate'
    ),
    failed = (
        SELECT count(*) FROM offers o
        WHERE o.run_id = sell_runs.id AND o.verdict IN ('failed', 'rejected')
    ),
    unknown = (
        SELECT count(*) FROM offers o WHERE o.run_id = sell_runs.id AND o.verdict = 'unknown'
    ),
    earned_cents = (
        SELECT coalesce(sum(
            CASE
                WHEN s.id IS NULL THEN coalesce(o.price_cents, 0)
                WHEN s.rejected_at IS NOT NULL THEN 0
                ELSE coalesce(s.price_cents, 0)
            END
        ), 0)
        FROM offers o
        LEFT JOIN sales s ON s.id = (SELECT max(s2.id) FROM sales s2 WHERE s2.offer_id = o.id)
        WHERE o.run_id = sell_runs.id AND o.verdict = 'sold'
    )
WHERE state NOT IN ('queued', 'running', 'paused', 'stopping')
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(RECOUNT)


def downgrade() -> None:
    """Deliberately does nothing.

    The values this overwrote were the counters of a run that stopped listening when it ended —
    a snapshot, not a fact anybody chose. Writing them back would restore ``sold = 0`` over
    credited sales, which is not a reversal but the fault again.
    """
