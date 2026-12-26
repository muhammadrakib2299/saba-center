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
import io
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs

from ...config import get_settings
from ...domain.phones import mask
from ...infra.logging import get_logger
from ...services import safety
from .gateway import (
    AccountCredential,
    AccountSnapshot,
    Authorization,
    CallTimedOut,
    ChatMessage,
    DialogDetails,
    DialogMeta,
    ExitCheck,
    FloodWait,
    Identity,
    LoginOutcome,
    LoginStep,
    Message,
    PasswordRemoval,
    PasswordReset,
    PinnedPeer,
    ProxySpec,
    SafeModeError,
    ScrubReport,
    ScrubStep,
    ServiceChatState,
    SessionEnded,
    SessionTooYoung,
    TelegramError,
    VerifyOutcome,
    VerifyResult,
    iso_utc,
    refuse_placeholder,
    refuse_placeholder_exit,
)

log = get_logger("telegram")

#: How long putting a connection down may take. Short, and its own: a disconnect through an
#: exit that has stopped answering is the last thing between a finished call and its caller,
#: and a `finally` that waits for ever cannot even be cancelled (review T4).
CLOSE_DEADLINE_S = 10.0


def call_deadline_s() -> float:
    """How long one call on a stock account's open connection may go unanswered (review T4).

    The same figure the connect and a verify's steps have always had (``verify_timeout_s``):
    one bound for one request through one exit, whichever request it is.
    """
    return float(get_settings().verify_timeout_s)


#: Why a call on a stock account's connection may have gone unanswered: it dials through an exit.
_THROUGH_AN_EXIT = (
    "after the exit had connected — the exit may have stopped carrying the connection"
)


async def _within(
    awaitable,
    phone: str,
    what: str,
    *,
    seconds: float | None = None,
    after: str = _THROUGH_AN_EXIT,
):
    """Wait for one call on an open connection — but not for ever (review **T4**).

    Raises :class:`CallTimedOut` when the deadline passes. A ``TimeoutError`` the call raised
    by itself is passed on as it came: this is for silence, and an answer of any kind —
    Telegram's refusal, a dropped socket — is the caller's to read.

    **And a call cancelled under us is a connection that ended, not a cancelled task.** The
    library gives a connection up without an error of its own when a second keep-alive goes
    unanswered and it may not redial (a verification's connection, review **T5**), and then
    it *cancels* whatever was still waiting (``MTProtoSender._disconnect``). A
    ``CancelledError`` is not an ``Exception``: it would pass every ``except Exception``
    between here and the worker, and the task would keep its lease and its account until the
    app was restarted. Nobody cancelled *this task* — that is asked of the task itself — so it
    is raised as what it is. A task that really is being cancelled, by a ceiling or by a
    deadline further out, is left to be.
    """
    deadline = call_deadline_s() if seconds is None else seconds
    try:
        async with asyncio.timeout(deadline) as scope:
            return await awaitable
    except TimeoutError as exc:
        if not scope.expired():
            raise
        raise CallTimedOut(
            f"{phone}: Telegram did not answer {what} within {deadline:g}s {after}"
        ) from exc
    except asyncio.CancelledError as exc:
        task = asyncio.current_task()
        if task is None or task.cancelling():
            raise
        raise TelegramError(
            f"{phone}: the connection ended before Telegram answered {what}"
        ) from exc


#: The requests a person is most likely to read about on a row, in their words. The sentence
#: is *"Telegram did not answer … within 45s"*; anything not here is named as Telegram names it.
_IN_WORDS = {
    "LogOutRequest": "the sign-out",
    "GetAuthorizationsRequest": "for its list of devices",
    "ResetAuthorizationsRequest": "the sign-out of its other devices",
    "GetPasswordRequest": "whether a cloud password is set",
    "ResetPasswordRequest": "the cloud-password reset",
    "UpdatePasswordSettingsRequest": "removing the cloud password",
    "DeclinePasswordResetRequest": "the cancel of its cloud-password reset",
    "GetUsersRequest": "who it is",
}


async def _close_quietly(client) -> None:
    """Disconnect a client whose work is over, and never let that hide why it is over."""
    with contextlib.suppress(Exception):
        await asyncio.wait_for(client.disconnect(), timeout=CLOSE_DEADLINE_S)
    # A line that dropped leaves its reason in a future of Telethon's own, for a caller that
    # waits on ``client.disconnected``. Nobody here does: the drop was read where it happened.
    # Looked at once, it is not reported as *never retrieved* when it is thrown away.
    with contextlib.suppress(Exception):
        lost = client._sender._disconnected
        if lost.done() and not lost.cancelled():
            lost.exception()


#: What a session stopped at the cloud-password step says about itself. One sentence, because
#: verification files on the outcome and the row shows the words.
PASSWORD_STEP = "the session stopped at Telegram's cloud-password step (SESSION_PASSWORD_NEEDED)"


def verdict_for_refusal(exc: BaseException) -> VerifyResult:
    """What Telegram's refusal of *"who am I?"* says about the account — read, not collapsed.

    Telethon answers ``is_user_authorized()`` by catching **every** ``RPCError`` and returning
    ``False``, and that ``False`` was filed as dead: a session stopped at the password step (alive
    behind a password), a banned account and a revoked one were one row with one sentence — 2,214
    of 2,258 notes on the operator's machine (todo.md §2a). The error is read here instead.

    **Only Telegram saying *this session is gone* is dead**: those rows are never re-checked by
    anything automatic, so a wrong one is permanent. Anything else — a flood wait, a server error,
    a refusal of the app's ``api_id``, a 401 this does not know — is unreachable: try again later,
    with Telegram's own words on the row.
    """
    from telethon import errors

    if isinstance(exc, errors.SessionPasswordNeededError):
        return VerifyResult(VerifyOutcome.NEEDS_2FA, detail=PASSWORD_STEP)
    # Telegram's own names, spelled out: Telethon's `.message` is only the category.
    for banned, name in (
        (errors.UserDeactivatedBanError, "USER_DEACTIVATED_BAN"),
        (errors.PhoneNumberBannedError, "PHONE_NUMBER_BANNED"),
    ):
        if isinstance(exc, banned):
            return VerifyResult(
                VerifyOutcome.BANNED, detail=f"Telegram has banned this account ({name})"
            )
    for gone, name, said in (
        (
            errors.AuthKeyUnregisteredError,
            "AUTH_KEY_UNREGISTERED",
            "Telegram no longer knows this session's key",
        ),
        (
            errors.SessionRevokedError,
            "SESSION_REVOKED",
            "the session was ended, from another device or by Telegram",
        ),
        (errors.SessionExpiredError, "SESSION_EXPIRED", "the session expired"),
        (errors.UserDeactivatedError, "USER_DEACTIVATED", "the account has been deleted"),
        (
            errors.AuthKeyDuplicatedError,
            "AUTH_KEY_DUPLICATED",
            "Telegram revoked the key: it was in use from two places",
        ),
    ):
        if isinstance(exc, gone):
            return VerifyResult(VerifyOutcome.DEAD, detail=f"{said} ({name})")
    if isinstance(exc, errors.FloodWaitError):
        return VerifyResult(
            VerifyOutcome.UNREACHABLE,
            detail=f"flood wait {exc.seconds}s",
            retry_after_s=int(exc.seconds),
        )
    if isinstance(exc, asyncio.IncompleteReadError):
        # The line dropped under the question. Not an `OSError`, so it used to fall to the
        # last line here with the library's own count of bytes for a sentence.
        return VerifyResult(VerifyOutcome.UNREACHABLE, detail=_why_it_dropped(exc, None))
    if isinstance(exc, OSError | ConnectionError | TimeoutError):
        return VerifyResult(VerifyOutcome.UNREACHABLE, detail=f"connection failed: {exc}")
    return VerifyResult(
        VerifyOutcome.UNREACHABLE,
        detail=f"Telegram refused the check ({type(exc).__name__}: {exc}) — not a verdict",
    )


async def _ask_who_i_am(client):
    """Telegram's own answer to *"who am I?"* — the user, or a verdict when it refused.

    Asked directly rather than through ``is_user_authorized()`` or ``get_me()``: both swallow
    Telegram's answer — every ``RPCError``, every 401 — and leave nothing to tell a session at
    the password step from a revoked one (todo.md §2a). Only Telegram's and the network's errors
    are read here; anything else is a fault in this code and is left to propagate.
    """
    from telethon import errors, functions, types

    try:
        users = await client(functions.users.GetUsersRequest([types.InputUserSelf()]))
    except (
        errors.RPCError,
        OSError,
        ConnectionError,
        TimeoutError,
        asyncio.IncompleteReadError,
    ) as exc:
        return verdict_for_refusal(exc)
    me = users[0] if users else None
    if me is None:
        return VerifyResult(VerifyOutcome.DEAD, detail="no identity returned")
    if not isinstance(me, types.User):
        return VerifyResult(
            VerifyOutcome.UNREACHABLE,
            detail=f"Telegram answered {type(me).__name__}, not a user — not a verdict",
        )
    return me


#: How many chats to count. An account with more than this is "a lot" for every purpose the
#: number serves, and walking a five-figure dialog list on every verification is a cost the
#: answer does not justify.
DIALOG_SCAN_LIMIT = 500


