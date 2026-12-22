"""Which buyer has a number is looked up, not read out of every message.

``ix_buyer_messages_event_phone`` holds the messages that name a number, by that number. Every
door that dials asks *does a buyer have it?* (D140), the import asks it for each number it brings,
and the check of the numbers for sale asks it for all of them (D263). With no index each question
read the whole table: 62 ms over 40,000 messages, under 5 with this one.

An addition: nothing is rebuilt and no row changes.

Revision ID: d1a6f3c8b047
Revises: c9e4a7b2d5f1
Create Date: 2026-12-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "d1a6f3c8b047"
down_revision: str | None = "c9e4a7b2d5f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_buyer_messages_event_phone",
        "buyer_messages",
        ["event_phone"],
        unique=False,
        sqlite_where=sa.text("event_phone IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_buyer_messages_event_phone", table_name="buyer_messages")
