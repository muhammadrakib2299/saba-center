"""NewOne: a duplicate never reaches the one-way door.

NewOne's only duplicate signal is its API answering ``idempotency_key_reused`` — *we have
submitted this number before*. That does not prove the buyer holds the account, so a
duplicate verdict must not sign the account out and destroy the credential (**B8**) —
the same reasoning that already sets ``signout_on_duplicate = 0`` for the two chat buyers.

The seed ships the right value for fresh databases; this migration puts the live row right
without touching anything the operator may have edited, and without enabling the buyer:
``supports_automated_settlement`` and ``live_runs_enabled`` stay exactly as they are.

Revision ID: b7e4d8c91f62
Revises: a9d3f1c72e64
Create Date: 2026-09-23 07:50:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b7e4d8c91f62"
down_revision: str | None = "a9d3f1c72e64"
branch_labels = None
depends_on = None


def upgrade() -> None:
    buyers = sa.table(
        "buyers", sa.column("key", sa.String), sa.column("signout_on_duplicate", sa.Boolean)
    )
    op.execute(buyers.update().where(buyers.c.key == "newone").values(signout_on_duplicate=False))


def downgrade() -> None:
    buyers = sa.table(
        "buyers", sa.column("key", sa.String), sa.column("signout_on_duplicate", sa.Boolean)
    )
    op.execute(buyers.update().where(buyers.c.key == "newone").values(signout_on_duplicate=True))
