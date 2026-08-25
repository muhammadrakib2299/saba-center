"""proxy probe verdict

A TCP connect could only answer "did something accept a socket". The probe now completes a
SOCKS5 handshake and dials Telegram through the exit, so there is a *reason* worth keeping:
an expired subscription and a vanished host need different fixes, and the first is invisible
to every check that came before.

Revision ID: a1f4c7d2e903
Revises: 006946abe87d
Create Date: 2026-08-25 14:10:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a1f4c7d2e903"
down_revision: str | None = "006946abe87d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("proxies", sa.Column("last_code", sa.String(length=24), nullable=True))
    op.add_column("proxies", sa.Column("last_detail", sa.String(length=300), nullable=True))


def downgrade() -> None:
    op.drop_column("proxies", "last_detail")
    op.drop_column("proxies", "last_code")
