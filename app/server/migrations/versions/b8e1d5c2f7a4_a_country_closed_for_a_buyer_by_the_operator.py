"""a country closed for a buyer by the operator

`country_capacity` has said *this country is full for this buyer* since **B11**, and every
reader — the run's pre-flight, the eligibility check, readiness, the price matrix — already
treats a row with no `reopen_after_at` as closed until further notice. What no row could say
was *who* closed it. The hourly price sync deletes the row the moment the buyer's own list says
the country is open again, which is right for a *Full* the list published and wrong for a
country the operator shut on purpose. Run 29 on 2026-09-15 sent four numbers to a buyer that
has never once delivered a login code for their country, and the only way to stop the next run
doing the same was to delist the price by hand — which the next sync would have put back.

`closed_by` names the hand. `"operator"` survives the sync and reopens only from the Prices
page (§242). Null is the sync's own *Full*, exactly as before. No row changes here: the
column is added empty.

Revision ID: b8e1d5c2f7a4
Revises: e7b3c9d1a2f4
Create Date: 2026-09-15 17:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b8e1d5c2f7a4"
down_revision = "e7b3c9d1a2f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("country_capacity", schema=None) as batch:
        batch.add_column(sa.Column("closed_by", sa.String(length=24), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("country_capacity", schema=None) as batch:
        batch.drop_column("closed_by")
