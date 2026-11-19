"""The website's access token, as the hub reads it (D184).

The website signs it with Ed25519 (`typ` `at+jwt`, RFC 9068) and the hub checks it against the
published keys (`keys.py`). Beyond signature, issuer, audience and expiry, the hub acts on these
claims, and refuses a token that lacks any of them:

| Claim | What it is |
|---|---|
| `sub` | the account (a UUID) |
| `sid` | the website session the token belongs to (a UUID) |
| `did` | the installation: one desktop app on one PC (D186) |
| `knd` | `client` (Saba MoBeLa Desktop) or `team` (Saba Center) (D187) |
| `ten` | the tenant -- required for a client, absent for the team (D188) |
| `scope` | what the token may do, space-separated (RFC 9068 §2.2.3) |
| `cnf.jkt` | the thumbprint of the installation's key the token is bound to (RFC 9449 §6.1) |
| `jti` | the token's own id |

A token that is not bound to a key is refused outright: the hub takes no plain bearer token
from a program (D186).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import jwt

from app.hub.auth.errors import Refused
from app.hub.auth.keys import WebsiteKeys

ALGORITHM = "EdDSA"
TOKEN_TYPE = "at+jwt"
KINDS = frozenset({"client", "team"})

_REQUIRED = ["iss", "aud", "sub", "sid", "did", "knd", "scope", "cnf", "iat", "exp", "jti"]
#: An installation id is an identifier, never free text.
_INSTALLATION = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
#: A SHA-256 thumbprint, base64url without padding.
_THUMBPRINT = re.compile(r"^[A-Za-z0-9_-]{43}$")


@dataclass(frozen=True, slots=True)
class ProgramClaims:
    """What a checked token says about the program calling."""

    account_id: uuid.UUID
    session_id: uuid.UUID
    installation_id: str
    kind: str
    tenant: str | None
    scopes: frozenset[str]
    jkt: str
    token_id: str
    expires_at: datetime

    def allows(self, scope: str) -> bool:
        return scope in self.scopes


def verify_access_token(
    token: str, *, keys: WebsiteKeys, issuer: str, audience: str
) -> ProgramClaims:
    """The claims of a genuine, unexpired, key-bound token for the hub; otherwise refused."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise Refused("token cannot be read") from None
    # The algorithm is the hub's to choose, not the token's: only EdDSA is ever checked, so a
    # token cannot ask to be checked some weaker way.
    if header.get("alg") != ALGORITHM:
        raise Refused("token is not signed with EdDSA")
    if header.get("typ") != TOKEN_TYPE:
        raise Refused("token is not an access token")
    key = keys.key_for(header.get("kid"))
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=[ALGORITHM],
            audience=audience,
            issuer=issuer,
            options={"require": _REQUIRED},
        )
    except jwt.ExpiredSignatureError:
        raise Refused("token has expired") from None
    except jwt.PyJWTError as error:
        raise Refused(f"token refused: {type(error).__name__}") from None
    return _claims_of(claims)


def _claims_of(claims: dict[str, object]) -> ProgramClaims:
    try:
        account_id = uuid.UUID(str(claims["sub"]))
        session_id = uuid.UUID(str(claims["sid"]))
    except ValueError:
        raise Refused("token's account or session is not an id") from None
    installation = claims["did"]
    if not isinstance(installation, str) or not _INSTALLATION.match(installation):
        raise Refused("token's installation is not an id")
    kind = claims["knd"]
    if kind not in KINDS:
        raise Refused("token is for no known kind of program")
    tenant = claims.get("ten")
    if tenant is not None and not (isinstance(tenant, str) and tenant):
        raise Refused("token's tenant is not an id")
    if kind == "client" and tenant is None:
        raise Refused("a client's token names no tenant")
    scope = claims["scope"]
    if not isinstance(scope, str):
        raise Refused("token's scope is not a list of words")
    confirmation = claims["cnf"]
    jkt = confirmation.get("jkt") if isinstance(confirmation, dict) else None
    if not isinstance(jkt, str) or not _THUMBPRINT.match(jkt):
        raise Refused("token is not bound to an installation's key")
    token_id = claims["jti"]
    if not isinstance(token_id, str) or not token_id:
        raise Refused("token has no id")
    expires = claims["exp"]
    if not isinstance(expires, int | float):
        raise Refused("token's expiry is not a time")
    return ProgramClaims(
        account_id=account_id,
        session_id=session_id,
        installation_id=installation,
        kind=str(kind),
        tenant=tenant,
        scopes=frozenset(scope.split()),
        jkt=jkt,
        token_id=token_id,
        expires_at=datetime.fromtimestamp(expires, tz=UTC),
    )
