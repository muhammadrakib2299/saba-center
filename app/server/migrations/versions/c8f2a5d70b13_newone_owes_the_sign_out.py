"""NewOne: a completed sign-in owes the sign-out.

``requires_sign_out`` is the standing instruction *this buyer will not credit until our
session is gone*. It was left at the default ``0`` for NewOne while the buyer was
read-and-assist (**D20**): nothing handed an account over automatically, so the flag drove
nothing. §272 made the hand-over real — a completed ``POST /telegram/{id}/sign-in`` means the
buyer is signed into the account and verifies it over the next 24 hours — and the flag was
never revisited.

With it off, a sale whose settlement is then refused (the account is leased by something
else, the log-out fails) put the number back into **sellable** stock while NewOne was signed
into it. **B6** is per buyer, so nothing stopped the next run offering the same account to
TG GET or TG-Lion, and both sales would be refused.

On it drives four things, and all four are right for this buyer: the account is parked
*held — awaiting sign-out* until settlement signs out; the pre-flight refuses a number
another device is signed in to when the possession policy is off; a session too young to
sign the others out parks the offer instead of handing over shared; and the Buyers page says
*will not credit until the account is signed out*, which is true.

Nothing here enables the buyer: ``supports_automated_settlement`` and ``live_runs_enabled``
are untouched and stay exactly as the operator left them.

Revision ID: c8f2a5d70b13
Revises: b7e4d8c91f62
Create Date: 2026-09-23 10:40:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c8f2a5d70b13"
down_revision: str | None = "b7e4d8c91f62"
branch_labels = None
depends_on = None


def _buyers() -> sa.TableClause:
    return sa.table(
        "buyers", sa.column("key", sa.String), sa.column("requires_sign_out", sa.Boolean)
    )


def upgrade() -> None:
    buyers = _buyers()
    op.execute(buyers.update().where(buyers.c.key == "newone").values(requires_sign_out=True))


def downgrade() -> None:
    buyers = _buyers()
    op.execute(buyers.update().where(buyers.c.key == "newone").values(requires_sign_out=False))
