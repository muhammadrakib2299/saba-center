"""BOT - STAR stops being inert

``seed_buyers`` never overwrites an existing buyer — operator edits win — so the correction
to the seed cannot reach a database that was seeded before it. The ``botstar`` row has been
there since the first seed carrying ``active = 0``, ``dialogue = NULL`` and the note
*"Entry: unknown — connected but never used"*, while the operator sold to that bot by hand
all along: 1,673 messages between 2026-06-03 and 09-01, and seven confirmed sales on the
morning of 09-01 alone.

What was read off those messages and the live chat:

* the entry is the **bare number** — ``/sell`` is echoed back as unknown input;
* the receipt is the *middle* of the hand-over, not the end. ``🇹🇭 Account +66… received!``
  arrives with *"To confirm the account, please log out then return to the bot and use the
  button below"*, and the button carries the offer (``You will get 0.32$``);
* the credit lands unprompted hours later — seven numbers handed over at 02:31 were all
  confirmed between 10:28 and 10:34;
* prices come from ``/cap``;
* two-step must be **off**, the opposite of TG-Lion.

Applied only where the row still holds the inert seeded values, so anything already edited
is left exactly as it is. Markers are not inserted here: ``seed_buyers`` now backfills them
at startup for any buyer that has none, which is the same guard from the other direction.

Revision ID: a7f3c81e40d2
Revises: d4a7f1b60e29
Create Date: 2026-09-01 16:20:00.000000
"""

from __future__ import annotations

import json

from alembic import op

revision: str = "a7f3c81e40d2"
down_revision: str | None = "d4a7f1b60e29"
branch_labels = None
depends_on = None

OLD_COMMANDS = {"start": "/start", "cancel": "/cancel"}
NEW_COMMANDS = {
    "start": "/start",
    "cancel": "/cancel",
    "prices": "/cap",
    "help": "/help",
    "wallet": "/coin",
    "confirm_button": "You will get",
}

NEW_DIALOGUE = [
    {"step": "submit_account"},
    {"step": "await", "kind": "received", "timeout_s": 120},
    {"step": "capture", "field": "quoted_price"},
    {"step": "sign_out_required"},
    {"step": "classify"},
]

NEW_NOTES = (
    "Entry: send the number — /sell is not a command here, the bot echoes it back\n"
    "Prices: /cap\n"
    "Channel: https://t.me/+WvuURnelU2kzM2Rk\n"
    "Reads the number, acknowledges it, and pays only once our session is gone: 'To confirm "
    "the account, please log out then return to the bot and use the button below'. The button "
    "carries the price. So the receipt is the middle of the hand-over, not the end — sign out, "
    "then press. The credit arrives unprompted hours later and reconciliation reads it. 2FA "
    "must be OFF (the opposite of TG-Lion): it refuses the account until two-step is "
    "cancelled. Sometimes asks for the login code instead of a sign-out, when it holds no "
    "session for the number yet."
)


def _row(bind):
    return bind.exec_driver_sql(
        "SELECT dialogue, active, commands FROM buyers WHERE key = 'botstar'"
    ).fetchone()


def _loads(value):
    if value is None:
        return None
    try:
        return json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return None


def upgrade() -> None:
    bind = op.get_bind()
    row = _row(bind)
    if row is None:
        return  # nothing seeded here yet; the seed itself now carries all of this
    dialogue, active, commands = row
    # Only the untouched inert row. A dialogue already present, or the buyer already active,
    # means somebody has configured this — leave it.
    if _loads(dialogue) is not None or bool(active):
        return
    if _loads(commands) not in (None, OLD_COMMANDS):
        return

    bind.exec_driver_sql(
        "UPDATE buyers SET dialogue = ?, commands = ?, active = 1, requires_sign_out = 1, "
        "signout_on_duplicate = 0, expects_otp = 0, verification_seconds = ?, notes = ?, "
        "live_runs_enabled = 0 WHERE key = 'botstar'",
        (json.dumps(NEW_DIALOGUE), json.dumps(NEW_COMMANDS), 12 * 3600, NEW_NOTES),
    )


def downgrade() -> None:
    bind = op.get_bind()
    row = _row(bind)
    if row is None:
        return
    dialogue, _active, _commands = row
    if _loads(dialogue) != NEW_DIALOGUE:
        return  # edited since; not ours to undo
    bind.exec_driver_sql(
        "UPDATE buyers SET dialogue = NULL, commands = ?, active = 0, requires_sign_out = 0, "
        "signout_on_duplicate = 1, verification_seconds = NULL, "
        "notes = 'Entry: unknown — connected but never used' WHERE key = 'botstar'",
        (json.dumps(OLD_COMMANDS),),
    )
