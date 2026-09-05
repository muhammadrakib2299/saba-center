"""the account is ours alone before it is handed over

Six TG GET refusals in two days — *"you have an active session you haven't logged out from.
Please wait 24 hours"* — every one on an account the app had provably signed out of within
eight seconds of the receipt, and every one on an account that carried another device's
session at its last verification. Nothing with another device on it has been paid for; nothing
without one has been refused. The session that blocks the sale is the registrator's, and until
now the app counted it and handed the number over anyway.

**D57** reverses **Q10** for the one moment it is safe: *before* the hand-over, from the
account's own connection, the other devices are signed out and the list is re-read; only an
account that is ours alone goes to a buyer that requires it. Four columns carry that:

* ``accounts.other_sessions_detail`` — the devices themselves, so "1 other session" becomes
  a device, an app, an address and a date;
* ``accounts.session_created_at`` — when our own session was created. Telegram only lets a
  session end the others once it is a day old, so this plus 24 hours is when a shared account
  can be made ours alone;
* ``accounts.waiting_until`` — when a *Waiting* fate ends, so the daily release job can put
  the account back on the day instead of a person remembering a note;
* ``offers.sessions_ended`` — how many devices were signed out right before this hand-over.

Additive only; every existing row reads NULL, which each column's docstring gives a meaning.

Revision ID: a1d7e5c92b40
Revises: f2a9c4d7e1b3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a1d7e5c92b40"
down_revision: str | None = "f2a9c4d7e1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("other_sessions_detail", sa.JSON(), nullable=True))
    op.add_column(
        "accounts", sa.Column("session_created_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("accounts", sa.Column("waiting_until", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_accounts_waiting_until", "accounts", ["waiting_until"])
    op.add_column("offers", sa.Column("sessions_ended", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("offers", "sessions_ended")
    op.drop_index("ix_accounts_waiting_until", table_name="accounts")
    op.drop_column("accounts", "waiting_until")
    op.drop_column("accounts", "session_created_at")
    op.drop_column("accounts", "other_sessions_detail")