def _pages(limit) -> int:
    """How many of Telegram's pages a read of ``limit`` items is: it answers a hundred at a time."""
    return max(1, -(-int(limit or 0) // 100))


#: PySocks numeric proxy types, the form Telethon expects.
_PROXY_TYPE = {"socks4": 1, "socks5": 2, "http": 3}

#: Telegram's service account. Login codes arrive from here and nowhere else.
SERVICE_NOTIFICATIONS_ID = 777000


class _ServiceChatUnreadable(Exception):
    """The service chat could not be read at all — a dropped exit, a DC reset, no such chat.

    Internal to this module: every public method turns it back into whatever *its* caller can
    act on. It exists because ``[]`` cannot: an empty read and an empty chat are opposite
    facts, and one of this gateway's callers ends a run on the second of them (§241).
    """


#: How long to wait for the message a button press produces (TG-Lion's price list).
CLICK_REPLY_TIMEOUT_S = 45

#: A bot's own deep link: ``https://t.me/TGLionAPI_bot?start=<payload>``. Half of TG-Lion's
#: keyboard is built from these rather than from callbacks, which is why every press shows
#: up in the chat as a plain ``/start`` — Telegram sends the command and hides the payload.
#: Telethon will not follow a URL button, so we read the payload out and send the command
#: ourselves; that is the same message the button would have sent, and it is what finally
#: gets the price list out of TG-Lion.
_DEEP_LINK = re.compile(r"^(?:https?://)?(?:t|telegram)\.me/[\w\d_]+/?\?(?P<query>.+)$", re.I)


def _deep_link_command(url: str) -> str | None:
    """``t.me/bot?start=sell`` → ``/start sell``. ``None`` when it is not a bot deep link."""
    match = _DEEP_LINK.match((url or "").strip())
    if match is None:
        return None
    params = parse_qs(match.group("query"), keep_blank_values=True)
    for key in ("start", "startapp", "startgroup"):
        if key in params:
            payload = (params[key][0] or "").strip()
            return f"/start {payload}".strip()
    return None


def _proxy_tuple(proxy: ProxySpec | None):
    """The exit as Telethon's proxy tuple, by the one rule the probe and the importer use
    (``domain.proxy_kind``).

    **An exit it cannot speak to is refused, never skipped.** This returned ``None`` for an
    unknown kind — ``socks5h``, a typo, a registrator's own numbering — and Telethon takes
    ``proxy=None`` as *no proxy*: a direct dial from the operator's own IP, the one thing every
    exit in this stock exists to prevent (**R5**).
    """
    from ...domain.proxy_kind import clean_host, kind_for

    if proxy is None:
        return None
    host = clean_host(proxy.host)
    kind_str = kind_for(proxy.kind, host, proxy.port)
    kind = _PROXY_TYPE.get(kind_str)
    if kind is None:
        log.warning("telegram.proxy_kind_unknown", kind=proxy.kind)
        raise TelegramError(
            f"the exit {host}:{proxy.port} declares a proxy type this app cannot speak "
            f"({proxy.kind!r}); refusing to dial Telegram directly"
        )
    return (kind, host, proxy.port, proxy.rdns, proxy.username, proxy.password)


def _refuse_no_exit(credential: AccountCredential) -> None:
    """A stock account is never dialled without an exit (review **T2**).

    Telethon reads ``proxy=None`` as *no proxy*: a direct dial from this machine's own IP.
    ``verification.build_credential`` refuses to build such a credential; this is the second
    lock, for any path that builds one by hand.
    """
    if credential.proxy is None:
        raise TelegramError(
            f"{credential.phone} has no exit; refusing to dial Telegram directly from this "
            "machine's own IP"
        )


def _require_proxy_support(proxy: ProxySpec | None) -> None:
    """Fail loud when Telethon cannot honour the proxy.

    Telethon 1.43 silently **ignores** ``proxy=`` when ``python-socks`` is not
    installed — it warns to stderr and dials DIRECT from the operator's own IP.
    That is exactly the R5/B23 failure this whole stock's exits exist to prevent,
    so a configured exit without proxy support is an error, never a direct dial.
    """
    if proxy is None:
        return
    try:
        import python_socks  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise TelegramError(
            "a proxy is configured but python-socks is not installed; "
            "refusing to dial Telegram directly"
        ) from exc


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


#: Language packs Telegram has refused in this process (``CONNECTION_LANG_PACK_INVALID``). One
#: refusal is the answer for every account that would send the same pack, so it is asked once
#: and not again until the app restarts (:func:`_replay_lang_pack`).
_REFUSED_LANG_PACKS: set[str] = set()


def _replay_lang_pack(client, fp: dict) -> str:
    """Send the language pack the account was registered with — the one ``_fingerprint`` cannot.
    Returns the pack that will be sent, ``""`` for none.

    ``lang_pack`` is in ``sidecar.FINGERPRINT_KEYS`` so that *"a re-dial does not look like a
    different machine"*, and it was never sent: Telethon builds ``initConnection`` with
    ``lang_pack=''`` whatever it is given (*"langPacks are for official apps only"*), and its
    constructor takes no such argument. The stock is signed in under ``api_id 6`` — the official
    Android app's — and the registrator's app said ``android`` (273 of the 275 accounts on the
    operator's PC, 2026-11-18). So every dial, from every PC, showed Telegram an official Android
    app with no language pack: the same auth key, a different client from the one that signed it
    in. The value is the file's, sent as written, on every dial; a file that names none sends
    ``''`` as before.

    **A pack Telegram refuses is not sent twice.** The refusal comes at the connect, and
    ``account_session`` then connects once more exactly as every dial did before this existed
    — no pack — and remembers it here, so the cost of being wrong is one connect, once.
    """
    pack = str(fp.get("lang_pack") or "").strip()
    request = getattr(client, "_init_request", None)
    if not pack or pack in _REFUSED_LANG_PACKS:
        return ""
    if request is None or not hasattr(request, "lang_pack"):
        return ""
    request.lang_pack = pack
    return pack


def _dialog_to_meta(dialog) -> DialogMeta:
    """Map one Telethon ``Dialog`` to adapter-neutral classification metadata.

    Uses only the documented Telethon ``Dialog`` surface: ``is_user`` / ``is_group`` /
    ``is_channel``, the entity's ``bot`` flag, and the dialog's own name/date flags. A
    megagroup answers yes to both ``is_group`` and ``is_channel`` — it is a supergroup,
    not a broadcast channel (the same order the snapshot counter already relies on).
    """
    entity = getattr(dialog, "entity", None)
    is_user = bool(getattr(dialog, "is_user", False))
    is_group = bool(getattr(dialog, "is_group", False))
    is_channel = bool(getattr(dialog, "is_channel", False))
    return DialogMeta(
        peer_id=getattr(entity, "id", None),
        is_user=is_user,
        is_bot=is_user and bool(getattr(entity, "bot", False)),
        is_group=is_group and not is_channel,
        is_supergroup=is_group and is_channel,
        is_channel=is_channel and not is_group,
        title=getattr(dialog, "name", "") or "",
        username=getattr(entity, "username", "") or "",
        is_archived=bool(getattr(dialog, "archived", False)),
        is_pinned=bool(getattr(dialog, "pinned", False)),
        last_activity_at=getattr(dialog, "date", None),
        participants=getattr(entity, "participants_count", None),
        verified=bool(getattr(entity, "verified", False)),
        unread_count=getattr(dialog, "unread_count", None),
        details=_dialog_details(
            dialog, entity, is_user=is_user, is_group=is_group, is_channel=is_channel
        ),
    )


def _dialog_details(dialog, entity, *, is_user: bool, is_group: bool, is_channel: bool):
    """The rest of what the same read said, field by field, every one guarded.

    Telegram omits most of these most of the time (a ``User`` has no ``creator``, a
    ``Channel`` no ``phone``, a basic ``Chat`` no ``megagroup``), the fake hands in bare
    objects, and ``getattr`` with a default is the honest reading of all three: absent is
    *not known*, and the default says so. Nothing here is a message.
    """
    raw = getattr(dialog, "dialog", None)  # the wire-level tl.Dialog under Telethon's wrapper
    message = getattr(dialog, "message", None)
    notify = getattr(raw, "notify_settings", None)
    draft = getattr(dialog, "draft", None)
    photo = getattr(entity, "photo", None)

    def flag(name: str) -> bool:
        return bool(getattr(entity, name, False))

    if is_user:
        chat_kind = ""
    elif is_group and not is_channel:
        chat_kind = "basic"
    elif flag("gigagroup"):
        chat_kind = "gigagroup"
    elif flag("forum"):
        chat_kind = "forum"
    elif flag("megagroup") or is_group:
        chat_kind = "supergroup"
    else:
        chat_kind = "broadcast"

    outgoing = getattr(message, "out", None) if message is not None else None
    return DialogDetails(
        first_name=(getattr(entity, "first_name", "") or "") if is_user else "",
        last_name=(getattr(entity, "last_name", "") or "") if is_user else "",
        phone=(getattr(entity, "phone", "") or "") if is_user else "",
        is_contact=is_user and flag("contact"),
        is_mutual_contact=is_user and flag("mutual_contact"),
        is_premium=is_user and flag("premium"),
        is_deleted=is_user and flag("deleted"),
        is_support=is_user and flag("support"),
        last_seen=_last_seen(getattr(entity, "status", None)) if is_user else "",
        scam=flag("scam"),
        fake=flag("fake"),
        restricted=flag("restricted"),
        restriction_reason=_restriction_text(entity) if entity is not None else "",
        has_photo=photo is not None and "Empty" not in type(photo).__name__,
        chat_kind=chat_kind,
        is_creator=not is_user and flag("creator"),
        is_admin=not is_user
        and (flag("creator") or getattr(entity, "admin_rights", None) is not None),
        has_left=not is_user and flag("left"),
        joined_at=_stamp(getattr(entity, "date", None)) if not is_user else None,
        has_linked_chat=not is_user and flag("has_link"),
        protected_content=not is_user and flag("noforwards"),
        slow_mode=not is_user and flag("slowmode_enabled"),
        is_deactivated=not is_user and flag("deactivated"),
        mute_until=_stamp(getattr(notify, "mute_until", None)),
        unread_mentions=_count(getattr(dialog, "unread_mentions_count", None)),
        unread_reactions=_count(getattr(raw, "unread_reactions_count", None)),
        last_message_id=_count(getattr(message, "id", None))
        if message is not None
        else _count(getattr(raw, "top_message", None)),
        last_message_outgoing=bool(outgoing) if isinstance(outgoing, bool) else None,
        has_draft=draft is not None and not getattr(draft, "is_empty", True),
    )


def _last_seen(status) -> str:
    """A person's presence in the port's vocabulary — Telegram's status classes, flattened,
    matched by name so the adapter needs no import to say ``recently``."""
    if status is None:
        return ""
    name = type(status).__name__
    if name == "UserStatusOnline":
        return "online"
    if name == "UserStatusOffline":
        return iso_utc(_stamp(getattr(status, "was_online", None))) or ""
    return {
        "UserStatusRecently": "recently",
        "UserStatusLastWeek": "within_week",
        "UserStatusLastMonth": "within_month",
    }.get(name, "")


def _stamp(value) -> datetime | None:
    return value if isinstance(value, datetime) else None


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


async def _snapshot(client, *, chats: bool = True) -> AccountSnapshot:
    """The face and the chat counts of whatever account ``client`` is signed in as.

    Deliberately total: every step is guarded, and a failure returns whatever was gathered
    so far. It is shared by the inventory account and the operator's own seller account —
    the picture and the counts are the same fact for both, and neither may be turned into a
    failure by a profile photo that will not download.

    ``chats=False`` leaves the chat list unwalked, and says so (``scanned`` is false): the
    caller has the counts coming from a read of its own.
    """
    photo: bytes | None = None
    try:
        buffer = io.BytesIO()
        if await client.download_profile_photo("me", file=buffer) is not None:
            photo = buffer.getvalue() or None
    except Exception as exc:  # pragma: no cover - live network only
        log.info("telegram.photo_unavailable", detail=str(exc)[:120])

    counts = dict.fromkeys(
        ("private", "bots", "groups", "channels", "archived", "unread", "total"), 0
    )
    scanned = False
    if not chats:
        return AccountSnapshot(photo=photo, dialogs={}, scanned=False)
    try:
        async for dialog in client.iter_dialogs(limit=DIALOG_SCAN_LIMIT):
            counts["total"] += 1
            if getattr(dialog, "archived", False):
                counts["archived"] += 1
            if getattr(dialog, "unread_count", 0):
                counts["unread"] += 1
            # Order matters: a megagroup answers yes to both `is_group` and `is_channel`,
            # and it is a group.
            if dialog.is_user:
                counts["bots" if getattr(dialog.entity, "bot", False) else "private"] += 1
            elif dialog.is_group:
                counts["groups"] += 1
            elif dialog.is_channel:
                counts["channels"] += 1
        scanned = True
    except Exception as exc:  # pragma: no cover - live network only
        log.info("telegram.dialogs_unavailable", detail=str(exc)[:120])

    return AccountSnapshot(photo=photo, dialogs=counts, scanned=scanned)


async def _iter_dialog_meta(client, limit: int) -> list[DialogMeta]:
    """Every conversation as adapter-neutral, content-free metadata."""
    metas: list[DialogMeta] = []
    async for dialog in client.iter_dialogs(limit=limit):
        metas.append(_dialog_to_meta(dialog))
    return metas


async def _who_stalled(credential, timeout: int) -> str:
    """Name what actually failed, instead of blaming the exit on no evidence.

    A dial that never completes used to report *"its exit did not answer"*. For three real
    accounts that sentence was simply false: the exit answered in about 350 ms, the MTProto
    DC in the session file accepted a connection through it, and Telegram still never
    finished the handshake. An operator reading that message goes hunting a proxy fault that
    does not exist — which is the exact trap that cost three sessions of this project.

    So ask the exit before accusing it, about the account's own data centre: one that carries
    another says nothing about this one. The probe is one short connection and only runs on a
    path that has already spent the full timeout, so it costs nothing that matters. In a thread
    of its own, because a silent exit takes all of its seconds.
    """
    from ...domain.credential import data_centre
    from ...domain.telegram_hello import FIRST
    from ...services.proxies import NO_TELEGRAM, probe

    if credential.proxy is None:
        return f"Telegram did not answer within {timeout}s (no exit configured; dialled direct)"
    spec = credential.proxy
    from ...domain.sidecar import Proxy as ProxyValue

    verdict = await asyncio.to_thread(
        probe,
        ProxyValue(
            kind=spec.kind,
            host=spec.host,
            port=spec.port,
            rdns=spec.rdns,
            username=spec.username,
            password=spec.password,
        ),
        centre=data_centre(credential.session_path) or FIRST,
    )
    if verdict.ok:
        return (
            f"the exit is fine ({spec.host}:{spec.port} answered in {verdict.ms} ms) — "
            f"Telegram did not finish the sign-in within {timeout}s"
        )
    if verdict.code == NO_TELEGRAM:
        return (
            f"its exit ({spec.host}:{spec.port}) opens a connection, and Telegram did not answer "
            f"through it within {timeout}s"
        )
    return f"its exit did not answer within {timeout}s ({verdict.code})"


#: ``HTTP``, read as the length of a packet. A frame that claims this length is not a frame:
#: the far end is speaking HTTP inside what should be the tunnel to Telegram.
_HTTP_AS_A_LENGTH = int.from_bytes(b"HTTP", "little")

#: What the transport has already taken off the front of a packet when it waits for the body:
#: the length and the sequence number (``telethon.network.connection.tcpfull``). It is why the
#: figure in the log is ``HTTP`` less eight — 1347703872 — and not ``HTTP`` itself.
_FRAME_HEADER = 8

#: The first line of a web server's answer, after the ``HTTP/1.1`` the transport took: a
#: status and, usually, its reason. Printable characters only, and not many of them.
_HTTP_STATUS = re.compile(rb"[ \t]*(\d{3})[ \t]*([ -~]*?)[ \t]*(?:\r?\n|$)")

#: How much of that reason a row repeats. Longer than any real one; short enough that a
#: provider cannot write a paragraph onto an account.
_HTTP_REASON_LENGTH = 48


def _answered_in_http(exc: asyncio.IncompleteReadError) -> bool:
    return (exc.expected or 0) + _FRAME_HEADER == _HTTP_AS_A_LENGTH


def _http_status(rest: bytes) -> str:
    """``502 Bad Gateway`` — the exit's own first line, and nothing after it.

    Only the first line: what follows is the provider's headers and page, and a row is no
    place for a realm or a session name it chose to send back.
    """
    match = _HTTP_STATUS.match(rest or b"")
    if match is None:
        return ""
    code, reason = match.group(1), (match.group(2) or b"")[:_HTTP_REASON_LENGTH].strip()
    return " ".join(part.decode("ascii") for part in (code, reason) if part)


def _why_it_dropped(exc: asyncio.IncompleteReadError, proxy: ProxySpec | None) -> str:
    """A connection that ended before Telegram answered, in words a person can act on.

    The library's own are *"0 bytes read on a total of 8 expected bytes"* and *"199 bytes read
    on a total of 1347703872 expected bytes"*: true, and no use on a row. They are the two
    things an exit did 1,130 times between them on 2026-11-17 (review **T5**):

    * **closed the line as soon as it opened** — nothing came back at all;
    * **answered in HTTP** — a web server's reply where a packet should have been. That is the
      provider speaking, not Telegram, and its first line is its reason, so it is repeated.

    Neither is a fact about the account, and neither says who closed the line: only that it
    was closed on this side of Telegram's answer.
    """
    exit_ = f"its exit ({proxy.host}:{proxy.port})" if proxy is not None else "its exit"
    if _answered_in_http(exc):
        status = _http_status(bytes(exc.partial or b""))
        said = f" (HTTP {status})" if status else ""
        return (
            f"{exit_} answered with a web page{said} instead of carrying the connection to "
            "Telegram — a provider does that when it has no address to give this account, "
            "often none in its country"
        )
    if not exc.partial:
        return (
            f"the connection through {exit_} was closed as soon as it opened, before "
            "Telegram answered"
        )
    return f"the connection through {exit_} ended in the middle of Telegram's answer"


class _TelethonLoggers(dict):
    """Telethon's own loggers by module name — what ``TelegramClient`` hands its connection, for
    the exit check, which builds a connection without a client."""

    def __missing__(self, key: str):
        import logging

        if key.startswith("telethon."):
            key = key.split(".", maxsplit=1)[1]
        return logging.getLogger("telethon").getChild(key)


def _exit_miss(exc: BaseException, dc_id: int, proxy: ProxySpec, timeout_s: float) -> ExitCheck:
    """Why the exit check got no ``res_pq``, as an answer — each shape the dial meets, in words.

    Closed at once, a web page, a reset (``[WinError 64] The specified network name is no longer
    available`` is one), refused, the exit out of reach, a wait that ran out: each is the exit's
    miss. A login the provider's door refused is too (``auth_failed``). Anything else is said as
    it came and not blamed on the exit (``unknown``).
    """
    from python_socks import ProxyConnectionError, ProxyError

    exit_ = f"its exit ({proxy.host}:{proxy.port})"
    if isinstance(exc, asyncio.IncompleteReadError):
        code = "web_page" if _answered_in_http(exc) else "closed"
        return ExitCheck(False, code, _why_it_dropped(exc, proxy), dc_id=dc_id)
    if isinstance(exc, TimeoutError):
        return ExitCheck(
            False,
            "timed_out",
            f"Telegram's data centre {dc_id} did not answer through {exit_} within {timeout_s:g} s",
            dc_id=dc_id,
        )
    if isinstance(exc, ProxyConnectionError):
        return ExitCheck(False, "unreachable", f"{exit_} could not be reached: {exc}", dc_id=dc_id)
    if isinstance(exc, ProxyError):
        said = str(exc)
        if "auth" in said.lower() or "407" in said:
            return ExitCheck(
                False, "auth_failed", f"{exit_} rejected the credentials: {said}", dc_id=dc_id
            )
        return ExitCheck(False, "refused", f"{exit_} refused the connection: {said}", dc_id=dc_id)
    if isinstance(exc, ConnectionRefusedError):
        return ExitCheck(False, "refused", f"{exit_} refused the connection: {exc}", dc_id=dc_id)
    if isinstance(exc, OSError | ConnectionError):
        return ExitCheck(
            False,
            "reset",
            f"the connection through {exit_} broke before Telegram answered: {exc}",
            dc_id=dc_id,
        )
    return ExitCheck(
        False,
        "unknown",
        f"the check through {exit_} could not finish: {type(exc).__name__}: {exc}",
        dc_id=dc_id,
    )


def _restriction_text(user) -> str:
    """Telegram's own words for why an account is limited, flattened to one line."""
    reasons = getattr(user, "restriction_reason", None) or []
    parts = [getattr(r, "text", "") or getattr(r, "reason", "") for r in reasons]
    return "; ".join(p for p in parts if p)


def _as_utc(value) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _authorization(entry) -> Authorization:
    """One row of ``account.getAuthorizations``, reduced to what the Devices screen shows."""
    return Authorization(
        device=str(getattr(entry, "device_model", "") or ""),
        app=str(getattr(entry, "app_name", "") or ""),
        ip=str(getattr(entry, "ip", "") or ""),
        country=str(getattr(entry, "country", "") or ""),
        created_at=_as_utc(getattr(entry, "date_created", None)),
        active_at=_as_utc(getattr(entry, "date_active", None)),
        current=bool(getattr(entry, "current", False)),
    )


class _Deadlined:
    """The two things `_snapshot` asks of a client, each with the account's deadline.

    `_snapshot` is shared with the operator's own accounts and takes a client; this is either
    session's client with a time limit on both calls, and nothing else (review T4, and the setup
    review's S5 for the operator's own).
    """

    def __init__(self, session: TelethonAccountSession | TelethonSellerSession) -> None:
        self._session = session

    async def download_profile_photo(self, *args, **kwargs):
        return await self._session._answer(
            self._session._client.download_profile_photo(*args, **kwargs), "its profile photo"
        )

    def iter_dialogs(self, **kwargs):
        return self._session._each(self._session._client.iter_dialogs(**kwargs), "its chat list")


class TelethonAccountSession:
    """One stock account's own connection, through its own exit.

    **Every call made on it has a deadline** (review **T4**). The client is never awaited
    directly: a request goes through :meth:`_ask`, any other call through :meth:`_answer`,
    and a paged read through :meth:`_each`, which bounds each page. An exit that stops
    carrying the connection after it opened answers nothing and raises nothing, so a bare
    ``await`` here is a task that holds its slot and its account until the app restarts.
    ``tests/test_every_call_after_the_connect_has_a_time_limit.py`` asks each public call of
    this class what it does when nothing answers, and fails for one that is not in its table.
    """

    def __init__(self, client, credential: AccountCredential) -> None:
        self._client = client
        self._credential = credential

    async def _answer(self, awaitable, what: str):
        """Wait for one call on this connection, with the deadline."""
        return await _within(awaitable, self._credential.phone, what)

    async def _ask(self, request):
        """Send one request and wait for its answer, with the deadline."""
        name = type(request).__name__
        return await self._answer(self._client(request), _IN_WORDS.get(name, name))

    async def _each(self, pages, what: str):
        """Read a paged answer item by item, with the deadline on every page."""
        iterator = pages.__aiter__()
        while True:
            try:
                item = await self._answer(iterator.__anext__(), what)
            except StopAsyncIteration:
                return
            yield item

    async def dialogs(self, limit: int = DIALOG_SCAN_LIMIT) -> list[DialogMeta]:
        """Iterate this account's conversations as classification metadata.

        Read-only, and bounded by the same limit the snapshot uses. A live-network failure
        raises — the scan service records it, it does not fabricate a completed scan.
        """
        return [
            _dialog_to_meta(dialog)
            async for dialog in self._each(self._client.iter_dialogs(limit=limit), "its chat list")
        ]

    async def whoami(self) -> VerifyResult:
        # `_ask_who_i_am` only ever calls what it is given with one request, so it is given
        # the bounded way to ask: silence is read as *unreachable*, like every other miss.
        me = await _ask_who_i_am(self._ask)
        if isinstance(me, VerifyResult):
            return me
        identity = Identity(
            user_id=int(me.id),
            first_name=me.first_name or "",
            last_name=me.last_name or "",
            username=me.username or "",
            phone=me.phone or "",
            deleted=bool(getattr(me, "deleted", False)),
            restricted=bool(getattr(me, "restricted", False)),
            restriction_reason=_restriction_text(me),
            scam=bool(getattr(me, "scam", False)),
            fake=bool(getattr(me, "fake", False)),
        )
        # An identity proves the *session* works. It does not prove the *number* does, and
        # the number is what is sold: a buyer types it in, Telegram sends a login code, our
        # session reads it. Telegram returns these flags on this very call, and an account
        # carrying one of them answers the health check perfectly while never delivering that
        # code -- which is how an inventory fills up with numbers that read `sellable` and no
        # buyer can sign in to.
        blocked = identity.unsellable_reason
        if blocked:
            return VerifyResult(VerifyOutcome.BANNED, identity=identity, detail=blocked)
        return VerifyResult(VerifyOutcome.ALIVE, identity=identity)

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
        """The newest login code already sitting in the service chat, if it is fresh.

        A read that fails answers *no code* here, which is what it has always answered and is
        the safe answer for this question: there is no code to hand over. The *other* question
        — did Telegram write anything at all — cannot be answered that way, and
        :meth:`service_chat_state` is where it is asked.
        """
        try:
            seen = await self._service_chat_codes()
        except _ServiceChatUnreadable:
            return None
        for age, code in seen:
            if code is not None and age <= max_age_s:
                return code
        return None

    async def service_chat_state(self) -> ServiceChatState:
        """See :meth:`Gateway.service_chat_state`. Read-only; never consumes anything.

        A failed read comes back as ``unreadable``, not as an empty chat. The two were one
        value, and the caller that decides *the login code never came* on the strength of an
        empty chat was therefore deciding it on a dropped socket (§241, corrected).
        """
        try:
            seen = await self._service_chat_codes()
        except _ServiceChatUnreadable as exc:
            return ServiceChatState(unreadable=True, error=str(exc)[:200])
        if not seen:
            return ServiceChatState()
        codes = [age for age, code in seen if code is not None]
        return ServiceChatState(
            newest_age_s=seen[0][0],
            code_age_s=min(codes) if codes else None,
            messages_seen=len(seen),
        )

    async def _service_chat_codes(self) -> list[tuple[int, str | None]]:
        """``[(age_seconds, code_or_None)]`` for the newest service messages, newest first.

        Ten rather than three. Telegram writes plenty to this chat that is not a login code —
        a terms update or a "new login" notice between the code and now would push the code out
        of a three-message window, and the reader would report "nothing came" while the code sat
        just below the fold.
        """
        import re
        from datetime import UTC, datetime

        pattern = re.compile(r"\b(\d{5,6})\b")
        now = datetime.now(UTC)
        try:
            messages = await self._answer(
                self._client.get_messages(SERVICE_NOTIFICATIONS_ID, limit=10),
                "for its service chat",
            )
        except Exception as exc:  # the chat may not exist yet on a fresh account
            # Raised rather than returned as `[]`: an empty list here is indistinguishable
            # from a chat Telegram has genuinely never written to, and one caller acts on
            # that silence by ending a run. `service_chat_state` turns this into a state.
            log.info("telegram.service_chat_unreadable", detail=str(exc)[:120])
            raise _ServiceChatUnreadable(str(exc)) from exc
        out: list[tuple[int, str | None]] = []
        for message in messages or []:
            stamp = getattr(message, "date", None)
            if stamp is None:
                continue
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
            match = pattern.search(getattr(message, "raw_text", "") or "")
            out.append((int((now - stamp).total_seconds()), match.group(1) if match else None))
        return out

    async def snapshot(self) -> AccountSnapshot:
        """The face and the chat counts, read while the client is already connected.

        This runs inside verification, and verification decides whether a credential is
        sellable — a profile photo that will not download must never be able to turn that
        answer into "unreachable", which is why the shared helper never raises.
        """
        return await _snapshot(_Deadlined(self))

    async def sessions(self) -> list[Authorization]:
        """Every device signed in to this account, as Telegram lists them, ours marked."""
        from telethon.tl import functions

        result = await self._ask(functions.account.GetAuthorizationsRequest())
        return [_authorization(entry) for entry in result.authorizations]

    async def authorizations(self) -> list[str]:
        """Other live sessions. TG GET refuses to pay while one exists (**B7b**)."""
        return [entry.label for entry in await self.sessions() if not entry.current]

    async def end_other_sessions(self) -> int:
        """Terminate every other device's session (``auth.resetAuthorizations``).

        Telegram lets a session do this only once it has been signed in for a day —
        ``FRESH_RESET_AUTHORISATION_FORBIDDEN`` otherwise — which is the very rule behind a
        buyer's *"Please wait 24 hours"*. The refusal is raised as :class:`SessionTooYoung`
        with the moment it stops applying, so the caller can park the account until then
        rather than hand it over shared.
        """
        from telethon import errors
        from telethon.tl import functions

        before = await self.sessions()
        others = [entry for entry in before if not entry.current]
        if not others:
            return 0
        try:
            await self._ask(functions.auth.ResetAuthorizationsRequest())
        except errors.FreshResetAuthorisationForbiddenError as exc:
            mine = next((entry for entry in before if entry.current), None)
            until = (
                mine.created_at + timedelta(hours=24)
                if mine is not None and mine.created_at is not None
                else None
            )
            raise SessionTooYoung(
                f"{self._credential.phone}: Telegram only lets a session end the others once "
                "it has been signed in for 24 hours",
                until=until,
            ) from exc
        return len(others)

    async def has_cloud_password(self) -> bool | None:
        from telethon.tl import functions

        result = await self._ask(functions.account.GetPasswordRequest())
        return bool(getattr(result, "has_password", False))

    async def reset_cloud_password(self) -> PasswordReset:
        from telethon.tl import functions, types

        result = await self._ask(functions.account.ResetPasswordRequest())
        if isinstance(result, types.account.ResetPasswordOk):
            return PasswordReset("ok")
        if isinstance(result, types.account.ResetPasswordRequestedWait):
            return PasswordReset("wait", until=_as_utc(result.until_date))
        if isinstance(result, types.account.ResetPasswordFailedWait):
            return PasswordReset("retry", until=_as_utc(result.retry_date))
        raise TelegramError(f"{self._credential.phone}: unexpected reset answer {result!r}")

    async def cancel_cloud_password_reset(self) -> None:
        from telethon.tl import functions

        await self._ask(functions.account.DeclinePasswordResetRequest())

    async def remove_cloud_password(self, current: str) -> PasswordRemoval:
        """Remove a standing cloud password immediately with ``current``.

        Uses ``self._ask`` on both RPCs so review T4's per-call deadline and flood-wait handling
        apply — unlike ``TelegramClient.edit_2fa`` which calls raw ``self(...)`` with no deadline.
        """
        import os

        from telethon import errors
        from telethon import password as pwd_mod
        from telethon.tl import functions, types

        pwd = await self._ask(functions.account.GetPasswordRequest())
        if not getattr(pwd, "has_password", False):
            return PasswordRemoval("none")
        if getattr(pwd, "new_algo", None) is not None and hasattr(pwd.new_algo, "salt1"):
            pwd.new_algo.salt1 += os.urandom(32)
        check = pwd_mod.compute_check(pwd, current)
        try:
            await self._ask(
                functions.account.UpdatePasswordSettingsRequest(
                    password=check,
                    new_settings=types.account.PasswordInputSettings(
                        new_algo=pwd.new_algo,
                        new_password_hash=b"",
                        hint="",
                        email=None,
                        new_secure_settings=None,
                    ),
                )
            )
        except errors.PasswordHashInvalidError:
            return PasswordRemoval("wrong_password")
        except (errors.SessionTooFreshError, errors.PasswordTooFreshError) as exc:
            seconds = int(getattr(exc, "seconds", None) or 86400)
            return PasswordRemoval("retry", until=datetime.now(UTC) + timedelta(seconds=seconds))
        return PasswordRemoval("ok")

    async def scrub(self) -> ScrubReport:
        """*Clear all data*: everything a fresh signup does not have, and nothing else.

        Eight steps, each guarded on its own. These are a dozen unrelated calls across
        several Telethon layers and one of them being unavailable in this build — or refused
        for this account — must not abandon the other eleven half way, so what ran is
        reported and what did not is named.

        Two things are kept on purpose. **The first name**, because Telegram refuses an empty
        one and silently renaming the operator's stock is not what this says it does. **The
        cloud password**, because removing one needs the password (**R2**) and this pass is
        never the place to guess at it.

        The authorisation reset goes **last**, for the reason it is last in
        ``end_other_sessions``: Telegram treats it as a security event and refuses it from a
        session under a day old. That refusal is reported with its date and is not a failure
        of the clear.

        Nothing here calls ``log_out``. The last thing it does is ask Telegram whether the
        account is still authorised, so a step that revoked us by accident is reported rather
        than discovered by a buyer days later.

        **A call that is not answered ends the pass** (review T4), by raising
        :class:`CallTimedOut`. That is the one failure the steps do not guard on their own:
        a refusal is about the step, and silence is about the connection.
        """
        from telethon import errors
        from telethon.tl import functions, types

        report = ScrubReport()

        async def step(name: str, run) -> None:
            try:
                await run()
                report.steps.append(ScrubStep(name, True))
            except TimeoutError:
                # Silence is not a step that was refused: it is the connection, and every
                # step after it would wait out the same deadline to learn the same thing.
                # The pass ends here and says so, and the caller records nothing as cleared —
                # a report full of steps that *could not be done* is written on the row as a
                # clear, and its last line reads *no longer signed in* (review T4).
                raise
            except Exception as exc:
                report.steps.append(ScrubStep(name, False, f"{type(exc).__name__}: {exc}"[:200]))

        async def photos() -> None:
            got = await self._ask(
                functions.photos.GetUserPhotosRequest(user_id="me", offset=0, max_id=0, limit=100)
            )
            shots = list(getattr(got, "photos", []) or [])
            if not shots:
                return
            await self._ask(
                functions.photos.DeletePhotosRequest(
                    id=[
                        types.InputPhoto(
                            id=shot.id,
                            access_hash=shot.access_hash,
                            file_reference=shot.file_reference,
                        )
                        for shot in shots
                    ]
                )
            )
            report.photos_deleted = len(shots)

        async def profile() -> None:
            await self._ask(functions.account.UpdateProfileRequest(last_name="", about=""))

        async def username() -> None:
            # Look first, the way `photos()` above does. `UpdateUsernameRequest(username="")`
            # on an account that has no username raises `UsernameNotModifiedError` — Telegram
            # saying nothing changed — and most registrator stock has none, so the first real
            # *Clear all data* (2026-09-10) filed itself as *incomplete* over the one step of
            # the pass whose result the operator cannot check by eye. Nothing to clear is the
            # step having nothing to do, not the step failing.
            me = await self._answer(self._client.get_me(), "who it is")
            if not (getattr(me, "username", None) or ""):
                return
            try:
                await self._ask(functions.account.UpdateUsernameRequest(username=""))
            except errors.UsernameNotModifiedError:
                # Gone between the look and the call, or a shape `get_me` reports and the
                # request will not touch. Either way the account ends with no username, which
                # is what this step promises.
                return

        async def contacts() -> None:
            got = await self._ask(functions.contacts.GetContactsRequest(hash=0))
            users = list(getattr(got, "users", []) or [])
            if users:
                await self._ask(
                    functions.contacts.DeleteContactsRequest(id=[user.id for user in users])
                )
                report.contacts_removed = len(users)
            # The other half: the record Telegram keeps of who imported *this* number.
            await self._ask(functions.contacts.ResetSavedRequest())

        async def drafts() -> None:
            await self._ask(functions.messages.ClearAllDraftsRequest())

        async def conversations() -> None:
            # Groups and channels are left; private histories are deleted on our side only.
            # `revoke=True` would delete the other party's copy too, which is well past
            # "make this look new" and cannot be undone for someone else.
            chats = self._each(self._client.iter_dialogs(limit=None), "its chat list")
            async for dialog in chats:
                try:
                    if dialog.is_channel or dialog.is_group:
                        await self._answer(self._client.delete_dialog(dialog), "leaving a chat")
                        report.chats_left += 1
                    else:
                        await self._answer(
                            self._client.delete_dialog(dialog, revoke=False), "clearing a chat"
                        )
                        report.chats_cleared += 1
                except TimeoutError:
                    # One chat that will not go is skipped. One that is *not answered* is
                    # the connection: 950 chats at a deadline apiece is twelve hours.
                    raise
                except Exception:
                    continue

        async def blocked() -> None:
            got = await self._ask(functions.contacts.GetBlockedRequest(offset=0, limit=100))
            for user in list(getattr(got, "users", []) or []):
                try:
                    await self._ask(functions.contacts.UnblockRequest(id=user.id))
                    report.unblocked += 1
                except TimeoutError:
                    raise  # the connection, not this one user — as above
                except Exception:
                    continue

        await step("photos", photos)
        await step("bio and last name", profile)
        await step("username", username)
        await step("contacts", contacts)
        await step("drafts", drafts)
        await step("conversations", conversations)
        await step("block list", blocked)

        # Last, and its refusal is not a failure of the clear.
        try:
            report.sessions_ended = await self.end_other_sessions()
            report.steps.append(ScrubStep("other devices", True))
        except SessionTooYoung as exc:
            report.sessions_too_young_until = exc.until
            report.steps.append(
                ScrubStep("other devices", True, "Telegram refuses this within a day of signup")
            )
        except TimeoutError:
            raise  # the connection — see `step` above
        except Exception as exc:
            report.steps.append(
                ScrubStep("other devices", False, f"{type(exc).__name__}: {exc}"[:200])
            )

        # Bounded like every call above, and a silence here raises like every one above: the
        # report's last line is the promise of the whole pass, and *not answered* is neither
        # of the two things it can say.
        try:
            report.still_signed_in = await self._answer(
                self._client.is_user_authorized(), "whether it is still signed in"
            )
        except errors.AuthKeyUnregisteredError:
            report.still_signed_in = False
        return report

    async def log_out(self) -> None:
        if safety.active(self._credential.phone):
            raise SafeModeError(
                "Safe mode is on: refusing to sign an account out. A manual sign-out "
                "opens a short release window around the operation; none is open for "
                "this account right now."
            )
        # Invalidate the authorization on Telegram servers (giving the buyer sole access)
        # while PERMANENTLY PRESERVING the local .session file on disk (do NOT call self.session.delete()).
        #
        # **A sign-out that did not happen must raise.** `settlement` is the one caller, and a
        # raise is how it learns to roll the archive back and leave the offer needing attention;
        # returning normally writes the sale as signed out and the account as sold. Catching
        # everything here did that for a timeout or a dropped connection — our session still
        # live on an account the buyer now owns. Only a 401 is success: Telegram saying the
        # key is already not signed in, which is what a sign-out is for.
        from telethon import errors, functions

        # **With a deadline, and a sign-out that was not answered raises like any other that
        # did not happen** (review T4). It may have reached Telegram all the same; settling
        # the offer again asks once more, and a key that is already gone answers 401 — which
        # is the success below.
        try:
            await self._ask(functions.auth.LogOutRequest())
        except errors.UnauthorizedError as exc:
            log.info("telethon.logout_already_gone", phone=self._credential.phone, error=str(exc))
        finally:
            if hasattr(self._client, "_mb_entity_cache"):
                self._client._mb_entity_cache.set_self_user(None, None, None)
            self._client._authorized = False
            await _close_quietly(self._client)

    async def close(self) -> None:
        # Disconnect must never raise upward: a failure here would mask the verdict. Nor may
        # it wait for ever: it is in every caller's `finally`.
        await _close_quietly(self._client)


def _telegrams_waits() -> tuple[type[BaseException], ...]:
    """Telegram's answers that name a wait, as Telethon raises them on a call. Each carries its
    seconds: the general flood wait, a group's slow mode, and the one a non-premium account
    meets."""
    from telethon import errors

    return (errors.FloodWaitError, errors.SlowModeWaitError, errors.FloodPremiumWaitError)


#: Why a call on one of the operator's own accounts may have gone unanswered. It dials Telegram
#: directly, with no exit in between, and the library redials by itself when the line drops.
_DIRECT = "— the account's connection may have dropped"


class TelethonSellerSession:
    """One of the operator's own connected accounts, open.

    **A wait Telegram names on a call is the gateway's** :class:`FloodWait` (the setup review's
    S6). The client is built with ``flood_sleep_threshold=0`` so that a wait is raised rather
    than slept through, and only the connect turned it into the gateway's own error. On a call
    it came out as Telethon's ``FloodWaitError``, which nothing past this module may name: the
    worker read it as an ordinary failure and tried again after two seconds and four, three
    attempts spent inside a wait that is routinely minutes long. :meth:`_answer` carries the
    seconds on, so the worker defers the task past them and the account is written down as
    waiting.

    **Every read has a deadline** (the setup review's S5), as every call on a stock account's
    connection has had since review T4: who it is, its photo, each page of its chat list, a
    chat's messages, a name looked up, a buyer's app opened. A read cut off changes nothing at
    the buyer's end. **A send and a button press have none**: what they leave there is not known
    when a deadline passes, and a sale decides whether a number reached the buyer from what it
    sent. The two passes that send are bounded as a whole instead (``worker.CEILING_SECONDS``).
    ``tests/test_every_call_after_the_connect_has_a_time_limit.py`` asks each public call of
    this class what it does when nothing answers, and fails for one that is not in its table.
    """

    def __init__(self, client, phone: str = "") -> None:
        self._client = client
        # Only ever said, in an error that goes onto a row, into the log and onto the screen: the
        # operator's own number is shown there as everywhere else, with its middle left out.
        self._phone = mask(phone) if phone else "this account"

    async def _answer(
        self, awaitable, what: str, *, deadline: bool = True, seconds: float | None = None
    ):
        """Wait for one call on this session: within its deadline unless it is a send or a
        press, and with Telegram's wait as the gateway's."""
        try:
            if not deadline:
                return await awaitable
            return await _within(awaitable, self._phone, what, seconds=seconds, after=_DIRECT)
        except _telegrams_waits() as exc:
            seconds_asked = max(1, int(getattr(exc, "seconds", 0) or 0))
            raise FloodWait(
                f"Telegram is asking us to wait {seconds_asked}s before using this account again.",
                retry_after_s=seconds_asked,
            ) from exc

    async def _ask(self, request):
        """*Who am I?*, within the deadline. Telegram's refusals, a wait among them, are left
        as they came: :func:`_ask_who_i_am` reads each into a verdict."""
        return await _within(self._client(request), self._phone, "who it is", after=_DIRECT)

    async def _each(self, pages, what: str):
        """Read a paged answer item by item, with the deadline on every page."""
        iterator = pages.__aiter__()
        while True:
            try:
                item = await self._answer(iterator.__anext__(), what)
            except StopAsyncIteration:
                return
            yield item

    async def approve_login(self, token: bytes) -> None:
        """Approve another device's QR sign-in to this account (D259): the request a phone
        makes when it scans *Link Desktop Device*. Within the deadline; Telegram's refusal of
        the token (expired, invalid, already used) is said in words."""
        from telethon import errors, functions

        try:
            await self._answer(
                self._client(functions.auth.AcceptLoginTokenRequest(token=token)),
                "the sign-in approval",
            )
        except errors.AuthTokenAlreadyAcceptedError:
            raise TelegramError("That sign-in was already approved.") from None
        except errors.AuthTokenExpiredError as exc:
            raise TelegramError("That sign-in expired before it was approved.") from exc
        except (
            errors.AuthTokenInvalidError,
            errors.AuthTokenInvalid2Error,
            errors.AuthTokenInvalidxError,
            errors.AuthTokenExceptionError,
        ) as exc:
            raise TelegramError("Telegram did not accept that sign-in to approve.") from exc

    async def whoami(self) -> VerifyResult:
        """Is this account still signed in, and as whom — the 15-minute health check.

        Read the same way as an inventory account's (todo.md §2d): a flood wait or a server
        error here used to read as *signed out*, and the account was then reported as needing to
        be connected again when nothing about it had changed. Silence is *unreachable* too."""
        me = await _ask_who_i_am(self._ask)
        if isinstance(me, VerifyResult):
            return me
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

    async def snapshot(self, *, chats: bool = True) -> AccountSnapshot:
        """The photo and the chat counts, or the photo alone. Read-only, and never raises."""
        return await _snapshot(_Deadlined(self), chats=chats)

    async def dialogs(self, limit: int = DIALOG_SCAN_LIMIT) -> list[DialogMeta]:
        """This account's conversations as metadata — the conversation scan's input."""
        return [
            _dialog_to_meta(dialog)
            async for dialog in self._each(self._client.iter_dialogs(limit=limit), "its chat list")
        ]

    async def read(
        self,
        peer_id: int,
        kind: str,
        *,
        limit: int = 50,
        before_id: int | None = None,
        query: str = "",
        handle: str = "",
    ) -> list[ChatMessage]:
        from telethon import errors

        peer = PinnedPeer(peer_id=peer_id, handle=handle, kind=kind)
        try:
            # One request. getHistory / search return the senders alongside the messages,
            # so `sender` below resolves from the response — no per-message round trip.
            raw = await self._fetch(
                peer, limit=limit, offset_id=before_id or 0, search=query or None
            )
        except (errors.ChannelPrivateError, errors.ChatForbiddenError) as exc:
            raise TelegramError("This account no longer has access to that chat.") from exc
        return [_to_chat_message(m) for m in raw]

    async def send(self, peer: PinnedPeer, text: str) -> Message:
        sent = await self._answer(
            self._client.send_message(peer.peer_id, text), "the message", deadline=False
        )
        return _to_message(sent, peer.peer_id, outgoing=True)

    async def send_chat_message(
        self,
        peer_id: int,
        kind: str,
        *,
        text: str = "",
        file_bytes: bytes | None = None,
        file_name: str | None = None,
        handle: str = "",
        reply_to: int | None = None,
    ) -> ChatMessage:
        import io

        peer = PinnedPeer(peer_id=peer_id, handle=handle, kind=kind)
        entity = await self._resolved(peer)
        if entity is None:
            entity = (await self._by_handle(peer)) or peer.peer_id
        if file_bytes:
            file_obj = io.BytesIO(file_bytes)
            file_obj.name = file_name or "attachment"
            sent = await self._answer(
                self._client.send_file(
                    entity,
                    file_obj,
                    caption=text or None,
                    reply_to=reply_to,
                ),
                "the file",
                deadline=False,
            )
        else:
            sent = await self._answer(
                self._client.send_message(
                    entity,
                    text,
                    reply_to=reply_to,
                ),
                "the message",
                deadline=False,
            )
        return _to_chat_message(sent)

    async def _resolved(self, peer: PinnedPeer):
        """What Telethon should be asked for, given what the caller actually knows.

        A bare integer is not enough. Telethon maps one to ``PeerUser``, so reading a price
        *channel* by its unmarked id asks Telegram for a user that does not exist, and the
        session's entity cache can only rescue it if some earlier call cached that id by
        accident.
        """
        return _peer_for(peer.kind, peer.peer_id) if peer.kind else peer.peer_id

    async def _prime_entity_cache(self) -> None:
        """Make this session's entity cache remember what it can already reach. Never raises."""
        with contextlib.suppress(Exception):
            await self._answer(
                self._client.get_dialogs(limit=DIALOG_SCAN_LIMIT),
                "its chat list",
                seconds=_pages(DIALOG_SCAN_LIMIT) * call_deadline_s(),
            )

    async def _by_handle(self, peer: PinnedPeer):
        """Find a peer by its public name, and refuse it if it is not the peer we pinned.

        This is the path for a **public channel the account has not joined** — which is the
        ordinary case for a price channel: the operator follows *TG-Liои Abouт новости* and not
        *TG-Liои We buy frом you*, so nothing ever cached the latter and priming the dialog list
        could not either. Telegram will hand over a public channel by name to anyone.

        The name is a way to *find* it and never a way to *identify* it. A handle is
        re-registerable and this system hands login codes to whatever answers (**D9**, **B13**,
        **N1**), so the resolved id must equal the pinned one — and when it does not, that is a
        hijack to report, not a pin to update.
        """
        if not peer.handle:
            return None
        entity = await self._answer(
            self._client.get_entity(
                peer.handle if peer.handle.startswith("@") else f"@{peer.handle}"
            ),
            "the look-up of a name",
        )
        found = int(getattr(entity, "id", 0) or 0)
        if found != int(peer.peer_id):
            raise TelegramError(
                f"@{peer.handle.lstrip('@')} now resolves to {found}, not the pinned "
                f"{peer.peer_id}. Refusing to read it — re-pin it deliberately if this is right."
            )
        return entity

    async def _fetch(self, peer: PinnedPeer, **kwargs):
        """``get_messages`` with the two recoveries a bare peer id needs. One place, both paths.

        Telethon cannot read a peer it has no ``access_hash`` for, and an id alone carries
        none. Two different situations produce that, and they need different answers:

        * the account **has** the chat but this session never cached it — priming the dialog
          list fixes it, and costs one call;
        * the account has **never joined** it, which is the ordinary case for a public price
          channel — no amount of priming helps, and only the public `@name` will do.

        Both were missing. `history()` did not even pass the kind, so a channel was asked for
        as a user (*"Could not find the input entity for PeerUser(…)"* on the Prices page), and
        `read()` had the kind but answered a cache miss with *"Rescan, then retry"* — advice
        that cannot work for a chat that is already in the scan.
        """
        from telethon import errors

        target = _peer_for(peer.kind, peer.peer_id) if peer.kind else peer.peer_id
        # A read of a thousand messages is ten requests: a page's deadline for each hundred.
        seconds = _pages(kwargs.get("limit")) * call_deadline_s()

        async def messages(of):
            return await self._answer(
                self._client.get_messages(of, **kwargs), "for the chat's messages", seconds=seconds
            )

        try:
            return await messages(target)
        except (errors.PeerIdInvalidError, ValueError):
            log.info("telegram.entity_cache_miss", peer=peer.peer_id, kind=peer.kind or "unknown")
            await self._prime_entity_cache()
            try:
                return await messages(target)
            except (errors.PeerIdInvalidError, ValueError) as second:
                entity = await self._by_handle(peer)
                if entity is None:
                    raise TelegramError(
                        f"This account cannot reach chat {peer.peer_id}: it is not in its "
                        "dialogs and no public @name is recorded for it. Re-scan this "
                        "account's chats, or attach the channel from an account that follows it."
                    ) from second
                log.info("telegram.resolved_by_handle", peer=peer.peer_id, handle=peer.handle)
                return await messages(entity)

    async def history(
        self,
        peer: PinnedPeer,
        limit: int = 100,
        since: datetime | None = None,
        after_id: int | None = None,
    ) -> list[Message]:
        # `min_id` is Telegram's own cursor: the server returns only what is newer than it, so
        # a top-up that has everything on record costs one request that comes back empty.
        from telethon import errors

        kwargs: dict = {"limit": limit}
        if after_id:
            kwargs["min_id"] = int(after_id)
        try:
            messages = await self._fetch(peer, **kwargs)
        except (errors.ChannelPrivateError, errors.ChatForbiddenError) as exc:
            # `read()` has always said this in the app's own words; the price path raised
            # Telethon's own class instead, so the one sentence an operator can act on --
            # "this account no longer has access" -- never reached a screen.
            raise TelegramError("This account no longer has access to that chat.") from exc
        out = [_to_message(m, peer.peer_id, outgoing=bool(m.out)) for m in reversed(messages)]
        if since is not None:
            # Bound by time rather than by count: a channel posting sixty times a day is read
            # as the last three days, not the last forty posts. An unstamped message is kept.
            out = [m for m in out if (stamp := _message_time(m)) is None or stamp >= since]
        return out

    async def await_reply(
        self, peer: PinnedPeer, after_id: int, timeout_s: int, *, quiet_s: float | None = None
    ) -> list[Message]:
        """Wait for what the buyer says next — including when it says it by editing.

        A bot's answer does not always arrive as a new message. TG GET posts **"🔄
        Processing, please wait..."** the instant a number lands and then *edits that same
        message* into the answer — "The code sent to number +351964263327". Listening for
        `NewMessage` alone hears only the placeholder, and the acknowledgement the whole
        sale turns on never arrives: watched live on 2026-09-01, one bubble at 08:35, two
        different texts.

        So edits count as replies. The caller sees a second `Message` carrying the same id
        and the new text, which is exactly what happened from its point of view: the buyer
        said something.

        **Only edits of bubbles from this wait on** (2026-11-18). The listener heard every edit
        the bot made, of any bubble, and the bot edits old ones: TG GET turns the receipt of
        the number *before* this one into its spam refusal a minute after the fact (**D62**).
        That edit landed inside this number's wait, ended it, and — naming no number of its
        own, or read as the last line — could decide this number's filing. ``after_id`` is the
        message the wait answers (the number, the command); a bubble older than it belongs to
        an earlier exchange, which is the bound the history fallback below has always kept.
        Edits of this offer's own bubbles — TG GET's *Processing* placeholder turned into the
        code request — are newer than it, and are heard as before.
        """
        from telethon import events

        collected: list[Message] = []
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()

        async def on_message(event) -> None:
            message = _to_message(event.message, peer.peer_id)
            if after_id and message.id < after_id:
                return
            collected.append(message)
            if not future.done():
                future.set_result(None)

        handlers = (
            (on_message, events.NewMessage(from_users=peer.peer_id)),
            (on_message, events.MessageEdited(from_users=peer.peer_id)),
        )
        for handler, event_type in handlers:
            self._client.add_event_handler(handler, event_type)
        loop = asyncio.get_running_loop()
        try:
            await asyncio.wait_for(future, timeout=timeout_s)
        except TimeoutError:
            pass
        else:
            if quiet_s is not None:
                # The first message landed; a price list may still have more coming. Keep
                # listening until the bot has gone quiet for `quiet_s`, bounded by the overall
                # timeout, so the whole list is collected rather than just its opening message
                # (review P1). The sale path leaves `quiet_s` None and never reaches here.
                deadline = loop.time() + timeout_s
                while collected and loop.time() < deadline:
                    seen = len(collected)
                    await asyncio.sleep(min(quiet_s, max(0.0, deadline - loop.time())))
                    if len(collected) == seen:
                        break
        finally:
            for handler, event_type in handlers:
                self._client.remove_event_handler(handler, event_type)

        if not collected:
            # `>= after_id` is deliberate, not an off-by-one. An edit leaves the id where it
            # was, so a message already seen once can still be carrying words we have not
            # read. The caller drops what it has genuinely already read, by id *and* text.
            collected = [
                m for m in await self.history(peer, limit=20) if m.id >= after_id and not m.outgoing
            ]
        return collected

    async def click(self, peer: PinnedPeer, message_id: int, button_label: str) -> Message | None:
        """Press an inline button and return the bot's next message.

        TG-Lion's ``/list`` reply carries a *Sell | Buy* inline keyboard; the actual price
        list only arrives after the button is pressed.

        Two kinds of button reach here and they behave nothing alike. A **callback** button
        is pressed over the wire and the bot replies with a new message. A **deep-link**
        button is a URL — ``t.me/TGLionAPI_bot?start=…`` — that Telethon will not follow: it
        just hands the URL back. TG-Lion's *Sell* is the second kind, so we turn the link
        into the ``/start <payload>`` the button would have sent and send that instead.
        Without this the press silently did nothing and the sync read the menu as the list.
        """
        from telethon import events

        target = await self._answer(
            self._client.get_messages(peer.peer_id, ids=message_id), "for the chat's messages"
        )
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
                pressed = await self._answer(
                    target.click(text=button_label), "the button", deadline=False
                )
            except FloodWait:
                # Telegram's wait is the caller's to honour, not a press that came to nothing.
                raise
            except Exception as exc:  # pragma: no cover - live network only
                log.warning("telegram.button_click_failed", detail=str(exc)[:160])
                return None
            # Telethon returns a plain string for a URL button: the link, unfollowed. Send
            # the command it encodes, and from here on it is an ordinary reply to wait for.
            if isinstance(pressed, str):
                command = _deep_link_command(pressed)
                log.info(
                    "telegram.button_is_deep_link",
                    label=button_label,
                    resolved=command or "not a bot deep link",
                )
                if command is None:
                    return None
                pressed = await self._answer(
                    self._client.send_message(peer.peer_id, command), "the message", deadline=False
                )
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

    async def mini_app_init_data(self, peer: PinnedPeer) -> str:
        """Ask Telegram to open a buyer's mini app, and return the signed blob it hands back.

        This is the whole reason driving a mini-app buyer needs no browser (TECHNOLOGY §2):
        `requestWebView` returns a URL whose fragment carries `tgWebAppData` — Telegram's own
        signature over this account's identity — and from there the buyer's backend is
        ordinary HTTP.

        **The return value is a bearer credential** (**T10**). It is passed straight to the
        mini-app port and never stored, logged or put in an error message. It is also
        short-lived, which is why it is minted per pass rather than cached: the blob observed
        on 2026-09-09 was refused when it was reused minutes later.

        Nothing is sent to the buyer by this call. Telegram mints the URL; the bot learns
        nothing until its own backend is called.
        """
        from telethon import errors
        from telethon.tl import functions

        entity = await self._answer(self._client.get_entity(peer.peer_id), "the look-up of a name")
        try:
            result = await self._answer(
                self._client(
                    functions.messages.RequestMainWebViewRequest(
                        peer=entity, bot=entity, platform="web"
                    )
                ),
                "for the buyer's app",
            )
        except (errors.RPCError, TypeError, ValueError) as exc:
            # Not every bot publishes a *main* mini app; some only hang one off the menu
            # button. Both answer with the same `WebViewResultUrl`, so the fallback is one
            # request rather than a second code path.
            log.info("telegram.main_webview_declined", peer=peer.peer_id, detail=str(exc)[:120])
            try:
                result = await self._answer(
                    self._client(
                        functions.messages.RequestWebViewRequest(
                            peer=entity, bot=entity, platform="web", from_bot_menu=True
                        )
                    ),
                    "for the buyer's app",
                )
            except errors.RPCError as inner:
                raise TelegramError(
                    f"{peer.handle or peer.peer_id} would not open its app: {inner}"
                ) from inner

        init_data = _init_data_from(getattr(result, "url", "") or "")
        if not init_data:
            raise TelegramError(
                "Telegram opened the buyer's app but returned no sign-in blob for it."
            )
        return init_data

    async def resolve(self, handle: str) -> PinnedPeer:
        entity = await self._answer(self._client.get_entity(handle), "the look-up of a name")
        return PinnedPeer(peer_id=int(entity.id), handle=handle)

    async def close(self) -> None:
        await _close_quietly(self._client)


def _init_data_from(url: str) -> str:
    """Lift `tgWebAppData` out of a web-app URL's fragment.

    The launch parameters ride in the **fragment**, not the query — which is what keeps them
    out of server logs and out of a `Referer`, and is why this reads `url.split("#", 1)`
    rather than `urlsplit().query`. `parse_qs` decodes once, which is the form the buyer's
    `/auth` call expects: it is posted verbatim, and re-encoding it invalidates the signature.
    """
    if "#" not in url:
        return ""
    fragment = url.split("#", 1)[1]
    values = parse_qs(fragment, keep_blank_values=True)
    return (values.get("tgWebAppData") or [""])[0]


def _message_time(message: Message) -> datetime | None:
    """Parse a message's ISO-ish timestamp, tolerating the ``str(date)`` the adapter stores."""
    if not message.at:
        return None
    try:
        return datetime.fromisoformat(message.at.replace("Z", "+00:00"))
    except ValueError:
        return None


_SELLER_FINGERPRINT: dict[str, str] = {
    "device": "Desktop",
    "sdk": "Windows 10",
    "app_version": "5.10.3 x64",
    "lang_code": "en",
    "system_lang_code": "en-US",
}

_NEXT_CODE_TYPE_MAP: dict[str, str] = {
    "CodeTypeSms": "sms",
    "CodeTypeCall": "call",
    "CodeTypeFlashCall": "flash_call",
    "CodeTypeMissedCall": "missed_call",
    "CodeTypeFragmentSms": "fragment",
}


def _describe_sent_code(sent) -> LoginStep:
    """Translate Telegram's ``auth.SentCode`` into honest UI delivery metadata (D206).

    Matches on TL class names so callers outside this module never depend on Telethon types.
    """
    if type(sent).__name__ == "SentCodeSuccess":
        return LoginStep(LoginOutcome.SIGNED_IN)

    code_type = getattr(sent, "type", None)
    kind_name = type(code_type).__name__ if code_type is not None else ""
    next_type = getattr(sent, "next_type", None)
    next_name = type(next_type).__name__ if next_type is not None else ""
    timeout = getattr(sent, "timeout", None)
    resend_after_s = int(timeout) if timeout is not None else None
    next_code_via = _NEXT_CODE_TYPE_MAP.get(next_name)
    length_raw = getattr(code_type, "length", None) if code_type is not None else None

    if kind_name == "SentCodeTypeApp":
        code_via = "app"
        code_length = int(length_raw) if length_raw is not None else 5
        detail = "Sent inside your signed-in Telegram app (look for the Telegram service chat)."
    elif kind_name == "SentCodeTypeSms":
        code_via = "sms"
        code_length = int(length_raw) if length_raw is not None else 5
        detail = "Sent by SMS to your phone number."
    elif kind_name == "SentCodeTypeCall":
        code_via = "call"
        code_length = int(length_raw) if length_raw is not None else 5
        detail = "Telegram is placing an automated voice call to read your code."
    elif kind_name == "SentCodeTypeFlashCall":
        code_via = "flash_call"
        code_length = None
        pattern = getattr(code_type, "pattern", "") or ""
        detail = (
            f"Telegram placed a verification call matching {pattern}."
            if pattern
            else "Telegram placed an automated verification call."
        )
    elif kind_name == "SentCodeTypeMissedCall":
        code_via = "missed_call"
        code_length = int(length_raw) if length_raw is not None else 5
        prefix = getattr(code_type, "prefix", "") or ""
        detail = (
            f"Enter the last {code_length} digits of the missed call starting with {prefix}."
            if prefix
            else f"Enter the last {code_length} digits of the missed call from Telegram."
        )
    elif kind_name == "SentCodeTypeEmailCode":
        code_via = "email"
        code_length = int(length_raw) if length_raw is not None else 6
        email_pattern = getattr(code_type, "email_pattern", "") or ""
        detail = (
            f"Sent to your Telegram login email ({email_pattern})."
            if email_pattern
            else "Sent to your Telegram login email."
        )
    elif kind_name == "SentCodeTypeSetUpEmailRequired":
        code_via = "email_setup_required"
        code_length = None
        detail = (
            "Telegram did not send an app/SMS code because this number requires email setup on "
            "an official mobile client. Sign in with the QR code instead."
        )
    elif kind_name == "SentCodeTypeFragmentSms":
        code_via = "fragment"
        code_length = int(length_raw) if length_raw is not None else 5
        detail = "Sent to your Fragment anonymous number inbox."
    elif kind_name == "SentCodeTypeFirebaseSms":
        code_via = "firebase"
        code_length = int(length_raw) if length_raw is not None else 5
        detail = "Sent via Firebase app verification."
    elif kind_name in {"SentCodeTypeSmsWord", "SentCodeTypeSmsPhrase"}:
        code_via = "sms"
        code_length = None
        detail = "Sent by SMS word/phrase to your phone number."
    else:
        code_via = "other"
        code_length = int(length_raw) if length_raw is not None else None
        detail = f"Delivery reported by Telegram ({kind_name or 'unknown'})."

    return LoginStep(
        LoginOutcome.CODE_SENT,
        code_via=code_via,
        code_length=code_length,
        resend_after_s=resend_after_s,
        next_code_via=next_code_via,
        delivery_detail=detail,
    )


class TelethonLoginSession:
    """A sign-in of one of the operator's own accounts, held open across two requests.

    Telegram's exceptions are mapped to :class:`LoginStep` outcomes here, at the edge, so the
    seller service never handles a Telethon error type — the same boundary the account path
    already keeps. Nothing typed into it (the code, the cloud password) is stored by the
    adapter.
    """

    def __init__(self, client, phone: str) -> None:
        self._client = client
        self._phone = phone
        self._phone_code_hash: str | None = None

    async def is_authorized(self) -> bool:
        return bool(await self._client.is_user_authorized())

    async def request_code(self) -> LoginStep:
        from telethon import errors as tg_errors

        try:
            sent = await self._client.send_code_request("+" + self._phone)
        except tg_errors.PhoneNumberInvalidError:
            return LoginStep(
                LoginOutcome.PHONE_INVALID, detail="Telegram does not know that number"
            )
        except tg_errors.FloodWaitError as exc:
            return LoginStep(
                LoginOutcome.FLOOD_WAIT,
                detail=f"Telegram is rate-limiting sign-ins; try again in {exc.seconds}s",
                retry_after_s=int(exc.seconds),
            )
        except Exception as exc:  # pragma: no cover - live network only
            return LoginStep(LoginOutcome.REFUSED, detail=f"Telegram refused to send a code: {exc}")
        self._phone_code_hash = getattr(sent, "phone_code_hash", None)
        return _describe_sent_code(sent)

    async def resend_code(self) -> LoginStep:
        from telethon import errors as tg_errors
        from telethon.tl import functions

        if not self._phone_code_hash:
            return await self.request_code()
        try:
            sent = await self._client(
                functions.auth.ResendCodeRequest(
                    phone_number="+" + self._phone,
                    phone_code_hash=self._phone_code_hash,
                )
            )
        except tg_errors.PhoneCodeExpiredError:
            return LoginStep(
                LoginOutcome.CODE_EXPIRED,
                detail="That code has expired; ask for a fresh sign-in code.",
            )
        except tg_errors.FloodWaitError as exc:
            return LoginStep(
                LoginOutcome.FLOOD_WAIT,
                detail=f"Telegram is rate-limiting resends; try again in {exc.seconds}s",
                retry_after_s=int(exc.seconds),
            )
        except tg_errors.SendCodeUnavailableError:
            return LoginStep(
                LoginOutcome.REFUSED,
                detail="Telegram has no fallback delivery method available right now. Try QR code sign-in.",
            )
        except Exception as exc:  # pragma: no cover - live network only
            return LoginStep(LoginOutcome.REFUSED, detail=f"Telegram refused to resend: {exc}")
        self._phone_code_hash = getattr(sent, "phone_code_hash", self._phone_code_hash)
        return _describe_sent_code(sent)

    async def submit_code(self, code: str) -> LoginStep:
        from telethon import errors as tg_errors
        from telethon.tl import functions

        try:
            await self._client.sign_in(
                phone="+" + self._phone, code=code, phone_code_hash=self._phone_code_hash
            )
        except tg_errors.SessionPasswordNeededError:
            hint = ""
            with contextlib.suppress(Exception):
                hint = (await self._client(functions.account.GetPasswordRequest())).hint or ""
            return LoginStep(LoginOutcome.PASSWORD_NEEDED, hint=hint)
        except tg_errors.PhoneCodeInvalidError:
            return LoginStep(LoginOutcome.CODE_INVALID, detail="that code is not right")
        except tg_errors.PhoneCodeExpiredError:
            return LoginStep(LoginOutcome.CODE_EXPIRED, detail="that code has expired")
        except Exception as exc:  # pragma: no cover - live network only
            return LoginStep(LoginOutcome.REFUSED, detail=f"Telegram refused the code: {exc}")
        return LoginStep(LoginOutcome.SIGNED_IN)

    async def submit_password(self, password: str) -> LoginStep:
        from telethon import errors as tg_errors

        try:
            await self._client.sign_in(password=password)
        except tg_errors.PasswordHashInvalidError:
            return LoginStep(LoginOutcome.PASSWORD_INVALID, detail="that password is not right")
        except Exception as exc:  # pragma: no cover - live network only
            return LoginStep(LoginOutcome.REFUSED, detail=f"Telegram refused the password: {exc}")
        return LoginStep(LoginOutcome.SIGNED_IN)

    async def whoami(self) -> VerifyResult:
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

    async def dialogs(self, limit: int = DIALOG_SCAN_LIMIT) -> list[DialogMeta]:
        return await _iter_dialog_meta(self._client, limit)

    async def close(self) -> None:
        await _close_quietly(self._client)


class TelethonQrLoginSession:
    """One in-flight official Telegram QR login (``auth.exportLoginToken``)."""

    def __init__(self, client, qr) -> None:
        self._client = client
        self._qr = qr
        self._result: LoginStep | None = None
        self._closed = False
        self._wait_task: asyncio.Task[None] | None = None
        if type(getattr(qr, "_resp", None)).__name__ == "LoginTokenSuccess":
            self._result = LoginStep(LoginOutcome.SIGNED_IN)
        else:
            self._wait_task = asyncio.create_task(self._watch())

    @property
    def qr_url(self) -> str:
        return self._qr.url

    @property
    def expires_in_s(self) -> int:
        exp = getattr(self._qr, "expires", None)
        if exp is None:
            return 30
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=UTC)
        return max(0, int((exp - datetime.now(UTC)).total_seconds()))

    async def _watch(self) -> None:
        from telethon import errors as tg_errors
        from telethon.tl import functions

        try:
            await self._qr.wait()
        except asyncio.CancelledError:
            return
        except TimeoutError:
            if not self._closed:
                self._result = LoginStep(
                    LoginOutcome.QR_EXPIRED,
                    detail="That QR code expired before it was scanned.",
                )
        except tg_errors.SessionPasswordNeededError:
            hint = ""
            with contextlib.suppress(Exception):
                hint = (await self._client(functions.account.GetPasswordRequest())).hint or ""
            self._result = LoginStep(LoginOutcome.PASSWORD_NEEDED, hint=hint)
        except tg_errors.FloodWaitError as exc:
            self._result = LoginStep(
                LoginOutcome.FLOOD_WAIT,
                detail=f"Telegram is rate-limiting sign-ins; try again in {exc.seconds}s",
                retry_after_s=int(exc.seconds),
            )
        except Exception as exc:  # pragma: no cover - live network only
            if not self._closed:
                self._result = LoginStep(
                    LoginOutcome.REFUSED,
                    detail=f"Telegram refused the QR sign-in: {exc}",
                )
        else:
            self._result = LoginStep(LoginOutcome.SIGNED_IN)

    async def poll(self) -> LoginStep:
        await asyncio.sleep(0)
        if self._result is not None:
            return self._result
        return LoginStep(LoginOutcome.QR_PENDING)

    async def submit_password(self, password: str) -> LoginStep:
        from telethon import errors as tg_errors

        try:
            await self._client.sign_in(password=password)
        except tg_errors.PasswordHashInvalidError:
            return LoginStep(LoginOutcome.PASSWORD_INVALID, detail="that password is not right")
        except Exception as exc:  # pragma: no cover - live network only
            return LoginStep(LoginOutcome.REFUSED, detail=f"Telegram refused the password: {exc}")
        return LoginStep(LoginOutcome.SIGNED_IN)

    async def whoami(self) -> VerifyResult:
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

    async def dialogs(self, limit: int = DIALOG_SCAN_LIMIT) -> list[DialogMeta]:
        return await _iter_dialog_meta(self._client, limit)

    async def close(self) -> None:
        self._closed = True
        if self._wait_task is not None and not self._wait_task.done():
            self._wait_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._wait_task
        await _close_quietly(self._client)


def _peer_for(kind: str, peer_id: int):
    """The scan stores an *unmarked* id and the kind separately; Telethon wants a Peer."""
    from telethon.tl.types import PeerChannel, PeerChat, PeerUser

    if kind in ("channel", "supergroup"):
        return PeerChannel(peer_id)
    if kind == "group":
        return PeerChat(peer_id)
    return PeerUser(peer_id)


def _sender_name(raw) -> str:
    sender = getattr(raw, "sender", None)
    if sender is None:
        return ""
    title = getattr(sender, "title", None)
    if title:
        return str(title)
    parts = [getattr(sender, "first_name", None), getattr(sender, "last_name", None)]
    name = " ".join(str(part) for part in parts if part)
    username = getattr(sender, "username", None)
    return name or (f"@{username}" if username else "")


def _media_of(raw) -> tuple[str, str]:
    """What kind of attachment, and the one short thing worth showing for it."""
    from telethon.tl import types as t

    media = getattr(raw, "media", None)
    if media is None or isinstance(media, t.MessageMediaWebPage):
        return "", ""
    if isinstance(media, t.MessageMediaPhoto):
        return "photo", ""
    if isinstance(media, t.MessageMediaContact):
        return "contact", " ".join(p for p in (media.first_name, media.last_name) if p)
    if isinstance(media, (t.MessageMediaGeo, t.MessageMediaGeoLive, t.MessageMediaVenue)):
        return "location", getattr(media, "title", "") or ""
    if isinstance(media, t.MessageMediaPoll):
        question = getattr(media.poll, "question", "")
        return "poll", getattr(question, "text", None) or str(question or "")
    if isinstance(media, t.MessageMediaDocument):
        document = media.document
        filename = ""
        for attribute in getattr(document, "attributes", None) or []:
            if isinstance(attribute, t.DocumentAttributeSticker):
                return "sticker", attribute.alt or ""
            if isinstance(attribute, t.DocumentAttributeAudio):
                return ("voice", "") if attribute.voice else ("audio", attribute.title or "")
            if isinstance(attribute, t.DocumentAttributeVideo):
                return ("video_note", "") if attribute.round_message else ("video", "")
            if isinstance(attribute, t.DocumentAttributeFilename):
                filename = attribute.file_name
        mime = getattr(document, "mime_type", "") or ""
        return ("photo" if mime.startswith("image/") else "file"), filename
    return "other", ""


def _service_label(raw) -> str:
    """`MessageActionChatAddUser` → `chat add user`: readable, never a guess at content."""
    action = getattr(raw, "action", None)
    if action is None:
        return ""
    name = type(action).__name__.removeprefix("MessageAction")
    words = "".join(f" {c.lower()}" if c.isupper() else c for c in name).strip()
    return words or "system message"


def _to_chat_message(raw) -> ChatMessage:
    service = getattr(raw, "action", None) is not None
    media, label = ("", "") if service else _media_of(raw)
    reply = getattr(raw, "reply_to", None)
    outgoing = bool(getattr(raw, "out", False))
    return ChatMessage(
        id=int(getattr(raw, "id", 0)),
        at=str(getattr(raw, "date", "") or ""),
        outgoing=outgoing,
        sender="" if outgoing else _sender_name(raw),
        text=_service_label(raw) if service else (getattr(raw, "message", None) or ""),
        media=media,
        media_label=label,
        service=service,
        reply_to=getattr(reply, "reply_to_msg_id", None) if reply is not None else None,
        edited=getattr(raw, "edit_date", None) is not None,
    )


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

    async def account_session(
        self, credential: AccountCredential, *, redial: bool = True
    ) -> TelethonAccountSession:
        from telethon import TelegramClient, errors

        _refuse_no_exit(credential)
        refuse_placeholder(credential)
        _require_proxy_support(credential.proxy)
        client = TelegramClient(
            str(credential.session_path),
            credential.api_id,
            credential.api_hash,
            proxy=_proxy_tuple(credential.proxy),
            # Telethon's default is 60: a flood wait of up to a minute is slept *inside* the
            # call, on the worker's serial lane, with a task lease running and every other job
            # behind it. The wait is real either way; the difference is whether the app spends
            # it blocked or gets on with something else and records when to come back.
            flood_sleep_threshold=0,
            # Whether the library may dial again by itself when the connection drops (review
            # **T5**). Its redial has no pause and no count once a redial *connects*: an exit
            # that accepts the connection and closes it again is dialled as fast as the
            # network answers, under this account's key, until the caller's own deadline. A
            # verification says no and retries by its own rule; every other dial says nothing
            # and keeps what it has always had (`TelegramGateway.account_session`).
            auto_reconnect=redial,
            **_fingerprint(credential.device_fingerprint),
        )
        sent_pack = _replay_lang_pack(client, credential.device_fingerprint or {})
        # A timeout, because an exit that accepts TCP but never completes the MTProto
        # handshake would otherwise hang this call — and the worker behind it — forever. One
        # such account stalled a 55-account import indefinitely. On timeout the half-open
        # client is disconnected and the account is reported UNREACHABLE, never dead.
        timeout = get_settings().verify_timeout_s
        try:
            await asyncio.wait_for(client.connect(), timeout=timeout)
        except BaseException as exc:
            # **Closed first, whatever failed the connect** (todo.md §2b). Only a timeout and a
            # network error used to be: a flood wait, a Telegram server error or
            # AUTH_KEY_DUPLICATED came out of `connect()` with the connection still open, and
            # the verify loop's next attempt — or the fresh exit the import queues from another
            # IP seconds later — then dialled the same key while it was. Telegram revokes a key
            # it sees in use from two places at once; that is a live account killed by us.
            await _close_quietly(client)
            if sent_pack and isinstance(exc, errors.ConnectionLangPackInvalidError):
                # Telegram will not take the file's language pack from this client. Nothing is
                # wrong with the account or its exit: connect once more as every dial did
                # before the pack was replayed, and do not offer that pack again in this
                # process (`_replay_lang_pack`) — the client above is closed, so the key is
                # never in use from two connections.
                _REFUSED_LANG_PACKS.add(sent_pack)
                log.warning("telegram.lang_pack_refused", pack=sent_pack, api_id=credential.api_id)
                return await self.account_session(credential, redial=redial)
            if isinstance(exc, TimeoutError):
                raise TelegramError(
                    f"{credential.phone}: {await _who_stalled(credential, timeout)}"
                ) from exc
            if isinstance(exc, asyncio.IncompleteReadError):
                # The line was closed under the connect: what a connection that may not be
                # redialled says at once, and what one that may said only after its exit had
                # been dialled for the whole deadline. Not an `OSError`, so it used to leave
                # here as it came, with the library's count of bytes for a sentence.
                raise TelegramError(
                    f"{credential.phone}: {_why_it_dropped(exc, credential.proxy)}"
                ) from exc
            if isinstance(exc, OSError | ConnectionError):
                raise TelegramError(f"Could not connect as {credential.phone}: {exc}") from exc
            # Telegram's own answers, in the gateway's words: a wait is not retried until it is
            # over, and a revoked key is not retried at all (`verification.verify_account`).
            if isinstance(exc, errors.FloodWaitError):
                raise FloodWait(
                    f"Telegram is asking us to wait {exc.seconds}s before using "
                    f"{credential.phone} again.",
                    retry_after_s=int(exc.seconds),
                ) from exc
            if isinstance(exc, errors.AuthKeyDuplicatedError):
                raise SessionEnded(
                    f"{credential.phone}: {verdict_for_refusal(exc).detail}"
                ) from exc
            raise
        return TelethonAccountSession(client, credential)

    async def seller_session(self, phone: str, session_path: Path) -> TelethonSellerSession:
        return TelethonSellerSession(await self._connect_seller(phone, session_path), phone)

    async def login_session(self, phone: str, session_path: Path) -> TelethonLoginSession:
        return TelethonLoginSession(await self._connect_seller(phone, session_path), phone)

    async def qr_login_session(self, session_path: Path) -> TelethonQrLoginSession:
        from telethon import errors

        client = await self._connect_seller("qr", session_path)
        try:
            qr = await client.qr_login()
        except BaseException as exc:
            await _close_quietly(client)
            if isinstance(exc, errors.FloodWaitError):
                raise FloodWait(
                    f"Telegram is asking us to wait {exc.seconds}s before starting a QR login.",
                    retry_after_s=int(exc.seconds),
                ) from exc
            if isinstance(exc, TimeoutError | OSError | ConnectionError):
                raise TelegramError(f"Could not start QR login: {exc}") from exc
            raise
        return TelethonQrLoginSession(client, qr)

    async def _connect_seller(self, phone: str, session_path: Path):
        from telethon import TelegramClient, errors

        settings = get_settings()
        client = TelegramClient(
            str(session_path),
            settings.seller_api_id,
            settings.seller_api_hash,
            # As above: raise, so the caller can persist the wait to `cooldown_until` and the
            # lane stays free. `sellers_for` has always filtered on that column.
            flood_sleep_threshold=0,
            **_fingerprint(_SELLER_FINGERPRINT),
        )
        # Official Desktop api_id (2040) expects `lang_pack="tdesktop"`; omitting it leaves
        # `initConnection.lang_pack=''` which looks abnormal when requesting login codes (D206).
        sent_pack = (
            _replay_lang_pack(client, {"lang_pack": "tdesktop"})
            if settings.seller_api_id == 2040
            else ""
        )

        try:
            await asyncio.wait_for(client.connect(), timeout=settings.verify_timeout_s)
        except BaseException as exc:
            # Closed first, whatever failed — the same rule as `account_session` (todo.md §2b).
            await _close_quietly(client)
            if sent_pack and isinstance(exc, errors.ConnectionLangPackInvalidError):
                _REFUSED_LANG_PACKS.add(sent_pack)
                log.warning(
                    "telegram.lang_pack_refused", pack=sent_pack, api_id=settings.seller_api_id
                )
                return await self._connect_seller(phone, session_path)
            if isinstance(exc, TimeoutError):
                raise TelegramError(
                    f"Connecting as {phone} timed out after {settings.verify_timeout_s}s."
                ) from exc
            if isinstance(exc, errors.FloodWaitError):
                # `flood_sleep_threshold=0` above is what makes this reachable rather than slept
                # through. Carrying the seconds is what makes it useful: the caller writes them
                # onto the account so the next run waits instead of meeting the same wall.
                raise FloodWait(
                    f"Telegram is asking us to wait {exc.seconds}s before using {phone} again.",
                    retry_after_s=int(exc.seconds),
                ) from exc
            if isinstance(exc, OSError | ConnectionError):
                raise TelegramError(f"Could not connect as the seller {phone}: {exc}") from exc
            raise
        return client

    async def exit_carries_telegram(
        self, session_path: Path, proxy: ProxySpec, *, timeout_s: float
    ) -> ExitCheck:
        """``req_pq_multi`` → ``res_pq``, plain, to the account's own data centre through ``proxy``
        (``TelegramGateway.exit_carries_telegram``).

        The connection is the one the dial builds — Telethon's default ``ConnectionTcpFull``, the
        proxy tuple ``_proxy_tuple`` makes — to the address, port and data centre the account's
        session names (``domain.credential.read_credential``, read-only). Nothing is signed with the
        account's key, nothing is written to its session, and the connection is closed whatever
        happens. Every miss comes back as an answer in words (:func:`_exit_miss`).
        """
        import os
        import time

        from telethon.errors import InvalidBufferError
        from telethon.network.connection import ConnectionTcpFull
        from telethon.network.mtprotoplainsender import MTProtoPlainSender
        from telethon.tl.functions import ReqPqMultiRequest

        from ...domain.credential import SessionError, read_credential

        refuse_placeholder_exit(proxy)
        _require_proxy_support(proxy)
        try:
            dc = read_credential(session_path)
        except SessionError as exc:
            return ExitCheck(
                False,
                "unreadable",
                f"the account's session does not say where its data centre is ({exc}), so "
                "nothing was asked",
            )
        loggers = _TelethonLoggers()
        connection = ConnectionTcpFull(
            dc.server_address, dc.port, dc.dc_id, loggers=loggers, proxy=_proxy_tuple(proxy)
        )
        started = time.monotonic()
        nonce = int.from_bytes(os.urandom(16), "big", signed=True)
        try:
            await asyncio.wait_for(connection.connect(timeout=timeout_s), timeout=timeout_s)
            sender = MTProtoPlainSender(connection, loggers=loggers)
            answer = await asyncio.wait_for(
                sender.send(ReqPqMultiRequest(nonce)), timeout=timeout_s
            )
        except InvalidBufferError as exc:
            # A transport error code is Telegram's own word, and it came back through the exit.
            ms = int((time.monotonic() - started) * 1000)
            return ExitCheck(
                True,
                "answered",
                f"Telegram's data centre {dc.dc_id} answered through the exit in {ms} ms "
                f"(transport code {exc.code})",
                dc_id=dc.dc_id,
                ms=ms,
            )
        except Exception as exc:
            return _exit_miss(exc, dc.dc_id, proxy, timeout_s)
        finally:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(connection.disconnect(), timeout=CLOSE_DEADLINE_S)
        ms = int((time.monotonic() - started) * 1000)
        said = f"Telegram's data centre {dc.dc_id} answered through the exit in {ms} ms"
        if getattr(answer, "nonce", None) != nonce:
            said += f", though not as a sign-in begins ({type(answer).__name__})"
        return ExitCheck(True, "answered", said, dc_id=dc.dc_id, ms=ms)
