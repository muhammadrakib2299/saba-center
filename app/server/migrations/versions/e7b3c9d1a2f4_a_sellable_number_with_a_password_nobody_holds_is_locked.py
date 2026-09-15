"""a sellable number with a password nobody holds is locked

`services/verification.verify_account` now parks an account as ``locked_2fa`` when the dial
that proves it signs in also finds a cloud password nobody here holds (**D84**). That closes
the hole for every verification from here on. This migration is for the rows already through
it.

The hole: verification has asked Telegram ``has_cloud_password`` on every alive dial since
**D59**, and wrote the answer to ``twofa_present`` — and nothing else. The availability came
from the dial's own outcome, which for a session that is already signed in is always
``alive``, so the account went to ``sellable`` carrying a flag that every later reader treats
as *not sellable*: the hourly reset sweep selects ``locked_2fa`` and never saw it, the 2FA
Waiting tab never listed it, and a run offered it until a buyer refused it for the password.
On the operator's laptop **29** accounts went through that state; on the desktop, whatever
this morning's import found.

**Repaired, not re-verified.** The flag was written by Telegram's own answer, so moving the
row to where that answer belongs is bookkeeping, not a verdict — the same reasoning as
``d4e9b3a71c58`` giving a dateless *Waiting* row its date. An account event says it happened
and a line on the row says why, in the shape every other note there uses. The hourly sweep
(``cloud_password.sweep``) then starts the reset like any other ``locked_2fa`` row, with the
switch's permission.

Revision ID: e7b3c9d1a2f4
Revises: d4e9b3a71c58
Create Date: 2026-09-15 14:10:00.000000
"""

from __future__ import annotations

import json

from alembic import op

import app.server.infra.db  # noqa: F401  — custom UtcDateTime type

revision = "e7b3c9d1a2f4"
down_revision = "d4e9b3a71c58"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.server.infra.db import iso_millis, utcnow

    bind = op.get_bind()
    now = utcnow()
    stamp = iso_millis(now)
    line = f"{now:%Y-%m-%d %H:%M}Z — Cloud password: found earlier; moved to 2FA Waiting (§236)"
    detail = json.dumps(
        {"reason": "a cloud password stands on it that nobody here holds — repaired by §236"}
    )

    rows = bind.exec_driver_sql(
        "SELECT id FROM accounts WHERE availability = 'sellable' AND twofa_present = 1 "
        "AND twofa_password_enc IS NULL AND deleted_at IS NULL"
    ).fetchall()

    for (account_id,) in rows:
        # The same columns `inventory.set_availability` clears on any move that is not a
        # hold or a fate, so the row is exactly what the app would have written itself.
        bind.exec_driver_sql(
            "UPDATE accounts SET availability = 'locked_2fa', disposition = NULL, "
            "waiting_until = NULL, waiting_kind = NULL, held_reason = NULL, updated_at = ?, "
            "notes = CASE WHEN notes IS NULL OR notes = '' THEN ? "
            "ELSE rtrim(notes) || char(10) || ? END WHERE id = ?",
            (stamp, line, line, account_id),
        )
        bind.exec_driver_sql(
            "INSERT INTO account_events (account_id, at, kind, from_state, to_state, actor, detail) "
            "VALUES (?, ?, 'resolved', 'sellable', 'locked_2fa', 'migration', ?)",
            (account_id, stamp, detail),
        )


def downgrade() -> None:
    """Deliberately does nothing.

    Putting these rows back to ``sellable`` would reintroduce the fault this migration exists
    to repair — a number a run will offer and a buyer will refuse. A row that should be stock
    again gets there the way every other ``locked_2fa`` row does: Telegram's *ok* on the reset.
    """
