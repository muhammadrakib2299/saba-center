"""Revocations from the website (the website's HB-15; D186, D202, the spec's section 6.7).

When the website ends a session or revokes an installation -- a sign-out, a suspension, a
password changed, a switch turned off, a program signed out from *Computers* or the Admin Portal
-- it tells the hub in a **signed batch**: a compact JWS made with the same Ed25519 key it signs
tokens with, so the hub checks it with the key set it already holds and no secret is shared
(D184). The hub keeps each revoked id (`revocations`) and the door refuses any token that names
one from then on, minutes before the token would have expired by itself.

The batch: header `alg` EdDSA, `kid`, `typ` `revocations+jwt`; claims `iss` the website, `aud`
the hub, `iat`, a short `exp`, and `items` -- each `{"seq", "kind": "session"|"installation",
"id", "at"}`. A batch sent twice changes nothing: a revocation is only ever applied, never
undone, so a replay can do no harm and is not guarded against.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import jwt
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.hub.auth.errors import Refused
from app.hub.auth.keys import WebsiteKeys
from app.hub.auth.tokens import ProgramClaims
from app.hub.db import as_staff

BATCH_TYPE = "revocations+jwt"
#: The most one batch may hold. The website sends no more (its `BATCH_LIMIT`): the two move
#: together, or the website's largest batch would be refused every time it was sent.
MAX_ITEMS = 500
KINDS = frozenset({"session", "installation"})
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
#: A session's revocation is kept this long: no token outlives its session by more.
SESSION_KEPT = "1 day"


@dataclass(frozen=True, slots=True)
class Revoked:
    kind: str
    subject_id: str
    at: datetime


def verify_batch(batch: str, *, keys: WebsiteKeys, issuer: str, audience: str) -> list[Revoked]:
    """The revocations a genuine, unexpired batch from the website carries; otherwise refused."""
    try:
        header = jwt.get_unverified_header(batch)
    except jwt.PyJWTError:
        raise Refused("revocation batch cannot be read") from None
    if header.get("alg") != "EdDSA" or header.get("typ") != BATCH_TYPE:
        raise Refused("not a revocation batch")
    key = keys.key_for(header.get("kid"))
    try:
        claims = jwt.decode(
            batch,
            key,
            algorithms=["EdDSA"],
            audience=audience,
            issuer=issuer,
            options={"require": ["iss", "aud", "iat", "exp", "items"]},
        )
    except jwt.PyJWTError as error:
        raise Refused(f"revocation batch refused: {type(error).__name__}") from None
    items = claims["items"]
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise Refused("revocation batch holds no list of items, or too long a one")
    return [_item(each) for each in items]


def _item(item: Any) -> Revoked:
    if not isinstance(item, dict):
        raise Refused("a revocation is not an object")
    kind, subject, at = item.get("kind"), item.get("id"), item.get("at")
    if kind not in KINDS or not isinstance(subject, str) or not _ID.match(subject):
        raise Refused("a revocation names no session or installation")
    try:
        when = datetime.fromisoformat(str(at))
    except ValueError:
        raise Refused("a revocation's time is not a time") from None
    if when.tzinfo is None:
        raise Refused("a revocation's time has no zone")
    return Revoked(kind=str(kind), subject_id=subject, at=when)


def apply_revocations(db: Session, revoked: list[Revoked]) -> int:
    """Keep each revocation, mark a revoked installation the hub knows as revoked, and sweep the
    sessions' rows no token can outlive -- in the caller's transaction; how many were new.

    The installations' writes cross tenants, so they run as staff: an instruction the website
    signed, not a person's read."""
    as_staff(db)
    new = 0
    for each in revoked:
        kept = db.execute(
            text(
                "insert into revocations (kind, subject_id, revoked_at) values (:kind, :id, :at) "
                "on conflict do nothing returning subject_id"
            ),
            {"kind": each.kind, "id": each.subject_id, "at": each.at},
        ).first()
        new += kept is not None
        if each.kind == "installation":
            db.execute(
                text(
                    "update installations set state = 'revoked', revoked_at = :at, "
                    "revoke_reason = 'revoked_on_the_website' "
                    "where installation_id = :id and state = 'active'"
                ),
                {"id": each.subject_id, "at": each.at},
            )
    # The spec's 6.7: a revoked holder's leases end, and their accounts go to review (H-30).
    from app.hub.leases import end_for_revoked

    for each in revoked:
        if each.kind == "installation":
            end_for_revoked(db, installation_id=each.subject_id)
        else:
            end_for_revoked(db, session_id=each.subject_id)
    db.execute(
        text(
            "delete from revocations where kind = 'session' "
            f"and received_at < now() - interval '{SESSION_KEPT}'"
        )
    )
    return new


class RevokedRefused(Refused):
    """The website revoked what the token stands on -- its ``kind`` says which (D217): a revoked
    **installation** is told to sign out and wipe; a revoked **session** only to sign in again.
    Telling the two apart is the WebSocket's business (`connect.py`); every HTTP route answers
    both the same, as any other refusal."""

    def __init__(self, kind: str) -> None:
        super().__init__(f"the website has revoked this {kind}")
        self.kind = kind


def refuse_if_revoked(db: Session, claims: ProgramClaims) -> None:
    """Refused if the website has ended the token's session or revoked its installation. An
    installation's revocation is named first: it is the stronger of the two."""
    revoked = db.execute(
        text(
            "select kind from revocations where (kind = 'installation' and subject_id = :did) "
            "or (kind = 'session' and subject_id = :sid) "
            "order by case kind when 'installation' then 0 else 1 end limit 1"
        ),
        {"did": claims.installation_id, "sid": str(claims.session_id)},
    ).first()
    if revoked is not None:
        raise RevokedRefused(str(revoked[0]))
