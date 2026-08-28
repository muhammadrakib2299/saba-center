"""Connecting the operator's own Telegram accounts.

Two things make this different from everything else in the system:

* **The code never reaches the backend by any route but the operator typing it.** Telegram
  sends it to their phone; they enter it; it is used once and never stored, never logged,
  never written to the database (**I7**).
* **A seller account is not inventory.** Its session lives in its own directory, so no
  import, verification, offer, purge or sign-out can ever reach it (**D19**).

A login is a conversation, so the half-finished sign-in is held in memory between the two
requests — as a :class:`~app.server.infra.telegram.gateway.LoginSession`, not a raw Telethon
client. That is the boundary this module used to leak through: it imported ``telethon``
directly, so ``TGSELL_TELEGRAM_FAKE=1`` did nothing for the seller path and the tests had to
monkeypatch Telethon itself. Now every Telegram call goes through the gateway, so the fake
drives this path like every other. Nothing about a pending login survives a restart, which is
the behaviour you want for something holding a live auth attempt.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import AppError, ConflictError, NotFoundError
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import SellerAccount
from ..infra.telegram import LoginOutcome, VerifyOutcome, get_gateway
from ..infra.telegram.gateway import DialogMeta, Identity
from . import audit

log = get_logger("sellers")

LOGIN_TTL = timedelta(minutes=10)


class LoginError(AppError):
    code = "seller.login_failed"
    http_status = 400
    title = "That sign-in could not be completed"


class LoginExpired(AppError):
    code = "seller.login_expired"
    http_status = 409
    title = "That sign-in attempt has expired"


@dataclass
class PendingLogin:
    login_id: str
    phone: str
    session: Any
    """A :class:`~app.server.infra.telegram.gateway.LoginSession`, held open between the
    ``code_sent`` reply and the operator typing the code."""
    started_at: Any
    needs_password: bool = False
    hint: str = ""
    attempts: int = 0


#: In memory only. A restart cancels every half-finished login, deliberately.
_pending: dict[str, PendingLogin] = {}


def seller_session_dir():
    from ..config import get_settings

    directory = get_settings().vault_dir / "sellers"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def seller_session_path(phone: str):
    return seller_session_dir() / f"{phone}.session"


def seller_photo_path(phone: str):
    """The account's own profile photo, cached beside its session — a picture belongs in a
    file, not in a column every list query reads. Deleting it costs one health check."""
    return seller_session_dir() / f"{phone}.photo.jpg"


#: What people actually type into a phone field, and what none of it means.
_PUNCTUATION = " \t-–—(). /"


def normalise_phone(raw: str) -> str:
    """``+44 7700 900123`` and ``+44-7700-900123`` are the same number.

    People paste numbers from wherever they keep them, with whatever separators that place
    used. Refusing a number over a space it contains is the kind of pedantry that makes an
    operator retype something the machine could have read.

    Returns bare digits — no ``+`` — which is the form the database and the vault use.
    """
    cleaned = "".join(ch for ch in raw.strip() if ch not in _PUNCTUATION).lstrip("+")
    if not cleaned.isdigit() or not (6 <= len(cleaned) <= 15):
        raise LoginError("That does not look like a phone number in international form.")
    return cleaned


# --------------------------------------------------------------- dialog mapping


def _dialog_kind(meta: DialogMeta) -> str | None:
    """Map a classified dialog to what the picker offers: ``bot`` · ``channel`` · ``group``.

    A private conversation returns ``None`` — those are the operator's own business and are
    never listed. A supergroup is a group (it is where sellers gather); a broadcast channel
    is where prices are posted.
    """
    if meta.is_bot:
        return "bot"
    if meta.is_channel:
        return "channel"
    if meta.is_group or meta.is_supergroup:
        return "group"
    return None


def _dialogs_out(metas: list[DialogMeta]) -> list[dict]:
    """The chat list a connected account can already reach, as the API's ``DialogOut`` shape.

    This is how a new buyer gets added without anyone hunting for a peer id — the account is
    already in the chat, so the id is already known (**B13**).
    """
    out: list[dict] = []
    for meta in metas:
        kind = _dialog_kind(meta)
        if kind is None or meta.peer_id is None:
            continue
        out.append(
            {
                "peer_id": int(meta.peer_id),
                "kind": kind,
                "title": (meta.title or "").strip(),
                "username": meta.username or None,
                "participants": meta.participants,
                "verified": bool(meta.verified),
            }
        )
    order = {"bot": 0, "channel": 1, "group": 2}
    out.sort(key=lambda d: (order.get(d["kind"], 9), -(d["participants"] or 0), d["title"]))
    return out


def _connected_payload(status: str, phone: str, identity: Identity | None, metas) -> dict:
    identity = identity or Identity(user_id=0)
    return {
        "status": status,
        "phone": phone,
        "username": identity.username or "",
        "name": identity.display_name,
        "telegram_user_id": identity.user_id or None,
        "dialogs": _dialogs_out(metas),
    }


def _expire_stale() -> None:
    cutoff = utcnow() - LOGIN_TTL
    for login_id, pending in list(_pending.items()):
        if pending.started_at < cutoff:
            _pending.pop(login_id, None)


# --------------------------------------------------------------- the login flow


async def start_login(phone: str, *, actor: str = "operator") -> dict:
    """Ask Telegram to send the login code to the operator's own phone."""
    _expire_stale()

    digits = normalise_phone(phone)

    with session_scope() as session:
        existing = session.scalar(select(SellerAccount).where(SellerAccount.phone == digits))
        if existing is not None and existing.authorized:
            raise ConflictError(f"+{digits} is already connected.")

    login = await get_gateway().login_session(digits, seller_session_path(digits))

    # A session file already on disk that still signs in needs no code at all.
    if await login.is_authorized():
        who = await login.whoami()
        metas = await login.dialogs()
        await _persist(digits, who.identity, actor=actor)
        await login.close()
        log.info("seller.already_authorized", phone=digits)
        return _connected_payload("already_authorized", digits, who.identity, metas)

    step = await login.request_code()
    if step.outcome is not LoginOutcome.CODE_SENT:
        await login.close()
        detail = {
            LoginOutcome.PHONE_INVALID: "Telegram does not recognise that number.",
            LoginOutcome.FLOOD_WAIT: (
                "Telegram is rate-limiting sign-ins for this number."
                + (f" Try again in {step.retry_after_s}s." if step.retry_after_s else "")
            ),
        }.get(step.outcome, step.detail or "Telegram refused to send a code.")
        raise LoginError(detail)

    login_id = secrets.token_urlsafe(16)
    _pending[login_id] = PendingLogin(
        login_id=login_id, phone=digits, session=login, started_at=utcnow()
    )
    log.info("seller.code_sent", phone=digits)
    return {
        "status": "code_sent",
        "login_id": login_id,
        "phone": digits,
        "expires_in_s": int(LOGIN_TTL.total_seconds()),
    }


