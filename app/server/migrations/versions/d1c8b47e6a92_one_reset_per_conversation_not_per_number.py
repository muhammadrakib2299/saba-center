"""one reset per conversation, not per number

TG GET's dialogue opens with `/start` and waits for the menu. `/start` is a **reset**: it puts
the bot back at the top of its own flow so the number cannot land in whatever the bot was left
in. That is worth doing — it is the guard that caught this bot sitting in its withdraw flow on
2026-09-01, where it answered a phone number with *"Sorry, this is not a valid address USDT"*.

It is worth doing **once per conversation**, not once per number. On the operator's first
fully automated three-account run every offer opened with the same two steps against a bot the
run had already greeted, and the round trip cost 2 seconds at best and 11 on one of them —
three times over, to re-read a menu that had not changed.

Both steps are now marked `once_per_run`, which the interpreter skips when the run has already
been through an account. Skipping is safe in a specific way rather than a hopeful one: if the
bot *has* drifted into another flow, the number is answered with something the markers do not
know, `buyer_acknowledged` stays false, and **no login code is sent** — so the account is not
handed over, which is exactly what happened in the withdraw-flow case.

TG-Lion is deliberately untouched. Its opener is `/sell`, which is not a reset but the command
that starts one sale, and it is needed for every number. That difference is why this lives in
the buyer's own dialogue (**D17**) and not as a rule in the interpreter.

Only the two opening steps are rewritten, matched on their shape, and only for `tg_get2` — a
dialogue an operator has edited by hand keeps whatever they made it.

Revision ID: d1c8b47e6a92
Revises: c9e4b1f83d70
Create Date: 2026-09-02 09:20:00.000000
"""

from __future__ import annotations

import json

from alembic import op

revision = "d1c8b47e6a92"
down_revision = "c9e4b1f83d70"
branch_labels = None
depends_on = None


def _rewrite(mark: bool) -> None:
    conn = op.get_bind()
    row = conn.exec_driver_sql("SELECT id, dialogue FROM buyers WHERE key = 'tg_get2'").fetchone()
    if row is None or not row[1]:
        return
    try:
        steps = json.loads(row[1]) if isinstance(row[1], str) else row[1]
    except (TypeError, ValueError):
        return
    if not isinstance(steps, list):
        return

    changed = False
    for step in steps:
        if not isinstance(step, dict):
            continue
        opener = step.get("step") == "send" and step.get("text") == "/start"
        prompt = step.get("step") == "await" and step.get("kind") == "prompt"
        if not (opener or prompt):
            continue
        if mark and not step.get("once_per_run"):
            step["once_per_run"] = True
            changed = True
        elif not mark and step.pop("once_per_run", None) is not None:
            changed = True

    if changed:
        conn.exec_driver_sql(
            "UPDATE buyers SET dialogue = ? WHERE id = ?",
            (json.dumps(steps), row[0]),
        )


def upgrade() -> None:
    _rewrite(mark=True)


def downgrade() -> None:
    _rewrite(mark=False)
