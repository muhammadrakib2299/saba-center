"""Saba Center's calls to the hub, from a team member's PC (H-32; D186, D219, D227, D228).

Every request carries the person's bound access token (``Authorization: DPoP``) and a fresh DPoP
proof made with this installation's key for the exact address (``htu`` without the query), and
says the app's version (``Saba-Client-Version``). The hub's ``Date`` teaches this PC its clock,
as the sign-in server's does (D218). No redirect is followed; a refusal comes back as
:class:`HubRefused` with the hub's own code and sentence.
"""

from __future__ import annotations

import ipaddress
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from .. import __version__
from ..config import get_settings
from . import installation_key

TIMEOUT_SECONDS = 20.0

_transport: httpx.BaseTransport | None = None


class HubUnreachable(Exception):
    """The hub did not answer, or its address is not one to send a token to."""


class HubRefused(Exception):
    """The hub answered no: its status, its code and its sentence (and what else it said)."""

    def __init__(self, status: int, code: str, message: str, details: dict[str, Any]) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def use_transport_for_tests(transport: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = transport


def _on_this_pc(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def base_url() -> str:
    configured = (get_settings().hub_url or "").strip().rstrip("/")
    parts = urlsplit(configured)
    if not parts.hostname or parts.username or parts.password or parts.path not in ("", "/"):
        raise HubUnreachable("The hub's address is not set correctly (TGSELL_HUB_URL).")
    if parts.scheme != "https" and not (parts.scheme == "http" and _on_this_pc(parts.hostname)):
        raise HubUnreachable("The hub's address must start with https:// (TGSELL_HUB_URL).")
    return configured


def _note_clock(response: httpx.Response) -> None:
    stamp = response.headers.get("date")
    if not stamp:
        return
    try:
        when = parsedate_to_datetime(stamp)
    except (TypeError, ValueError, IndexError):
        return
    if when.tzinfo is not None:
        installation_key.note_server_time(when.timestamp())


def raw(
    method: str,
    path: str,
    *,
    token: str,
    json: Any = None,
    content: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = TIMEOUT_SECONDS,
) -> httpx.Response:
    """One request to ``<hub>/hub/v1<path>``: the hub's answer, whatever its status. For the
    caller that reads a refusal itself -- sending a file in pieces, where the hub's *no* says
    where to go on from (`services/hub_sending`)."""
    root = base_url()
    address = f"{root}/hub/v1{path}"
    before = installation_key.clock_offset()
    for attempt in (1, 2):
        sent = {
            **(headers or {}),
            "Authorization": f"DPoP {token}",
            "DPoP": installation_key.dpop_proof(
                htm=method, htu=address.split("?", 1)[0], access_token=token
            ),
            "Saba-Client-Version": __version__,
            "Accept": "application/json",
        }
        try:
            with httpx.Client(
                transport=_transport, trust_env=False, follow_redirects=False, timeout=timeout
            ) as client:
                response = client.request(method, address, headers=sent, json=json, content=content)
        except httpx.HTTPError as exc:
            raise HubUnreachable(f"The hub could not be reached ({type(exc).__name__}).") from exc
        _note_clock(response)
        moved = abs(installation_key.clock_offset() - before) >= 2.0
        if response.status_code == 401 and attempt == 1 and moved:
            continue  # the proof's time was off and is now right: once more
        break
    return response


def call(
    method: str,
    path: str,
    *,
    token: str,
    json: Any = None,
    timeout: float = TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """One request to ``<hub>/hub/v1<path>``: the hub's JSON answer, or a refusal."""
    response = raw(method, path, token=token, json=json, timeout=timeout)
    try:
        body = response.json() if response.content else {}
    except ValueError:
        body = {}
    if response.is_success:
        return body if isinstance(body, dict) else {}
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    raise HubRefused(
        response.status_code,
        str(error.get("code") or ""),
        str(error.get("message") or f"The hub answered {response.status_code}."),
        error,
    )


# ------------------------------------------------------------------ what the desktop asks


def assignments(token: str, *, batch_id: str | None = None) -> list[dict[str, Any]]:
    """What is assigned to this computer and still to be worked; or, with ``batch_id``, this
    computer's accounts of that one batch, in any state."""
    path = "/assignments" if batch_id is None else f"/assignments?batch={batch_id}"
    return list(call("GET", path, token=token).get("items") or [])


def lease(token: str, account_id: str) -> dict[str, Any]:
    return call("POST", "/leases", token=token, json={"account_id": account_id})


#: The most lease ids the hub renews in one request (`app.hub.leases.MOST_AT_ONCE`).
RENEW_AT_ONCE = 500


def renew(token: str, lease_ids: list[str]) -> dict[str, Any]:
    """Every lease in ``lease_ids`` renewed, in requests of at most `RENEW_AT_ONCE`.

    One request carried them all, and the hub refuses more than 500 at once whole: a desk that
    held 501 live leases had every renewal refused, every turn, until all of them ran out (the
    audit of 2026-11-30, H-INTAKE-2)."""
    renewed: list[Any] = []
    lost: list[Any] = []
    for start in range(0, len(lease_ids), RENEW_AT_ONCE):
        part = lease_ids[start : start + RENEW_AT_ONCE]
        answer = call("POST", "/leases/renew", token=token, json={"lease_ids": part})
        renewed.extend(answer.get("renewed") or [])
        lost.extend(answer.get("lost") or [])
    return {"renewed": renewed, "lost": lost}


def release(
    token: str, lease_id: str, fencing: int, *, review: str | None = None
) -> dict[str, Any]:
    """The work stopped. With ``review``, the account goes to the hub's staff with that reason
    instead of back to free -- for a delivery this computer could not take into stock."""
    body: dict[str, Any] = {"fencing": fencing}
    if review is not None:
        body["review"] = review[:200]
    return call("POST", f"/leases/{lease_id}/release", token=token, json=body)


def complete(token: str, lease_id: str, fencing: int, outcome: str) -> dict[str, Any]:
    return call(
        "POST",
        f"/leases/{lease_id}/complete",
        token=token,
        json={"fencing": fencing, "outcome": outcome},
    )


def file(token: str, lease_id: str) -> dict[str, Any]:
    return call("GET", f"/leases/{lease_id}/file", token=token, timeout=60.0)


def set_delivery_key(token: str, public_key: str) -> dict[str, Any]:
    return call(
        "PUT", "/installations/me/delivery-key", token=token, json={"public_key": public_key}
    )


def send_events(token: str, events: list[dict[str, Any]]) -> int:
    """The outbox's events kept at the hub; the highest sequence it holds with none missing."""
    return int(call("POST", "/events", token=token, json={"events": events}).get("acked") or 0)


def record_offers(token: str, offers: list[dict[str, Any]]) -> dict[str, Any]:
    """Report spent offers to the hub so other computers avoid re-offering them (todo §29)."""
    return call("POST", "/offers", token=token, json={"offers": offers})


def lookup_offers(token: str, phones: list[str], *, timeout: float = 5.0) -> list[dict[str, Any]]:
    """Ask the hub what buyers any team computer has already offered or sold these numbers to."""
    return list(
        call("POST", "/offers/lookup", token=token, json={"phones": phones}, timeout=timeout).get(
            "items"
        )
        or []
    )


__all__ = [
    "HubRefused",
    "HubUnreachable",
    "assignments",
    "base_url",
    "call",
    "complete",
    "file",
    "lease",
    "lookup_offers",
    "raw",
    "record_offers",
    "release",
    "renew",
    "send_events",
    "set_delivery_key",
    "use_transport_for_tests",
]
