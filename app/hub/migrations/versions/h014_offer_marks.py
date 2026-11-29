"""Cross-computer offer marks (todo §29).

A number another team computer already offered or sold to a buyer used to be found out only by
offering it again (*Number already exists*). ``offer_marks`` records ``(number_index, buyer_peer,
installation_id)`` under an HMAC key held by the door — never the number in clear — so any team
computer can ask before offering.

Under row-level security, enabled and forced: readable and writable by team and staff
transactions only, never by a client.

Revision ID: h014
Revises: h013
Create Date: 2026-11-29 09:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h014"
down_revision: str | None = "h013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "offer_marks",
        sa.Column("number_index", sa.String(length=64), nullable=False),
        sa.Column("buyer_peer", sa.BigInteger(), nullable=False),
        sa.Column("installation_id", sa.String(length=64), nullable=False),
        sa.Column("buyer_key", sa.String(length=64), nullable=False),
        sa.Column("buyer_name", sa.String(length=128), nullable=False),
        sa.Column("member_id", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("phone_tail", sa.String(length=4), nullable=False),
        sa.Column(
            "first_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "number_index ~ '^[0-9a-f]{64}$'", name=op.f("ck_offer_marks_index_is_hmac")
        ),
        sa.CheckConstraint(
            "outcome in ('offered', 'refused', 'duplicate', 'sold')",
            name=op.f("ck_offer_marks_outcome_is_known"),
        ),
        sa.PrimaryKeyConstraint(
            "number_index", "buyer_peer", "installation_id", name=op.f("pk_offer_marks")
        ),
    )
    op.create_index(op.f("ix_offer_marks_number_index"), "offer_marks", ["number_index"])
    op.create_index(op.f("ix_offer_marks_last_at"), "offer_marks", ["last_at"])

    op.execute("alter table offer_marks enable row level security")
    op.execute("alter table offer_marks force row level security")
    op.execute(
        "create policy team_all_rows on offer_marks "
        "using (saba_is_team()) with check (saba_is_team())"
    )
    op.execute(
        "create policy staff_all_rows on offer_marks "
        "using (saba_is_staff()) with check (saba_is_staff())"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_offer_marks_last_at"), table_name="offer_marks")
    op.drop_index(op.f("ix_offer_marks_number_index"), table_name="offer_marks")
    op.drop_table("offer_marks")
