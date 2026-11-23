"""What each connected proxy account has left, asked of the provider itself — and one dial to
prove its gateway, when the operator asks for it.

The Connects → Proxy cards used to show the exits in the pool and nothing about the account
behind them: no traffic left, no money, no plan, nothing that would have said *this runs out on
Friday*. This reads it from each provider's own API with the credentials already sealed in the
vault, keeps the answer two minutes in memory, and writes nothing down — a balance is the
provider's figure, not this app's.

**NodeMaven** — ``GET https://api.nodemaven.com/api/v2/base/account/`` with the sealed API key
(``Authorization: x-api-key <key>``, docs/nodemaven/API_REFERENCE.md): ``traffic_allowed``, the
first failing ``reason``, ``subscription`` (plan, status, valid until) and ``balance`` —
``traffic_remaining`` in **bytes**, which may be negative (overdrawn).

**kookeey** — the developer API, signed with the sealed developer token
(docs/kookeey/API_REFERENCE.md): ``/package?t=2`` — residential traffic left and bought, in
**GB**, the package name and its expiry — and ``/info?u=<developer id>`` — funds in **fen**
(hundredths of a yuan; kookeey's own account page shows ``¥``) and the traffic fee not yet
billed. The signature is base64 of the *hex* HMAC-SHA1 of the parameters in URL order with
``ts`` last — pinned in the tests by the documentation's own sample. The documentation names
two base URLs; each is tried in turn, and the first that answers with kookeey's envelope is
remembered.

**The gateway check** (:func:`check_gateway`) is one real dial of Telegram through the gateway
with the connected credentials — the same dial the connect dialog's *Test connection* makes. It
runs only when asked: a dial through a residential gateway spends the account's traffic.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import threading
import time
import urllib.parse
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from ..infra.db import iso_millis, utcnow
from ..infra.logging import get_logger
from ..infra.secrets import secret_box
from . import device_permissions, proxy_provider

log = get_logger("provider_accounts")

NODEMAVEN_ACCOUNT_URL = "https://api.nodemaven.com/api/v2/base/account/"

#: The documentation gives two (``https://www.kookeey.com/clientapi/`` in Chinese,
#: ``https://kookeey.com/`` in English, and its own examples use a third spelling). Tried in
#: this order; the first that answers with kookeey's envelope is kept for the process.
KOOKEEY_BASES = (
    "https://www.kookeey.com/clientapi/",
    "https://kookeey.com/clientapi/",
    "https://kookeey.com/",
)

#: How long an account read is reused. The card polls; the providers are asked at most this often.
CACHE_SECONDS = 120.0

TIMEOUT_S = 10.0
_USER_AGENT = "TG-Sell-Automation/1.0"

_lock = threading.Lock()
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_checks: dict[str, dict[str, Any]] = {}
_kookeey_base: str | None = None


class ProviderApiError(Exception):
    """A provider answered, and the answer was a refusal — its own code and words."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def reset() -> None:
    """Forget every cached read, check and remembered base — for tests and a disconnect."""
    global _kookeey_base
    with _lock:
        _cache.clear()
        _checks.clear()
        _kookeey_base = None


# --------------------------------------------------------------------------- the network


