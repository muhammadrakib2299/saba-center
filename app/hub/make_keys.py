"""`python -m app.hub.make_keys` -- the hub's keys, made once by the deploy (D223).

Prints, as `deploy/.env` lines, every key the hub needs and `deploy/.env` does not yet hold
(its names are read from standard input, one per line, as `deploy.sh` sends them): the intake
key pair (X25519), the key the door signs the intake key with (Ed25519), the master key and the
blind-index key (32 random bytes each). Raw keys in base64url. Nothing is printed twice: a key
that is there stays the key.
"""

from __future__ import annotations

import os
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from app.hub.sealing import b64

_RAW = serialization.Encoding.Raw


def _raw_private(key: X25519PrivateKey | Ed25519PrivateKey) -> bytes:
    return key.private_bytes(_RAW, serialization.PrivateFormat.Raw, serialization.NoEncryption())


def _raw_public(key: X25519PrivateKey | Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(_RAW, serialization.PublicFormat.Raw)


def made(have: set[str]) -> list[str]:
    lines: list[str] = []
    if "HUB_INTAKE_PRIVATE_KEY" not in have or "HUB_INTAKE_PUBLIC_KEY" not in have:
        intake = X25519PrivateKey.generate()
        lines += [
            f"HUB_INTAKE_PRIVATE_KEY={b64(_raw_private(intake))}",
            f"HUB_INTAKE_PUBLIC_KEY={b64(_raw_public(intake))}",
        ]
    if "HUB_SIGNING_KEY" not in have or "HUB_SIGNING_PUBLIC_KEY" not in have:
        signing = Ed25519PrivateKey.generate()
        lines += [
            f"HUB_SIGNING_KEY={b64(_raw_private(signing))}",
            f"HUB_SIGNING_PUBLIC_KEY={b64(_raw_public(signing))}",
        ]
    for name in ("HUB_MASTER_KEY", "HUB_BLIND_KEY"):
        if name not in have:
            lines.append(f"{name}={b64(os.urandom(32))}")
    return lines


def main() -> None:
    have = {line.strip() for line in sys.stdin if line.strip()}
    for line in made(have):
        print(line)


if __name__ == "__main__":
    main()
