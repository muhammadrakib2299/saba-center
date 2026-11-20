"""The website's public keys: fetched, kept, and refreshed (D184; website HB-10).

The website publishes the public halves of the Ed25519 keys it signs program tokens with
(`GET /api/v1/center/jwks`). The hub fetches that set, keeps it for a while, and checks every
token against it -- no call to the website per request, and no secret of the website's here.

**When the set is fetched again.** When it is older than `cache_seconds`; and early when a token
names a key id the hub has not seen -- a rotation has begun -- but at most once every
`refetch_seconds`, so that a stream of made-up ids cannot make the hub hammer the website.

**When the website cannot be reached.** The set already held is still used for
`stale_grace_seconds` past its time, so a short outage of the website does not stop every
desktop; after that the hub refuses everything, because a key set nobody has confirmed for
hours could be one the website has since withdrawn. With no set at all, it refuses: it never
guesses a key.

**While the website is being asked.** One caller fetches, with the lock released, and nobody
else starts a second fetch. A caller the set already held can answer is answered from it at
once -- a slow website delays the one check that fetches, not every check behind it. Only a
caller the held set cannot answer (a key id it lacks, or no set yet, or one too old) waits for
that fetch, and for `wait_seconds` at most.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
import jwt
import structlog

from app.hub.auth.errors import Refused

log = structlog.get_logger(__name__)

#: Reads the key set document. Injected, so that tests and the WebSocket gateway need no network.
Fetch = Callable[[], Any]


def fetch_from(url: str, *, timeout: float = 5.0) -> Fetch:
    """A fetch of ``url`` over HTTPS that follows no redirect: the key set is where it was
    configured to be, or it is not there."""

    def fetch() -> Any:
        response = httpx.get(
            url, timeout=timeout, follow_redirects=False, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.json()

    return fetch


def _usable(jwk: Any) -> tuple[str, Any] | None:
    """A key from the set the hub may check tokens with, by its id; None for anything else.

    Only an Ed25519 signing key qualifies (`OKP`/`Ed25519`, `alg` EdDSA, `use` sig). A set that
    contains a private key by mistake does not get it used: it is skipped like any other wrong
    entry.
    """
    if not isinstance(jwk, dict) or "d" in jwk:
        return None
    if (jwk.get("kty"), jwk.get("crv")) != ("OKP", "Ed25519"):
        return None
    if jwk.get("alg", "EdDSA") != "EdDSA" or jwk.get("use", "sig") != "sig":
        return None
    kid = jwk.get("kid")
    if not isinstance(kid, str) or not kid:
        return None
    try:
        return kid, jwt.PyJWK(jwk, algorithm="EdDSA").key
    except (jwt.PyJWKError, jwt.InvalidKeyError, ValueError, TypeError):
        return None


def parse_key_set(document: Any) -> dict[str, Any]:
    """The usable keys of a JWKS document, by id. Raises ValueError for a document that is not a
    key set, or holds no usable key."""
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
        raise ValueError("not a JSON Web Key Set")
    found = dict(entry for entry in map(_usable, document["keys"]) if entry is not None)
    if not found:
        raise ValueError("the key set holds no usable Ed25519 signing key")
    return found


class WebsiteKeys:
    """The website's signing keys, as last fetched. Safe to share between threads."""

    def __init__(
        self,
        fetch: Fetch,
        *,
        cache_seconds: float = 300,
        refetch_seconds: float = 30,
        stale_grace_seconds: float = 3600,
        wait_seconds: float = 10,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetch = fetch
        self._cache_seconds = cache_seconds
        self._refetch_seconds = refetch_seconds
        self._stale_grace_seconds = stale_grace_seconds
        self._wait_seconds = wait_seconds
        self._clock = clock
        self._keys: dict[str, Any] = {}
        self._fetched_at: float | None = None
        self._attempted_at: float | None = None
        self._fetching = False
        self._lock = threading.Lock()
        self._fetch_ended = threading.Condition(self._lock)

    def key_for(self, kid: object) -> Any:
        """The public key ``kid`` names, or refused."""
        if not isinstance(kid, str) or not kid:
            raise Refused("token names no key")
        with self._lock:
            now = self._clock()
            if self._due(now) and self._may_fetch(now):
                self._fetch_unlocked(now)
            elif self._fetching and not self._answers(kid, now):
                self._fetch_ended.wait_for(lambda: not self._fetching, self._wait_seconds)
            if kid not in self._keys and self._may_fetch(now):
                self._fetch_unlocked(now)
            if self._fetched_at is None:
                raise Refused("the website's keys could not be fetched")
            if self._too_old(now):
                raise Refused("the website's keys are too old to trust")
            key = self._keys.get(kid)
            if key is None:
                raise Refused("token names a key the website does not publish")
            return key

    def _due(self, now: float) -> bool:
        return self._fetched_at is None or now - self._fetched_at >= self._cache_seconds

    def _too_old(self, now: float) -> bool:
        if self._fetched_at is None:
            return True
        return now - self._fetched_at > self._cache_seconds + self._stale_grace_seconds

    def _answers(self, kid: str, now: float) -> bool:
        """Whether the set held now can answer for ``kid`` without waiting for a fetch."""
        return not self._too_old(now) and kid in self._keys

    def _may_fetch(self, now: float) -> bool:
        if self._fetching:
            return False
        return self._attempted_at is None or now - self._attempted_at >= self._refetch_seconds

    def _fetch_unlocked(self, now: float) -> None:
        """Fetches the set with the lock released, as the one fetch in flight. Called, and
        returns, with the lock held."""
        self._fetching, self._attempted_at = True, now
        keys: dict[str, Any] | None = None
        self._lock.release()
        try:
            keys = self._read()
        finally:
            self._lock.acquire()
            if keys is not None:
                self._keys, self._fetched_at = keys, now
            self._fetching = False
            self._fetch_ended.notify_all()

    def _read(self) -> dict[str, Any] | None:
        try:
            return parse_key_set(self._fetch())
        except Exception as error:  # network, HTTP status, JSON, shape: all the same here
            log.warning("hub.jwks_fetch_failed", error=type(error).__name__)
            return None
