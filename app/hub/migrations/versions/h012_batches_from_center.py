"""a batch may come from center, for a client

Revision ID: h012
Revises: h011
Create Date: 2026-11-25 09:00:00

H-26, H-27 (D234; the owner, 25 Nov 2026). Until now a batch came from one place: a client's own
program, signed in as the client, which is why every batch named a computer and a person. Files
a client sends to center.sabamobela.com/upload with a key stayed on center, in a second store the
hub knew nothing of, where no desktop could lease them.

Those files now come here too, handed over by center's server for the one client staff tied the
key to. Such a batch has no computer and no person signed in: it says `source = 'center'` and,
in `sender`, what center calls the key. A client's own batch is as it was (`source = 'client'`,
with its computer and person), and the checks keep the two from being mixed.

Row-level security is unchanged: a batch is a tenant's rows whoever carried it in.

Downgrade puts the columns back as they were. It refuses while a batch from center exists: such
a row has no computer to name, and dropping it would lose a client's delivery.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h012"
down_revision: str | None = "h011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "intake_batches",
        sa.Column("source", sa.String(length=16), server_default="client", nullable=False),
    )
    op.add_column("intake_batches", sa.Column("sender", sa.String(length=80), nullable=True))
    op.alter_column("intake_batches", "installation_id", existing_type=sa.String(), nullable=True)
    op.alter_column("intake_batches", "account_id", existing_type=sa.Uuid(), nullable=True)
    op.create_check_constraint(
        op.f("ck_intake_batches_source_is_known"),
        "intake_batches",
        "source in ('client', 'center')",
    )
    op.create_check_constraint(
        op.f("ck_intake_batches_a_clients_batch_names_its_computer"),
        "intake_batches",
        "(source = 'client') = (installation_id is not null and account_id is not null)",
    )
    op.create_check_constraint(
        op.f("ck_intake_batches_centers_batch_names_its_key"),
        "intake_batches",
        "(source = 'center') = (sender is not null)",
    )


def downgrade() -> None:
    op.execute(
        "do $$ begin "
        "if exists (select 1 from intake_batches where source <> 'client') then "
        "raise exception 'batches from center exist: they have no computer to go back to'; "
        "end if; end $$"
    )
    op.drop_constraint(
        op.f("ck_intake_batches_centers_batch_names_its_key"), "intake_batches", type_="check"
    )
    op.drop_constraint(
        op.f("ck_intake_batches_a_clients_batch_names_its_computer"),
        "intake_batches",
        type_="check",
    )
    op.drop_constraint(op.f("ck_intake_batches_source_is_known"), "intake_batches", type_="check")
    op.alter_column("intake_batches", "account_id", existing_type=sa.Uuid(), nullable=False)
    op.alter_column("intake_batches", "installation_id", existing_type=sa.String(), nullable=False)
    op.drop_column("intake_batches", "sender")
    op.drop_column("intake_batches", "source")
