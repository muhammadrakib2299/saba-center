"""a sold row keeps no waiting fate

`sold` is terminal, and a terminal row must carry no reason for having been *parked*. Three
doors reach `sold`: settlement, a hand sale, and reconciliation from the buyer's own message.
The first two cleared `disposition`/`held_reason`; **reconciliation cleared none of the parked
fields**, so a number sitting in `2FA Waiting` (`quarantined · waiting · twofa_reset`) that the
buyer then paid for became `sold` while keeping `disposition = waiting`, `waiting_kind =
twofa_reset` and `waiting_until`. All three doors now clear all four fields on the way to
`sold`; this migration is for the rows already through the gap.

On the operator's own database that is **seventeen** rows: 9 `sold · waiting · twofa_reset`
(the reset that ran after the sale — which is also why ten `reset_cloud_password` tasks died
reading *"A sold account is not ours to touch."*), 1 `sold · dead · twofa_reset`, and 7
`sold · dead`. The last eight matter most: the Dead tab filters on `disposition = 'dead'` with
no `availability` constraint, so a `sold · dead` row shows up under **both** Sold **and** Dead —
a sold number reading as dead stock. This tidies all of them so a terminal row stops reading as
parked/dead stock and no future query on `disposition`/`waiting_kind` alone can miscount it.

Money is untouched: this changes only the parked/fate columns, never the sale, the price, or
`sold_offer_id`. `availability` stays `sold`.

Revision ID: a9d3f1c72e64
Revises: 6e2156a08d53
Create Date: 2026-09-18 12:30:00.000000
"""

from __future__ import annotations

from alembic import op

import app.server.infra.db  # noqa: F401  — custom UtcDateTime type

revision = "a9d3f1c72e64"
down_revision = "6e2156a08d53"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    # Idempotent: a row already clean matches nothing. Only sold rows, and only the four
    # fields that mean "parked" — never the sale itself.
    bind.exec_driver_sql(
        "UPDATE accounts "
        "SET disposition = NULL, held_reason = NULL, "
        "    waiting_until = NULL, waiting_kind = NULL "
        "WHERE availability = 'sold' "
        "  AND (disposition IS NOT NULL OR held_reason IS NOT NULL "
        "       OR waiting_until IS NOT NULL OR waiting_kind IS NOT NULL)"
    )


def downgrade() -> None:
    """Deliberately does nothing.

    There is no earlier value worth restoring: these columns described a *parked* state that a
    terminal `sold` row should never have carried, and re-writing them would reintroduce the
    fault (a sold row reading as waiting stock, a reset queued against it) rather than reverse
    anything.
    """