def _get_json(url: str, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    """``(status, parsed JSON or None)``. The one network seam; the tests replace it."""
    response = httpx.get(
        url,
        headers={"User-Agent": _USER_AGENT, "Accept": "application/json", **(headers or {})},
        timeout=TIMEOUT_S,
        follow_redirects=False,
    )
    try:
        body = response.json()
    except ValueError:
        body = None
    return response.status_code, body


# --------------------------------------------------------------------------- kookeey


def sign(token: str, params: str) -> str:
    """kookeey's signature: base64 of the **hex** HMAC-SHA1 of the parameter string."""
    digest = hmac.new(token.encode("utf-8"), params.encode("utf-8"), hashlib.sha1).hexdigest()
    return base64.b64encode(digest.encode("utf-8")).decode("ascii")


def _kookeey_get(
    method: str, params: list[tuple[str, str]], developer_id: str, token: str
) -> dict[str, Any]:
    """One signed GET to kookeey; ``data`` on success, :class:`ProviderApiError` otherwise."""
    global _kookeey_base
    signed = "&".join(f"{key}={value}" for key, value in [*params, ("ts", str(int(time.time())))])
    query = (
        f"{signed}&accessid={urllib.parse.quote(developer_id, safe='')}"
        f"&signature={urllib.parse.quote(sign(token, signed), safe='')}"
    )
    with _lock:
        remembered = _kookeey_base
    bases = (remembered,) if remembered else KOOKEEY_BASES
    last_problem = "kookeey did not answer"
    for base in bases:
        try:
            status, body = _get_json(f"{base}{method}?{query}")
        except httpx.HTTPError as exc:
            last_problem = f"kookeey could not be reached: {type(exc).__name__}"
            continue
        if not isinstance(body, dict) or "code" not in body:
            last_problem = f"kookeey answered HTTP {status} without its envelope at {base}"
            continue
        with _lock:
            _kookeey_base = base
        if body.get("code") == 0:
            data = body.get("data")
            return data if isinstance(data, dict) else {}
        raise ProviderApiError(str(body.get("code")), str(body.get("msg") or "refused"))
    raise ProviderApiError("unreachable", last_problem)


def kookeey_account(developer_id: str | None, token: str | None) -> dict[str, Any]:
    """Residential traffic, funds and plan, read from kookeey's developer API."""
    if not developer_id or not token:
        return {
            "ok": False,
            "error": "Add the developer ID and token (Edit) to read the balance",
            "needs": "developer_token",
        }
    result: dict[str, Any] = {"ok": False, "traffic": None, "funds": None, "plan": None}
    problems: list[str] = []
    try:
        package = _kookeey_get("package", [("u", developer_id), ("t", "2")], developer_id, token)
        left = package.get("traffic_left")
        total = package.get("traffic_total")
        expires = package.get("expire_time")
        result["traffic"] = {
            "left_bytes": round(float(left) * 1e9) if left is not None else None,
            "total_bytes": round(float(total) * 1e9) if total is not None else None,
            "updated_at": None,
        }
        plan = package.get("package") if isinstance(package.get("package"), dict) else {}
        result["plan"] = {
            "name": plan.get("name") or None,
            "status": None,
            "valid_until": (
                iso_millis(datetime.fromtimestamp(int(expires), UTC)) if expires else None
            ),
        }
        result["ok"] = True
    except (ProviderApiError, TypeError, ValueError) as exc:
        problems.append(_say(exc))
    try:
        info = _kookeey_get("info", [("u", developer_id)], developer_id, token)
        if info.get("balance") is not None:
            result["funds"] = {
                "cents": int(info["balance"]),
                "currency": "CNY",
                "unbilled_cents": int(info["uncount"]) if info.get("uncount") is not None else None,
            }
            result["ok"] = True
    except (ProviderApiError, TypeError, ValueError) as exc:
        problems.append(_say(exc))

    traffic = result.get("traffic") or {}
    plan = result.get("plan") or {}
    expired = bool(plan.get("valid_until")) and plan["valid_until"] < iso_millis(utcnow())
    if traffic.get("left_bytes") is not None:
        result["can_dial"] = traffic["left_bytes"] > 0 and not expired
        result["reason"] = (
            "The package has expired"
            if expired
            else None
            if traffic["left_bytes"] > 0
            else "No residential traffic left"
        )
    else:
        result["can_dial"] = None
        result["reason"] = None
    if not result["ok"]:
        result["error"] = problems[0] if problems else "kookeey said nothing"
    elif problems:
        result["warning"] = problems[0]
    return result


# --------------------------------------------------------------------------- NodeMaven


def nodemaven_account(api_key: str | None) -> dict[str, Any]:
    """Traffic left, plan and whether it may dial, read from NodeMaven's own API."""
    if not api_key:
        return {"ok": False, "error": "No API key is open — connect NodeMaven again"}
    try:
        status, body = _get_json(NODEMAVEN_ACCOUNT_URL, {"Authorization": f"x-api-key {api_key}"})
    except httpx.HTTPError as exc:
        return {"ok": False, "error": f"NodeMaven could not be reached: {type(exc).__name__}"}
    if status in (401, 403):
        return {"ok": False, "error": f"NodeMaven refused the API key (HTTP {status})"}
    if status != 200 or not isinstance(body, dict):
        return {"ok": False, "error": f"NodeMaven answered HTTP {status}"}
    balance = body.get("balance") if isinstance(body.get("balance"), dict) else {}
    subscription = body.get("subscription") if isinstance(body.get("subscription"), dict) else {}
    remaining = balance.get("traffic_remaining")
    return {
        "ok": True,
        "traffic": {
            "left_bytes": int(remaining) if remaining is not None else None,
            "total_bytes": None,
            "updated_at": balance.get("updated_at"),
        },
        "funds": None,
        "plan": {
            "name": subscription.get("plan_name") or None,
            "status": subscription.get("status") or None,
            "valid_until": subscription.get("valid_until"),
        },
        "can_dial": bool(body.get("traffic_allowed")),
        "reason": body.get("reason") or body.get("reason_code"),
    }


# --------------------------------------------------------------------------- the view


def _say(exc: Exception) -> str:
    if isinstance(exc, ProviderApiError):
        return (
            exc.message
            if exc.code == "unreachable"
            else f"kookeey answered {exc.code}: {exc.message}"
        )
    return f"kookeey's answer could not be read ({type(exc).__name__})"


def _connected(provider: str) -> bool:
    if provider == "kookeey":
        return bool(proxy_provider.security_name() and proxy_provider.security_pass())
    return bool(proxy_provider.connected_nodemaven_key())


def _sealed_but_locked(provider: str) -> bool:
    with proxy_provider._lock:
        sealed = (
            proxy_provider._sealed if provider == "kookeey" else proxy_provider._sealed_nodemaven
        )
    return bool(sealed) and not secret_box.unlocked


def _read(session: Session, provider: str) -> dict[str, Any]:
    if provider == "kookeey":
        return kookeey_account(
            proxy_provider._developer_id(session), proxy_provider.developer_token()
        )
    return nodemaven_account(proxy_provider.connected_nodemaven_key())


def account(session: Session, provider: str, *, refresh: bool = False) -> dict[str, Any]:
    """One provider's card data: the account read (cached), and the last gateway check."""
    base: dict[str, Any] = {"provider": provider}
    with _lock:
        check = _checks.get(provider)
    if _sealed_but_locked(provider):
        return {
            **base,
            "connected": True,
            "ok": False,
            "error": "Unlock the vault to read it",
            "gateway_check": check,
        }
    if not _connected(provider):
        return {**base, "connected": False, "ok": False, "gateway_check": None}
    now = time.monotonic()
    with _lock:
        cached = _cache.get(provider)
    if cached and not refresh and now - cached[0] < CACHE_SECONDS:
        read = cached[1]
    else:
        try:
            device_permissions.require_capability("API Access")
            read = {**_read(session, provider), "checked_at": iso_millis(utcnow())}
        except device_permissions.CapabilityDenied as exc:
            read = {"ok": False, "error": str(exc), "checked_at": iso_millis(utcnow())}
        with _lock:
            _cache[provider] = (now, read)
        if read.get("ok"):
            log.info("provider_accounts.read", provider=provider)
        else:
            log.warning("provider_accounts.read_failed", provider=provider, error=read.get("error"))
    return {**base, "connected": True, **read, "gateway_check": check}


def status(session: Session, *, refresh: bool = False) -> dict[str, Any]:
    """Both providers, for the Connects → Proxy cards."""
    return {
        "providers": {
            name: account(session, name, refresh=refresh) for name in ("kookeey", "nodemaven")
        },
    }


# --------------------------------------------------------------------------- the balance, said

#: Under this much traffic left, a proxy account is running low — the line the card draws amber
#: at (`providerCardState.ts`, `LOW_TRAFFIC_BYTES`). One line, so the card and the bell agree.
LOW_TRAFFIC_BYTES = 200_000_000


def balance_state(read: dict[str, Any] | None) -> tuple[str, str] | None:
    """``("empty" | "low", words)`` when a read says the account cannot carry traffic, or is
    close to it; ``None`` when it can, or when nothing is known — an unknown is not news."""
    if not read or not read.get("ok"):
        return None
    left = (read.get("traffic") or {}).get("left_bytes")
    if read.get("can_dial") is False or (left is not None and left <= 0):
        reason = read.get("reason") or "no traffic left"
        return "empty", str(reason)
    if left is not None and left < LOW_TRAFFIC_BYTES:
        return "low", f"{left / 1e6:.0f} MB left"
    return None


def last_read(provider: str) -> dict[str, Any] | None:
    """The last account read kept in memory, however old — no network."""
    with _lock:
        cached = _cache.get(provider)
    return cached[1] if cached else None


def balance_warnings() -> list[tuple[str, str, str]]:
    """``(provider, "empty" | "low", words)`` for each **connected** proxy account whose last read
    says it has no balance, or little. Memory only, so the bell and an import's Review never
    wait on a provider's API; :func:`read_balances` keeps the memory fresh."""
    out = []
    for provider in proxy_provider.PROVIDERS:
        if not proxy_provider.is_connected(provider):
            continue
        said = balance_state(last_read(provider))
        if said is not None:
            out.append((provider, *said))
    return out


def read_balances(session: Session) -> dict[str, str]:
    """Ask each connected proxy account afresh what it has left — the scheduled read
    (``read_proxy_balances``: every thirty minutes, and as the vault opens), so the bell knows
    without Connects → Proxy being open (2026-11-09). → ``{provider: empty | low | ok |
    unread}`` for the log. Reads only; dials nothing."""
    out: dict[str, str] = {}
    for provider in proxy_provider.PROVIDERS:
        if not _connected(provider) or _sealed_but_locked(provider):
            continue
        read = account(session, provider, refresh=True)
        said = balance_state(read)
        out[provider] = said[0] if said else ("ok" if read.get("ok") else "unread")
    return out


# --------------------------------------------------------------------------- the gateway


def check_gateway(session: Session, provider: str) -> dict[str, Any]:
    """Dial Telegram through the provider's gateway with the connected credentials — once for
    kookeey, and once through each of NodeMaven's two doors (SOCKS5 1080, HTTP 8080)."""
    device_permissions.require_capability("Network Access")
    at = iso_millis(utcnow())
    if _sealed_but_locked(provider):
        result = {"ok": False, "code": "locked", "detail": "Unlock the vault first", "ms": 0}
    elif not _connected(provider):
        result = {"ok": False, "code": "not_connected", "detail": "Not connected", "ms": 0}
    elif provider == "kookeey":
        probe = proxy_provider.try_identity(
            session,
            security_name=proxy_provider.security_name() or "",
            security_pass=proxy_provider.security_pass() or "",
            developer_id=proxy_provider._developer_id(session),
        )
        result = {"ok": probe.ok, "code": probe.code, "detail": probe.detail, "ms": probe.ms}
    else:
        user = proxy_provider.connected_nodemaven_user()
        password = proxy_provider.connected_nodemaven_pass()
        if not user or not password:
            result = {
                "ok": False,
                "code": "no_credentials",
                "detail": "No gateway username and password are sealed — Edit to add them",
                "ms": 0,
            }
        else:
            # Both doors, together: one answering is a working gateway, and when the door in
            # use is the one that did not, the account moves to the one that did (2026-11-09).
            host, port, scheme = proxy_provider.nodemaven_gateway()
            dials = proxy_provider.dial_nodemaven_doors(user, password, host=host, timeout_s=8.0)
            in_use = proxy_provider.remember_nodemaven_doors(session, dials)
            if in_use is None and not _connected(provider):
                # Disconnected while the doors were dialled: what they said is of an account
                # that is no longer here (2026-11-22, a 500 before).
                result = {"ok": False, "code": "not_connected", "detail": "Not connected", "ms": 0}
            else:
                in_use = in_use or (scheme, port)
                used = next((d for d in dials if (d["scheme"], d["port"]) == in_use), dials[0])
                result = {
                    "ok": any(d["ok"] for d in dials),
                    "code": used["code"],
                    "detail": proxy_provider.doors_said(dials),
                    "ms": used["ms"],
                }
    result = {"provider": provider, **result, "checked_at": at}
    with _lock:
        _checks[provider] = result
    log.info(
        "provider_accounts.gateway_checked",
        provider=provider,
        ok=result["ok"],
        code=result["code"],
        ms=result["ms"],
    )
    return result
