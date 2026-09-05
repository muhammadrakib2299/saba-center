"""a Waiting fate knows what it waits for

`waiting_until` (a1d7e5c92b40) says *when* a Waiting account comes back; the hourly sweep needs
to know *what for*, because the day means different things: a session old enough to sign the
other devices out (**D57**) is released and the reset queued; a cloud-password reset that
completes on the date (**D59**) has to be asked for again, and only then is the account back;
a date the operator typed is released and re-verified. One nullable column.

Revision ID: b2e8f6d13c57
Revises: a1d7e5c92b40
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b2e8f6d13c57"
down_revision: str | None = "a1d7e5c92b40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("waiting_kind", sa.String(length=24), nullable=True))


def downgrade() -> None:
    op.drop_column("accounts", "waiting_kind")
