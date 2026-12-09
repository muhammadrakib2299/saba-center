"""A member's connections on center, brought to their own PC (**D259**).

The owner, 2026-12-09: on `center.sabamobela.com/profile` a member has already connected their
Telegram accounts and their proxy account, and after installing the exe "currently user need
again telegram and proxy account connectaions, why ?? … after login … also need syncs the users
connceted the telegram and proxy data also so that user don't need connecte their accounts".
And whose: "Each member they connected their own telegram and accounts and proxy, some times
proxy accounts can be same".

**Center's half** (the server copy) answers a signed-in desktop (`api/desktop_member.py`):

- **whose** is read from center's own record of who connected what (`audit_events`, never
  pruned): the member's usernames (`users.website_account_id`), every *connected* by one of
  them since the account or provider was last disconnected or deleted. A proxy account a second
  member connected too is both members'.
- **a Telegram account is never copied.** The desktop opens a QR sign-in of its own and center's
  session of that account approves it (``auth.acceptLoginToken``, the request a phone makes at
  *Settings → Devices → Link Desktop Device*). The PC gets a session of its own: two places
  never share one, which Telegram may end for both (``AUTH_KEY_DUPLICATED``). An account with a
  cloud password asks for it once, on the PC.
- **a proxy account's credentials** are sealed to the desktop's own key (`infra.delivery_key`,
  the key the hub seals leases to) with the hub's seal, so the answer is readable on that PC
  alone, whatever the line it crossed.

**The desktop's half** asks after a sign-in and every few minutes while one of the member's
connections is missing here (:func:`bring`): it connects each proxy account with the existing
connect (which tests the gateway), and signs each Telegram account in through center's
approval. A cloud password waits in :data:`awaiting_password` for the Connects screen.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..infra.db import session_scope
from ..infra.logging import get_logger
from ..infra.models import AuditEvent, SellerAccount, User
from . import proxy_provider

log = get_logger("shared_connections")

#: The proxy providers a member's PC may be given, and how each is connected there.
PROVIDERS = (proxy_provider.PROVIDER, proxy_provider.PROVIDER_NODEMAVEN)

# ================================================================== center's half


def usernames_of(session: Session, website_account_id: str) -> set[str]:
    """Every name a member has acted under here: their Saba MoBeLa account's users."""
    return set(
        session.scalars(select(User.username).where(User.website_account_id == website_account_id))
    )


def _owned(
    session: Session,
    names: set[str],
    *,
    connected: str,
    ended: tuple[str, ...],
    entity_type: str,
) -> set[str]:
    """The entities one of ``names`` connected since each was last disconnected or deleted."""
    if not names:
        return set()
    last_end = dict(
        session.execute(
            select(AuditEvent.entity_id, func.max(AuditEvent.id))
            .where(AuditEvent.action.in_(ended), AuditEvent.entity_type == entity_type)
            .group_by(AuditEvent.entity_id)
        ).all()
    )
    owned: set[str] = set()
    for event_id, entity in session.execute(
        select(AuditEvent.id, AuditEvent.entity_id).where(
            AuditEvent.action == connected,
            AuditEvent.entity_type == entity_type,
            AuditEvent.actor.in_(names),
        )
    ):
        if entity and event_id > (last_end.get(entity) or 0):
            owned.add(entity)
    return owned


def sellers_of(session: Session, website_account_id: str) -> list[SellerAccount]:
    """The Telegram accounts this member connected here, still connected and signed in."""
    phones = _owned(
        session,
        usernames_of(session, website_account_id),
        connected="seller.connected",
        ended=("seller.disconnected", "seller.deleted"),
        entity_type="seller",
    )
    if not phones:
        return []
    return list(
        session.scalars(
            select(SellerAccount)
            .where(
                SellerAccount.phone.in_(phones),
                SellerAccount.authorized.is_(True),
                SellerAccount.active.is_(True),
            )
            .order_by(SellerAccount.phone)
        )
    )


def providers_of(session: Session, website_account_id: str) -> list[str]:
    """The proxy providers this member connected here, still connected."""
    owned = _owned(
        session,
        usernames_of(session, website_account_id),
        connected="proxy_provider.connected",
        ended=("proxy_provider.disconnected",),
        entity_type="proxy",
    )
    proxy_provider.load(session)
    return [p for p in PROVIDERS if p in owned and proxy_provider.is_connected(p)]


