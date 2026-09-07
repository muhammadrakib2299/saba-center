"""buyer_channels: why a channel could not be read, and when to try again

A price channel the connected account has been removed from raises ``ChannelPrivateError`` every
sixty seconds, for ever. There was nowhere to write that down, so nothing could back off — and
when the entity is not cached that path calls ``get_dialogs(500)``, the very request that earns
flood waits, once a minute against a channel that will never answer.

Two nullable columns. ``last_error`` is the reason in the app's own words, kept so a screen can
say *why* rather than *unavailable*; ``retry_after_at`` is when it is worth dialling again.
Both are cleared the moment a read succeeds, so a channel that recovers needs no dismissing —
the same self-retiring shape as ``parse_failed`` and ``no_reply`` (SESSION §188, §191).

Nullable with no backfill: a channel that has never failed has never had a reason, and NULL is
the honest way to say so.

Revision ID: c1a7e3f95b62
Revises: b8d4f6a20c37
Create Date: 2026-09-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c1a7e3f95b62"
down_revision: str | None = "b8d4f6a20c37"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("buyer_channels", schema=None) as batch:
        batch.add_column(sa.Column("last_error", sa.Text(), nullable=True))
        batch.add_column(sa.Column("retry_after_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("buyer_channels", schema=None) as batch:
        batch.drop_column("retry_after_at")
        batch.drop_column("last_error")
