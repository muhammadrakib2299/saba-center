"""Connecting the operator's own Telegram accounts.

Two things make this different from everything else in the system:

* **The code never reaches the backend by any route but the operator typing it.** Telegram
  sends it to their phone; they enter it; it is used once and never stored, never logged,
  never written to the database (**I7**).
* **A seller account is not inventory.** Its session lives in its own directory, so no
  import, verification, offer, purge or sign-out can ever reach it (**D19**).

A login is a conversation, so the half-finished client is held in memory between the two
requests. Nothing about a pending login survives a restart, which is the behaviour you
want for something holding a live auth attempt.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import AppError, ConflictError, NotFoundError
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import SellerAccount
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
    client: Any
    phone_code_hash: str
    started_at: Any
    needs_password: bool = False
    hint: str = ""
    attempts: int = 0
    detail: dict = field(default_factory=dict)


#: In memory only. A restart cancels every half-finished login, deliberately.
_pending: dict[str, PendingLogin] = {}


def seller_session_dir():
    directory = get_settings().vault_dir / "sellers"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def seller_session_path(phone: str):
    return seller_session_dir() / f"{phone}.session"


#: What people actually type into a phone field, and what none of it means.
_PUNCTUATION = " \t-–—(). /"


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


def _expire_stale() -> None:
    cutoff = utcnow() - LOGIN_TTL
    for login_id, pending in list(_pending.items()):
        if pending.started_at < cutoff:
            _pending.pop(login_id, None)


async def start_login(phone: str, *, actor: str = "operator") -> dict:
    """Ask Telegram to send the login code to the operator's own phone."""
    from telethon import TelegramClient
    from telethon import errors as tg_errors

    _expire_stale()
    settings = get_settings()

    digits = normalise_phone(phone)
    phone = "+" + digits

    with session_scope() as session:
        existing = session.scalar(select(SellerAccount).where(SellerAccount.phone == digits))
        if existing is not None and existing.authorized:
            raise ConflictError(f"{phone} is already connected.")

    client = TelegramClient(
        str(seller_session_path(digits)),
        settings.seller_api_id,
        settings.seller_api_hash,
    )
    await client.connect()

    if await client.is_user_authorized():
        me = await client.get_me()
        await _persist(digits, me, actor=actor)
        await client.disconnect()
        return {"status": "already_authorized", "phone": digits}

    try:
        sent = await client.send_code_request(phone)
    except tg_errors.PhoneNumberInvalidError as exc:
        await client.disconnect()
        raise LoginError("Telegram does not recognise that number.") from exc
    except tg_errors.FloodWaitError as exc:
        await client.disconnect()
        raise LoginError(
            f"Telegram is rate-limiting sign-ins for this number. Try again in {exc.seconds}s."
        ) from exc
    except Exception as exc:
        await client.disconnect()
        raise LoginError(f"Telegram refused to send a code: {exc}") from exc

    login_id = secrets.token_urlsafe(16)
    _pending[login_id] = PendingLogin(
        login_id=login_id,
        phone=digits,
        client=client,
        phone_code_hash=sent.phone_code_hash,
        started_at=utcnow(),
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
    from telethon import errors as tg_errors

    _expire_stale()
    pending = _pending.get(login_id)
    if pending is None:
        raise LoginExpired("That sign-in has expired. Start again.")

    pending.attempts += 1
    code = "".join(ch for ch in code if ch.isdigit())
    if not code:
        raise LoginError("Enter the digits Telegram sent you.")

    try:
        await pending.client.sign_in(
            phone="+" + pending.phone, code=code, phone_code_hash=pending.phone_code_hash
        )
    except tg_errors.SessionPasswordNeededError:
        pending.needs_password = True
        try:
            hint = (await pending.client(_password_request())).hint or ""
        except Exception:  # pragma: no cover - the hint is a nicety
            hint = ""
        pending.hint = hint
        log.info("seller.needs_password", phone=pending.phone)
        return {"status": "password_needed", "login_id": login_id, "hint": hint}
    except tg_errors.PhoneCodeInvalidError as exc:
        raise LoginError("That code is not right. Check it and try again.") from exc
    except tg_errors.PhoneCodeExpiredError as exc:
        _pending.pop(login_id, None)
        await pending.client.disconnect()
        raise LoginExpired("That code has expired. Ask for a new one.") from exc
    except Exception as exc:
        raise LoginError(f"Telegram refused the code: {exc}") from exc

    return await _finish(pending, actor=actor)


async def submit_password(login_id: str, password: str, *, actor: str = "operator") -> dict:
    """The cloud password, if the account has one. Also used once and discarded."""
    from telethon import errors as tg_errors

    pending = _pending.get(login_id)
    if pending is None:
        raise LoginExpired("That sign-in has expired. Start again.")

    try:
        await pending.client.sign_in(password=password)
    except tg_errors.PasswordHashInvalidError as exc:
        raise LoginError("That password is not right.") from exc
    except Exception as exc:
        raise LoginError(f"Telegram refused the password: {exc}") from exc

    return await _finish(pending, actor=actor)


def _password_request():
    from telethon.tl import functions

    return functions.account.GetPasswordRequest()


async def _finish(pending: PendingLogin, *, actor: str) -> dict:
    me = await pending.client.get_me()
    await _persist(pending.phone, me, actor=actor)
    dialogs = await _read_dialogs(pending.client)

    _pending.pop(pending.login_id, None)
    await pending.client.disconnect()

    log.info("seller.connected", phone=pending.phone, dialogs=len(dialogs))
    return {
        "status": "connected",
        "phone": pending.phone,
        "username": getattr(me, "username", "") or "",
        "name": " ".join(
            part for part in (getattr(me, "first_name", ""), getattr(me, "last_name", "")) if part
        ),
        "telegram_user_id": int(me.id),
        "dialogs": dialogs,
    }


async def _persist(phone: str, me, *, actor: str) -> None:
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if row is None:
            row = SellerAccount(phone=phone)
            session.add(row)
        row.telegram_user_id = int(me.id)
        row.username = getattr(me, "username", "") or ""
        row.label = row.label or (
            " ".join(
                part
                for part in (getattr(me, "first_name", ""), getattr(me, "last_name", ""))
                if part
            )
            or phone
        )
        row.authorized = True
        row.session_path = str(seller_session_path(phone))
        row.last_check_at = utcnow()
        session.flush()
        audit.record(
            session,
            action="seller.connected",
            actor=actor,
            entity_type="seller",
            entity_id=phone,
            after={"telegram_user_id": int(me.id), "username": row.username},
        )


async def _read_dialogs(client, limit: int = 300) -> list[dict]:
    """What this account can already reach: bots, channels and groups.

    This is how a new buyer gets added without anyone hunting for a peer id — the account
    is already in the chat, so the id is already known.
    """
    out: list[dict] = []
    async for dialog in client.iter_dialogs(limit=limit):
        entity = dialog.entity
        if getattr(entity, "bot", False):
            kind = "bot"
        elif getattr(entity, "broadcast", False):
            kind = "channel"
        elif dialog.is_group:
            kind = "group"
        elif dialog.is_user:
            continue  # private conversations are not our business
        else:
            kind = "other"

        out.append(
            {
                "peer_id": int(entity.id),
                "kind": kind,
                "title": (dialog.name or "").strip(),
                "username": getattr(entity, "username", None),
                "participants": getattr(entity, "participants_count", None),
                "verified": bool(getattr(entity, "verified", False)),
            }
        )
    order = {"bot": 0, "channel": 1, "group": 2, "other": 3}
    out.sort(key=lambda d: (order.get(d["kind"], 9), -(d["participants"] or 0), d["title"]))
    return out


async def list_dialogs(phone: str) -> list[dict]:
    """Re-read what a connected account can reach, without signing in again."""
    from telethon import TelegramClient

    settings = get_settings()
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if row is None or not row.authorized:
            raise NotFoundError(f"{phone} is not connected.")

    client = TelegramClient(
        str(seller_session_path(phone)), settings.seller_api_id, settings.seller_api_hash
    )
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise ConflictError(f"{phone} is no longer authorised. Connect it again.")
        return await _read_dialogs(client)
    finally:
        await client.disconnect()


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
