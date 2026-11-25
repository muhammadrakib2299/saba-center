"""What this desktop sent to the hub (**H-36**, D235).

``hub_uploads``: one row for each import whose new accounts go to the hub -- the numbers to
send, in order, the parts the hub holds, and how its worker made of them. ``hub_uploaded_accounts``:
for each account sent, the batch and place it went to, and what this desk told the hub became of
it. Two new tables; nothing existing changes.

Revision ID: f7b4c0d3e5a2
Revises: e6a3b9c2d4f1
Create Date: 2026-11-25 17:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "f7b4c0d3e5a2"
down_revision: str | None = "e6a3b9c2d4f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hub_uploads",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("import_id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_try_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("phones", sa.JSON(), nullable=False),
        sa.Column("batches", sa.JSON(), nullable=False),
        sa.Column("accounts", sa.JSON(), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("sent_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("done_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("hub_uploads", schema=None) as batch:
        batch.create_index(batch.f("ix_hub_uploads_import_id"), ["import_id"], unique=True)
        batch.create_index(batch.f("ix_hub_uploads_state"), ["state"], unique=False)
    op.create_table(
        "hub_uploaded_accounts",
        sa.Column("phone", sa.String(length=32), nullable=False),
        sa.Column("upload_id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.String(length=36), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("reported", sa.String(length=16), nullable=True),
        sa.Column("reported_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.PrimaryKeyConstraint("phone"),
    )
    with op.batch_alter_table("hub_uploaded_accounts", schema=None) as batch:
        batch.create_index(
            batch.f("ix_hub_uploaded_accounts_batch_id"), ["batch_id"], unique=False
        )
        batch.create_index(
            batch.f("ix_hub_uploaded_accounts_upload_id"), ["upload_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("hub_uploaded_accounts", schema=None) as batch:
        batch.drop_index(batch.f("ix_hub_uploaded_accounts_upload_id"))
        batch.drop_index(batch.f("ix_hub_uploaded_accounts_batch_id"))
    op.drop_table("hub_uploaded_accounts")
    with op.batch_alter_table("hub_uploads", schema=None) as batch:
        batch.drop_index(batch.f("ix_hub_uploads_state"))
        batch.drop_index(batch.f("ix_hub_uploads_import_id"))
    op.drop_table("hub_uploads")
