"""H-11: the installation proves, on every request, that it holds the key its token is bound to
(RFC 9449; D186).

The proofs refused here are the ones an attacker holds: a proof seen on the wire (replayed, or
used for another request, URL or token), a proof by the wrong key, a proof made with a key it
should never have sent, and a proof older or newer than any honest clock.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.hub.auth.dpop import MemoryReplayStore, normalised_url, verify_proof
from app.hub.auth.errors import Refused
from app.hub.auth.jwk import b64url, thumbprint
from tests.hub_fakes import HUB, WHOAMI, Installation, Website

URL = HUB + WHOAMI


@pytest.fixture
def installation() -> Installation:
    return Installation()


@pytest.fixture
def token(installation: Installation) -> str:
    return Website().token(installation)


def check(proof: str, token: str, installation: Installation, **overrides: Any) -> None:
    arguments: dict[str, Any] = {
        "method": "GET",
        "url": URL,
        "access_token": token,
        "expected_jkt": installation.jkt,
        "replay": MemoryReplayStore(),
        "max_age": 60,
        "clock_skew": 5,
    } | overrides
    verify_proof(proof, **arguments)


@pytest.mark.parametrize("algorithm", ["EdDSA", "ES256"])
def test_a_proof_by_the_bound_key_holds(algorithm: str) -> None:
    """Ed25519 in software, and P-256 -- what a TPM can hold."""
    installation = Installation(algorithm)
    token = Website().token(installation)

    check(installation.proof("GET", URL, token), token, installation)


def test_the_same_proof_twice_is_refused(installation: Installation, token: str) -> None:
    replay = MemoryReplayStore()
    proof = installation.proof("GET", URL, token)
    check(proof, token, installation, replay=replay)

    with pytest.raises(Refused, match="used before"):
        check(proof, token, installation, replay=replay)


def test_a_proof_refused_for_something_else_does_not_use_up_its_id(
    installation: Installation, token: str
) -> None:
    replay = MemoryReplayStore()
    proof = installation.proof("GET", URL, token, jti="a" * 32)
    with pytest.raises(Refused, match="another method"):
        check(proof, token, installation, replay=replay, method="POST")

    check(proof, token, installation, replay=replay)


def test_a_proof_by_another_installations_key_is_refused(token: str) -> None:
    """A real proof, by a real key -- not the one this token is bound to."""
    bound, other = Installation(), Installation()
    token = Website().token(bound)

    with pytest.raises(Refused, match="not bound to"):
        check(other.proof("GET", URL, token), token, bound)


def test_a_proof_that_names_the_bound_key_but_is_signed_by_another_is_refused() -> None:
    bound, thief = Installation(), Installation()
    token = Website().token(bound)
    forged = thief.proof("GET", URL, token, headers={"jwk": bound.public_jwk})

    with pytest.raises(Refused, match="InvalidSignatureError"):
        check(forged, token, bound)


def test_a_proof_that_carries_its_private_key_is_refused(
    installation: Installation, token: str
) -> None:
    leaked = installation.public_jwk | {"d": b64url(b"\x01" * 32)}

    with pytest.raises(Refused, match="private key"):
        check(installation.proof("GET", URL, token, headers={"jwk": leaked}), token, installation)


@pytest.mark.parametrize(
    ("headers", "match"),
    [
        ({"typ": "JWT"}, "not a DPoP proof"),
        ({"typ": None}, "not a DPoP proof"),
        ({"jwk": None}, "no key"),
        ({"jwk": "not-an-object"}, "no key"),
    ],
)
def test_a_proof_of_the_wrong_kind_is_refused(
    installation: Installation, token: str, headers: dict[str, Any], match: str
) -> None:
    with pytest.raises(Refused, match=match):
        check(installation.proof("GET", URL, token, headers=headers), token, installation)


def test_an_rsa_proof_is_not_accepted(token: str) -> None:
    import jwt

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
    proof = jwt.encode(
        {"jti": "r" * 32, "htm": "GET", "htu": URL, "iat": int(time.time())},
        private,
        "RS256",
        headers={"typ": "dpop+jwt", "jwk": jwk},
    )
    bound = Installation()

    with pytest.raises(Refused, match="algorithm"):
        check(proof, Website().token(bound), bound)


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"htm": "POST"}, "another method"),
        ({"htu": HUB + "/hub/v1/events"}, "another URL"),
        ({"htu": "https://evil.example.test" + WHOAMI}, "another URL"),
        ({"htu": "http://hub.example.test" + WHOAMI}, "another URL"),
        # Times as offsets from when the test runs, not from when it was collected: under load
        # the two can be far enough apart that "30 s ahead" is no longer ahead (2026-11-20).
        ({"iat": lambda now: now - 61}, "too old"),
        ({"iat": lambda now: now + 30}, "ImmatureSignatureError|future"),
        ({"ath": None}, "another token"),
        ({"ath": b64url(b"\x00" * 32)}, "another token"),
        ({"jti": "short"}, "random id"),
        ({"jti": None}, "MissingRequiredClaimError"),
        ({"htm": None}, "MissingRequiredClaimError"),
    ],
)
def test_a_proof_for_another_request_is_refused(
    installation: Installation, token: str, changes: dict[str, Any], match: str
) -> None:
    now = int(time.time())
    changes = {key: value(now) if callable(value) else value for key, value in changes.items()}

    with pytest.raises(Refused, match=match):
        check(installation.proof("GET", URL, token, **changes), token, installation)


def test_a_proof_made_for_another_token_is_refused(installation: Installation) -> None:
    website = Website()
    first, second = website.token(installation), website.token(installation)

    with pytest.raises(Refused, match="another token"):
        check(installation.proof("GET", URL, first), second, installation)


def test_a_little_clock_skew_is_forgiven(installation: Installation, token: str) -> None:
    check(installation.proof("GET", URL, token, iat=int(time.time()) + 3), token, installation)


def test_the_query_and_fragment_are_not_part_of_the_url(
    installation: Installation, token: str
) -> None:
    proof = installation.proof("GET", URL + "?page=2#top", token)

    check(proof, token, installation, url=URL + "?page=3")


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("https://HUB.Example.TEST/hub/v1/whoami", "https://hub.example.test/hub/v1/whoami"),
        ("https://hub.example.test:443/hub/v1/whoami", "https://hub.example.test/hub/v1/whoami"),
        ("https://hub.example.test:8443/x?y=1#z", "https://hub.example.test:8443/x"),
        ("https://hub.example.test", "https://hub.example.test/"),
        ("https://hub.example.test:notaport/x", ""),
    ],
)
def test_urls_are_compared_as_rfc_3986_normalises_them(given: str, expected: str) -> None:
    assert normalised_url(given) == expected


def test_a_replay_store_forgets_an_id_once_no_proof_could_carry_it() -> None:
    now = [1000.0]
    store = MemoryReplayStore(clock=lambda: now[0])
    assert store.first_use("j" * 32, keep_for=65)
    assert not store.first_use("j" * 32, keep_for=65)

    now[0] += 66

    assert store.first_use("j" * 32, keep_for=65)


def test_a_replay_store_sweeps_out_old_ids_at_most_once_a_second() -> None:
    """Not a walk through every id held on every proof: a busy hub sweeps once a second."""
    now = [0.0]
    store = MemoryReplayStore(clock=lambda: now[0])
    assert store.first_use("a" * 32, keep_for=0.5)

    now[0] = 0.6
    assert store.first_use("b" * 32, keep_for=0.5)
    assert len(store) == 2  # a's time is up, but the last sweep was under a second ago

    now[0] = 1.2
    assert store.first_use("c" * 32, keep_for=0.5)
    assert len(store) == 1  # swept: a and b are gone, c is held


def test_an_id_whose_time_is_up_is_free_again_before_any_sweep() -> None:
    now = [0.0]
    store = MemoryReplayStore(clock=lambda: now[0])
    assert store.first_use("j" * 32, keep_for=0.5)

    now[0] = 0.6  # past its time, and no sweep yet

    assert store.first_use("j" * 32, keep_for=0.5)
    assert not store.first_use("j" * 32, keep_for=0.5)


def test_the_thumbprint_is_rfc_8037s() -> None:
    """RFC 8037 appendix A.3: the same function the website names its keys with."""
    jwk = {"kty": "OKP", "crv": "Ed25519", "x": "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo"}

    assert thumbprint(jwk) == "kPrK_qmxVWaYVA9wwBF6Iuo3vVzz7TxHCTwXBygrS4k"
