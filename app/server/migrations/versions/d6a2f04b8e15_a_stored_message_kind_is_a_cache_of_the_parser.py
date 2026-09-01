"""re-read the buyer record with the parser as it stands today

`buyer_messages.event_kind` is written once, when the message is stored, by whatever
`parse_event` knew at that moment — and nothing has ever re-derived it. `reconcile_from_record`
then selects on `event_kind IN ('sold','received','rejected','blocked','frozen')`, so a message
stamped `NULL` is invisible to reconciliation **for ever**, however many patterns are added
afterwards.

That is why BOT - STAR showed 1,673 messages on its Buyer history tab and **zero sales**. Its
`🎉 Congratulations, number +66820937389 confirmed` lines were stored while the parser had no
BOT - STAR patterns at all (the buyer was inactive until 2026-09-01, SESSION §100), so every one
of them carries `event_kind = NULL`. Giving the parser the patterns did not, and could not,
reach them.

On the office desktop this fills:

    botstar   148 received · 140 sold · 18 rejected     (watermark 0 — all still to be read)
    tg_get2    24 rejected  ("Number verification expired..", the §101 pattern)
    tglion      0

**Only ever fills a blank.** Every difference measured on real data was `NULL → something`, so
that rule loses nothing here — and it means a pattern that is later narrowed can never erase a
kind a message already had, which would hide a real sale from reconciliation. A wrong stored
kind is a different problem and needs a person, not a sweep.

The watermarks are deliberately **not** rewound. BOT - STAR has none (it was never reconciled),
so its whole record is read on the next pass. TG GET's 24 refusals sit below its watermark, and
re-reading them would achieve nothing — a refusal never creates a sale, it only marks one that
exists, and none of those 24 numbers has a sale row. Rewinding would re-insert every
`BuyerBalanceRow` in the range for no gain.

Revision ID: d6a2f04b8e15
Revises: c4d8b1e73f20
Create Date: 2026-09-01 19:05:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "d6a2f04b8e15"
down_revision: str | None = "c4d8b1e73f20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.server.services.buyer_history import _annotate

    bind = op.get_bind()
    rows = bind.exec_driver_sql(
        "SELECT id, text FROM buyer_messages "
        "WHERE outgoing = 0 AND event_kind IS NULL AND text IS NOT NULL AND text != ''"
    ).fetchall()

    for message_id, text in rows:
        kind, phone, cents = _annotate(str(text))
        if kind is None:
            continue
        bind.exec_driver_sql(
            "UPDATE buyer_messages SET event_kind = ?, event_phone = ?, price_cents = ? "
            "WHERE id = ?",
            (kind, phone, cents, message_id),
        )


def downgrade() -> None:
    """Deliberately does nothing.

    The kind is derived from the message text, not entered, so there is no prior value to
    restore — the prior value was the absence this migration exists to correct. Clearing them
    again would only re-hide real sales from reconciliation.
    """
