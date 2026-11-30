"""A person's Saba MoBeLa account id, kept to be shown on My account (**D254**).

``users.website_account_id``: the id the website gives the person's account, as it last said it
at a sign-in or a check (its ``MemberOut.account_id``). The owner asked to see the id on the
profile page; nothing here decides anything on it. Nullable: a row from before, or a website
that does not send it yet, has none until the next sign-in.

Revision ID: b6d1e8f3a9c2
Revises: a8c4e9f1b2d3
Create Date: 2026-11-30 21:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b6d1e8f3a9c2"
down_revision: str | None = "a8c4e9f1b2d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch:
        batch.add_column(sa.Column("website_account_id", sa.String(length=36), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch:
        batch.drop_column("website_account_id")