def credentials(provider: str) -> dict[str, Any] | None:
    """What the desktop's connect needs for ``provider``, opened from this copy's vault."""
    if provider == proxy_provider.PROVIDER:
        name, password = proxy_provider.connected_name(), proxy_provider.connected_pass()
        if not (name and password):
            return None
        return {
            "security_name": name,
            "security_pass": password,
            "developer_id": proxy_provider.connected_developer_id(),
            "developer_token": proxy_provider.connected_token(),
        }
    if provider == proxy_provider.PROVIDER_NODEMAVEN:
        key = proxy_provider.connected_nodemaven_key()
        if not key:
            return None
        kept = proxy_provider.nodemaven_settings()
        return {
            "api_key": key,
            "proxy_username": proxy_provider.connected_nodemaven_user(),
            "proxy_password": proxy_provider.connected_nodemaven_pass(),
            "gateway_host": kept.get("gateway_host") or "gate.nodemaven.com",
            "ip_type": kept.get("ip_type") or "residential",
            "filter": kept.get("filter") or "medium",
        }
    return None


def sealed_for(payload: dict[str, Any], public_key: str, kid: str) -> str:
    """``payload`` sealed to a desktop's delivery key: readable there alone."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

    from app.hub.sealing import seal

    raw = base64.urlsafe_b64decode(public_key + "=" * (-len(public_key) % 4))
    blob = seal(json.dumps(payload).encode(), X25519PublicKey.from_public_bytes(raw), kid)
    return base64.b64encode(blob).decode()


def connections_for(
    session: Session, website_account_id: str, *, public_key: str, kid: str
) -> dict[str, Any]:
    """The answer to a member's desktop: their Telegram accounts, and their proxy accounts
    sealed to that desktop's key."""
    sellers = [
        {
            "phone": row.phone,
            "label": row.label or "",
            "username": row.username or "",
            "telegram_user_id": row.telegram_user_id,
        }
        for row in sellers_of(session, website_account_id)
    ]
    proxies = []
    for provider in providers_of(session, website_account_id):
        opened = credentials(provider)
        if opened is not None:
            proxies.append({"provider": provider, "sealed": sealed_for(opened, public_key, kid)})
    return {"sellers": sellers, "proxies": proxies}


async def approve(session_factory, website_account_id: str, phone: str, token: bytes) -> None:
    """Center's session of the member's own account approves the desktop's QR sign-in."""
    from ..domain.errors import NotFoundError
    from .sellers import open_seller

    with session_factory() as session:
        mine = {row.phone for row in sellers_of(session, website_account_id)}
    if phone not in mine:
        # Never says whether the account is here: only that it is not this member's.
        raise NotFoundError("That Telegram account is not one you connected on center.")
    client = await open_seller(phone)
    try:
        await client.approve_login(token)
    finally:
        await client.close()
    log.info("shared_connections.approved", phone=phone)


# ================================================================== the desktop's half


@dataclass
class Waiting:
    """A Telegram account center approved, waiting for its cloud password on this PC."""

    phone: str
    login_id: str
    hint: str = ""
    since: float = field(default_factory=time.monotonic)


#: By phone. In memory, as the sign-in it stands for is (`sellers._pending`, ten minutes).
awaiting_password: dict[str, Waiting] = {}
#: What the last pass found and did, for the Connects screen.
last_pass: dict[str, Any] = {}
#: How long to wait for Telegram to say an approved QR sign-in has gone through.
POLL_SECONDS = 20.0
#: After a Telegram account could not be brought, how long before it is tried again: each try
#: is a sign-in Telegram sees, and one a pass every ten minutes would be too many.
RETRY_SECONDS = 3600.0
#: By phone: when the next try may be.
_next_try: dict[str, float] = {}


def _token_from(qr_url: str) -> bytes:
    raw = qr_url.split("token=", 1)[1]
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def missing_here(session: Session, answer: dict[str, Any]) -> dict[str, list]:
    """What center says is the member's and is not connected on this PC."""
    here = {
        row.phone
        for row in session.scalars(select(SellerAccount).where(SellerAccount.authorized.is_(True)))
    }
    proxy_provider.load(session)
    return {
        "sellers": [s for s in answer.get("sellers") or [] if s.get("phone") not in here],
        "proxies": [
            p
            for p in answer.get("proxies") or []
            if not proxy_provider.is_connected(str(p.get("provider")))
        ],
    }


