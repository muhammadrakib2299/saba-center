"""The clients' app and the hub seal alike (H-23, D223, D225).

The app (`client-desktop/`, Node) seals each account's files to the hub's intake key; the hub's
worker (`app/hub/sealing.py`, Python) opens them. Two languages, one format: a difference in a
byte of the header, the key derivation or the bundle would mean every delivery fails. So
`tests/fixtures/client_app/vectors.json` -- test keys only -- carries a file sealed by the app's
own `lib/seal.cjs`, which the worker must open, and one sealed here, which the app's tests open
(`client-desktop/test/seal.test.cjs`). The intake key's signature, made by the hub's door, is
checked by the app against the signing key built into it: the same message on both sides.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.hub.intake import INTAKE_KEY_CONTEXT, intake_key_message
from app.hub.sealing import SEAL_INFO, secret_key, unbundle, unseal, x25519_private

ROOT = Path(__file__).resolve().parents[1]
VECTORS = json.loads((ROOT / "tests" / "fixtures" / "client_app" / "vectors.json").read_text())
APP = ROOT / "client-desktop" / "lib"


def _keys() -> dict:
    return {VECTORS["intake_kid"]: x25519_private(VECTORS["intake_private_key"])}


def test_the_worker_opens_what_the_app_sealed() -> None:
    files = unbundle(unseal(base64.b64decode(VECTORS["node_sealed"]), _keys()))

    assert [name for name, _ in files] == [entry["name"] for entry in VECTORS["node_files"]]
    assert [data for _, data in files] == [
        base64.b64decode(entry["text_base64"]) for entry in VECTORS["node_files"]
    ]


def test_what_this_side_sealed_for_the_app_still_opens() -> None:
    files = unbundle(unseal(base64.b64decode(VECTORS["python_sealed"]), _keys()))

    assert [(name, len(data)) for name, data in files] == [
        (entry["name"], entry["size"]) for entry in VECTORS["files"]
    ]


def test_the_doors_signature_is_over_what_the_app_checks() -> None:
    signed = VECTORS["signed_intake_key"]
    public = Ed25519PublicKey.from_public_bytes(secret_key(VECTORS["signing_public_key"]))

    # Raises if the signature is not over this message.
    public.verify(
        secret_key(signed["signature"], length=64),
        intake_key_message(signed["kid"], signed["public_key"]),
    )


def test_the_app_names_the_same_contexts() -> None:
    hub = (APP / "hub.cjs").read_text(encoding="utf-8")
    seal = (APP / "seal.cjs").read_text(encoding="utf-8")

    assert f'INTAKE_KEY_CONTEXT = "{INTAKE_KEY_CONTEXT}"' in hub
    assert f'Buffer.from("{SEAL_INFO.decode()}", "ascii")' in seal
