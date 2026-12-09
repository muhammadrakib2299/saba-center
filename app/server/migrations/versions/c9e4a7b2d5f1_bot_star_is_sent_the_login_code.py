"""BOT - STAR is sent the login code it asks for

No run ever sold to BOT - STAR. Its dialogue sent the number and waited for the receipt, and the
receipt never came, because the bot asks for the login code first and waits for it:

    +number          ->  "- Enter the code sent to the number +32479014386 . /cancel"
    <login code>     ->  the same bubble, edited: "🇧🇪 Account +32479014386 received! ..."

The first reading of the record (2026-09-01) missed this because a stored message keeps only its
last words: the code request had already become the receipt, so the receipt seemed to answer the
number directly and the code request looked like a rare other path. Read again on 2026-12-09
from 3,273 messages: 143 times *number, receipt, code*, never once *number, code request, code*.

The dialogue now opens with ``/start`` (sent by the operator before every number), waits for the
code request, reads and sends the code, then waits for the receipt. ``close_code_prompt`` is
added to the commands: ``/cancel`` after an offer that leaves the code prompt unanswered, which
otherwise reads the next number as a wrong code.

Applied only where the row still holds the dialogue ``a7f3c81e40d2`` (and the seed) wrote, so a
dialogue somebody changed is left exactly as it is. ``expects_otp`` follows the dialogue, as
the seed derives it.

The verification window goes from 12h to 25h where it is still the seeded 12h: of 174
confirmations on the operator's account, 25 came at 24.0-25.1h and two at 48h, and at 12h each
of them rang the bell as overdue a day before it was. Its own condition, since an operator may
have changed one and not the other.

Revision ID: c9e4a7b2d5f1
Revises: b6d1e8f3a9c2
Create Date: 2026-12-09 12:00:00.000000
"""

from __future__ import annotations

import json

from alembic import op

revision: str = "c9e4a7b2d5f1"
down_revision: str | None = "b6d1e8f3a9c2"
branch_labels = None
depends_on = None

OLD_DIALOGUE = [
    {"step": "submit_account"},
    {"step": "await", "kind": "received", "timeout_s": 120},
    {"step": "capture", "field": "quoted_price"},
    {"step": "sign_out_required"},
    {"step": "classify"},
]

NEW_DIALOGUE = [
    {"step": "send", "text": "/start"},
    {"step": "await", "kind": "prompt", "timeout_s": 20},
    {"step": "submit_account"},
    {"step": "await", "kind": "code_requested", "timeout_s": 60},
    {"step": "read_otp"},
    {"step": "await", "kind": "received", "timeout_s": 120},
    {"step": "capture", "field": "quoted_price"},
    {"step": "sign_out_required"},
    {"step": "classify"},
]

OLD_WINDOW = 12 * 3600
NEW_WINDOW = 25 * 3600

CLOSE_KEY = "close_code_prompt"
CLOSE_COMMAND = "/cancel"

OLD_NOTE = (
    "Sometimes asks for the login code instead of a sign-out, when it holds no session for "
    "the number yet."
)
NEW_NOTE = (
    "Always asks for the login code first ('Enter the code sent to the number'), then edits "
    "that message into the receipt or a refusal once the code is in."
)


def _loads(value):
    if value is None:
        return None
    try:
        return json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return None


def _row(bind):
    return bind.exec_driver_sql(
        "SELECT dialogue, commands, notes FROM buyers WHERE key = 'botstar'"
    ).fetchone()


def _window(bind, old: int, new: int) -> None:
    bind.exec_driver_sql(
        "UPDATE buyers SET verification_seconds = ? WHERE key = 'botstar' "
        "AND verification_seconds = ?",
        (new, old),
    )


def upgrade() -> None:
    bind = op.get_bind()
    row = _row(bind)
    if row is None:
        return  # not seeded here yet; the seed itself now carries all of this
    _window(bind, OLD_WINDOW, NEW_WINDOW)
    dialogue, commands, notes = row
    if _loads(dialogue) != OLD_DIALOGUE:
        return  # changed since the seed: somebody's, not ours to rewrite
    commands = _loads(commands) or {}
    if not isinstance(commands, dict):
        commands = {}
    commands.setdefault(CLOSE_KEY, CLOSE_COMMAND)
    notes = (notes or "").replace(OLD_NOTE, NEW_NOTE)
    bind.exec_driver_sql(
        "UPDATE buyers SET dialogue = ?, commands = ?, expects_otp = 1, notes = ? "
        "WHERE key = 'botstar'",
        (json.dumps(NEW_DIALOGUE), json.dumps(commands), notes),
    )


def downgrade() -> None:
    bind = op.get_bind()
    row = _row(bind)
    if row is None:
        return
    _window(bind, NEW_WINDOW, OLD_WINDOW)
    dialogue, commands, notes = row
    if _loads(dialogue) != NEW_DIALOGUE:
        return  # edited since; not ours to undo
    commands = _loads(commands) or {}
    if isinstance(commands, dict) and commands.get(CLOSE_KEY) == CLOSE_COMMAND:
        commands.pop(CLOSE_KEY)
    notes = (notes or "").replace(NEW_NOTE, OLD_NOTE)
    bind.exec_driver_sql(
        "UPDATE buyers SET dialogue = ?, commands = ?, expects_otp = 0, notes = ? "
        "WHERE key = 'botstar'",
        (json.dumps(OLD_DIALOGUE), json.dumps(commands), notes),
    )
