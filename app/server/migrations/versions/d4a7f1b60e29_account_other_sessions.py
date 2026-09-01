"""accounts.other_sessions — the count that decides whether a buyer will pay

`authorizations()` has existed since P1 carrying the docstring *"Other live sessions. TG GET
refuses to pay while one exists (B7b)"*, and nothing has ever called it. So the one number that
determines whether a sale can complete was never read, never stored, and never shown.

Two sales on 2026-08-31 were refused with *"you have an active session you haven't logged out
from. Please wait 24 hours"* — after our own session had been provably revoked seconds after the
sale. The session the buyer meant was one we had never looked at.

Recorded, not acted on: **Q10** answered *no* to resetting an account's other authorizations.

Revision ID: d4a7f1b60e29
Revises: c7d1e93a5b28
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "d4a7f1b60e29"
down_revision: str | None = "c7d1e93a5b28"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("other_sessions", sa.Integer(), nullable=True))
    op.add_column(
        "accounts", sa.Column("other_sessions_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Deliberately left NULL on every existing row. NULL means "nobody has looked", which is a
    # different fact from 0 and must not be guessed at — an account last verified before this
    # column existed says nothing about its other sessions.


def downgrade() -> None:
    op.drop_column("accounts", "other_sessions_at")
    op.drop_column("accounts", "other_sessions")
