"""offers.stage / stage_at: where an offer is right now, inside the buyer's own sequence

`state` is the coarse lifecycle the ledger keeps (precheck → classified → settled). It cannot
say whether the number has merely been submitted, whether the buyer has asked for the login
code, or whether the buyer is now holding the account — three different facts the operator
needs while a run is in flight, and one column cannot carry them.

`stage` is that live position, written as the dialogue walks the buyer's script, and `stage_at`
is when it last moved (what the live console counts *elapsed* from). Both nullable: an offer
from before this migration simply has no live trace, and every historical verdict is unchanged.

Revision ID: b6c4f9e207a1
Revises: a3e8d1c6f204
Create Date: 2026-09-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "b6c4f9e207a1"
down_revision: str | None = "a3e8d1c6f204"
branch_labels = None
depends_on = None

#: VARCHAR + CHECK, the shape `models._enum` builds for every other enum column.
_STAGE = sa.Enum(
    "queued",
    "preflight",
    "opening",
    "awaiting_prompt",
    "submitting_number",
    "awaiting_otp_request",
    "otp_requested",
    "reading_code",
    "code_sent",
    "awaiting_receipt",
    "account_received",
    "buyer_processing",
    "classifying",
    "signing_out",
    "done",
    name="offer_stage",
    native_enum=False,
    length=32,
)


def upgrade() -> None:
    with op.batch_alter_table("offers", schema=None) as batch:
        batch.add_column(sa.Column("stage", _STAGE, nullable=True))
        batch.add_column(
            sa.Column("stage_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("offers", schema=None) as batch:
        batch.drop_column("stage_at")
        batch.drop_column("stage")
