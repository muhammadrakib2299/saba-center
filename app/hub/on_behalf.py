"""A client's own deliveries, read by the website on the client's behalf (the website's HB-18; D226).

The client portal at sabamobela.com shows a client the batches their program sent and what the
hub made of them. The website asks the hub **on the client's behalf**: for each read it signs a
short assertion with the same Ed25519 key it signs tokens and revocation batches with, so the hub
checks it with the key set it already holds and no secret is shared (D184). The assertion names
the one tenant -- the client's website account (D188) -- and the hub answers that tenant's
batches, under row-level security as that tenant, and nothing else. It reads; it changes nothing.

The assertion: header `alg` EdDSA, `kid`, `typ` `tenant-read+jwt`; claims `iss` the website, `aud`
the hub, `iat`, `exp` at most two minutes later, a `jti` used once, `ten` the tenant (a UUID) and
`scope` `deliveries.read`. Sent as `Authorization: Bearer`; `typ` keeps it from ever being
mistaken for a program's token, which a bearer scheme would not be taken for anyway.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass
from typing import Any

import jwt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.hub.auth.dpop import ReplayStore
from app.hub.auth.errors import Refused
from app.hub.auth.keys import WebsiteKeys
from app.hub.db import as_tenant
from app.hub.intake import status_of
from app.hub.models import Account, IntakeBatch

READ_TYPE = "tenant-read+jwt"
READ_SCOPE = "deliveries.read"
#: One read needs seconds; an assertion that lives longer is refused.
MAX_LIFE_SECONDS = 120
CLOCK_SKEW_SECONDS = 5
#: The most batches one read lists.
MOST = 50
_ID = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


@dataclass(frozen=True, slots=True)
class TenantRead:
    tenant: uuid.UUID
    assertion_id: str


def verify_read(
    assertion: str,
    *,
    keys: WebsiteKeys,
    issuer: str,
    audience: str,
    replay: ReplayStore,
    now: float | None = None,
) -> TenantRead:
    """The tenant a genuine, fresh, never-seen read from the website names; otherwise refused."""
    try:
        header = jwt.get_unverified_header(assertion)
    except jwt.PyJWTError:
        raise Refused("the read cannot be read") from None
    # The algorithm and the type are the hub's to require: nothing else is ever checked.
    if header.get("alg") != "EdDSA" or header.get("typ") != READ_TYPE:
        raise Refused("not a read the website signed")
    key = keys.key_for(header.get("kid"))
    try:
        claims = jwt.decode(
            assertion,
            key,
            algorithms=["EdDSA"],
            audience=audience,
            issuer=issuer,
            options={"require": ["iss", "aud", "iat", "exp", "jti", "ten", "scope"]},
            leeway=CLOCK_SKEW_SECONDS,
        )
    except jwt.PyJWTError as error:
        raise Refused(f"the read is refused: {type(error).__name__}") from None
    issued, expires = claims["iat"], claims["exp"]
    if not isinstance(issued, int | float) or not isinstance(expires, int | float):
        raise Refused("the read's times are not times")
    current = time.time() if now is None else now
    if issued > current + CLOCK_SKEW_SECONDS:
        raise Refused("the read says it was made in the future")
    if expires <= issued or expires - issued > MAX_LIFE_SECONDS:
        raise Refused("the read lives longer than one request needs")
    if claims["scope"] != READ_SCOPE:
        raise Refused("the read asks for something else")
    try:
        tenant = uuid.UUID(str(claims["ten"]))
    except ValueError:
        raise Refused("the read names no tenant") from None
    assertion_id = claims["jti"]
    if not isinstance(assertion_id, str) or not _ID.match(assertion_id):
        raise Refused("the read's id is not an id")
    # Kept as long as the read could still be taken, in the store the proofs use; the prefix
    # keeps the kinds of id apart.
    if not replay.first_use(
        f"tenant-read:{assertion_id}", keep_for=MAX_LIFE_SECONDS + CLOCK_SKEW_SECONDS
    ):
        raise Refused("the read was used before")
    return TenantRead(tenant=tenant, assertion_id=assertion_id)


def deliveries_of(db: Session, tenant: uuid.UUID, limit: int) -> dict[str, Any]:
    """The tenant's newest batches, as its program sees them, and its totals -- read as that
    tenant, so row-level security shows nobody else's."""
    as_tenant(db, tenant)
    rows = db.scalars(
        select(IntakeBatch).order_by(IntakeBatch.created_at.desc()).limit(max(1, min(limit, MOST)))
    ).all()
    totals = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(IntakeBatch.file_count), 0),
            func.coalesce(func.sum(IntakeBatch.accepted), 0),
            func.coalesce(func.sum(IntakeBatch.duplicate), 0),
            func.coalesce(func.sum(IntakeBatch.rejected), 0),
            func.coalesce(func.sum(IntakeBatch.quarantined), 0),
        )
    ).one()
    held = db.scalar(select(func.count()).select_from(Account))
    return {
        "batches": [status_of(db, row) for row in rows],
        "totals": {
            "batches": int(totals[0]),
            "files": int(totals[1]),
            "accepted": int(totals[2]),
            "duplicate": int(totals[3]),
            "rejected": int(totals[4]),
            "quarantined": int(totals[5]),
            "held": int(held or 0),
        },
    }


__all__ = ["READ_SCOPE", "READ_TYPE", "TenantRead", "deliveries_of", "verify_read"]
