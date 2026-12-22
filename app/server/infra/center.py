"""The Saba Center sign-in gateway, from this side: the calls this app makes to it (**D115**),
and the one address it sends a browser to (**D128**).

The website's gateway (``saba-mobela-website-platform``, ``DOCS/center-gateway/plan.md``) is
where a person's email, password and authenticator code are checked, and where their team
manager turns the project switch *Saba Center* on or off. This module only carries the calls:

* ``sign_in`` — email, password, code and what this PC says about itself, for a pair of
  tokens and the member's name. Sent **without a code** it is the first half only (**D207**):
  the gateway checks the password and says that the code is what is next;
* ``refresh`` — a refresh token, spent once, for the next pair;
* ``me`` — the access token, for *may this person still use Saba Center?*;
* ``sign_out`` — ends this PC's session at the gateway;
* ``exchange`` — on a server only: a hand-off's code, with the verifier that answers its
  challenge, for the same pair of tokens (one sign-in for both sites). ``authorize_url`` is
  where the browser is sent first.

**Two kinds of failure, and they mean different things.** :class:`CenterRefusal` is the
gateway's answer — a wrong password, a used code, the switch off — and is final.
:class:`CenterUnreachable` is no answer at all — no network, a timeout, a server error, a
page that is not the gateway — and is what the seven offline days are for.

**No proxy, no redirects, HTTPS.** The request leaves directly: an ``HTTPS_PROXY`` in the
environment is not given the password to read (``trust_env=False``, the MCP server's lesson).
A redirect is not followed with a password in the body. And the address must be ``https://``
unless it is this PC itself, where a website run for development answers on plain HTTP.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx
import jwt

from .. import __version__
from ..config import get_settings
from . import installation_key
from .installation_key import dpop_proof, thumbprint

#: This app's key in the gateway's project registry.
PROJECT = "tg_sell"

#: How long a person who has signed in on this PC before may sign in here without reaching
#: the gateway: seven days after the last time it answered (the operator, 2026-11-12).
OFFLINE_DAYS = 7

#: A gateway that takes longer than this is treated as unreachable, not waited for.
TIMEOUT_SECONDS = 10.0

#: What the gateway says of ``body.code`` when a sign-in came without one and the password was
#: right (**D207**): the code is what is owed next. It comes with ``MFA_REQUIRED``, the same code
#: as *this account has no authenticator* — which names no field, and so is told apart by this.
CODE_REQUIRED = "code_required"

#: A gateway from before D207, asked the same thing: its own validation refuses a body with no
#: code before anything is checked (``VALIDATION_FAILED``, ``body.code: missing``). Nothing was
#: proven by that answer — not the password either.
CODE_MISSING = "missing"

#: The code the website is asked to give a revoked installation of its own (the sign-in review's
#: SI5). It does not yet: see :func:`installation_revoked`.
INSTALLATION_REVOKED = "INSTALLATION_REVOKED"

_transport: httpx.BaseTransport | None = None

#: Local mode's answers (**D261**), in the network's place while it is on.
_here: httpx.BaseTransport | None = None


class CenterUnreachable(Exception):
    """The gateway gave no answer this side can trust: what the offline days are for."""


class CenterRefusal(Exception):
    """The gateway's own refusal, final: its code, its words and, for a wrong authenticator
    code, the field it names."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        retry_after: int | None = None,
        field_reason: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.field_reason = field_reason


def installation_revoked(refusal: CenterRefusal) -> bool:
    """Whether the gateway refused this installation's key for good (the website's HB-14): the
    Admin Portal revoked this computer for the account signing in, and the key opens nothing for
    it again. The website answers it as ``FORBIDDEN``, the code a switched-off account gets too,
    and only its sentence tells the two apart: *"This computer's access to Saba Center was
    revoked. Sign in again to set it up as a new computer."* So the words are read, and a code
    of its own is read too, for the day the website sends one. Mistaking one for the other is
    never a way in, but it is not cheap: the key is the PC's, so a new one also ends every other
    person's sign-in on this PC at its next check, kept sign-ins included (**D246**)."""
    if refusal.code == INSTALLATION_REVOKED:
        return True
    return refusal.code == "FORBIDDEN" and "was revoked" in refusal.message.lower()


@dataclass(frozen=True, slots=True)
class Tokens:
    access_token: str
    refresh_token: str
    expires_in: int


