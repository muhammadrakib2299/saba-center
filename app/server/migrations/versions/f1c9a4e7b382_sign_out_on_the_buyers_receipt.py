"""sign out when the buyer acknowledges the number, not when it finally pays

An automated run has never signed out of anything, and could not have. `settle()` — the only
`log_out()` call site — refuses any verdict that is not `sold` or `duplicate`, and neither
buyer's receipt classifies as either:

    TG-Lion  "Account Received completed-[US] … Sell price: 0.20 USD … 18 hrs"  -> unknown
    TG GET   "Account received … Price ( 0.65 ) … verified after 3600 seconds"  -> unknown

So the run ended, the account stayed signed in, and TG GET answered *"you have an active
session you haven't logged out from"* and never paid. TG-Lion's credit is eighteen hours out
and arrives through reconciliation, which has no sign-out either — leaving inventory reading
`sold` on an account whose session was still live. Every sale that has ever completed went
through the *manual* path, which signs out.

This adds the second door: `offers.handover_ack_at`, set from the buyer's own message naming
the number back to us. Evidence, never a marker — and it only opens the door for a buyer the
operator has marked `requires_sign_out`, which TG-Lion now is.

The cost is stated plainly because it is real: signing out on the receipt means signing out
*before* the money is confirmed, so a later `Freeze … No Add` destroys the account for
nothing. TG-Lion froze one of eight on 2026-08-24. The alternative is a deadlock in which
neither buyer ever pays, and the manual path has always accepted exactly this risk.

Revision ID: f1c9a4e7b382
Revises: e8b41c9d3a72
Create Date: 2026-08-25 21:40:00.000000
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "f1c9a4e7b382"
down_revision: str | None = "e8b41c9d3a72"
branch_labels = None
depends_on = None

#: "Cannot verify the number +…" with no reason. The existing blocked marker wants "the
#: account with number", so the short form matched nothing and classified as `unknown`.
NEW_MARKER = ("tg_get2", "rejected", "cannot verify the number", 0)


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def upgrade() -> None:
    with op.batch_alter_table("offers") as batch:
        batch.add_column(sa.Column("handover_ack_at", sa.String(32), nullable=True))

    bind = op.get_bind()
    # TG-Lion will not credit an account it cannot take over either. Applied only where the
    # flag is still the seeded default, so an operator who has already changed it wins.
    bind.exec_driver_sql(
        "UPDATE buyers SET requires_sign_out = 1 WHERE key = 'tglion' AND requires_sign_out = 0"
    )

    key, kind, pattern, is_regex = NEW_MARKER
    row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = ?", (key,)).fetchone()
    if row is None:
        return
    seen = bind.exec_driver_sql(
        "SELECT 1 FROM buyer_markers WHERE buyer_id = ? AND pattern = ?", (row[0], pattern)
    ).fetchone()
    if seen is None:
        bind.exec_driver_sql(
            "INSERT INTO buyer_markers (buyer_id, kind, pattern, is_regex, priority, "
            "enabled, source, created_by, created_at) "
            "VALUES (?, ?, ?, ?, 100, 1, 'captured', 'system', ?)",
            (row[0], kind, pattern, is_regex, _stamp()),
        )


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("UPDATE buyers SET requires_sign_out = 0 WHERE key = 'tglion'")
    key, _kind, pattern, _is_regex = NEW_MARKER
    row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = ?", (key,)).fetchone()
    if row is not None:
        bind.exec_driver_sql(
            "DELETE FROM buyer_markers WHERE buyer_id = ? AND pattern = ?", (row[0], pattern)
        )
    with op.batch_alter_table("offers") as batch:
        batch.drop_column("handover_ack_at")
