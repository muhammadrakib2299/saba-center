"""A key for /upload is tied to one client (**H-26**, D234).

``api_keys.hub_tenant_id``: the client a key sends account files for -- the client's
sabamobela.com account, which is the hub's tenant (D188). Chosen by staff when the key is made,
read from this row and never from what a sender says, set once. ``hub_tenant_label`` is what
staff call that client, so that the list of keys does not show a bare id.

Both are empty for every key that exists: such a key goes on doing whatever else it is for, and
is refused at /upload until staff give it a client.

Revision ID: e6a3b9c2d4f1
Revises: d5f2a8b3c1e7
Create Date: 2026-11-25 10:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "e6a3b9c2d4f1"
down_revision: str | None = "d5f2a8b3c1e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("api_keys") as batch:
        batch.add_column(sa.Column("hub_tenant_id", sa.String(length=36), nullable=True))
        batch.add_column(
            sa.Column("hub_tenant_label", sa.String(length=60), nullable=False, server_default="")
        )


def downgrade() -> None:
    with op.batch_alter_table("api_keys") as batch:
        batch.drop_column("hub_tenant_label")
        batch.drop_column("hub_tenant_id")
