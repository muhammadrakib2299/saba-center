"""accounts.disposition: why an account was set aside

One nullable enum column — ``frozen`` · ``banned`` · ``dead`` · ``deleted`` — carrying the
operator's own verdict on stock that did not sell. An account with any of these reads
``availability = quarantined`` and keeps its row and its files; releasing it back to
``sellable`` clears the disposition. Distinct from Telegram's own refusal at verification,
which removes the row entirely (**D41**).

Nullable, no backfill: existing rows — and every generic hand-withdrawal — stay ``NULL``,
which the inventory bar reads as the plain *Set aside* bucket.

Revision ID: f4b9c2e7a1d8
Revises: e2f7a9c14d58
Create Date: 2026-08-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "f4b9c2e7a1d8"
down_revision: str | None = "e2f7a9c14d58"
branch_labels = None
depends_on = None

#: VARCHAR + CHECK, the same shape ``models._enum`` builds for every other enum column, so
#: the migrated database carries the constraint that would catch an out-of-range value.
_DISPOSITION = sa.Enum(
    "frozen",
    "banned",
    "dead",
    "deleted",
    name="account_disposition",
    native_enum=False,
    length=32,
)


def upgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch:
        batch.add_column(sa.Column("disposition", _DISPOSITION, nullable=True))
        batch.create_index("ix_accounts_disposition", ["disposition"])


def downgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch:
        batch.drop_index("ix_accounts_disposition")
        batch.drop_column("disposition")
