"""one row per unreadable shape, not one per shape per poll

`ingest_price_list` inserted a `price_alerts` row for every line the parser could not read,
on every pass. The price channels are polled every sixty seconds, so a feed the parser does
not understand writes its whole width once a minute, for ever.

On the machine that found this (2026-09-03), BOT - STAR's channel had produced **972 rows
from 35 distinct lines in thirty-four minutes** — about 41,000 a day — against an ack
endpoint that clears one id at a time. The same 35 lines were also the reason its column in
the price matrix was empty: they are a fifth price format, and `_BOTSTAR_CHANNEL` now reads
all thirty-five, so these rows are stale as well as duplicated.

This collapses each `(buyer, detail)` to its **oldest** unacknowledged row — the one that
records when the shape was first seen, which is the fact worth keeping — and leaves
acknowledged rows alone.

**Why deleting is right here and wrong for an audit row.** A price alert is a *derived*
diagnostic: it says "this line does not parse", it is re-derived from the feed on the next
poll, and nothing is keyed to it. An `audit_events` row is a record that something happened
and is never deleted by this project (**D52**, §113) — so the matching flood of
`prices.ingested` rows saying `parsed: 0 · updated: 0` is deliberately left where it is. No
new ones are written, and they age out of the Activity log's window on their own.

Reversible in shape but not in content: `downgrade` is a no-op, because restoring a thousand
exact duplicates of a row that is still present would be restoring noise, not information.

Revision ID: a2c5e81b4d90
Revises: e4b7a2c19f36
Create Date: 2026-09-03 09:10:00.000000
"""

from __future__ import annotations

from alembic import op

revision = "a2c5e81b4d90"
down_revision = "e4b7a2c19f36"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. One row per distinct shape, keeping the oldest — the one that dates the first sighting.
    op.execute(
        """
        DELETE FROM price_alerts
         WHERE code = 'parse_failed'
           AND acknowledged_at IS NULL
           AND id NOT IN (
                 SELECT MIN(id) FROM price_alerts
                  WHERE code = 'parse_failed' AND acknowledged_at IS NULL
                  GROUP BY buyer_id, detail
               )
        """
    )

    # 2. A line the parser can now read is not an unreadable line.
    #
    # De-duplicating alone would leave 35 open complaints about BOT - STAR's channel, and the
    # bell would go on reporting "35 lines not understood" about lines `_BOTSTAR_CHANNEL` reads
    # perfectly. Re-deriving with the parser as it stands today is what `d6a2f04b8e15` did for
    # `buyer_messages.event_kind`, and for the same reason: a cached verdict from an older
    # parser is not evidence, it is a stale opinion.
    #
    # Only rows that *now parse* go. Anything still unreadable stays open, dated as first seen.
    from app.server.domain.price_parsers import parse_line

    bind = op.get_bind()
    rows = bind.exec_driver_sql(
        "SELECT id, detail FROM price_alerts WHERE code = 'parse_failed' "
        "AND acknowledged_at IS NULL"
    ).fetchall()
    readable = [int(row[0]) for row in rows if row[1] and parse_line(str(row[1])) is not None]
    for alert_id in readable:
        bind.exec_driver_sql("DELETE FROM price_alerts WHERE id = ?", (alert_id,))


def downgrade() -> None:
    """Nothing to put back. See the note above."""
