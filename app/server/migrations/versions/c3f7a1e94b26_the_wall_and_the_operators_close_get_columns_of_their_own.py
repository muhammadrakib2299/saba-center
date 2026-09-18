"""the wall, and the operator's close, get columns of their own

Two facts were being carried by columns that already meant something else, and in both cases
the borrowed column's real owner could destroy the borrower — or be destroyed by it.

**`accounts.twofa_wall`.** §240 read the registrator's *saved at the cloud-password wall* into
`twofa_present`, because a password does stand on such a number. True, and the wrong place:
`twofa_present AND twofa_password_enc IS NULL` is `cloud_password_gap`, and every consumer of
that offers the seven-day reset — which a session that was never signed in can never ask for.
One click enqueued `reset_cloud_password` against an unauthorised session, raised
`AuthKeyUnregistered` and left a dead task, 23 per import by §240's own count; the drawer drew
the button, and the dashboard counted the number as sellable stock at risk. The wall is its own
column now. `twofa_present` is left exactly as it stands — Telegram's answer writes it
(**D41**), and clearing it here would overwrite an answer this migration cannot re-ask.

Backfilled from the two places §240 already wrote the wall down: the import item's detail, and
the note line the import put at the top of the row.

**`country_capacity.closed_at` / `.closed_note`, and `last_full_at` becomes nullable.** §242
gave the operator's close a `closed_by` and left it writing `last_full_at`, `reopen_after_at`
and `note` — the buyer's own three. So *Don't offer* on a self-healing 24h Full made that Full
permanent, and *Offer again* deleted the buyer's published Full outright while their list still
carried it, after which runs walked numbers into a full country until a later sync re-created
the row. The operator's fact gets its own columns; `last_full_at IS NULL` is now a row that
exists only because the operator shut the country, which is why the column has to be nullable.

No existing row is reinterpreted: every row written before today has a `last_full_at`, and
`buyer_full()` reads a row with no `reopen_after_at` as a Full that stands, exactly as
`_full_pairs` always did.

Revision ID: c3f7a1e94b26
Revises: b8e1d5c2f7a4
Create Date: 2026-09-18 10:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision = "c3f7a1e94b26"
down_revision = "b8e1d5c2f7a4"
branch_labels = None
depends_on = None

#: The sentence §240 writes in both places. Quoted here rather than imported: a migration is a
#: record of what the schema was on this date, and must not change meaning when prose does.
WALL_NOTE = "saved at the cloud-password wall — the registrator never signed in"


def upgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch:
        batch.add_column(
            sa.Column("twofa_wall", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    bind = op.get_bind()
    # The import item first: it is the machine-written one, and it is what the History row
    # and the scan already count. The note is the second reading, for a row whose item was
    # written before §240 or whose delivery was re-imported under a different detail.
    bind.execute(
        sa.text(
            "UPDATE accounts SET twofa_wall = 1 WHERE id IN ("
            "  SELECT a.id FROM accounts a"
            "  JOIN import_items i"
            "    ON i.import_id = a.import_id AND i.phone = a.phone"
            "  WHERE i.detail = :note"
            ")"
        ),
        {"note": WALL_NOTE},
    )
    bind.execute(
        sa.text("UPDATE accounts SET twofa_wall = 1 WHERE notes LIKE :like"),
        {"like": f"%{WALL_NOTE}%"},
    )

    with op.batch_alter_table("country_capacity", schema=None) as batch:
        batch.add_column(
            sa.Column("closed_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )
        batch.add_column(sa.Column("closed_note", sa.Text(), nullable=True))
        batch.alter_column(
            "last_full_at",
            existing_type=app.server.infra.db.UtcDateTime(length=32),
            nullable=True,
        )

    # A close made under §242 wrote its words into `note` and its moment into `last_full_at`.
    # Move both to the columns that own them, so the buyer's side of the row is empty rather
    # than carrying a Full the buyer never published.
    bind.execute(
        sa.text(
            "UPDATE country_capacity "
            "SET closed_at = last_full_at, closed_note = note, "
            "    last_full_at = NULL, reopen_after_at = NULL, note = NULL "
            "WHERE closed_by IS NOT NULL"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE country_capacity "
            "SET last_full_at = COALESCE(last_full_at, closed_at), "
            "    note = COALESCE(note, closed_note) "
            "WHERE closed_by IS NOT NULL"
        )
    )
    # `last_full_at` is ISO-8601 text (`UtcDateTime`), so the filler is written in that shape
    # rather than by `CURRENT_TIMESTAMP`, which would leave a string nothing can parse back.
    bind.execute(
        sa.text("UPDATE country_capacity SET last_full_at = :now WHERE last_full_at IS NULL"),
        {"now": app.server.infra.db.iso_millis(app.server.infra.db.utcnow())},
    )
    with op.batch_alter_table("country_capacity", schema=None) as batch:
        batch.alter_column(
            "last_full_at",
            existing_type=app.server.infra.db.UtcDateTime(length=32),
            nullable=False,
        )
        batch.drop_column("closed_note")
        batch.drop_column("closed_at")

    with op.batch_alter_table("accounts", schema=None) as batch:
        batch.drop_column("twofa_wall")
