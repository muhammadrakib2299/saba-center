"""a waiting row with no date gets one

`services/inventory.set_availability` now refuses to store a *Waiting* fate without a date,
because a row with no date is invisible to the only job that releases one: `possession.sweep`
selects on ``waiting_until IS NOT NULL``. That closes the hole for everything written from
here on. This migration is for the rows already through it.

On the operator's own database that is exactly one — ``+584247813563``, set aside by hand on
2026-09-10 at 23:33 UTC with the fate grid's one-click *Waiting* button, which sends no date
(``BulkAction.until`` defaults to null). It had been sitting there ever since, and would have
sat there for ever: fourteen neighbours parked by the cloud-password reset all carried
Telegram's seven-day date and swept correctly, so nothing about the mechanism looked wrong.

**The date is measured from when the account was parked, not from now.** The operator's click
meant "seven days", and seven days from the click is what they meant — a row parked five days
ago is two days from coming back, not nine. A repair dated from *now* would silently add the
whole delay again for every row it touched, which on a slow-noticed fault is the difference
between a stranded account and a re-stranded one.

A row whose seven days have already passed comes due at the next hourly sweep, which is the
correct reading of a wait that expired while nothing was watching. Release puts it back to
``sellable`` and queues a re-verification, so Telegram gets the last word on whether the
account is still worth anything — including ``+584247813563``, whose six reset attempts all
died against ``ResetPasswordRequest`` on a frozen account.

Revision ID: d4e9b3a71c58
Revises: c3f7a9d21b64
Create Date: 2026-09-15 00:44:00.000000
"""

from __future__ import annotations

from datetime import datetime, timedelta

from alembic import op

import app.server.infra.db  # noqa: F401  — custom UtcDateTime type

revision = "d4e9b3a71c58"
down_revision = "c3f7a9d21b64"
branch_labels = None
depends_on = None

#: The same seven days `inventory.HAND_WAIT` gives a dateless Waiting fate from here on.
HAND_WAIT = timedelta(days=7)


def upgrade() -> None:
    from app.server.infra.db import iso_millis, utcnow

    bind = op.get_bind()
    rows = bind.exec_driver_sql(
        "SELECT id, updated_at FROM accounts "
        "WHERE disposition = 'waiting' AND waiting_until IS NULL AND deleted_at IS NULL"
    ).fetchall()

    for account_id, updated_at in rows:
        parked = _parse(updated_at) or utcnow()
        bind.exec_driver_sql(
            "UPDATE accounts SET waiting_until = ? WHERE id = ?",
            (iso_millis(parked + HAND_WAIT), account_id),
        )


def _parse(value: object) -> datetime | None:
    """``updated_at`` is ISO-8601 text with a ``Z`` (``UtcDateTime``), and may be null."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def downgrade() -> None:
    """Deliberately does nothing.

    There is no earlier value to restore — the column was null, and null is the state this
    migration exists to make unreachable. Clearing these dates again would re-strand the very
    rows it repaired, which is not a reversal but a reintroduction of the fault.
    """
