"""The Telethon adapter — the only module in the project that imports ``telethon``.

Telegram's exceptions are mapped to domain outcomes here, at the edge, so no service ever
handles a Telethon error type. That is what makes the client replaceable.

Nothing in this file is exercised by the test suite against real Telegram: the tests use
``fake.FakeGateway``. Proving this adapter works against the live network is the operator's
first real run, and it is deliberately the last thing that happens.
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

from ...config import get_settings
from ...infra.logging import get_logger
from ...services import safety
from .gateway import (
    AccountCredential,
    Identity,
    Message,
    PinnedPeer,
    ProxySpec,
    SafeModeError,
    TelegramError,
    VerifyOutcome,
    VerifyResult,
)

log = get_logger("telegram")

#: PySocks numeric proxy types, the form Telethon expects.
_PROXY_TYPE = {"socks4": 1, "socks5": 2, "http": 3}

#: Telegram's service account. Login codes arrive from here and nowhere else.
SERVICE_NOTIFICATIONS_ID = 777000

#: How long to wait for the message a button press produces (TG-Lion's price list).
CLICK_REPLY_TIMEOUT_S = 45


def _proxy_tuple(proxy: ProxySpec | None):
    if proxy is None:
        return None
    kind = _PROXY_TYPE.get(proxy.kind.lower())
    if kind is None:
        log.warning("telegram.proxy_kind_unknown", kind=proxy.kind)
        return None
    return (kind, proxy.host, proxy.port, proxy.rdns, proxy.username, proxy.password)


def _fingerprint(fp: dict) -> dict:
    """Re-present the device the account was registered with.

    A different device string on a re-dial looks like a new machine to Telegram, so the
    fingerprint stored at import is replayed verbatim.
    """
    return {
        "device_model": str(fp.get("device") or "Desktop"),
        "system_version": str(fp.get("sdk") or "Windows"),
        "app_version": str(fp.get("app_version") or "1.0"),
        "lang_code": str(fp.get("lang_code") or "en")[:2] or "en",
        "system_lang_code": str(fp.get("system_lang_code") or "en"),
    }


class TelethonAccountSession:
    def __init__(self, client, credential: AccountCredential) -> None:
        self._client = client
        self._credential = credential

    async def whoami(self) -> VerifyResult:
        from telethon import errors

        try:
            if not await self._client.is_user_authorized():
                return VerifyResult(VerifyOutcome.DEAD, detail="Telegram holds no authorisation")
            me = await self._client.get_me()
            if me is None:
                return VerifyResult(VerifyOutcome.DEAD, detail="no identity returned")
            return VerifyResult(
                VerifyOutcome.ALIVE,
                identity=Identity(
                    user_id=int(me.id),
                    first_name=me.first_name or "",
                    last_name=me.last_name or "",
                    username=me.username or "",
                    phone=me.phone or "",
                ),
            )
        except errors.AuthKeyUnregisteredError:
            return VerifyResult(VerifyOutcome.DEAD, detail="auth key is not registered")
        except errors.AuthKeyDuplicatedError:
            return VerifyResult(VerifyOutcome.DEAD, detail="auth key used elsewhere; revoked")
        except (errors.UserDeactivatedBanError, errors.PhoneNumberBannedError):
            return VerifyResult(VerifyOutcome.BANNED, detail="account is banned")
        except errors.SessionPasswordNeededError:
            return VerifyResult(VerifyOutcome.NEEDS_2FA, detail="a cloud password is set")
        except errors.FloodWaitError as exc:
            return VerifyResult(
                VerifyOutcome.UNREACHABLE,
                detail=f"flood wait {exc.seconds}s",
                retry_after_s=int(exc.seconds),
            )
        except (OSError, ConnectionError, TimeoutError) as exc:
            return VerifyResult(VerifyOutcome.UNREACHABLE, detail=f"connection failed: {exc}")

    async def wait_for_login_code(self, timeout_s: int) -> str | None:
        """Event-driven, not polling.

        The predecessor polled on a 40-second granularity and its ledgers carry
        "gave up after 420s" (**R3**). Here the handler fires the moment the message lands.
        """
        import re

        from telethon import events

        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        pattern = re.compile(r"\b(\d{5,6})\b")

        async def on_message(event) -> None:
            if future.done():
                return
            match = pattern.search(event.raw_text or "")
            if match:
                future.set_result(match.group(1))

        self._client.add_event_handler(
            on_message, events.NewMessage(from_users=SERVICE_NOTIFICATIONS_ID)
        )
        try:
            return await asyncio.wait_for(future, timeout=timeout_s)
        except TimeoutError:
            return None
        finally:
            self._client.remove_event_handler(on_message)

    async def recent_login_code(self, max_age_s: int) -> str | None:
        """The newest login code already sitting in the service chat, if it is fresh."""
        import re
        from datetime import UTC, datetime, timedelta

        pattern = re.compile(r"\b(\d{5,6})\b")
        cutoff = datetime.now(UTC) - timedelta(seconds=max_age_s)
        try:
            messages = await self._client.get_messages(SERVICE_NOTIFICATIONS_ID, limit=3)
        except Exception as exc:  # the chat may not exist yet on a fresh account
            log.info("telegram.service_chat_unreadable", detail=str(exc)[:120])
            return None
        for message in messages or []:
            stamp = getattr(message, "date", None)
            if stamp is not None and stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
            if stamp is not None and stamp < cutoff:
                continue
            match = pattern.search(getattr(message, "raw_text", "") or "")
            if match:
                return match.group(1)
        return None

    async def authorizations(self) -> list[str]:
        """Other live sessions. TG GET refuses to pay while one exists (**B7b**)."""
        from telethon.tl import functions

        result = await self._client(functions.account.GetAuthorizationsRequest())
        return [
            f"{a.device_model} / {a.app_name} / {a.ip}"
            for a in result.authorizations
            if not a.current
        ]

    async def log_out(self) -> None:
        if safety.active(self._credential.phone):
            raise SafeModeError(
                "Safe mode is on: refusing to sign an account out. A manual sign-out "
                "opens a short release window around the operation; none is open for "
                "this account right now."
            )
        await self._client.log_out()

    async def close(self) -> None:
        # Disconnect must never raise upward: a failure here would mask the verdict.
        with contextlib.suppress(Exception):
            await self._client.disconnect()


class TelethonSellerSession:
    def __init__(self, client) -> None:
        self._client = client

    async def send(self, peer: PinnedPeer, text: str) -> Message:
        sent = await self._client.send_message(peer.peer_id, text)
        return _to_message(sent, peer.peer_id, outgoing=True)

    async def history(self, peer: PinnedPeer, limit: int = 100) -> list[Message]:
        messages = await self._client.get_messages(peer.peer_id, limit=limit)
        return [_to_message(m, peer.peer_id, outgoing=bool(m.out)) for m in reversed(messages)]

    async def await_reply(self, peer: PinnedPeer, after_id: int, timeout_s: int) -> list[Message]:
        from telethon import events

        collected: list[Message] = []
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()

        async def on_message(event) -> None:
            collected.append(_to_message(event.message, peer.peer_id))
            if not future.done():
                future.set_result(None)

        self._client.add_event_handler(on_message, events.NewMessage(from_users=peer.peer_id))
        try:
            await asyncio.wait_for(future, timeout=timeout_s)
        except TimeoutError:
            pass
        finally:
            self._client.remove_event_handler(on_message)

        if not collected:
            collected = [
                m for m in await self.history(peer, limit=20) if m.id > after_id and not m.outgoing
            ]
        return collected

    async def click(self, peer: PinnedPeer, message_id: int, button_label: str) -> Message | None:
        """Press an inline button and return the bot's next message.

        TG-Lion's ``/list`` reply carries a *Sell | Buy* inline keyboard; the actual price
        list only arrives after the button is pressed. Pressing a real inline button is a
        callback, not a text message, so we ask Telethon to press it and then wait for the
        next message the bot sends.
        """
        from telethon import events

        target = await self._client.get_messages(peer.peer_id, ids=message_id)
        if target is None:
            return None
        if button_label not in _to_message(target, peer.peer_id).buttons:
            return None

        # Listen *before* pressing. The bot's reply routinely lands while the callback is
        # still in flight, and a handler added afterwards would miss it entirely — the sync
        # would then sit out the whole timeout before the history fallback found it.
        collected: list[Message] = []
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()

        async def on_message(event) -> None:
            collected.append(_to_message(event.message, peer.peer_id))
            if not future.done():
                future.set_result(None)

        self._client.add_event_handler(on_message, events.NewMessage(from_users=peer.peer_id))
        answer_text = ""
        try:
            try:
                pressed = await target.click(text=button_label)
            except Exception as exc:  # pragma: no cover - live network only
                log.warning("telegram.button_click_failed", detail=str(exc)[:160])
                return None
            # A callback press answers with a toast (``BotCallbackAnswer.message``). That is
            # a status line — "Loading…" — not the price list, so it is only a last resort.
            answer_text = (
                str(getattr(pressed, "message", "") or "")
                if pressed is not None and not hasattr(pressed, "out")
                else ""
            )
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(future, timeout=CLICK_REPLY_TIMEOUT_S)
        finally:
            self._client.remove_event_handler(on_message)

        if not collected:
            collected = [
                m
                for m in await self.history(peer, limit=20)
                if m.id > message_id and not m.outgoing
            ]
        if collected:
            return collected[-1]
        if answer_text.strip():
            return Message(id=int(message_id), peer_id=peer.peer_id, text=answer_text, at="")
        return None

    async def resolve(self, handle: str) -> PinnedPeer:
        entity = await self._client.get_entity(handle)
        return PinnedPeer(peer_id=int(entity.id), handle=handle)

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self._client.disconnect()


def _to_message(raw, peer_id: int, *, outgoing: bool = False) -> Message:
    buttons: list[str] = []
    markup = getattr(raw, "reply_markup", None)
    if markup is not None:
        for row in getattr(markup, "rows", []) or []:
            for button in getattr(row, "buttons", []) or []:
                label = getattr(button, "text", None)
                if label:
                    buttons.append(str(label))
    return Message(
        id=int(getattr(raw, "id", 0)),
        peer_id=peer_id,
        text=getattr(raw, "message", None) or getattr(raw, "raw_text", "") or "",
        at=str(getattr(raw, "date", "")),
        outgoing=outgoing,
        buttons=tuple(buttons),
    )


class TelethonGateway:
    """Builds clients. Holds no state beyond what it hands out."""

    async def account_session(self, credential: AccountCredential) -> TelethonAccountSession:
        from telethon import TelegramClient

        client = TelegramClient(
            str(credential.session_path),
            credential.api_id,
            credential.api_hash,
            proxy=_proxy_tuple(credential.proxy),
            **_fingerprint(credential.device_fingerprint),
        )
        try:
            await client.connect()
        except (OSError, ConnectionError) as exc:
            raise TelegramError(f"Could not connect as {credential.phone}: {exc}") from exc
        return TelethonAccountSession(client, credential)

    async def seller_session(self, phone: str, session_path: Path) -> TelethonSellerSession:
        from telethon import TelegramClient

        settings = get_settings()
        client = TelegramClient(
            str(session_path),
            settings.seller_api_id,
            settings.seller_api_hash,
        )
        try:
            await client.connect()
        except (OSError, ConnectionError) as exc:
            raise TelegramError(f"Could not connect as the seller {phone}: {exc}") from exc
        return TelethonSellerSession(client)