@dataclass(frozen=True, slots=True)
class Member:
    email: str
    display_name: str | None
    #: The person's Saba MoBeLa account id, as the website sends it since **D254** (its
    #: ``MemberOut.account_id``); None from a website that does not send it yet.
    account_id: str | None = None


@dataclass(frozen=True, slots=True)
class WebsiteClient:
    """A client as the website tells a team project about them (**D254**, the website's CG-17):
    their account id -- which is the hub's tenant (D188) -- their address, name and status."""

    account_id: str
    email: str
    display_name: str | None
    status: str
    created_at: str | None = None


def _account_id(value: object) -> str | None:
    """An account id the website sent, as the hub writes one (a UUID, lower case), or None."""
    try:
        return str(uuid.UUID(str(value))) if value else None
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class SignedIn:
    tokens: Tokens
    member: Member


@dataclass(frozen=True, slots=True)
class Device:
    """What this PC says about itself. Shown to the member in their list of where they are
    signed in; the gateway never decides anything on it."""

    reference: str
    name: str | None
    platform: str
    architecture: str
    version: str = __version__


def use_transport_for_tests(transport: httpx.BaseTransport | None) -> None:
    """A fake gateway for the tests; ``None`` puts the network back."""
    global _transport
    _transport = transport


def answer_here(transport: httpx.BaseTransport | None) -> None:
    """Local mode (**D261**): every call of this module is answered by ``transport``, in this
    process, and none leaves the PC. ``None`` asks the sign-in server again."""
    global _here
    _here = transport


#: A token this PC made for itself in local mode (``services/local_mode``): how it begins, and
#: whose it is on this PC.
MADE_HERE = re.compile(r"^local-(\d+)-")


def _theirs(token: str) -> str:
    """``token``, on its way to the sign-in server -- unless this PC made it for itself in local
    mode and local mode is over (**D261**). The server never gave that one: it is not shown to
    it, by any call, and the sign-in it stood for ends as a refusal of the server's ends one.
    While local mode is on, every call is answered here and the token goes nowhere."""
    if _here is None and MADE_HERE.match(token or ""):
        raise CenterRefusal(401, "LOCAL_MODE_ENDED", "Local mode has ended.")
    return token


