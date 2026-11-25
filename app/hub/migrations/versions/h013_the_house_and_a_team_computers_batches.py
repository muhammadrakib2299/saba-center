"""The house, and a team computer's batches (**H-35**, D235).

The owner, 25 Nov 2026: when a team member imports account files with the desktop program,
"the imports record and imports account files must be upload in the database". Until now only a
client's program sent files (D222), and every tenant was a client.

- ``tenants.kind``: ``client`` for every tenant there is, and ``house`` for one more -- the
  team's own, which holds what a team member's desktop imports. A partial unique index keeps it
  to one. The hub makes the row itself the first time a team computer sends (``app/hub/house.py``),
  with an id it draws at random, so it is nobody's website account and no client's token, and
  no read on a client's behalf, can name it.
- ``intake_batches.source`` may be ``team``: such a batch names its computer and its person,
  as a client's does, and belongs to the house.

Revision ID: h013
Revises: h012
Create Date: 2026-11-25 16:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h013"
down_revision: str | None = "h012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("kind", sa.String(length=16), server_default="client", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_tenants_kind_is_known"), "tenants", "kind in ('client', 'house')"
    )
    op.create_index(
        "uq_tenants_one_house",
        "tenants",
        ["kind"],
        unique=True,
        postgresql_where=sa.text("kind = 'house'"),
    )
    op.drop_constraint(op.f("ck_intake_batches_source_is_known"), "intake_batches", type_="check")
    op.create_check_constraint(
        op.f("ck_intake_batches_source_is_known"),
        "intake_batches",
        "source in ('client', 'center', 'team')",
    )
    op.drop_constraint(
        op.f("ck_intake_batches_a_clients_batch_names_its_computer"),
        "intake_batches",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_intake_batches_a_programs_batch_names_its_computer"),
        "intake_batches",
        "(source in ('client', 'team')) = (installation_id is not null and account_id is not null)",
    )


def downgrade() -> None:
    op.execute(
        "do $$ begin "
        "if exists (select 1 from intake_batches where source = 'team') then "
        "raise exception 'batches from team computers exist: they are no client''s'; "
        "end if; end $$"
    )
    op.drop_constraint(
        op.f("ck_intake_batches_a_programs_batch_names_its_computer"),
        "intake_batches",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_intake_batches_a_clients_batch_names_its_computer"),
        "intake_batches",
        "(source = 'client') = (installation_id is not null and account_id is not null)",
    )
    op.drop_constraint(op.f("ck_intake_batches_source_is_known"), "intake_batches", type_="check")
    op.create_check_constraint(
        op.f("ck_intake_batches_source_is_known"),
        "intake_batches",
        "source in ('client', 'center')",
    )
    op.drop_index("uq_tenants_one_house", table_name="tenants")
    op.drop_constraint(op.f("ck_tenants_kind_is_known"), "tenants", type_="check")
    op.drop_column("tenants", "kind")
