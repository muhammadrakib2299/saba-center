"""A person signs in through Saba Center.

Three columns on ``users`` (**D115**): when the person first signed in here through the
gateway, when it last answered for them — the start of their seven offline days — and the
gateway's refresh token for this PC, sealed with the vault key. All three are empty for every
existing row: nobody has signed in through the gateway yet.

Revision ID: c1d5e8a2f0b7
Revises: b9d5f2a40e63
Create Date: 2026-11-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "c1d5e8a2f0b7"
down_revision: str | None = "b9d5f2a40e63"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("center_linked_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )
        batch.add_column(
            sa.Column(
                "center_contact_at", app.server.infra.db.UtcDateTime(length=32), nullable=True
            )
        )
        batch.add_column(sa.Column("center_refresh_enc", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("center_refresh_enc")
        batch.drop_column("center_contact_at")
        batch.drop_column("center_linked_at")
