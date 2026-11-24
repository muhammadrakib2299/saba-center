"""A website that signs program tokens, and installations that prove their keys -- for the hub's
tests. Real keys, real signatures: nothing here is mocked except who holds them."""

from __future__ import annotations

import time
import uuid
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.hub.auth.dpop import access_token_hash
from app.hub.auth.jwk import b64url, thumbprint

ISSUER = "saba-center"
AUDIENCE = "saba-hub"
HUB = "https://hub.example.test"
WHOAMI = "/hub/v1/whoami"


def _ed25519_x(private: Ed25519PrivateKey) -> str:
    return b64url(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


class Website:
    """sabamobela.com as the hub sees it: a key set, and tokens signed with its key."""

    def __init__(self) -> None:
        self.private = Ed25519PrivateKey.generate()
        self.x = _ed25519_x(self.private)
        self.kid = thumbprint({"kty": "OKP", "crv": "Ed25519", "x": self.x})

    def jwk(self) -> dict[str, str]:
        return {
            "kty": "OKP",
            "crv": "Ed25519",
            "x": self.x,
            "kid": self.kid,
            "use": "sig",
            "alg": "EdDSA",
        }

    def jwks(self) -> dict[str, Any]:
        return {"keys": [self.jwk()]}

    def token(
        self,
        installation: Installation,
        *,
        headers: dict[str, Any] | None = None,
        **changes: Any,
    ) -> str:
        """A team member's token bound to ``installation``; ``changes`` replace claims, and a
        claim changed to None is left out."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": str(uuid.uuid4()),
            "sid": str(uuid.uuid4()),
            "did": "DV-7Q2M9K",
            "knd": "team",
            "scope": "hub:assignments hub:events",
            "cnf": {"jkt": installation.jkt},
            "iat": now,
            "exp": now + 600,
            "jti": uuid.uuid4().hex,
        } | changes
        header = {"kid": self.kid, "typ": "at+jwt"} | (headers or {})
        return jwt.encode(
            {key: value for key, value in claims.items() if value is not None},
            self.private,
            algorithm="EdDSA",
            headers=header,
        )

    def revocations(
        self,
        revoked: list[dict[str, Any]],
        *,
        headers: dict[str, Any] | None = None,
        key: Any = None,
        **changes: Any,
    ) -> str:
        """A batch of revocations as the website signs one (HB-15); ``changes`` replace claims
        (None leaves one out), ``key`` signs with another key than the website's."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "exp": now + 300,
            "jti": uuid.uuid4().hex,
            "items": revoked,
        } | changes
        header = {"kid": self.kid, "typ": "revocations+jwt"} | (headers or {})
        return jwt.encode(
            {name: value for name, value in claims.items() if value is not None},
            key or self.private,
            algorithm="EdDSA",
            headers=header,
        )

    def tenant_read(
        self,
        tenant: str,
        *,
        headers: dict[str, Any] | None = None,
        key: Any = None,
        **changes: Any,
    ) -> str:
        """A read of ``tenant``'s deliveries as the website signs one for its client portal
        (HB-18); ``changes`` replace claims (None leaves one out), ``key`` signs with another."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "exp": now + 60,
            "jti": uuid.uuid4().hex,
            "ten": tenant,
            "scope": "deliveries.read",
        } | changes
        header = {"kid": self.kid, "typ": "tenant-read+jwt"} | (headers or {})
        return jwt.encode(
            {name: value for name, value in claims.items() if value is not None},
            key or self.private,
            algorithm="EdDSA",
            headers=header,
        )


class Installation:
    """One desktop app on one PC, with the key pair it made there."""

    def __init__(self, algorithm: str = "EdDSA") -> None:
        self.algorithm = algorithm
        self.private: Any
        if algorithm == "EdDSA":
            self.private = Ed25519PrivateKey.generate()
            self.public_jwk: dict[str, str] = {
                "kty": "OKP",
                "crv": "Ed25519",
                "x": _ed25519_x(self.private),
            }
        else:
            self.private = ec.generate_private_key(ec.SECP256R1())
            numbers = self.private.public_key().public_numbers()
            self.public_jwk = {
                "kty": "EC",
                "crv": "P-256",
                "x": b64url(numbers.x.to_bytes(32, "big")),
                "y": b64url(numbers.y.to_bytes(32, "big")),
            }
        self.jkt = thumbprint(self.public_jwk)

    def proof(
        self,
        method: str,
        url: str,
        token: str,
        *,
        headers: dict[str, Any] | None = None,
        **changes: Any,
    ) -> str:
        """A DPoP proof for one request; ``changes`` replace claims (None leaves one out)."""
        claims: dict[str, Any] = {
            "jti": uuid.uuid4().hex,
            "htm": method,
            "htu": url,
            "iat": int(time.time()),
            "ath": access_token_hash(token),
        } | changes
        header = {"typ": "dpop+jwt", "jwk": self.public_jwk} | (headers or {})
        return jwt.encode(
            {key: value for key, value in claims.items() if value is not None},
            self.private,
            algorithm=self.algorithm,
            headers=header,
        )
