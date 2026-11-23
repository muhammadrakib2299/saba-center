"""This installation's own key and the DPoP proofs it signs (D210)."""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import time

import jwt
import pytest

from app.server.config import get_settings
from app.server.infra import dpapi, installation_key


def b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _raise(exc):
    def raiser(*_args, **_kwargs):
        raise exc

    return raiser


def test_the_key_is_made_once_and_kept():
    first = installation_key.thumbprint()
    installation_key.reset_for_tests()
    assert installation_key.thumbprint() == first
    assert (get_settings().data_dir / "installation.key").exists()


def test_the_thumbprint_is_rfc_7638():
    jwk = installation_key.public_jwk()
    assert jwk.keys() == {"crv", "kty", "x"} and (jwk["kty"], jwk["crv"]) == ("OKP", "Ed25519")
    canonical = json.dumps(jwk, sort_keys=True, separators=(",", ":")).encode()
    assert installation_key.thumbprint() == b64url(hashlib.sha256(canonical).digest())


def test_a_proof_carries_what_the_gateway_requires():
    htu = "https://center.sabamobela.com/api/v1/center/device/token"
    proof = installation_key.dpop_proof(htm="POST", htu=htu)
    header = jwt.get_unverified_header(proof)
    assert header["typ"] == "dpop+jwt" and header["alg"] == "EdDSA"
    assert header["jwk"] == installation_key.public_jwk()
    claims = jwt.decode(proof, jwt.PyJWK(header["jwk"]).key, algorithms=["EdDSA"])
    assert claims["htm"] == "POST" and claims["htu"] == htu
    assert 16 <= len(claims["jti"]) <= 128 and abs(claims["iat"] - time.time()) < 5
    assert "ath" not in claims


def test_ath_is_the_hash_of_the_token_it_travels_with():
    proof = installation_key.dpop_proof(
        htm="GET", htu="https://x/api/v1/center/me", access_token="a.b.c"
    )
    claims = jwt.decode(proof, options={"verify_signature": False})
    assert claims["ath"] == b64url(hashlib.sha256(b"a.b.c").digest())


def test_every_proof_has_its_own_jti():
    jtis = {
        jwt.decode(
            installation_key.dpop_proof(htm="GET", htu="https://x/me"),
            options={"verify_signature": False},
        )["jti"]
        for _ in range(3)
    }
    assert len(jtis) == 3


def test_the_device_secret_is_32_bytes_and_kept():
    secret = installation_key.device_secret()
    installation_key.reset_for_tests()
    assert len(secret) == 32 and installation_key.device_secret() == secret


def test_a_key_file_this_pc_cannot_open_is_set_aside_and_replaced(monkeypatch):
    first = installation_key.thumbprint()
    installation_key.reset_for_tests()
    monkeypatch.setattr(dpapi, "unprotect", _raise(dpapi.DpapiError("another user")))
    assert installation_key.thumbprint() != first
    assert list(get_settings().data_dir.glob("installation.key.unreadable-*"))


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows'")
def test_on_windows_the_file_holds_no_key_in_the_clear():
    installation_key.thumbprint()
    stored = json.loads((get_settings().data_dir / "installation.key").read_text())
    assert dpapi.SEALS and stored["sealed"] is True
    assert len(base64.b64decode(stored["private"])) > 32  # a DPAPI blob, not the raw 32 bytes