def _connect_proxy(provider: str, opened: dict[str, Any], actor: str) -> None:
    with session_scope() as session:
        if provider == proxy_provider.PROVIDER:
            proxy_provider.connect(
                session,
                security_name=opened["security_name"],
                security_pass=opened["security_pass"],
                developer_id=opened.get("developer_id"),
                developer_token=opened.get("developer_token"),
                actor=actor,
            )
        elif provider == proxy_provider.PROVIDER_NODEMAVEN:
            proxy_provider.connect_nodemaven(
                session,
                api_key=opened["api_key"],
                proxy_username=opened.get("proxy_username"),
                proxy_password=opened.get("proxy_password"),
                gateway_host=opened.get("gateway_host") or "gate.nodemaven.com",
                ip_type=opened.get("ip_type") or "residential",
                filter=opened.get("filter") or "medium",
                actor=actor,
            )


def _first_sync(phone: str) -> None:
    """What the connect dialog queues for an account it connects, queued for one brought from
    center: its chats, its buyer record, the prices, the books -- now, not at the next pass."""
    from ..api.routes.sellers import start_first_sync

    try:
        with session_scope() as session:
            start_first_sync(phone, None, session, "center")
    except Exception:  # the hourly passes read it all the same
        log.exception("shared_connections.first_sync_failed", phone=phone)


async def _bring_seller(token: str, phone: str, actor: str) -> str:
    """One Telegram account, signed in here through center's approval. What came of it."""
    import asyncio

    from ..infra import center as gateway
    from . import sellers

    if phone in awaiting_password:
        if phone and awaiting_password[phone].login_id in sellers._pending:
            return "password_needed"
        awaiting_password.pop(phone, None)
    if _next_try.get(phone, 0.0) > time.monotonic():
        return "later"
    started = await sellers.start_qr_login(actor=actor)
    login_id = started["login_id"]
    try:
        await asyncio.to_thread(
            gateway.approve_seller_login, token, phone, _token_from(started["qr_url"])
        )
    except Exception:
        await sellers.cancel_login(login_id)
        raise
    deadline = time.monotonic() + POLL_SECONDS
    while True:
        step = await sellers.poll_qr_login(login_id, actor=actor)
        status = step.get("status")
        if status == "connected":
            _first_sync(str(step.get("phone") or phone))
            return "connected"
        if status == "password_needed":
            awaiting_password[phone] = Waiting(phone, login_id, str(step.get("hint") or ""))
            return "password_needed"
        if status == "qr_expired" or time.monotonic() >= deadline:
            await sellers.cancel_login(login_id)
            _next_try[phone] = time.monotonic() + RETRY_SECONDS
            return "not_yet"
        await asyncio.sleep(1.0)


async def bring(token: str, *, actor: str) -> dict[str, Any]:
    """One pass: ask center for this member's connections and bring the missing ones here."""
    import asyncio

    from app.hub.sealing import unseal

    from ..infra import center as gateway
    from ..infra import delivery_key

    answer = await asyncio.to_thread(
        gateway.my_connections, token, delivery_key.public_key(), delivery_key.key_id()
    )
    with session_scope() as session:
        missing = missing_here(session, answer)
    done: dict[str, Any] = {"proxies": {}, "sellers": {}}
    for proxy in missing["proxies"]:
        provider = str(proxy["provider"])
        try:
            opened = json.loads(
                unseal(
                    base64.b64decode(proxy["sealed"]),
                    {delivery_key.key_id(): delivery_key.private_key()},
                )
            )
            await asyncio.to_thread(_connect_proxy, provider, opened, actor)
            done["proxies"][provider] = "connected"
        except Exception as error:
            log.warning(
                "shared_connections.proxy_failed", provider=provider, error=str(error)[:200]
            )
            done["proxies"][provider] = f"failed: {getattr(error, 'message', None) or error}"[:200]
    for seller in missing["sellers"]:
        phone = str(seller["phone"])
        try:
            done["sellers"][phone] = await _bring_seller(token, phone, actor)
        except Exception as error:
            _next_try[phone] = time.monotonic() + RETRY_SECONDS
            log.warning("shared_connections.seller_failed", phone=phone, error=str(error)[:200])
            done["sellers"][phone] = f"failed: {getattr(error, 'message', None) or error}"[:200]
    last_pass.clear()
    last_pass.update({"at": time.time(), **done})
    return done


def forget_waiting(phone: str) -> None:
    awaiting_password.pop(phone, None)
