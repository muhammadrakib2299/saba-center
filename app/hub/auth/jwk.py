"""Public keys as JWKs: which the hub accepts, and their thumbprints (RFC 7517, 7638, 8037).

An installation proves itself with a key pair it made on its PC (D186). Two kinds are accepted:

- **Ed25519** (`EdDSA`), which any PC makes in software and Windows keeps with DPAPI;
- **P-256** (`ES256`), which is what a TPM can hold -- D186's "a TPM-held key later" -- since a
  TPM 2.0 does not do Ed25519.

A key is named by its RFC 7638 thumbprint everywhere: the website writes it into the token it
binds to the installation (`cnf.jkt`, RFC 9449 §6.1), and the hub compares it with the key the
proof carries. One function computes it for both kinds.
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

import jwt

from app.hub.auth.errors import Refused

#: What an installation may sign a proof with, and the key that algorithm needs.
PROOF_ALGORITHMS: dict[str, tuple[str, str]] = {
    "EdDSA": ("OKP", "Ed25519"),
    "ES256": ("EC", "P-256"),
}

#: The members RFC 7638 §3.2 hashes, per key type, already in lexicographic order.
_REQUIRED = {"OKP": ("crv", "kty", "x"), "EC": ("crv", "kty", "x", "y")}

#: Members that only a private key (or a symmetric one) has. A proof that carries one has sent
#: its secret over the wire, and is refused rather than used.
_PRIVATE = frozenset({"d", "p", "q", "dp", "dq", "qi", "oth", "k"})


def b64url(raw: bytes) -> str:
    """Base64url without padding, as every JOSE value is written."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def thumbprint(jwk: Any) -> str:
    """The RFC 7638 thumbprint of a public JWK: SHA-256 of its required members, in
    lexicographic order and without whitespace, base64url-encoded."""
    if not isinstance(jwk, dict):
        raise Refused("key is not a JSON object", proof=True)
    members = _REQUIRED.get(str(jwk.get("kty")))
    if members is None:
        raise Refused("key type has no thumbprint here", proof=True)
    values = {member: jwk.get(member) for member in members}
    if not all(isinstance(value, str) and value for value in values.values()):
        raise Refused("key is missing a required member", proof=True)
    canonical = json.dumps(values, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return b64url(hashlib.sha256(canonical).digest())


def public_key_for(jwk: Any, algorithm: str) -> Any:
    """The key object a proof's `jwk` header describes, if it is a **public** key of the kind
    ``algorithm`` signs with; otherwise refused."""
    if not isinstance(jwk, dict):
        raise Refused("proof carries no key", proof=True)
    if _PRIVATE & jwk.keys():
        raise Refused("proof carries a private key", proof=True)
    expected = PROOF_ALGORITHMS.get(algorithm)
    if expected is None:
        raise Refused("proof algorithm is not accepted", proof=True)
    if (jwk.get("kty"), jwk.get("crv")) != expected:
        raise Refused("proof key does not match its algorithm", proof=True)
    try:
        return jwt.PyJWK(jwk, algorithm=algorithm).key
    except (jwt.PyJWKError, jwt.InvalidKeyError, ValueError, TypeError):
        raise Refused("proof key cannot be read", proof=True) from None
