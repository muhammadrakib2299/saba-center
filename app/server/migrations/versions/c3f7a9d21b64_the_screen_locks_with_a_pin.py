"""users.screen_pin_hash: the PIN that draws the curtain back

A **screen lock** is not the vault lock (**D80**). The vault lock drops the data key and ends
everyone's session; this one hides *your* screen while you are away from the desk, leaves the
process holding its key and the worker running, and comes back with a short PIN.

The PIN is stored the way a password is — argon2id, via ``services/passwords`` — and it
**never touches the vault key**. Four digits wrapping the data key would be an offline brute
force in seconds; the process keeps the key it already holds and the PIN gates the screen,
which is how a desktop lock works over an already-decrypted disk.

Nullable, no backfill: nobody has a PIN until they choose one, and until then the rail's lock
button offers to set one rather than pretending to lock.

Revision ID: c3f7a9d21b64
Revises: b7c5e91a04d2
Create Date: 2026-09-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c3f7a9d21b64"
down_revision: str | None = "b7c5e91a04d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch:
        batch.add_column(sa.Column("screen_pin_hash", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("screen_pin_set_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch:
        batch.drop_column("screen_pin_set_at")
        batch.drop_column("screen_pin_hash")
