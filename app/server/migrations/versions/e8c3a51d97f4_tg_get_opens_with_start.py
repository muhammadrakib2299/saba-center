"""a bot chat has no fresh start, so TG GET's dialogue asks for one

The first live run, 2026-09-01, sent `+4915905471498` to TG GET and was answered
**"Sorry, this is not a valid address USDT"**. Nothing was wrong with the number. The
conversation was simply where the previous one had left it — in the bot's withdraw flow,
waiting for a payout wallet — and a phone number arriving there reads as an address.

`entry` has said *"send the account — /start answers 'To start, send the default account'"*
since the buyer was first recorded, and every completed sale in the 90-day transcript opens
the same way:

    /start   ->  "Welcome to the account receiving bot! - To start, send the default account"
    /sell    ->  (an error; this bot has no /sell — it is TG-Lion habit, and harmless)
    +number  ->  "- Account received - Number - +14734046716 [ GD ] - Price ( 0.50 )"

Only `/start` matters, so only `/start` is added, followed by a short `await` so the number
cannot overtake the reset. That `await` also gives a dry run something real to rehearse:
before this, TG GET's script began at `submit_account`, which a dry run skips, so the
rehearsal sent nothing at all and proved nothing.

This is TG GET's opener, not a rule for every buyer — each bot has its own workflow, wording
and menu (**D17**). TG-Lion already opens with `/sell`; BOT - STAR's own opener is not
established and is deliberately left alone.

`seed_buyers` never touches an existing row — operator edits win — so the seed change cannot
reach a database that already has this buyer, and the seed is where the fix would otherwise
have stopped.

Revision ID: e8c3a51d97f4
Revises: d6a2f04b8e15
Create Date: 2026-09-01 20:15:00.000000
"""

from __future__ import annotations

import json

from alembic import op

revision: str = "e8c3a51d97f4"
down_revision: str | None = "d6a2f04b8e15"
branch_labels = None
depends_on = None

OPENER: list[dict] = [
    {"step": "send", "text": "/start"},
    {"step": "await", "kind": "prompt", "timeout_s": 20},
]


def _dialogue(bind) -> list | None:
    row = bind.exec_driver_sql("SELECT dialogue FROM buyers WHERE key = 'tg_get2'").fetchone()
    if row is None or not row[0]:
        return None
    try:
        steps = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    except (TypeError, ValueError):
        return None
    return steps if isinstance(steps, list) else None


def _write(bind, steps: list) -> None:
    bind.exec_driver_sql(
        "UPDATE buyers SET dialogue = ? WHERE key = 'tg_get2'", (json.dumps(steps),)
    )


def upgrade() -> None:
    bind = op.get_bind()
    steps = _dialogue(bind)
    if not steps:
        return
    # Only ever prepends, and only to the shape the seed left. A dialogue an operator has
    # rewritten, or one already carrying the opener, is theirs and is left exactly as it is.
    if str(steps[0].get("step", "")) != "submit_account":
        return
    _write(bind, OPENER + steps)


def downgrade() -> None:
    bind = op.get_bind()
    steps = _dialogue(bind)
    if not steps or steps[: len(OPENER)] != OPENER:
        return
    _write(bind, steps[len(OPENER) :])
