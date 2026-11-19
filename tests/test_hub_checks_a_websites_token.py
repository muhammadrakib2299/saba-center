"""H-11: the hub reads a program token the website signed (D184), and nothing else.

Every refusal here is a token someone could plausibly make: a real signature on the wrong
claims, a right-looking token under the wrong key, an old algorithm.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.hub.auth.errors import Refused
from app.hub.auth.keys import WebsiteKeys
from app.hub.auth.tokens import verify_access_token
from tests.hub_fakes import AUDIENCE, ISSUER, Installation, Website


@pytest.fixture
def website() -> Website:
    return Website()


@pytest.fixture
def installation() -> Installation:
    return Installation()


def check(website: Website, token: str):
    keys = WebsiteKeys(website.jwks)
    return verify_access_token(token, keys=keys, issuer=ISSUER, audience=AUDIENCE)


def test_a_team_members_token_is_read_whole(website: Website, installation: Installation) -> None:
    account = uuid.uuid4()

    claims = check(website, website.token(installation, sub=str(account)))

    assert claims.account_id == account
    assert (claims.installation_id, claims.kind, claims.tenant) == ("DV-7Q2M9K", "team", None)
    assert claims.scopes == frozenset({"hub:assignments", "hub:events"})
    assert claims.jkt == installation.jkt
    assert claims.allows("hub:events") and not claims.allows("hub:intake")


def test_a_clients_token_names_its_tenant(website: Website, installation: Installation) -> None:
    token = website.token(installation, knd="client", ten="T-81QW", scope="hub:intake")

    claims = check(website, token)

    assert (claims.kind, claims.tenant, claims.scopes) == ("client", "T-81QW", {"hub:intake"})


def test_a_clients_token_without_a_tenant_is_refused(
    website: Website, installation: Installation
) -> None:
    with pytest.raises(Refused, match="tenant"):
        check(website, website.token(installation, knd="client", scope="hub:intake"))


@pytest.mark.parametrize(
    "changes",
    [
        {"exp": int(time.time()) - 1},
        {"aud": "saba-center/tg_sell"},  # today's gateway token: for the app, not the hub
        {"iss": "someone-else"},
        {"did": None},
        {"did": "has spaces in it"},
        {"knd": "admin"},
        {"knd": None},
        {"scope": None},
        {"scope": ["hub:events"]},
        {"cnf": None},
        {"cnf": {"x5t#S256": "abc"}},
        {"cnf": {"jkt": "too-short"}},
        {"sub": "not-an-id"},
        {"sid": None},
        {"jti": None},
        {"ten": ""},
    ],
)
def test_a_well_signed_token_of_the_wrong_shape_is_refused(
    website: Website, installation: Installation, changes: dict[str, Any]
) -> None:
    with pytest.raises(Refused):
        check(website, website.token(installation, **changes))


def test_a_token_that_is_not_an_access_token_is_refused(
    website: Website, installation: Installation
) -> None:
    with pytest.raises(Refused, match="access token"):
        check(website, website.token(installation, headers={"typ": "JWT"}))


def test_a_token_under_a_key_the_website_does_not_publish_is_refused(
    website: Website, installation: Installation
) -> None:
    with pytest.raises(Refused, match="does not publish"):
        check(website, website.token(installation, headers={"kid": "a-key-nobody-has"}))


def test_another_key_signing_under_the_websites_id_forges_nothing(
    website: Website, installation: Installation
) -> None:
    forger = Website()
    forger.kid = website.kid

    with pytest.raises(Refused, match="InvalidSignatureError"):
        check(website, forger.token(installation))


def test_the_public_key_used_as_an_hmac_secret_forges_nothing(
    website: Website, installation: Installation
) -> None:
    public = website.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    claims = jwt.decode(website.token(installation), options={"verify_signature": False})
    for secret in (public, website.x.encode()):
        forged = jwt.encode(claims, secret, "HS256", headers={"kid": website.kid, "typ": "at+jwt"})

        with pytest.raises(Refused, match="EdDSA"):
            check(website, forged)


def test_an_unsigned_token_is_refused(website: Website, installation: Installation) -> None:
    claims = jwt.decode(website.token(installation), options={"verify_signature": False})
    unsigned = jwt.encode(claims, None, "none", headers={"kid": website.kid, "typ": "at+jwt"})

    with pytest.raises(Refused):
        check(website, unsigned)


@pytest.mark.parametrize("token", ["", "not.a.token", "a.b", "....."])
def test_what_is_not_a_token_is_refused(website: Website, token: str) -> None:
    with pytest.raises(Refused):
        check(website, token)


def test_a_rotated_in_key_is_found_without_waiting(installation: Installation) -> None:
    """The website puts a new key first; a token under it arrives before the hub's cached set
    has expired. The hub fetches early, once, and accepts it."""
    old, new = Website(), Website()
    published = {"keys": [old.jwk()]}
    keys = WebsiteKeys(lambda: published, refetch_seconds=0)
    verify_access_token(old.token(installation), keys=keys, issuer=ISSUER, audience=AUDIENCE)

    published = {"keys": [new.jwk(), old.jwk()]}

    claims = verify_access_token(
        new.token(installation), keys=keys, issuer=ISSUER, audience=AUDIENCE
    )
    assert claims.jkt == installation.jkt


def test_a_stranger_key_in_the_set_is_never_ours_to_sign(installation: Installation) -> None:
    """The set holds public keys only; a key someone else generated is not in it."""
    stranger = Ed25519PrivateKey.generate()
    website = Website()
    token = jwt.encode(
        jwt.decode(website.token(installation), options={"verify_signature": False}),
        stranger,
        "EdDSA",
        headers={"kid": website.kid, "typ": "at+jwt"},
    )

    with pytest.raises(Refused):
        check(website, token)
