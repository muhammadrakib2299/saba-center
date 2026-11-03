"""The buyer's books name their connected account, as a foreign key.

``b5e2a1c8f3d7`` added ``buyer_balances.seller_account_id`` as a bare integer; the model has
always declared it a foreign key to ``seller_accounts`` with ``ON DELETE SET NULL``. The code
deletes the rows itself when an account goes, so nothing was orphaned by design — but a
database and its model that disagree on a constraint is drift that ``alembic check`` (and
``tests/test_the_models_and_the_migrations_agree.py``) now refuses, and the one that was
missing is the one a future delete path would rely on.

Any row that already points at an account that no longer exists is set to null first, so the
rebuild copies a table the constraint holds for. Batch mode rebuilds the table; ``env.py``
runs with foreign-key enforcement off, so the rebuild cannot cascade into anything.

Revision ID: e1f6a9c3b7d2
Revises: 5d1c2e9f7a3b
Create Date: 2026-11-03
"""

from __future__ import annotations

from alembic import op

revision: str = "e1f6a9c3b7d2"
down_revision: str | None = "5d1c2e9f7a3b"
branch_labels = None
depends_on = None

FK_NAME = "fk_buyer_balances_seller_account_id"


def upgrade() -> None:
    op.execute(
        "UPDATE buyer_balances SET seller_account_id = NULL "
        "WHERE seller_account_id IS NOT NULL "
        "AND seller_account_id NOT IN (SELECT id FROM seller_accounts)"
    )
    with op.batch_alter_table("buyer_balances") as batch:
        batch.create_foreign_key(
            FK_NAME, "seller_accounts", ["seller_account_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("buyer_balances") as batch:
        batch.drop_constraint(FK_NAME, type_="foreignkey")
