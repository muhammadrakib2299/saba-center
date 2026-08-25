"""reseed the buyer dialogues that were inferred rather than observed

``seed_buyers`` deliberately never overwrites an existing buyer — operator edits win. That
also means a correction to the seed never reaches a database that was seeded earlier, and
the TG-Lion and TG GET rows still carry workflows that were *guessed* in P2.

SESSION.md §24 observed both for real on 2026-08-25:

  TG GET   +963992400915  ->  "The code sent to number +963992400915"
  TG-Lion  +4915157863848 -> 92541 -> "Account Received completed-[DE] ... 18 hrs"

Two things were wrong. TG-Lion's flow has no *Sell Account* button in it at all, and neither
dialogue ever sent the login code both bots wait for — an automated run would stall right
after the number. TG-Lion's price command is also changed to `/start`, which returns the
payout list directly instead of opening a Sell|Buy menu.

Applied **only** where the stored value still equals the old seeded default, so anything the
operator has edited is left exactly as it is.

Revision ID: c3a81f24d7b0
Revises: b7e3d90c14aa
Create Date: 2026-08-25 15:30:00.000000
"""

from __future__ import annotations

import json

from alembic import op

revision: str = "c3a81f24d7b0"
down_revision: str | None = "b7e3d90c14aa"
branch_labels = None
depends_on = None

OLD_TGLION_DIALOGUE = [
    {"step": "press", "button": "Sell Account"},
    {"step": "submit_account"},
    {"step": "await_final", "timeout_s": 600},
    {"step": "classify"},
]
NEW_TGLION_DIALOGUE = [
    {"step": "submit_account"},
    {"step": "read_otp"},
    {"step": "await_final", "timeout_s": 600},
    {"step": "classify"},
]
OLD_TGGET_DIALOGUE = [
    {"step": "submit_account"},
    {"step": "await", "kind": "received", "timeout_s": 60},
    {"step": "capture", "field": "quoted_price"},
    {"step": "capture", "field": "verification_deadline"},
    {"step": "sign_out_required"},
    {"step": "await_final", "timeout_s": 3600},
    {"step": "classify"},
]
NEW_TGGET_DIALOGUE = [
    {"step": "submit_account"},
    {"step": "await", "kind": "code_requested", "timeout_s": 60},
    {"step": "read_otp"},
    {"step": "await", "kind": "received", "timeout_s": 120},
    {"step": "capture", "field": "quoted_price"},
    {"step": "capture", "field": "verification_deadline"},
    {"step": "sign_out_required"},
    {"step": "await_final", "timeout_s": 3600},
    {"step": "classify"},
]


def _swap_dialogue(bind, key: str, expected: list, replacement: list) -> None:
    row = bind.exec_driver_sql("SELECT dialogue FROM buyers WHERE key = ?", (key,)).fetchone()
    if row is None or row[0] is None:
        return
    try:
        current = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    except (TypeError, ValueError):
        return
    if current != expected:
        return  # edited by the operator, or already migrated — leave it alone
    bind.exec_driver_sql(
        "UPDATE buyers SET dialogue = ? WHERE key = ?", (json.dumps(replacement), key)
    )


def _swap_prices_command(bind, key: str, expected: str, replacement: str) -> None:
    row = bind.exec_driver_sql("SELECT commands FROM buyers WHERE key = ?", (key,)).fetchone()
    if row is None or row[0] is None:
        return
    try:
        commands = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    except (TypeError, ValueError):
        return
    if not isinstance(commands, dict) or commands.get("prices") != expected:
        return
    commands["prices"] = replacement
    bind.exec_driver_sql(
        "UPDATE buyers SET commands = ? WHERE key = ?", (json.dumps(commands), key)
    )


def upgrade() -> None:
    bind = op.get_bind()
    _swap_dialogue(bind, "tglion", OLD_TGLION_DIALOGUE, NEW_TGLION_DIALOGUE)
    _swap_dialogue(bind, "tg_get2", OLD_TGGET_DIALOGUE, NEW_TGGET_DIALOGUE)
    _swap_prices_command(bind, "tglion", "/list", "/start")


def downgrade() -> None:
    bind = op.get_bind()
    _swap_dialogue(bind, "tglion", NEW_TGLION_DIALOGUE, OLD_TGLION_DIALOGUE)
    _swap_dialogue(bind, "tg_get2", NEW_TGGET_DIALOGUE, OLD_TGGET_DIALOGUE)
    _swap_prices_command(bind, "tglion", "/start", "/list")
