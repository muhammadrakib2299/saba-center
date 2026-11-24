"""Center reading the hub for the people signed in here (H-16, **D220**).

The hub's staff process (`hub-staff`) answers this copy alone, on a network only the two of them
share. Each read carries an assertion this copy signs with its own Ed25519 key for the person
asking: `iss` `center-dashboard`, `aud` `saba-hub-staff`, `sub` the person, a minute to live, an
id used once. Who may ask is decided here, before any of this (`hub.read`); the hub decides only
that it was this copy that asked, and when.

Only on the server: a PC has neither the address nor the key (`config.Settings` refuses them
there), and the *Hub* pages are not offered on one.
"""

from __future__ import annotations

import base64
import binascii
import secrets
import time
from functools import lru_cache
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from ..config import get_settings
from ..domain.errors import AppError

ISSUER = "center-dashboard"
AUDIENCE = "saba-hub-staff"
ALGORITHM = "EdDSA"
#: One request's worth: the hub refuses more than two minutes.
LIFE_SECONDS = 60
#: The hub is beside this copy on the same server: a slow answer is a sick hub, not a far one.
TIMEOUT = httpx.Timeout(15.0, connect=3.0)


#: The tests' stand-in for the hub (``use_transport_for_tests``); None everywhere else.
_test_transport: httpx.BaseTransport | None = None


def use_transport_for_tests(transport: httpx.BaseTransport | None) -> None:
    global _test_transport
    _test_transport = transport
    _private_key.cache_clear()


class HubNotConnected(AppError):
    """This copy has no hub to read: on a PC always, on a server until the deploy says where."""

    code = "hub.not_connected"
    http_status = 503
    title = "The hub is not connected"


class HubUnavailable(AppError):
    """The hub was asked and did not answer as it should."""

    code = "hub.unavailable"
    http_status = 502
    title = "The hub did not answer"


@lru_cache(maxsize=2)
def _private_key(value: str) -> Ed25519PrivateKey:
    pem = value.strip()
    if not pem.startswith("-----BEGIN"):
        try:
            pem = base64.b64decode(pem, validate=True).decode("ascii")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            raise HubNotConnected(
                "This site's key for the hub is not a key. Deploy again to make it."
            ) from None
    key = load_pem_private_key(pem.encode("ascii"), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise HubNotConnected("This site's key for the hub is not an Ed25519 key.")
    return key


def connected() -> bool:
    """Whether this copy can read the hub at all: on a server, with both its address and key."""
    settings = get_settings()
    return bool(settings.server_mode and settings.hub_staff_url and settings.hub_dashboard_key)


def assertion(person: str, *, key: Ed25519PrivateKey, now: float | None = None) -> str:
    """What one read of the hub carries: this copy vouching for ``person``, for a minute."""
    issued = int(time.time() if now is None else now)
    return jwt.encode(
        {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": person,
            "iat": issued,
            "exp": issued + LIFE_SECONDS,
            "jti": secrets.token_urlsafe(24),
        },
        key,
        algorithm=ALGORITHM,
    )


def read(
    path: str,
    *,
    person: str,
    params: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """``GET /hub/v1/staff/<path>`` for ``person``: the hub's answer, or one sentence why not."""
    settings = get_settings()
    if not connected():
        raise HubNotConnected(
            "The hub is not connected to this site yet."
            if settings.server_mode
            else "The hub's pages are center.sabamobela.com's, not the desktop app's."
        )
    assert settings.hub_staff_url is not None and settings.hub_dashboard_key is not None
    key = _private_key(settings.hub_dashboard_key)
    url = f"{settings.hub_staff_url.rstrip('/')}/hub/v1/staff/{path.lstrip('/')}"
    clean = {name: value for name, value in (params or {}).items() if value not in (None, "")}
    try:
        with httpx.Client(
            timeout=TIMEOUT, transport=transport or _test_transport, follow_redirects=False
        ) as client:
            answer = client.get(
                url,
                params=clean,
                headers={"Authorization": f"Bearer {assertion(person, key=key)}"},
            )
    except httpx.HTTPError:
        raise HubUnavailable("The hub did not answer. Try again in a minute.") from None
    if answer.status_code == 404:
        raise HubUnavailable("The hub holds no such thing.", code="hub.not_found", http_status=404)
    if answer.status_code == 503:
        raise HubNotConnected("The hub's staff view is not set up on the server yet.")
    if answer.status_code == 401:
        raise HubUnavailable(
            "The hub did not take this site's signature. The two keys must be made again by a "
            "deploy."
        )
    if answer.status_code != 200:
        raise HubUnavailable(f"The hub answered {answer.status_code}.")
    try:
        body = answer.json()
    except ValueError:
        raise HubUnavailable("The hub's answer could not be read.") from None
    if not isinstance(body, dict):
        raise HubUnavailable("The hub's answer could not be read.")
    return body
