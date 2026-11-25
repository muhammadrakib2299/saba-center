"""The house (**H-35**, D235): the one tenant that is the team's own.

Every tenant at the hub was a client: the website account the client signed up with (D188).
What a team member's desktop imports is no client's. It belongs to the team, and the hub keeps
it under one tenant more -- the **house** -- so that it is stored, sealed, assigned and leased
exactly as a client's accounts are, by the same code and under the same row-level security.

**Whose id it is.** Nobody's. The hub draws it at random the first time a team computer sends,
and it is the only row whose ``kind`` is ``house`` (the database keeps it to one). It is not a
website account, so no client's token names it (a token's ``ten`` is its own account), and no
read on a client's behalf can ask for it.

**Its limits.** A client's defaults would be the whole team's: fifty batches a day between
every desktop. The house starts with room for a team, and staff change it where they change any
tenant's limits.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import text

from app.hub.db import HubDatabase, as_staff

KIND = "house"
#: What the house starts with, over the hub's defaults (`intake.default_limits`).
LIMITS = {
    "batches_per_day": 5_000,
    "batches_per_day_per_computer": 500,
    "open_batches_per_computer": 20,
}

_FIND = text("select tenant_id, status from tenants where kind = 'house'")


def house_of(database: HubDatabase) -> tuple[uuid.UUID, str]:
    """The house and whether staff have suspended it -- made, the first time it is asked for.

    Read as staff, in a transaction of its own: what is written afterwards is written as the
    house and under no wider sight. Two computers asking at once make one house: the second
    insert finds the first one's row in its way and writes nothing.
    """
    with database.session() as db:
        as_staff(db)
        found = db.execute(_FIND).first()
        if found is None:
            db.execute(
                text(
                    "insert into tenants (tenant_id, kind, limits) "
                    "values (:tenant, 'house', cast(:limits as jsonb)) on conflict do nothing"
                ),
                {"tenant": uuid.uuid4(), "limits": json.dumps(LIMITS)},
            )
            db.commit()
            as_staff(db)
            found = db.execute(_FIND).one()
        db.rollback()
    return found.tenant_id, str(found.status)