async def submit_code(login_id: str, code: str, *, actor: str = "operator") -> dict:
    """The operator types the code Telegram sent them. It is used once and discarded."""
    _expire_stale()
    pending = _pending.get(login_id)
    if pending is None:
        raise LoginExpired("That sign-in has expired. Start again.")

    pending.attempts += 1
    code = "".join(ch for ch in code if ch.isdigit())
    if not code:
        raise LoginError("Enter the digits Telegram sent you.")

    step = await pending.session.submit_code(code)
    if step.outcome is LoginOutcome.PASSWORD_NEEDED:
        pending.needs_password = True
        pending.hint = step.hint
        log.info("seller.needs_password", phone=pending.phone)
        return {"status": "password_needed", "login_id": login_id, "hint": step.hint}
    if step.outcome is LoginOutcome.CODE_INVALID:
        raise LoginError("That code is not right. Check it and try again.")
    if step.outcome is LoginOutcome.CODE_EXPIRED:
        _pending.pop(login_id, None)
        await pending.session.close()
        raise LoginExpired("That code has expired. Ask for a new one.")
    if step.outcome is LoginOutcome.REFUSED:
        raise LoginError(step.detail or "Telegram refused the code.")
    return await _finish(pending, actor=actor)


async def submit_password(login_id: str, password: str, *, actor: str = "operator") -> dict:
    """The cloud password, if the account has one. Also used once and discarded."""
    pending = _pending.get(login_id)
    if pending is None:
        raise LoginExpired("That sign-in has expired. Start again.")

    step = await pending.session.submit_password(password)
    if step.outcome is LoginOutcome.PASSWORD_INVALID:
        raise LoginError("That password is not right.")
    if step.outcome is LoginOutcome.REFUSED:
        raise LoginError(step.detail or "Telegram refused the password.")
    return await _finish(pending, actor=actor)


async def _finish(pending: PendingLogin, *, actor: str) -> dict:
    who = await pending.session.whoami()
    metas = await pending.session.dialogs()
    await _persist(pending.phone, who.identity, actor=actor)

    _pending.pop(pending.login_id, None)
    await pending.session.close()

    log.info("seller.connected", phone=pending.phone, dialogs=len(metas))
    return _connected_payload("connected", pending.phone, who.identity, metas)


