"""A sign-in this PC was asked to keep.

The owner, 2026-11-22: *"if user login successfully then if the app user close then reopen the
app then need again login, with all details … need save cookies or sessions so that user will
don't need login lots of time."* A session is a token in memory and ends with the process, and
the vault shuts with the last one, so every time the app was opened it asked for the email, the
password and the authenticator code again.

``kept_sign_ins`` (**D208**): one row for each sign-in a person ticked *Keep me signed in* on. It
holds the SHA-256 of a token the app's window keeps in a cookie, the vault's key wrapped under
that token and this PC's pepper, and the day it ends. With it the same person comes back with
their PIN. The token itself is nowhere in the database.

A new table; nothing existing changes. Reversible: :func:`downgrade` drops it, and everybody
signs in with their password and code the next time — which is all a kept sign-in ever saved.

Revision ID: a7c3e9d15b48
Revises: f3a9c2d7e1b4
Create Date: 2026-11-23 09:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "a7c3e9d15b48"
down_revision: str | None = "f3a9c2d7e1b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kept_sign_ins",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("key_copy", sa.JSON(), nullable=False),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("expires_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("last_used_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("failed_attempts", sa.Integer(), nullable=False),
        sa.Column("ip", sa.String(length=64), nullable=False),
        sa.Column("device", sa.String(length=80), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("kept_sign_ins", schema=None) as batch:
        batch.create_index(batch.f("ix_kept_sign_ins_expires_at"), ["expires_at"], unique=False)
        batch.create_index(batch.f("ix_kept_sign_ins_token_hash"), ["token_hash"], unique=True)
        batch.create_index(batch.f("ix_kept_sign_ins_user_id"), ["user_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("kept_sign_ins", schema=None) as batch:
        batch.drop_index(batch.f("ix_kept_sign_ins_user_id"))
        batch.drop_index(batch.f("ix_kept_sign_ins_token_hash"))
        batch.drop_index(batch.f("ix_kept_sign_ins_expires_at"))
    op.drop_table("kept_sign_ins")
