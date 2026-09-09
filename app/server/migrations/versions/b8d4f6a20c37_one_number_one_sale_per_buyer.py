"""sales: one number, one sale, per buyer

``_find_sale`` selected on ``(buyer_id, account_phone)`` and took whatever came back first —
with no ordering, so "first" meant whatever SQLite felt like. Nothing stopped a second sale for
the same pair existing, and once two did, a credit finalised one of them and the other stayed
*pending* for ever, with nothing on any screen able to say why.

A unique index makes the assumption the code was already making true. It is also the guard
behind time-aware reconciliation (SESSION §192): a ninety-day-old *Congrats* replayed after a
number is re-imported must not open a second sale beside the first.

**Rehearsed against the operator's own database before writing** — 904 sales, **0 duplicate
``(buyer_id, account_phone)`` groups** — so this applies without a repair step. A database that
*did* carry duplicates would fail here rather than silently keeping one, which is the right
failure: choosing which of two sales to destroy is not a migration's decision.

Revision ID: b8d4f6a20c37
Revises: a7c3e5b91d24
Create Date: 2026-09-08
"""

from __future__ import annotations

from alembic import op

revision: str = "b8d4f6a20c37"
down_revision: str | None = "a7c3e5b91d24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sales", schema=None) as batch:
        batch.create_index(
            "uq_sales_buyer_account_phone", ["buyer_id", "account_phone"], unique=True
        )


def downgrade() -> None:
    with op.batch_alter_table("sales", schema=None) as batch:
        batch.drop_index("uq_sales_buyer_account_phone")