async def _persist(phone: str, identity: Identity | None, *, actor: str) -> None:
    identity = identity or Identity(user_id=0)
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if row is None:
            row = SellerAccount(phone=phone)
            session.add(row)
        row.telegram_user_id = identity.user_id or row.telegram_user_id
        row.username = identity.username or ""
        row.label = row.label or (identity.display_name or phone)
        row.authorized = True
        # Reconnecting a previously-disconnected account makes it usable again — a disconnect
        # set `active=False`, and leaving it there would connect it and never use it.
        row.active = True
        row.session_path = str(seller_session_path(phone))
        row.last_check_at = utcnow()
        session.flush()
        audit.record(
            session,
            action="seller.connected",
            actor=actor,
            entity_type="seller",
            entity_id=phone,
            after={"telegram_user_id": identity.user_id, "username": row.username},
        )


async def list_dialogs(phone: str) -> list[dict]:
    """Re-read what a connected account can reach, without signing in again.

    A ``409`` here — *no longer authorised* — is a real answer the picker draws: a seller
    signed out from another device is a dead session, not an account with no chats.
    """
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if row is None or not row.authorized:
            raise NotFoundError(f"+{phone} is not connected.")

    client = await get_gateway().seller_session(phone, seller_session_path(phone))
    try:
        who = await client.whoami()
        if who.outcome is not VerifyOutcome.ALIVE:
            raise ConflictError(f"+{phone} is no longer authorised. Connect it again.")
        return _dialogs_out(await client.dialogs())
    finally:
        await client.close()


async def read_conversation(
    phone: str,
    conversation_id: int,
    *,
    limit: int = 50,
    before_id: int | None = None,
    query: str = "",
) -> dict:
    """One page of one chat, straight from Telegram, for a person to read.

    The row is looked up *through* the account — a conversation id from another account's
    scan is a 404 here, not a read. The stored ``conversation_type`` travels with the peer
    id because Telegram's unmarked id does not say whether it names a user or a channel.
    Nothing that comes back is stored; the audit row says a read happened and how many
    messages it returned, and no more than that.
    """
    from dataclasses import asdict

    from ..domain.phones import mask
    from ..infra.models import AccountConversation

    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if row is None or not row.authorized:
            raise NotFoundError(f"+{phone} is not connected.")
        conversation = session.scalar(
            select(AccountConversation).where(
                AccountConversation.id == conversation_id,
                AccountConversation.seller_account_id == row.id,
            )
        )
        if conversation is None:
            raise NotFoundError("No such conversation for this account.")
        if conversation.external_conversation_id is None:
            raise ConflictError("Telegram gave this chat no id to read from.")
        peer_id = int(conversation.external_conversation_id)
        kind = str(getattr(conversation.conversation_type, "value", conversation.conversation_type))
        title = conversation.title or (f"@{conversation.username}" if conversation.username else "")

    client = await get_gateway().seller_session(phone, seller_session_path(phone))
    try:
        who = await client.whoami()
        if who.outcome is not VerifyOutcome.ALIVE:
            raise ConflictError(f"+{phone} is no longer authorised. Connect it again.")
        messages = await client.read(peer_id, kind, limit=limit, before_id=before_id, query=query)
    finally:
        await client.close()

    with session_scope() as session:
        audit.record(
            session,
            action="seller.conversation_read",
            entity_type="seller_account",
            entity_id=phone,
            after={
                "phone_masked": mask(phone),
                "conversation_id": conversation_id,
                "messages": len(messages),
                "searched": bool(query),
            },
        )
    return {
        "conversation_id": conversation_id,
        "title": title,
        "items": [asdict(message) for message in messages],
        "has_more": len(messages) >= limit,
    }


def list_sellers(session: Session) -> list[SellerAccount]:
    return list(session.scalars(select(SellerAccount).order_by(SellerAccount.created_at)))


def disconnect(session: Session, phone: str, *, actor: str = "operator") -> None:
    """Forget a seller account locally. Does not sign it out at Telegram's end.

    Signing out is reserved for inventory; doing it to the operator's own account by
    accident would be a bad surprise.
    """
    row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
    if row is None:
        raise NotFoundError(f"No connected account {phone}.")
    row.authorized = False
    row.active = False
    audit.record(
        session,
        action="seller.disconnected",
        actor=actor,
        entity_type="seller",
        entity_id=phone,
        note="local record only; the Telegram session was not revoked",
    )


def cancel_login(login_id: str) -> None:
    _pending.pop(login_id, None)


def pending_count() -> int:
    _expire_stale()
    return len(_pending)