def _on_this_pc(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def base_url() -> str:
    """The gateway's API root, or :class:`CenterUnreachable` for an address that may not be
    given a password: anything but HTTPS, unless it is this PC."""
    configured = (get_settings().center_url or "").strip().rstrip("/")
    parts = urlsplit(configured)
    if not parts.hostname or parts.username or parts.password:
        raise CenterUnreachable(
            "The sign-in server's address is not set correctly (TGSELL_CENTER_URL)."
        )
    if parts.scheme != "https" and not (parts.scheme == "http" and _on_this_pc(parts.hostname)):
        raise CenterUnreachable(
            "The sign-in server's address must start with https:// (TGSELL_CENTER_URL)."
        )
    return f"{configured}/api/v1/center"


def _client(timeout: float = TIMEOUT_SECONDS) -> httpx.Client:
    return httpx.Client(
        base_url=base_url(),
        transport=_here or _transport,
        trust_env=False,
        follow_redirects=False,
        timeout=timeout,
        headers={"Accept": "application/json", "User-Agent": f"TG-Sell/{__version__}"},
    )


#: Refusals a call carrying a proof may get because the proof's time was off (D218).
_PROOF_REFUSALS = frozenset({"INVALID_TOKEN", "INVALID_DPOP_PROOF"})
#: How far the learned clock must move for a refused proof to be made again.
_SKEW_WORTH_A_RETRY = 2.0


def _note_clock(response: httpx.Response) -> None:
    """Learn the sign-in server's time from its answer's ``Date`` header (D218)."""
    stamp = response.headers.get("date")
    if not stamp:
        return
    try:
        when = parsedate_to_datetime(stamp)
    except (TypeError, ValueError, IndexError):
        return
    if when.tzinfo is not None:
        installation_key.note_server_time(when.timestamp())


def _send(
    method: str,
    path: str,
    timeout: float,
    sign: Callable[[], dict[str, str]] | None,
    kwargs: dict[str, object],
) -> httpx.Response:
    headers = {**dict(kwargs.get("headers") or {}), **(sign() if sign else {})}  # type: ignore[arg-type]
    asked = {key: value for key, value in kwargs.items() if key != "headers"}
    try:
        with _client(timeout) as client:
            response = client.request(method, path, headers=headers, **asked)  # type: ignore[arg-type]
    except httpx.HTTPError as exc:
        raise CenterUnreachable(
            f"The sign-in server could not be reached ({type(exc).__name__})."
        ) from exc
    _note_clock(response)
    return response


def _error_code(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    return str(error.get("code") or "") if isinstance(error, dict) else ""


def _call(
    method: str,
    path: str,
    *,
    timeout: float = TIMEOUT_SECONDS,
    sign: Callable[[], dict[str, str]] | None = None,
    **kwargs: object,
) -> dict:
    """One request to the sign-in server, and its answer or refusal.

    ``sign`` makes the request's proof headers, afresh for each try (D218). A proof is signed
    with the website's time as this app last learned it; when a call with one is refused as
    ``INVALID_TOKEN`` and its answer moved that clock, the proof was likely refused for its
    time, and the call is made once more with a proof of the corrected time. The website checks
    the proof before it spends a code or a refresh token, so the second try finds them unspent.
    """
    before = installation_key.clock_offset()
    response = _send(method, path, timeout, sign, kwargs)
    if (
        sign is not None
        and response.status_code == 401
        and _error_code(response) in _PROOF_REFUSALS
        and abs(installation_key.clock_offset() - before) >= _SKEW_WORTH_A_RETRY
    ):
        response = _send(method, path, timeout, sign, kwargs)
    return _answer(response)


def _answer(response: httpx.Response) -> dict:
    if response.status_code == 204:
        return {}
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise CenterUnreachable(
            f"What answered is not the sign-in server (HTTP {response.status_code})."
        )
    if 200 <= response.status_code < 300:
        return body
    error = body.get("error")
    if response.status_code >= 500 or not isinstance(error, dict):
        raise CenterUnreachable(
            f"The sign-in server did not answer properly (HTTP {response.status_code})."
        )
    details = error.get("details") if isinstance(error.get("details"), dict) else {}
    fields = details.get("fields") if isinstance(details.get("fields"), list) else []
    reason = next(
        (
            str(f.get("reason"))
            for f in fields
            if isinstance(f, dict) and f.get("field") == "body.code"
        ),
        None,
    )
    retry = details.get("retry_after_seconds")
    raise CenterRefusal(
        response.status_code,
        str(error.get("code") or ""),
        str(error.get("message") or "The sign-in server refused the request."),
        retry_after=retry if isinstance(retry, int) else None,
        field_reason=reason,
    )


def _tokens(body: dict) -> Tokens:
    try:
        return Tokens(
            access_token=str(body["access_token"]),
            refresh_token=str(body["refresh_token"]),
            expires_in=int(body["expires_in"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise CenterUnreachable("The sign-in server's answer is missing its tokens.") from exc


def _device(device: Device) -> dict:
    return {
        "reference": device.reference,
        "name": device.name,
        "platform": device.platform,
        "architecture": device.architecture,
        "version": device.version,
    }


def _signed_in(body: dict, *, address: str) -> SignedIn:
    """The answer both ways in give: the tokens, and who the gateway says it is."""
    member = body.get("member") if isinstance(body.get("member"), dict) else {}
    name = member.get("display_name")
    return SignedIn(
        tokens=_tokens(body),
        member=Member(
            email=str(member.get("email") or address),
            display_name=str(name) if name else None,
            account_id=_account_id(member.get("account_id")),
        ),
    )


def is_bound(access_token: str) -> bool:
    """Whether the gateway tied this access token to a key (``cnf.jkt``, **D210**). A token
    that is not a JWT is unbound: it travels as ``Bearer`` and carries no proof."""
    try:
        claims = jwt.decode(access_token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return False
    cnf = claims.get("cnf")
    return isinstance(cnf, dict) and bool(cnf.get("jkt"))


def _proof_header(method: str, path: str, *, access_token: str | None = None) -> dict[str, str]:
    """This installation's proof for one request: ``ath`` only when a token goes with it.

    **None on a server**: the hosted copy is not an installation the gateway binds (D128 is
    unchanged there), and the installation key is never loaded, so none is made."""
    if get_settings().server_mode:
        return {}
    return {"DPoP": dpop_proof(htm=method, htu=f"{base_url()}{path}", access_token=access_token)}


def _authorization(method: str, path: str, access_token: str) -> dict[str, str]:
    """How an access token is presented: a bound one as ``DPoP`` with a proof of its key, an
    unbound one as ``Bearer`` — the gateway refuses each the other way round."""
    access_token = _theirs(access_token)
    if is_bound(access_token) and not get_settings().server_mode:
        return {
            "Authorization": f"DPoP {access_token}",
            **_proof_header(method, path, access_token=access_token),
        }
    return {"Authorization": f"Bearer {access_token}"}


def answers(*, timeout: float = TIMEOUT_SECONDS) -> bool:
    """Whether the sign-in server is there at all (**D261**): asked for its published keys, which
    need no sign-in and tell it nothing about who asks. A refusal in the gateway's own words is an
    answer too. A page that is not the gateway -- a parked name, a server with no website on it
    yet -- is none."""
    try:
        return isinstance(_call("GET", "/jwks", timeout=timeout).get("keys"), list)
    except CenterRefusal:
        return True
    except CenterUnreachable:
        return False


def sign_in(*, email: str, password: str, code: str, device: Device) -> SignedIn:
    """Email, password and code, for the tokens — or, with no code, the first half only.

    **With no code the request carries none** (**D207**): the gateway checks the password and,
    for an account with an authenticator, refuses with ``MFA_REQUIRED`` naming ``body.code`` as
    :data:`CODE_REQUIRED`. That refusal is the answer the first screen of a sign-in waits for;
    nobody is signed in by it. An empty string is never sent in its place: the gateway's own
    validation would refuse it before the password was looked at.
    """
    asked: dict[str, object] = {
        "project": PROJECT,
        "email": email,
        "password": password,
        "device": _device(device),
    }
    if code:
        asked["code"] = code
    body = _call(
        "POST",
        "/desktop/sign-in",
        json=asked,
        sign=lambda: _proof_header("POST", "/desktop/sign-in"),
    )
    return _signed_in(body, address=email)


def authorize_url(*, state: str, challenge: str) -> str:
    """Where a browser is sent to be vouched for (**D128**): the gateway's ``authorize``, under
    the address this app was given and no other.

    The gateway sends a request that arrives on its own host on to the website's, where the
    browser's session is; so the one address this app already has is enough, and nothing a
    caller says chooses where a browser goes. Raises :class:`CenterUnreachable` for an address
    that may not be used, exactly as a sign-in does.
    """
    return f"{base_url()}/authorize?" + urlencode(
        {"project": PROJECT, "state": state, "code_challenge": challenge}
    )


def device_authorize_url(*, state: str, challenge: str, redirect_uri: str, device: Device) -> str:
    """Where this PC's own browser is sent to be vouched for (**D210**): the gateway's device
    ``authorize``, naming this installation's key (``dpop_jkt``) and the loopback address the
    browser is sent back to. Raises :class:`CenterUnreachable` as :func:`authorize_url` does."""
    query = {
        "project": PROJECT,
        "state": state,
        "code_challenge": challenge,
        "dpop_jkt": thumbprint(),
        "redirect_uri": redirect_uri,
    }
    if device.name is not None:
        query["device_name"] = device.name
    query["platform"] = device.platform
    query["client_version"] = device.version
    return f"{base_url()}/device/authorize?" + urlencode(query)


def account_url() -> str | None:
    """Where a person changes their own details: *My account* on center.sabamobela.com.

    On the desktop app the details and the picture are read-only (2026-11-25, the owner: "keep
    edit, update, all those actions in center.sabamobela.com"); its menu and its My account page
    link here. The copy on the server is that site, and changes them in place. ``None`` for an
    address that may not be used, exactly as a sign-in would refuse it.
    """
    try:
        base_url()
    except CenterUnreachable:
        return None
    return f"{(get_settings().center_url or '').strip().rstrip('/')}/account"


def api_reference_url() -> str | None:
    """Where a PC's *API reference* is: center.sabamobela.com's, as the keys a program uses are
    made there (SP-02, D219), and the PC's own ``/api/docs`` sends whoever asks there.

    The screens open it themselves (2026-11-25, install review, startup A7). The installed
    app's window hands an address that is not its own to the person's browser, and refuses a
    redirect that would take one of its own windows there. ``None`` for an address that may not
    be used, exactly as a sign-in would refuse it.
    """
    try:
        base_url()
    except CenterUnreachable:
        return None
    return f"{(get_settings().center_url or '').strip().rstrip('/')}/api/docs"


def password_reset_url() -> str | None:
    """Where a person who has forgotten their password resets it: the website's own page.

    The sign-in form's *Forgot password?* (2026-11-23). The password is the Saba MoBeLa account's
    and is reset on the website, never here. Its address is made of the one this app was given:
    the gateway is served at ``center.`` in front of the website's host (the website's
    ``center_origin``), so the website is that host without it. ``None`` for an address that may
    not be used, exactly as a sign-in would refuse it.
    """
    site = website_url()
    return f"{site}/password-reset/request" if site else None


def website_url() -> str | None:
    """The website's own address, made of the one this app was given: the gateway is served at
    ``center.`` in front of the website's host (the website's ``center_origin``), so the website
    is that host without it. For links to its pages -- *Forgot password?*, a client's page in
    the Admin Portal from the key dialog (**D254**). ``None`` for an address that may not be
    used, exactly as a sign-in would refuse it."""
    try:
        base_url()
    except CenterUnreachable:
        return None
    parts = urlsplit((get_settings().center_url or "").strip())
    host = parts.netloc.lower()
    if host.startswith("center."):
        host = host[len("center.") :]
    return f"{parts.scheme}://{host}"


def exchange(*, code: str, verifier: str, device: Device) -> SignedIn:
    """A hand-off's code, for the tokens a sign-in on the form gives (**D128**).

    **Asked once.** The gateway ends the session a code's first use opened when the code is
    shown again, so this is never retried: an exchange that got no answer is a hand-off that
    starts over. Nothing here does retry — :func:`_call` sends one request — and the caller
    spends its state before it asks.

    As careful as :func:`sign_in`: the same client, so no redirect is followed with a code in
    the body, no proxy from the environment reads it, and the address is HTTPS.
    """
    body = _call(
        "POST",
        "/handoff/exchange",
        json={
            "project": PROJECT,
            "code": code,
            "code_verifier": verifier,
            "device": _device(device),
        },
    )
    signed_in = _signed_in(body, address="")
    if not signed_in.member.email:
        # A sign-in on the form knows whose it is; here only the gateway does.
        raise CenterUnreachable("The sign-in server's answer does not say who signed in.")
    return signed_in


def device_token(*, code: str, verifier: str, redirect_uri: str, device: Device) -> SignedIn:
    """A device flow's code, for the tokens, bound to this installation's key (**D210**).

    **Asked once**, as :func:`exchange` is: the proof names the key, and the gateway spends the
    code only for the key it was issued to. The answer and the refusals are :func:`exchange`'s.
    """
    body = _call(
        "POST",
        "/device/token",
        json={
            "project": PROJECT,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
            "device": _device(device),
        },
        sign=lambda: _proof_header("POST", "/device/token"),
    )
    signed_in = _signed_in(body, address="")
    if not signed_in.member.email:
        raise CenterUnreachable("The sign-in server's answer does not say who signed in.")
    return signed_in


def refresh(refresh_token: str, *, timeout: float = TIMEOUT_SECONDS) -> Tokens:
    """A refresh token, spent once, for the next pair. ``timeout`` is for a caller a person is
    waiting on: a kept sign-in coming back (**D208**) does not hold a screen for ten seconds on
    a network that is not there."""
    return _tokens(
        _call(
            "POST",
            "/token/refresh",
            timeout=timeout,
            json={"project": PROJECT, "refresh_token": _theirs(refresh_token)},
            sign=lambda: _proof_header("POST", "/token/refresh"),
        )
    )


def me(access_token: str, *, timeout: float = TIMEOUT_SECONDS) -> Member:
    body = _call(
        "GET",
        "/me",
        timeout=timeout,
        params={"project": PROJECT},
        sign=lambda: _authorization("GET", "/me", access_token),
    )
    member = body.get("member") if isinstance(body.get("member"), dict) else {}
    name = member.get("display_name")
    return Member(
        email=str(member.get("email") or ""),
        display_name=str(name) if name else None,
        account_id=_account_id(member.get("account_id")),
    )


def _website_client(body: dict) -> WebsiteClient | None:
    account_id = _account_id(body.get("account_id"))
    if account_id is None:
        return None
    name = body.get("display_name")
    return WebsiteClient(
        account_id=account_id,
        email=str(body.get("email") or ""),
        display_name=str(name) if name else None,
        status=str(body.get("status") or ""),
        created_at=str(body["created_at"]) if body.get("created_at") else None,
    )


def find_clients(
    access_token: str, query: str, *, limit: int = 10, timeout: float = TIMEOUT_SECONDS
) -> list[WebsiteClient]:
    """The website's clients whose address or name holds ``query`` (**D254**), as the member
    whose token this is may see them: the website answers only a team project's member who
    holds *Clients: View* there (``customer:read``) and refuses anyone else with 403, raised
    here as :class:`CenterRefusal`. Closed clients, staff and the first System Admin are never
    in it -- the website's rule, not this side's. A website from before D254 answers 404, raised
    as :class:`CenterUnreachable` (it did not answer the question)."""
    try:
        body = _call(
            "GET",
            "/clients",
            timeout=timeout,
            params={"project": PROJECT, "q": query, "limit": limit},
            sign=lambda: _authorization("GET", "/clients", access_token),
        )
    except CenterRefusal as refusal:
        if refusal.status == 404:
            raise _no_lookups_yet() from None
        raise
    items = body.get("items") if isinstance(body.get("items"), list) else []
    found = (_website_client(item) for item in items if isinstance(item, dict))
    return [client for client in found if client is not None]


def get_client(
    access_token: str, account_id: str, *, timeout: float = TIMEOUT_SECONDS
) -> WebsiteClient | None:
    """One client, by their account id (**D254**): what the website says they are, or None
    when that id is no client of the website's -- unknown, staff, or the first System Admin,
    which the website answers alike so that nothing tells them apart. A closed client is
    answered, with its status, so that a key is refused for the right reason. Only a UUID is
    ever written into the address."""
    cleaned = _account_id(account_id)
    if cleaned is None:
        return None
    path = f"/clients/{cleaned}"
    try:
        body = _call(
            "GET",
            path,
            timeout=timeout,
            params={"project": PROJECT},
            sign=lambda: _authorization("GET", path, access_token),
        )
    except CenterRefusal as refusal:
        if refusal.status == 404 and refusal.code == CLIENT_NOT_FOUND:
            return None
        if refusal.status == 404:
            raise _no_lookups_yet() from None
        raise
    found = _website_client(body)
    if found is None:
        # A 200 without a client in it is a website that did not answer the question -- never
        # *no such client*, which only its own CLIENT_NOT_FOUND says.
        raise CenterUnreachable("sabamobela.com answered a client lookup without a client.")
    return found


#: What the website calls an id that is no client of its own (**D254**), as told apart from
#: ``NOT_FOUND``, which it answers for an address it does not have at all.
CLIENT_NOT_FOUND = "CLIENT_NOT_FOUND"


def _no_lookups_yet() -> CenterUnreachable:
    """A website from before **D254** has no client lookups and answers their addresses with a
    plain ``NOT_FOUND`` -- the very answer it gives for a page it does not have. That is never
    read as *no such client*: a key would be refused for a client who exists. It is the website
    not answering the question, so what the hub already knows is used instead."""
    return CenterUnreachable("sabamobela.com does not answer client lookups yet.")


def sign_out(access_token: str) -> None:
    """Ends this PC's session at the gateway. Quick to give up: a person signing out does not
    wait on a network that is not there."""
    _call(
        "POST",
        "/sign-out",
        timeout=3.0,
        params={"project": PROJECT},
        sign=lambda: _authorization("POST", "/sign-out", access_token),
    )


def latest_version(access_token: str, *, timeout: float = TIMEOUT_SECONDS) -> dict:
    """The version the website offers this project's program (`GET /update`, 2026-11-29): its
    ``version`` (None while none is offered), ``released_at``, ``size_bytes`` and
    ``checksum_sha256``, for the installed app to update itself (`services/updates.py`)."""
    return _call(
        "GET",
        "/update",
        timeout=timeout,
        params={"project": PROJECT},
        sign=lambda: _authorization("GET", "/update", access_token),
    )


#: The most an installer may be: about four times 0.2.2's 144 MB, so that an answer that is not
#: an installer cannot fill the disk it is written to.
INSTALLER_MAX_BYTES = 600 * 1024 * 1024
#: Time for 144 MB on a slow line; each read is bounded by it, not the whole download.
DOWNLOAD_TIMEOUT_SECONDS = 120.0


def download_installer(
    access_token: str, *, version: str, size: int, sha256: str, target: Path
) -> Path:
    """Fetch the installer of ``version`` into ``target`` (`GET /update/installer`, through this
    installation's own session, D210), kept only when its size and SHA-256 are the ones the
    website named for it: written under ``.part`` and renamed whole, so a download that was cut
    or was not the installer leaves nothing that looks finished. Refused before a byte is
    written when the size named is not one an installer can be."""
    if not 0 < size <= INSTALLER_MAX_BYTES or len(sha256) != 64:
        raise CenterUnreachable("The website named an installer that cannot be one.")
    path = "/update/installer"
    partial = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    written = 0
    headers = {"Accept": "application/octet-stream", **_authorization("GET", path, access_token)}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with (
            _client(DOWNLOAD_TIMEOUT_SECONDS) as client,
            client.stream(
                "GET", path, params={"project": PROJECT, "version": version}, headers=headers
            ) as response,
        ):
            _note_clock(response)
            if response.status_code != 200:
                response.read()
                _answer(response)
                raise CenterUnreachable(
                    f"The installer did not come (HTTP {response.status_code})."
                )
            with partial.open("wb") as out:
                for chunk in response.iter_bytes(1024 * 1024):
                    written += len(chunk)
                    if written > size:
                        raise CenterUnreachable("The installer is larger than the website said.")
                    digest.update(chunk)
                    out.write(chunk)
    except httpx.HTTPError as exc:
        partial.unlink(missing_ok=True)
        raise CenterUnreachable(
            f"The installer could not be downloaded ({type(exc).__name__})."
        ) from exc
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    if written != size or digest.hexdigest() != sha256.lower():
        partial.unlink(missing_ok=True)
        raise CenterUnreachable(
            "The installer is not the one the website named: its size or SHA-256 differs."
        )
    os.replace(partial, target)
    return target


# ------------------------------------------------------------------ center's own copy (D259)


def _center_address(path: str) -> str:
    """An address on center.sabamobela.com's own API (the server copy), not the sign-in
    gateway's. The same checks as the gateway's: HTTPS, or this PC."""
    base_url()
    return f"{(get_settings().center_url or '').strip().rstrip('/')}{path}"


def _to_center(method: str, path: str, access_token: str, **kwargs: object) -> dict:
    """One request from this desktop to center, as its signed-in member: the bound token and a
    proof of this installation's key for the full address. Center answers in its own problem
    shape (``detail``, ``code``)."""
    address = _center_address(path)
    headers = {
        "Authorization": f"DPoP {_theirs(access_token)}",
        "DPoP": dpop_proof(htm=method, htu=address, access_token=access_token),
    }
    response = _send(method, address, TIMEOUT_SECONDS, None, {"headers": headers, **kwargs})
    try:
        body = response.json() if response.content else {}
    except ValueError:
        body = None
    if 200 <= response.status_code < 300 and isinstance(body, dict):
        return body
    if response.status_code >= 500 or not isinstance(body, dict):
        raise CenterUnreachable(f"center did not answer properly (HTTP {response.status_code}).")
    raise CenterRefusal(
        response.status_code,
        str(body.get("code") or ""),
        str(body.get("detail") or body.get("title") or "center refused the request."),
    )


def my_connections(access_token: str, public_key: str, key_id: str) -> dict:
    """The member's Telegram accounts on center, and their proxy accounts sealed to this PC's
    delivery key (D259)."""
    return _to_center(
        "POST",
        "/api/v1/desktop/connections",
        access_token,
        json={"public_key": public_key, "kid": key_id},
    )


def approve_seller_login(access_token: str, phone: str, login_token: bytes) -> None:
    """Center's session of the member's account approves this PC's QR sign-in (D259)."""
    _to_center(
        "POST",
        f"/api/v1/desktop/sellers/{phone}/approve-login",
        access_token,
        json={"token": base64.urlsafe_b64encode(login_token).decode().rstrip("=")},
    )
