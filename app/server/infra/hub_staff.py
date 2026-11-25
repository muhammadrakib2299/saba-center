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
#: A piece of a file is megabytes, and the hub hashes a whole file when its last piece lands.
DELIVER_TIMEOUT = httpx.Timeout(120.0, connect=3.0)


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


def assertion(
    person: str,
    *,
    key: Ed25519PrivateKey,
    now: float | None = None,
    may: tuple[str, ...] = (),
) -> str:
    """What one call to the hub carries: this copy vouching for ``person``, for a minute -- and,
    for a change, what the person may change there (``may``, the hub's permissions they hold)."""
    issued = int(time.time() if now is None else now)
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": person,
        "iat": issued,
        "exp": issued + LIFE_SECONDS,
        "jti": secrets.token_urlsafe(24),
    }
    if may:
        claims["may"] = sorted(may)
    return jwt.encode(claims, key, algorithm=ALGORITHM)


def _call(
    method: str,
    path: str,
    *,
    person: str,
    params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
    may: tuple[str, ...] = (),
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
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
            answer = client.request(
                method,
                url,
                params=clean,
                json=body,
                headers={"Authorization": f"Bearer {assertion(person, key=key, may=may)}"},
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
    if answer.status_code == 403:
        raise HubUnavailable(
            "The hub refused this change: it needs a permission you do not hold.",
            code="hub.forbidden",
            http_status=403,
        )
    if answer.status_code == 422:
        raise HubUnavailable(
            "The hub did not take those values.", code="hub.invalid", http_status=422
        )
    if answer.status_code in (400, 409, 413):
        # A step the hub will not take (an account already leased, a computer signed out for
        # good): its own one sentence, as the person can act on it.
        raise HubUnavailable(
            _hubs_words(answer) or "The hub would not take that step now.",
            code="hub.refused",
            http_status=409,
        )
    if answer.status_code != 200:
        raise HubUnavailable(f"The hub answered {answer.status_code}.")
    try:
        answered = answer.json()
    except ValueError:
        raise HubUnavailable("The hub's answer could not be read.") from None
    if not isinstance(answered, dict):
        raise HubUnavailable("The hub's answer could not be read.")
    return answered


def deliver(
    method: str,
    path: str,
    *,
    person: str,
    json_body: dict[str, Any] | None = None,
    content: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """One step of handing a client's delivery to the hub (H-28, D234): the hub's own answer,
    as it came.

    Signed like every call here, with the one permission that lets this copy write files there
    (``hub.deliver``) -- which no person signed in is ever given: ``person`` is the key the
    files came by. The hand-off reads the status itself, because a batch that is there already,
    a piece to send again and a limit are three different things to it, where a person reading
    the hub is owed one sentence (`_call`). Out of reach is still said the same way.
    """
    settings = get_settings()
    if not connected():
        raise HubNotConnected("The hub is not connected to this site yet.")
    assert settings.hub_staff_url is not None and settings.hub_dashboard_key is not None
    key = _private_key(settings.hub_dashboard_key)
    url = f"{settings.hub_staff_url.rstrip('/')}/hub/v1/staff/{path.lstrip('/')}"
    signed = {"Authorization": f"Bearer {assertion(person, key=key, may=('hub.deliver',))}"}
    try:
        with httpx.Client(
            timeout=DELIVER_TIMEOUT, transport=_test_transport, follow_redirects=False
        ) as client:
            return client.request(
                method, url, json=json_body, content=content, headers={**(headers or {}), **signed}
            )
    except httpx.HTTPError:
        raise HubUnavailable("The hub did not answer. Try again in a minute.") from None


def _hubs_words(answer: httpx.Response) -> str | None:
    """The hub's one sentence in a refusal, if it gave a short, plain one."""
    try:
        error = answer.json().get("error")
    except (ValueError, AttributeError):
        return None
    message = error.get("message") if isinstance(error, dict) else None
    if isinstance(message, str) and 0 < len(message) <= 300 and message.isprintable():
        return message
    return None


def read(
    path: str,
    *,
    person: str,
    params: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """``GET /hub/v1/staff/<path>`` for ``person``: the hub's answer, or one sentence why not."""
    return _call("GET", path, person=person, params=params, transport=transport)


def change(
    method: str,
    path: str,
    *,
    person: str,
    may: tuple[str, ...],
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A change at the hub for ``person``, saying what they may change there (H-24)."""
    return _call(method, path, person=person, body=body, may=may)
