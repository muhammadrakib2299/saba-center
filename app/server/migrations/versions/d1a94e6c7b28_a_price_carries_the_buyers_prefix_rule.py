"""A price carries the buyer's own prefix rule.

A mini-app buyer publishes ``require_phone_prefix`` beside every order, and it is **not
always the dial code**: `docs/capture/newone-miniapp.md` records Kazakhstan listed under
``+7`` while only ``+77`` is accepted, with four countries differing today (BM, DO, KZ, VG).
The field was read into `Order` from the first pass and then dropped on the way to the price
table, so routing matched an account to a price on the **country alone**.

For a chat buyer a wrong match costs the offer. For NewOne it costs the account: their own
sell screen says *"Rejected accounts are deleted right away and can't be returned."* The
column lets the pre-flight refuse such a number for free, before a byte goes over.

``NULL`` means *this buyer publishes no rule* — every price read off a chat message or a
channel post — and nothing is checked. The next order-book pass fills it for the buyers that
do publish one; a blank never overwrites a rule already stored.

Revision ID: d1a94e6c7b28
Revises: c8f2a5d70b13
Create Date: 2026-09-23 10:55:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "d1a94e6c7b28"
down_revision: str | None = "c8f2a5d70b13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "buyer_country_prices",
        sa.Column("required_prefix", sa.String(length=8), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("buyer_country_prices", "required_prefix")
