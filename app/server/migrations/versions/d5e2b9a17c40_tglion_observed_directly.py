"""correct TG-Lion from the bot itself, and answer the complaints the parser can now read

Everything here was read off `@TGLionAPI_bot` on 2026-08-25, command menu included:

    /start     Main menu            <- *not* the price list; this is the bug
    /sell      Sell account
    /list      List country prices  -> "Select price list type: Sell | Buy"
    /withdraw  Withdraw balance
    /payment   Top up balance
    /settings  My Profile

The previous migration set the price command to `/start` on the belief that it returned the
payout list. It returns the account menu, which contains no `$` at all — so the sync parsed
nothing, complained about nothing, and TG-Lion sat at "never" with an empty column while TG
GET filled in beside it. The list is `/list`, then the *Sell* button.

Two more corrections from the same session:

* `/sell` exists. The dialogue said it did not and went straight to the number.
* The receipt says "Country wait time: 18 hrs" and the Congrats line lands about that much
  later (+380969539213: received 16:58, credited 11:02 next day). `verification_seconds` was
  null, so every TG-Lion sale had no deadline to be late against.

Finally, the parse failures. 94 alerts said "unreadable" about lines the parser now reads —
TG-Lion brackets its flags, NewOne puts the flag last. Those are acknowledged rather than
deleted: the complaint was real when it was made (**B19**), it is just answered now.

Applied only where the stored value still equals what was seeded, so operator edits win.

Revision ID: d5e2b9a17c40
Revises: c3a81f24d7b0
Create Date: 2026-08-25 18:20:00.000000
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from alembic import op

revision: str = "d5e2b9a17c40"
down_revision: str | None = "c3a81f24d7b0"
branch_labels = None
depends_on = None

OLD_DIALOGUE = [
    {"step": "submit_account"},
    {"step": "read_otp"},
    {"step": "await_final", "timeout_s": 600},
    {"step": "classify"},
]
NEW_DIALOGUE = [
    {"step": "send", "text": "/sell"},
    {"step": "await", "kind": "prompt", "timeout_s": 60},
    {"step": "submit_account"},
    {"step": "read_otp"},
    {"step": "await", "kind": "received", "timeout_s": 180},
    {"step": "capture", "field": "quoted_price"},
    {"step": "capture", "field": "verification_deadline"},
    {"step": "await_final", "timeout_s": 600},
    {"step": "classify"},
]

OLD_COMMANDS = {"start": "/start", "settings": "/settings", "prices": "/start"}
NEW_COMMANDS = {
    "start": "/start",
    "sell": "/sell",
    "settings": "/settings",
    "prices": "/list",
    "withdraw": "/withdraw",
    "payment": "/payment",
}

#: The bot's own *Countries we buy* button opens this: t.me/TGLion_API, 209,560 subscribers,
#: one country per post — `+964 | 🇮🇶 | Iraq | 1.4$`. Telethon's bare channel id, the same
#: form the NewOne row already uses.
CHANNEL_PEER_ID = 2335370166
CHANNEL_TITLE = "TG-Lion We buy from you"
CHANNEL_HANDLE = "TGLion_API"

NEW_MARKERS = (
    ("country_full", "this country is full", 0),
    ("needs_2fa", r"send\s+password\s*\[?\s*two[\s-]*step", 1),
)


def _stamp() -> str:
    """The same shape ``UtcDateTime`` writes — ISO-8601 with a ``Z``, milliseconds only.

    A raw INSERT bypasses the type decorator, and a stray ``+00:00`` here would read back
    fine but sort differently from every other row in the column.
    """
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _buyer_id(bind, key: str) -> int | None:
    row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def _load(value):
    if value is None:
        return None
    try:
        return json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return None


def _swap_json(bind, column: str, key: str, expected, replacement) -> None:
    row = bind.exec_driver_sql(f"SELECT {column} FROM buyers WHERE key = ?", (key,)).fetchone()
    if row is None or _load(row[0]) != expected:
        return  # edited by the operator, or already migrated — leave it alone
    bind.exec_driver_sql(
        f"UPDATE buyers SET {column} = ? WHERE key = ?", (json.dumps(replacement), key)
    )


def upgrade() -> None:
    bind = op.get_bind()
    _swap_json(bind, "commands", "tglion", OLD_COMMANDS, NEW_COMMANDS)
    _swap_json(bind, "dialogue", "tglion", OLD_DIALOGUE, NEW_DIALOGUE)
    bind.exec_driver_sql(
        "UPDATE buyers SET verification_seconds = 64800 "
        "WHERE key = 'tglion' AND verification_seconds IS NULL"
    )

    buyer_id = _buyer_id(bind, "tglion")
    if buyer_id is None:
        return

    for kind, pattern, is_regex in NEW_MARKERS:
        seen = bind.exec_driver_sql(
            "SELECT 1 FROM buyer_markers WHERE buyer_id = ? AND pattern = ?", (buyer_id, pattern)
        ).fetchone()
        if seen is None:
            # `priority` orders patterns within a kind and has no server default, only an
            # ORM one — so a raw INSERT has to state it. 100 is what the ORM would write.
            bind.exec_driver_sql(
                "INSERT INTO buyer_markers (buyer_id, kind, pattern, is_regex, priority, "
                "enabled, source, created_by, created_at) "
                "VALUES (?, ?, ?, ?, 100, 1, 'captured', 'system', ?)",
                (buyer_id, kind, pattern, is_regex, _stamp()),
            )

    attached = bind.exec_driver_sql(
        "SELECT 1 FROM buyer_channels WHERE buyer_id = ? AND channel_peer_id = ?",
        (buyer_id, CHANNEL_PEER_ID),
    ).fetchone()
    if attached is None:
        bind.exec_driver_sql(
            "INSERT INTO buyer_channels "
            "(buyer_id, channel_peer_id, title, invite_or_handle, format_key, joined, active) "
            "VALUES (?, ?, ?, ?, 'auto', 1, 1)",
            (buyer_id, CHANNEL_PEER_ID, CHANNEL_TITLE, CHANNEL_HANDLE),
        )

    _acknowledge_answered_parse_failures(bind)


def _acknowledge_answered_parse_failures(bind) -> None:
    """Close every "unreadable" alert the parser would no longer raise — and only those.

    Feeding each stored line back through the parser is the only honest rule, and it is
    deliberately "would no longer complain" rather than "now parses": TG GET's `+0`
    territories still yield no price, but they are no longer a complaint either — no phone
    number can carry that code, so there is nothing for a human to fix. A line that would
    still be flagged stays flagged, because that one is still worth a look.
    """
    from app.server.domain.price_parsers import parse_price_list

    now = _stamp()
    rows = bind.exec_driver_sql(
        "SELECT id, detail FROM price_alerts "
        "WHERE code = 'parse_failed' AND acknowledged_at IS NULL"
    ).fetchall()
    answered = [row[0] for row in rows if not parse_price_list(row[1] or "").unparsed]
    for alert_id in answered:
        bind.exec_driver_sql(
            "UPDATE price_alerts SET acknowledged_at = ? WHERE id = ?", (now, alert_id)
        )


def downgrade() -> None:
    bind = op.get_bind()
    _swap_json(bind, "commands", "tglion", NEW_COMMANDS, OLD_COMMANDS)
    _swap_json(bind, "dialogue", "tglion", NEW_DIALOGUE, OLD_DIALOGUE)
    buyer_id = _buyer_id(bind, "tglion")
    if buyer_id is None:
        return
    bind.exec_driver_sql(
        "DELETE FROM buyer_channels WHERE buyer_id = ? AND channel_peer_id = ?",
        (buyer_id, CHANNEL_PEER_ID),
    )
    for _kind, pattern, _is_regex in NEW_MARKERS:
        bind.exec_driver_sql(
            "DELETE FROM buyer_markers WHERE buyer_id = ? AND pattern = ?", (buyer_id, pattern)
        )
