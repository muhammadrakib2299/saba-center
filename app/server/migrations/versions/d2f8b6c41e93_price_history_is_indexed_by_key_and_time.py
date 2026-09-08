"""buyer_price_history: an index on the key and the moment

``moves()`` reconstructs each country's price at the moment its window opened, by reading every
row *before* that window and keeping the last one per key. With a row written per country per
pass — four buyers on a one-minute channel cadence — that is the fastest-growing table in the
database, and the scan grew with it.

Two changes make it cheap: the pass stops writing a row that says nothing (a move, or a daily
heartbeat, only), and this index lets the remaining walk seek by key and time instead of
reading the table.

``(buyer_id, country_iso, seen_at)`` in that order: every query here filters a buyer, usually a
country, and always orders by time.

Revision ID: d2f8b6c41e93
Revises: c1a7e3f95b62
Create Date: 2026-09-08
"""

from __future__ import annotations

from alembic import op

revision: str = "d2f8b6c41e93"
down_revision: str | None = "c1a7e3f95b62"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("buyer_price_history", schema=None) as batch:
        batch.create_index(
            "ix_price_history_key_time", ["buyer_id", "country_iso", "seen_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("buyer_price_history", schema=None) as batch:
        batch.drop_index("ix_price_history_key_time")
