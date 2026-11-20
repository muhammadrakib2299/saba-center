"""The installation's proof of possession, on every request (RFC 9449; D186).

The desktop app signs a short JWT for each request with its own private key, which never
leaves its PC, and sends it in the `DPoP` header beside the token. The checks are RFC 9449
§4.3's, in its order, plus §4.3's token binding (§7.1) -- each a refusal of its own in the log:

1. one JWT; `typ` is `dpop+jwt`; `alg` is one the hub accepts (`jwk.PROOF_ALGORITHMS`);
2. its `jwk` header is a **public** key of that kind, and it is **the key the token is bound
   to** (its thumbprint is the token's `cnf.jkt`);
3. the signature holds with that key;
4. `htm` is this request's method and `htu` its URL, without query or fragment;
5. `iat` is recent: not older than `max_age`, not ahead by more than `clock_skew`;
6. `ath` is the hash of the access token it was sent with;
7. `jti` was never seen before (checked last, so a proof refused for anything else does not
   use up an id).

A token stolen from a PC is useless without the key; a proof seen on the wire is useless for
another request, another URL, another token, or a second time.
"""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections.abc import Callable
from typing import Protocol
from urllib.parse import urlsplit, urlunsplit

import jwt

from app.hub.auth.errors import Refused
from app.hub.auth.jwk import PROOF_ALGORITHMS, b64url, public_key_for, thumbprint

PROOF_TYPE = "dpop+jwt"
_DEFAULT_PORTS = {("https", 443), ("http", 80)}


class ReplayStore(Protocol):
    def first_use(self, jti: str, *, keep_for: float) -> bool:
        """True the first time ``jti`` is seen within ``keep_for`` seconds, False after."""
        ...


class MemoryReplayStore:
    """The proof ids seen lately, in this process (stage 1, D193).

    Each id is kept as long as a proof bearing it could still be accepted, then forgotten. An
    id's own time is checked whenever it comes back; the ids whose time is up are swept out all
    at once at most every ``sweep_seconds``, not on every proof, so a busy hub does not walk the
    whole table for each request. A second hub process needs a store both share (PostgreSQL), or
    a proof could be used once at each of them.
    """

    def __init__(
        self, clock: Callable[[], float] = time.monotonic, *, sweep_seconds: float = 1.0
    ) -> None:
        self._clock = clock
        self._sweep_seconds = sweep_seconds
        self._seen: dict[str, float] = {}
        self._swept_at: float | None = None
        self._lock = threading.Lock()

    def __len__(self) -> int:
        """How many ids are held now, the swept-out not counted."""
        with self._lock:
            return len(self._seen)

    def first_use(self, jti: str, *, keep_for: float) -> bool:
        with self._lock:
            now = self._clock()
            if self._swept_at is None or now - self._swept_at >= self._sweep_seconds:
                self._seen = {seen: until for seen, until in self._seen.items() if until > now}
                self._swept_at = now
            until = self._seen.get(jti)
            if until is not None and until > now:
                return False
            self._seen[jti] = now + keep_for
            return True


def access_token_hash(token: str) -> str:
    """`ath`: base64url of the SHA-256 of the access token's ASCII (RFC 9449 §4.2)."""
    return b64url(hashlib.sha256(token.encode("ascii")).digest())


def normalised_url(url: str) -> str:
    """A URL as RFC 9449 §4.3 compares it: no query, no fragment; scheme and host in lower case
    and a default port left out (RFC 3986 §6.2.2)."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:
        return ""
    netloc = host if port is None or (scheme, port) in _DEFAULT_PORTS else f"{host}:{port}"
    return urlunsplit((scheme, netloc, parts.path or "/", "", ""))


def verify_proof(
    proof: str,
    *,
    method: str,
    url: str,
    access_token: str,
    expected_jkt: str,
    replay: ReplayStore,
    max_age: int,
    clock_skew: int,
    now: float | None = None,
) -> None:
    """Returns when ``proof`` holds for this request and this token; otherwise refused."""
    try:
        header = jwt.get_unverified_header(proof)
    except jwt.PyJWTError:
        raise Refused("proof cannot be read", proof=True) from None
    if header.get("typ") != PROOF_TYPE:
        raise Refused("proof is not a DPoP proof", proof=True)
    algorithm = header.get("alg")
    if algorithm not in PROOF_ALGORITHMS:
        raise Refused("proof algorithm is not accepted", proof=True)
    jwk = header.get("jwk")
    key = public_key_for(jwk, algorithm)
    if not hmac.compare_digest(thumbprint(jwk), expected_jkt):
        raise Refused("proof is signed by a key the token is not bound to", proof=True)
    try:
        claims = jwt.decode(
            proof,
            key,
            algorithms=[algorithm],
            # `iat` may be ahead by the skew we allow; how old it may be is checked below.
            leeway=clock_skew,
            options={"require": ["jti", "htm", "htu", "iat"], "verify_aud": False},
        )
    except jwt.PyJWTError as error:
        raise Refused(f"proof refused: {type(error).__name__}", proof=True) from None

    if claims["htm"] != method.upper():
        raise Refused("proof is for another method", proof=True)
    target = claims["htu"]
    if not isinstance(target, str) or normalised_url(target) != normalised_url(url):
        raise Refused("proof is for another URL", proof=True)
    issued = claims["iat"]
    if not isinstance(issued, int | float):
        raise Refused("proof's time is not a time", proof=True)
    current = time.time() if now is None else now
    if issued > current + clock_skew:
        raise Refused("proof is from the future", proof=True)
    if issued < current - max_age:
        raise Refused("proof is too old", proof=True)
    bound_to = claims.get("ath")
    if not isinstance(bound_to, str) or not hmac.compare_digest(
        bound_to, access_token_hash(access_token)
    ):
        raise Refused("proof is for another token", proof=True)
    jti = claims["jti"]
    if not isinstance(jti, str) or not 16 <= len(jti) <= 128:
        raise Refused("proof's id is not a random id", proof=True)
    if not replay.first_use(jti, keep_for=max_age + clock_skew):
        raise Refused("proof was used before", proof=True)
