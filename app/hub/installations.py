"""Installations as the hub meets them (H-12; D186, D188).

Every program request that has passed the door (`main.require_installation`) is a contact. The
first one records the installation the token names: its id (`did`), whose it is -- the client's
tenant, recorded too the first time, or the team's, which is no tenant's -- its kind and its key.
Each later one notes when it was heard from, from where, and the version it says it is; at most
once a minute, so that a busy program does not write a row on every request.

**Refused:** an installation revoked (for good: its program has to sign in again on the website
and make a new key, which is a new installation); and a token that names an installation the hub
has recorded differently -- another key, another kind, another tenant. The website binds an
installation id to one account, project and key, so a genuine token never does that.

The bookkeeping runs as the caller (`as_tenant` for a client, `as_team` for the team), so row-
level security holds it to the caller's own rows like everything else: an installation id that
is recorded as somebody else's is simply not there to read, and is refused.
"""

from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.hub.auth.errors import Refused
from app.hub.auth.tokens import ProgramClaims
from app.hub.db import as_team, as_tenant
from app.hub.models import Installation

#: How stale `last_seen_at` may get before a contact writes it again.
SEEN_EVERY_SECONDS = 60
#: What a program may say its version is: shown, never trusted.
_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,31}$")


def reported_version(value: str | None) -> str | None:
    """The version a program says it is, if it is shaped like one; None for anything else."""
    return value if value is not None and _VERSION.match(value) else None


def record_contact(
    db: Session, claims: ProgramClaims, *, address: str | None, version: str | None
) -> Installation:
    """The installation ``claims`` names, recorded the first time and kept up to date after, in
    the caller's transaction, as the caller; otherwise refused."""
    client = claims.kind == "client"
    if client:
        try:
            as_tenant(db, claims.tenant or "")
        except ValueError:
            raise Refused("token's tenant is not one the hub can hold") from None
    else:
        as_team(db)
    installation = db.get(Installation, claims.installation_id, with_for_update=True)
    if installation is None:
        _first_contact(db, claims, address=address, version=version)
        installation = db.get(Installation, claims.installation_id, with_for_update=True)
    if installation is None:
        # It exists -- the insert did nothing -- but not as anything this caller may see.
        raise Refused("installation is recorded as somebody else's")
    if installation.state != "active":
        raise Refused("installation was revoked")
    if installation.key_thumbprint != claims.jkt or installation.kind != claims.kind:
        raise Refused("token does not match the installation the hub recorded")
    db.execute(
        text(
            "update installations set last_seen_at = now(), last_address = :address, "
            "client_version = coalesce(cast(:version as varchar), client_version) "
            "where installation_id = :id and ("
            "last_seen_at < now() - make_interval(secs => :every) "
            "or last_address is distinct from cast(:address as varchar) "
            "or (cast(:version as varchar) is not null "
            "and client_version is distinct from cast(:version as varchar)))"
        ),
        {
            "id": claims.installation_id,
            "address": address,
            "version": version,
            "every": SEEN_EVERY_SECONDS,
        },
    )
    return installation


def _first_contact(
    db: Session, claims: ProgramClaims, *, address: str | None, version: str | None
) -> None:
    """Record the installation -- and, for a client, its tenant -- unless it is already there,
    as two first contacts at the same moment both find."""
    client = claims.kind == "client"
    if client:
        db.execute(
            text("insert into tenants (tenant_id) values (:tenant) on conflict do nothing"),
            {"tenant": claims.tenant},
        )
    db.execute(
        text(
            "insert into installations "
            "(installation_id, tenant_id, kind, key_thumbprint, client_version, last_address) "
            "values (:id, :tenant, :kind, :jkt, :version, :address) "
            "on conflict (installation_id) do nothing"
        ),
        {
            "id": claims.installation_id,
            "tenant": claims.tenant if client else None,
            "kind": claims.kind,
            "jkt": claims.jkt,
            "version": version,
            "address": address,
        },
    )
