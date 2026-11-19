"""H-10: the hub's application -- its health, and the door every program comes through.

End to end through the ASGI app: the headers a desktop sends, the answers it gets back.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.main import create_app
from tests.hub_fakes import HUB, WHOAMI, Installation, Website


@pytest.fixture
def website() -> Website:
    return Website()


@pytest.fixture
def installation() -> Installation:
    return Installation()


@pytest.fixture
def hub(website: Website) -> Iterator[TestClient]:
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    app = create_app(settings, keys=WebsiteKeys(website.jwks))
    with TestClient(app) as client:
        yield client


def signed(installation: Installation, token: str, path: str = WHOAMI) -> dict[str, str]:
    return {
        "Authorization": f"DPoP {token}",
        "DPoP": installation.proof("GET", HUB + path, token),
    }


def test_the_hub_says_it_is_up(hub: TestClient) -> None:
    response = hub.get("/hub/v1/health")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_a_program_with_its_token_and_its_proof_is_let_in(
    hub: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, knd="client", ten="T-81QW", scope="hub:intake")

    response = hub.get(WHOAMI, headers=signed(installation, token))

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "installation": "DV-7Q2M9K",
        "kind": "client",
        "tenant": "T-81QW",
        "scopes": ["hub:intake"],
    }


def test_a_bearer_token_is_refused_even_with_a_proof(
    hub: TestClient, website: Website, installation: Installation
) -> None:
    """A program token is bound to its installation's key: sent as a bearer token, it is a
    token that someone is trying to use without the key."""
    token = website.token(installation)
    headers = signed(installation, token) | {"Authorization": f"Bearer {token}"}

    response = hub.get(WHOAMI, headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == 'DPoP error="invalid_token", algs="EdDSA ES256"'


def test_a_token_without_its_proof_is_refused(
    hub: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation)

    response = hub.get(WHOAMI, headers={"Authorization": f"DPoP {token}"})

    assert response.status_code == 401
    assert 'error="invalid_dpop_proof"' in response.headers["www-authenticate"]


def test_a_proof_seen_once_is_refused_the_second_time(
    hub: TestClient, website: Website, installation: Installation
) -> None:
    headers = signed(installation, website.token(installation))

    assert hub.get(WHOAMI, headers=headers).status_code == 200
    assert hub.get(WHOAMI, headers=headers).status_code == 401


def test_a_proof_for_another_route_is_refused(
    hub: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation)

    response = hub.get(WHOAMI, headers=signed(installation, token, path="/hub/v1/health"))

    assert response.status_code == 401


def test_the_url_a_proof_names_is_the_hubs_own_not_the_host_the_client_sent(
    hub: TestClient, website: Website, installation: Installation
) -> None:
    """A client chooses the Host header. The proof is compared with the hub's configured
    address, so a proof made for whatever Host was sent proves nothing."""
    token = website.token(installation)
    for_the_host = {
        "Authorization": f"DPoP {token}",
        "DPoP": installation.proof("GET", "https://evil.example.test" + WHOAMI, token),
        "Host": "evil.example.test",
    }

    assert hub.get(WHOAMI, headers=for_the_host).status_code == 401
    assert hub.get(WHOAMI, headers=signed(installation, token) | {"Host": "x"}).status_code == 200


def test_two_proofs_or_two_tokens_are_refused(
    hub: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation)
    proof = installation.proof("GET", HUB + WHOAMI, token)
    two_proofs = [("Authorization", f"DPoP {token}"), ("DPoP", proof), ("DPoP", proof)]
    two_tokens = [("Authorization", f"DPoP {token}"), ("Authorization", f"DPoP {token}")]

    assert hub.get(WHOAMI, headers=two_proofs).status_code == 401
    assert hub.get(WHOAMI, headers=[*two_tokens, ("DPoP", proof)]).status_code == 401


def test_a_refusal_says_nothing_about_which_check_failed(
    hub: TestClient, website: Website, installation: Installation
) -> None:
    expired = website.token(installation, exp=1)
    wrong_audience = website.token(installation, aud="saba-center/tg_sell")

    answers = {
        hub.get(WHOAMI, headers=signed(installation, token)).text
        for token in (expired, wrong_audience, "nonsense")
    }

    assert answers == {'{"error":{"code":"UNAUTHORIZED","message":"Sign in again."}}'}


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_hub_publishes_no_map_of_itself(hub: TestClient, path: str) -> None:
    assert hub.get(path).status_code == 404


def test_the_hub_takes_its_keys_and_addresses_over_https_only() -> None:
    with pytest.raises(ValueError, match="https"):
        HubSettings(jwks_url="http://sabamobela.com/api/v1/center/jwks")
    with pytest.raises(ValueError, match="https"):
        HubSettings(public_url="http://hub.sabamobela.com")
