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

import asyncio
import contextlib
import secrets
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import AppError, ConflictError, NotFoundError
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import SellerAccount
from ..infra.telegram import LoginOutcome, VerifyOutcome, VerifyResult, get_gateway
from ..infra.telegram.gateway import ChatMessage, DialogMeta, FloodWait, Identity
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
    """A ``LoginSession`` or ``QrLoginSession`` held open across sign-in requests."""
    started_at: Any
    mode: str = "phone"
    temp_session_path: Path | None = None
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


#: How long an opener waits for an account another task is holding before giving up.
#:
#: Short on purpose, and much shorter than the thing it queues behind. A live run holds its
#: connected account for the whole run — half an hour on a big batch — and a hand-sale watch
#: or a price pass that *waited* for it would hold a worker thread doing nothing for the
#: duration, then do work that was half an hour stale. Failing here is a **retry**: the
#: watcher re-queues itself in eight seconds, the price pass on its own clock, and both come
#: back when the account is free. A stall is the only outcome with no way out.
SELLER_LOCK_WAIT_S = 30.0


class SellerBusyError(ConflictError):
    """Another task is using this connected account right now.

    A 409 with its own title, because a person can meet it: *Refresh prices*, *Read chats* and
    *Sync now* all open a connected account, and since the lanes (**D74**) a run may be holding
    it. ``ConflictError``'s own title — *"That conflicts with the current state"* — is true and
    tells the operator nothing they can act on; *wait, or use another account* is the whole
    answer.
    """

    code = "seller.busy"
    title = "That account is in use"


_lock_registry_guard = threading.Lock()
_seller_locks: dict[str, threading.Lock] = {}


def _seller_lock(phone: str) -> threading.Lock:
    """One lock per connected account, for the whole **process**.

    It used to hang off the running event loop. The reasoning was sound as far as it went --
    ``worker._call`` runs an async handler with ``asyncio.run``, so a lock cached across that
    boundary belongs to a closed loop -- but the conclusion was the wrong way round. Every
    task gets its *own* loop, in its own thread, so a loop-local registry gives every task its
    own private lock, and a private lock excludes nobody. It protected two coroutines inside
    one loop, which is the one case the scheduler was already keeping apart, and not the case
    the scheduler was relying on it for.

    That was survivable while the worker ran one batch at a time and kept the price passes
    away from the sell lane by scheduling. **D74** widens the lanes and lets those lanes run
    beside each other on purpose, which puts the guarantee back where the file's own docstring
    says it belongs: on the resource. A ``threading.Lock`` is the primitive that spans threads
    *and* loops, which is exactly the boundary that is being crossed.

    Taken without blocking, again and again (:func:`_take`), so waiting for an account never
    blocks the loop that is waiting.
    """
    with _lock_registry_guard:
        lock = _seller_locks.get(phone)
        if lock is None:
            lock = _seller_locks[phone] = threading.Lock()
        return lock


#: How often a wait for an account in use asks for it again.
_LOCK_ASK_EVERY_S = 0.05


async def _take(lock: threading.Lock, timeout: float) -> bool:
    """The account's lock, waited for on the loop, by asking — never by a thread left waiting.

    It was waited for in a thread (``asyncio.to_thread(lock.acquire, …)``), and a thread blocked
    in ``acquire`` cannot be told to stop. A task stopped while it waited — at a pass's ceiling
    (the setup review's S5) — left the thread to take the lock a moment later and keep it: no
    session was handed back to close it, so every later open of the account waited out the
    wait and was refused as busy, until the app was restarted. A stop lands between two asks
    here, and nothing is left holding it.
    """
    deadline = time.monotonic() + timeout
    while not lock.acquire(blocking=False):
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(_LOCK_ASK_EVERY_S)
    return True


def reset_locks() -> None:
    """Forget every account lock. Only the suite calls this, and it has to.

    The registry is now process-wide, which is the whole point — and it means a lock lives
    longer than the test that took it. One test that leaves a session open (a fake whose
    ``close`` is stubbed, a failure path that skips the ``finally``) would make every later
    test touching that number wait :data:`SELLER_LOCK_WAIT_S` and then fail on a busy
    account, in a file that has nothing to do with the one that leaked it. That is the worst
    kind of test failure: real, reproducible only in a full run, and pointing at the wrong
    place. The old loop-local registry got this for free by being thrown away with its loop.
    """
    with _lock_registry_guard:
        _seller_locks.clear()


class _LockedSellerSession:
    """A seller session that gives its account's lock back when it is closed.

    Every existing caller already has ``finally: await client.close()`` -- eleven of them, in
    seven modules, each with slightly different error handling around it. Putting the release
    on ``close`` means the guarantee reaches all of them by changing one line each, instead of
    restructuring eleven try/except/finally blocks and risking a behaviour change in each.

    Everything else is delegated untouched, so this is invisible to the code that uses it.
    """

    def __init__(self, inner, lock: threading.Lock, phone: str) -> None:
        self._inner = inner
        self._lock = lock
        self._phone = phone
        self._released = False

    def __getattr__(self, name: str):
        return getattr(object.__getattribute__(self, "_inner"), name)

    async def whoami(self):
        """Ask the account who it is, and file the answer when it is *signed out*.

        Here, because every reader of a connected account comes through :func:`open_seller`. The
        price pass, the books and the history each met a dead key and wrote it in their own
        report alone, so on 2026-12-22 the card read *connected* for hours after Telegram had
        signed the account out (``bugs.md``, 2026-12-23).
        """
        who = await self._inner.whoami()
        if who.outcome in SIGNED_OUT_OUTCOMES:
            _file_a_sign_out(self._phone, who)
        return who

    async def close(self) -> None:
        try:
            await self._inner.close()
        finally:
            # Idempotent: a caller that closes twice must not release a lock it no longer
            # holds, which would let a second reader in while the first is still working.
            if not self._released:
                self._released = True
                self._lock.release()


async def open_seller(phone: str) -> _LockedSellerSession:
    """Open a connected account, alone. The caller closes it, which releases the account.

    This is the plain form for the eleven existing call sites; :func:`seller_client` is the
    context manager new code should reach for.
    """
    lock = _seller_lock(phone)
    # Never a blocking acquire: it would stop the very loop that has to run the holder's work
    # before the lock can be given back (`_take`).
    if not await _take(lock, SELLER_LOCK_WAIT_S):
        raise SellerBusyError(
            f"{phone} is being used by something else right now. It will be tried again.",
        )
    try:
        inner = await get_gateway().seller_session(phone, seller_session_path(phone))
    except FloodWait as exc:
        lock.release()
        _note_flood_wait(phone, exc.retry_after_s)
        raise
    except BaseException as exc:
        lock.release()
        from .possession import session_revoked

        if session_revoked(exc):
            # Telegram refused the key at the connect, before anybody could ask who it is.
            _file_a_sign_out(phone, VerifyResult(VerifyOutcome.DEAD, detail=str(exc)[:200]))
        raise
    return _LockedSellerSession(inner, lock, phone)


def _file_a_sign_out(phone: str, who) -> None:
    """:func:`note_signed_out`, for a reader in the middle of its work.

    A database that is busy for a moment must not become the reader's answer, nor keep it from
    giving the account back. The next read meets the same key and files it then.
    """
    try:
        note_signed_out(phone, who)
    except Exception as exc:
        log.warning("seller.sign_out_not_filed", phone=phone, error=str(exc)[:200])


def _note_flood_wait(phone: str, seconds: int, *, on_the_card: bool = True) -> None:
    """Write Telegram's wait onto the account, so the next run does not meet it again.

    Found live on 2026-09-08: a run of thirteen numbers died in 0.2 seconds on *"a wait of 517
    seconds"*, having reached no account at all, and did it three times in half an hour. The
    wait had been earned honestly -- roughly 690 connections through that account in a few
    hours -- and the log carried twenty-five of them between 385 and 576 seconds. But only the
    price path ever wrote one down, so ``cooldown_until`` was NULL and ``sellers_for``, which
    has always filtered on that column, had nothing to filter on.

    Here rather than at the call sites because every opener goes through ``open_seller``: one
    place to catch it, and the sell path, the verifier, the conversation scan and the history
    sync are all covered by the same four lines.

    Never shortens an existing wait: two requests can meet the same wall a second apart, and
    the second one's remaining seconds are the smaller number.

    ``on_the_card=False`` writes the wait and not the sentence. ``last_error`` outlives the
    wait: only a health check that reaches the account clears it, so once ``cooldown_until``
    has passed the card reads *failing* with this sentence for as long as nobody presses *Sync
    now*. The chat scan meets a wait more often than anything else (every account, every hour)
    and waits it out itself, so it writes only the wait; the card says *rate-limited* while it
    lasts, from ``cooldown_until`` (the second review of the setup work).
    """
    from ..infra.db import session_scope, utcnow
    from ..infra.models import SellerAccount

    if seconds <= 0:
        return
    until = utcnow() + timedelta(seconds=seconds)
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if row is None:
            return
        if row.cooldown_until is None or row.cooldown_until < until:
            row.cooldown_until = until
        if on_the_card:
            row.last_error = (
                f"Telegram asked us to wait {seconds}s before using this account again."
            )
    log.warning("seller.flood_wait", phone=phone, seconds=seconds)


@asynccontextmanager
async def seller_client(phone: str):
    """Open one connected account's session, and hold it alone until the caller is done.

    The other half of §187. That entry stopped a *serial* task being batched beside a parallel
    one, because a one-minute price pass was opening the operator's own ``.session`` file while
    a live run held it -- and two Telethon clients on one SQLite session file is the corruption
    this project's own documentation warns about. It fixed the *scheduling*; it did not stop
    two coroutines inside one batch doing the same thing, and eleven call sites open a seller
    session. The guarantee belongs on the resource, not on the scheduler.

    **Not** the long-lived client the plan asked for. That needs the worker to stop giving each
    task its own event loop, because a Telethon client belongs to the loop that created it --
    a larger change, in the component §187 has just stabilised. This removes the hazard; the
    remaining churn is a cost.

    The session is closed and the lock released even when the body raises, because an account
    stranded behind a leaked lock would be unreachable for the life of the process.
    """
    client = await open_seller(phone)
    try:
        yield client
    finally:
        with contextlib.suppress(Exception):
            await client.close()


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


def _cleanup_temp_session(temp_path: Path | None) -> None:
    if temp_path is None:
        return
    for suffix in ("", "-wal", "-shm", "-journal"):
        with contextlib.suppress(OSError):
            Path(f"{temp_path}{suffix}").unlink(missing_ok=True)


async def _discard(pending: PendingLogin) -> None:
    """Close a login session the flow is done with, and drop any scratch QR session file.

    Cancel, expiry and a second *Send the code* used to pop the entry and leave the Telethon
    client behind it connected — its receive loop running and its SQLite handle on the
    ``.session`` file open — while the next ``start_login`` opened a second client on the
    same file, which is the one condition **B23** exists to prevent. A session being thrown
    away must not fail the request that throws it away.
    """
    try:
        await pending.session.close()
    except Exception as exc:  # the session is being discarded either way
        log.warning("seller.login_close_failed", phone=pending.phone, error=str(exc))
    finally:
        _cleanup_temp_session(pending.temp_session_path)


async def _expire_stale() -> None:
    cutoff = utcnow() - LOGIN_TTL
    for login_id, pending in list(_pending.items()):
        if pending.started_at < cutoff:
            _pending.pop(login_id, None)
            await _discard(pending)


async def _drop_pending_for(phone: str) -> None:
    """A new sign-in for a number supersedes any earlier one still waiting for its code."""
    for login_id, pending in list(_pending.items()):
        if pending.phone == phone:
            _pending.pop(login_id, None)
            await _discard(pending)


# --------------------------------------------------------------- the login flow


async def start_login(phone: str, *, actor: str = "operator") -> dict:
    """Ask Telegram to send the login code to the operator's own phone."""
    await _expire_stale()

    digits = normalise_phone(phone)

    with session_scope() as session:
        existing = session.scalar(select(SellerAccount).where(SellerAccount.phone == digits))
        if existing is not None and existing.authorized:
            raise ConflictError(f"+{digits} is already connected.")

    # *Send a new one* and *Change number* both land here while the earlier attempt's client
    # is still open on the same session file. One client per file: close it first.
    await _drop_pending_for(digits)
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
    if step.outcome is LoginOutcome.SIGNED_IN:
        who = await login.whoami()
        metas = await login.dialogs()
        await _persist(digits, who.identity, actor=actor)
        await login.close()
        log.info("seller.already_authorized", phone=digits)
        return _connected_payload("already_authorized", digits, who.identity, metas)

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
    log.info(
        "seller.code_sent",
        phone=digits,
        via=step.code_via,
        next_via=step.next_code_via,
    )
    return {
        "status": "code_sent",
        "login_id": login_id,
        "phone": digits,
        "expires_in_s": int(LOGIN_TTL.total_seconds()),
        "code_via": step.code_via,
        "code_length": step.code_length,
        "resend_after_s": step.resend_after_s,
        "next_code_via": step.next_code_via,
        "delivery_detail": step.delivery_detail or None,
    }


async def resend_code(login_id: str, *, actor: str = "operator") -> dict:
    """Ask Telegram to try the next login delivery channel on the open sign-in."""
    await _expire_stale()
    pending = _pending.get(login_id)
    if pending is None or pending.mode != "phone":
        raise LoginExpired("That sign-in has expired. Start again.")

    step = await pending.session.resend_code()
    if step.outcome is LoginOutcome.SIGNED_IN:
        return await _finish(pending, actor=actor)
    if step.outcome is LoginOutcome.CODE_EXPIRED:
        _pending.pop(login_id, None)
        await _discard(pending)
        raise LoginExpired(step.detail or "That code has expired. Start again.")
    if step.outcome is not LoginOutcome.CODE_SENT:
        raise LoginError(step.detail or "Telegram refused to resend the code.")

    pending.started_at = utcnow()
    log.info(
        "seller.code_resent",
        phone=pending.phone,
        via=step.code_via,
        next_via=step.next_code_via,
    )
    return {
        "status": "code_sent",
        "login_id": login_id,
        "phone": pending.phone,
        "expires_in_s": int(LOGIN_TTL.total_seconds()),
        "code_via": step.code_via,
        "code_length": step.code_length,
        "resend_after_s": step.resend_after_s,
        "next_code_via": step.next_code_via,
        "delivery_detail": step.delivery_detail or None,
    }


async def start_qr_login(*, actor: str = "operator") -> dict:
    """Open an official Telegram QR login token on a scratch session file (D206)."""
    await _expire_stale()
    login_id = secrets.token_urlsafe(16)
    temp_path = seller_session_dir() / f"_qr_{login_id}.session"
    session = await get_gateway().qr_login_session(temp_path)
    _pending[login_id] = PendingLogin(
        login_id=login_id,
        phone="",
        session=session,
        started_at=utcnow(),
        mode="qr",
        temp_session_path=temp_path,
    )
    log.info("seller.qr_started", login_id=login_id)
    return {
        "status": "qr_pending",
        "login_id": login_id,
        "qr_url": session.qr_url,
        "expires_in_s": session.expires_in_s,
        "delivery_detail": (
            "Open Telegram on your phone -> Settings -> Devices -> Link Desktop Device, "
            "then scan this code."
        ),
    }


async def poll_qr_login(login_id: str, *, actor: str = "operator") -> dict:
    """Poll an active QR sign-in for scan confirmation, 2FA challenge, or expiry."""
    await _expire_stale()
    pending = _pending.get(login_id)
    if pending is None or pending.mode != "qr":
        raise LoginExpired("That QR sign-in has expired. Refresh to try again.")

    step = await pending.session.poll()
    if step.outcome is LoginOutcome.QR_PENDING:
        return {
            "status": "qr_pending",
            "login_id": login_id,
            "qr_url": pending.session.qr_url,
            "expires_in_s": pending.session.expires_in_s,
        }
    if step.outcome is LoginOutcome.QR_EXPIRED:
        _pending.pop(login_id, None)
        await _discard(pending)
        return {
            "status": "qr_expired",
            "login_id": login_id,
            "delivery_detail": step.detail or "That QR code expired before it was scanned.",
        }
    if step.outcome is LoginOutcome.PASSWORD_NEEDED:
        pending.needs_password = True
        pending.hint = step.hint
        log.info("seller.qr_needs_password", login_id=login_id)
        return {"status": "password_needed", "login_id": login_id, "hint": step.hint}
    if step.outcome is not LoginOutcome.SIGNED_IN:
        _pending.pop(login_id, None)
        await _discard(pending)
        raise LoginError(step.detail or "Telegram refused the QR sign-in.")
    return await _finish_qr(pending, actor=actor)


async def submit_code(login_id: str, code: str, *, actor: str = "operator") -> dict:
    """The operator types the code Telegram sent them. It is used once and discarded."""
    await _expire_stale()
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
        await _discard(pending)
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
    if pending.mode == "qr":
        return await _finish_qr(pending, actor=actor)
    return await _finish(pending, actor=actor)


async def _finish_qr(pending: PendingLogin, *, actor: str) -> dict:
    who = await pending.session.whoami()
    identity = who.identity
    if who.outcome is not VerifyOutcome.ALIVE or identity is None:
        _pending.pop(pending.login_id, None)
        await _discard(pending)
        raise LoginError(who.detail or "Telegram could not verify the signed-in account.")

    metas = await pending.session.dialogs()
    digits = normalise_phone(identity.phone) if identity.phone else f"tg{identity.user_id}"

    with session_scope() as session:
        existing = session.scalar(select(SellerAccount).where(SellerAccount.phone == digits))
        already_connected = existing is not None and existing.authorized
    if already_connected:
        _pending.pop(pending.login_id, None)
        await _discard(pending)
        raise ConflictError(f"+{digits} is already connected.")

    await _drop_pending_for(digits)
    target_path = seller_session_path(digits)
    _pending.pop(pending.login_id, None)
    await pending.session.close()

    if pending.temp_session_path is not None:
        for suffix in ("", "-wal", "-shm", "-journal"):
            src = Path(f"{pending.temp_session_path}{suffix}")
            dst = Path(f"{target_path}{suffix}")
            if src.exists():
                src.replace(dst)
            elif suffix:
                with contextlib.suppress(OSError):
                    dst.unlink(missing_ok=True)
        _cleanup_temp_session(pending.temp_session_path)

    await _persist(digits, identity, actor=actor)
    log.info("seller.qr_connected", phone=digits, dialogs=len(metas))
    return _connected_payload("connected", digits, identity, metas)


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
        # The default is a connected account (D56). With none connected holding it, the one
        # that just signed in takes it — which is what every page that "follows the default"
        # needs to be true for the account the operator can actually see.
        adopt_default(session, row, actor=actor)


class TelegramUnreachable(AppError):
    """The account's own connection did not answer. Nothing about the account changed."""

    code = "seller.unreachable"
    http_status = 503
    title = "Telegram could not be reached"


#: Telegram's verdicts on the session itself. *Unreachable* is the network's, and is not one.
SIGNED_OUT_OUTCOMES = frozenset({VerifyOutcome.DEAD, VerifyOutcome.BANNED, VerifyOutcome.NEEDS_2FA})


def note_signed_out(phone: str, who) -> None:
    """Write down what a live read just learned: the session is gone. Once.

    Only ``seller_health.check_one`` used to do this, on its own clock, and that job is off
    (**D175**). Until it ran, every read answered *no longer authorised — connect it again*
    while the row still said ``authorized``, so the reconnect the error pointed at was refused
    with *already connected*: a dead end, and the card read "connected" the whole time.
    """
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if row is None or not row.authorized:
            return
        row.authorized = False
        row.last_error = {
            VerifyOutcome.NEEDS_2FA: (
                "Telegram is asking this account for its cloud password — reconnect it and "
                "enter the password."
            ),
            # Nothing brings it back, so it is not told to reconnect.
            VerifyOutcome.BANNED: "Telegram has banned this account.",
        }.get(who.outcome, "Signed out at Telegram's end — reconnect this account to use it.")
        audit.record(
            session,
            action="seller.deauthorized",
            entity_type="seller",
            entity_id=phone,
            after={
                "reason": who.outcome.value,
                "detail": (who.detail or "")[:200],
                "source": "live_read",
            },
        )
    log.warning("seller.deauthorized_on_read", phone=phone, reason=who.outcome.value)


async def _require_alive(client, phone: str) -> None:
    """``whoami`` before a live read, with each answer filed where it belongs.

    *Dead*, *banned* and *needs a password* are Telegram's verdicts on the session and are
    written to the row by the question itself; *unreachable* is the network's, changes
    nothing, and is answered as such rather than as "connect it again".
    """
    who = await client.whoami()
    if who.outcome is VerifyOutcome.ALIVE:
        return
    if who.outcome in SIGNED_OUT_OUTCOMES:
        raise ConflictError(f"+{phone} is no longer authorised. Connect it again.")
    raise TelegramUnreachable(
        f"Could not reach Telegram through +{phone}'s connection"
        + (f": {who.detail}" if who.detail else "")
        + ". Nothing was changed; try again in a moment."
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

    client = await open_seller(phone)
    try:
        await _require_alive(client, phone)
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
        username = conversation.username or ""
        title = conversation.title or (f"@{username}" if username else "")

    client = await open_seller(phone)
    try:
        await _require_alive(client, phone)
        messages = await client.read(
            peer_id, kind, limit=limit, before_id=before_id, query=query, handle=username
        )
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


async def send_conversation_message(
    phone: str,
    conversation_id: int,
    *,
    text: str = "",
    file_bytes: bytes | None = None,
    file_name: str | None = None,
    reply_to: int | None = None,
) -> ChatMessage:
    """Send text, SMS, photo, video or document into a Telegram chat live through this account."""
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
            raise ConflictError("Telegram gave this chat no id to write to.")
        peer_id = int(conversation.external_conversation_id)
        kind = str(getattr(conversation.conversation_type, "value", conversation.conversation_type))
        username = conversation.username or ""

    client = await open_seller(phone)
    try:
        await _require_alive(client, phone)
        message = await client.send_chat_message(
            peer_id,
            kind,
            text=text,
            file_bytes=file_bytes,
            file_name=file_name,
            handle=username,
            reply_to=reply_to,
        )
    finally:
        await client.close()

    with session_scope() as session:
        audit.record(
            session,
            action="seller.conversation_message_sent",
            entity_type="seller_account",
            entity_id=phone,
            after={
                "phone_masked": mask(phone),
                "conversation_id": conversation_id,
                "has_file": bool(file_bytes),
                "text_length": len(text),
            },
        )
    return message


async def export_conversation(
    phone: str, conversation_id: int, *, days: int | None = None, fmt: str = "txt"
):
    """One chat's history back to ``days`` ago, read live for a file — never for a table.

    The same door as :func:`read_conversation` — the row looked up through the account, the
    session checked before it is used, nothing kept — walked further: page after page of the
    port's ``read``, newest first, until the window is covered, the chat is exhausted, or
    the cap says stop. A page that fails after others succeeded ends the read rather than
    the file: the operator gets what was read, and the foot of the file says where it
    stopped and why. Returns a :class:`~.chat_export.ChatExport`, oldest message first.
    """
    from ..config import get_settings
    from ..domain.phones import mask
    from ..infra.models import AccountConversation
    from .chat_export import PAGE, ChatExport, message_stamp

    settings = get_settings()
    days = days or settings.chat_export_days
    cap = settings.chat_export_max_messages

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
        title = conversation.title or ""
        username = conversation.username or ""
        label = row.label or ""

    until = utcnow()
    since = until - timedelta(days=days)
    messages: list = []
    truncated = False
    note = ""

    client = await open_seller(phone)
    try:
        await _require_alive(client, phone)
        before: int | None = None
        while True:
            try:
                # The @name the scan already stored. A chat Telegram will not hand over by
                # bare id is often still public by name, and dropping it here was why a
                # 90-day export could fail on a bot sitting in the very list it was opened from.
                page = await client.read(
                    peer_id, kind, limit=PAGE, before_id=before, handle=username
                )
            except Exception as exc:
                if not messages:
                    raise
                truncated = True
                note = (
                    f"Telegram stopped answering after {len(messages)} messages "
                    f"({type(exc).__name__}: {str(exc)[:120]})"
                )
                break
            if not page:
                break
            reached_window = False
            for message in page:
                stamp = message_stamp(message)
                # Newest first: the first message older than the window means the rest are.
                if stamp is not None and stamp < since:
                    reached_window = True
                    break
                messages.append(message)
            if reached_window or len(page) < PAGE:
                break
            if len(messages) >= cap:
                truncated = True
                note = (
                    f"the {cap:,}-message cap was reached before {_day(since)}; "
                    "ask for fewer days, or raise TGSELL_CHAT_EXPORT_MAX_MESSAGES"
                )
                break
            before = page[-1].id
    finally:
        await client.close()

    # Trim to the cap *here*, while the list is still newest-first. The walk overshoots by up
    # to a page — it appends a whole page and only then notices it is over — so a trim has to
    # happen somewhere. Doing it after the reverse (`messages[:cap]`, as it was) kept the
    # OLDEST `cap` and silently dropped the newest, which is the opposite of what "the last
    # ninety days" means: the file stopped short of today, and the foot of it blamed the cap
    # in a way that reads as though the far end had been cut.
    del messages[cap:]
    messages.reverse()  # oldest first — the order a person reads a chat in
    with session_scope() as session:
        audit.record(
            session,
            action="seller.conversation_exported",
            entity_type="seller_account",
            entity_id=phone,
            after={
                "phone_masked": mask(phone),
                "conversation_id": conversation_id,
                "messages": len(messages),
                "days": days,
                "format": fmt,
                "truncated": truncated,
            },
        )
    log.info(
        "seller.conversation_exported",
        phone=mask(phone),
        conversation_id=conversation_id,
        messages=len(messages),
        days=days,
        truncated=truncated,
    )
    return ChatExport(
        conversation_id=conversation_id,
        title=title,
        username=username,
        kind=kind,
        account_phone=phone,
        account_label=label,
        days=days,
        since=since,
        until=until,
        messages=messages,
        truncated=truncated,
        note=note,
    )


def _day(stamp) -> str:
    return stamp.strftime("%Y-%m-%d")


def display_name(label: str | None, username: str | None, phone: str | None) -> str | None:
    """What to call one of the operator's own accounts on a screen.

    Its label, else its @name, else its number masked. The Sales picker and the Buyers card
    each wrote this expression out for themselves; the row that now names the seller on
    `/sales` and on the Sold view is the third place, and three copies of a naming rule is how
    the readiness blockers drifted in §138. One home, one answer, so the header of a column and
    the entry in the picker above it cannot disagree about the same account.

    ``None`` when there is no account at all — a sale traceable to nobody must not borrow the
    name of whichever account happens to be selected, which is the refusal `earned_here` and
    `earned_by` already make in SQL.
    """
    from ..domain.phones import mask

    if not phone:
        return None
    return label or username or mask(phone)


def list_sellers(session: Session) -> list[SellerAccount]:
    """Every connected account, the default first.

    Same order the resolvers use, so the card at the top of Profile is the account a run with
    no explicit choice would speak through.
    """
    return list(
        session.scalars(
            select(SellerAccount).order_by(
                SellerAccount.is_default.desc(), SellerAccount.created_at
            )
        )
    )


def connected_account(session: Session) -> SellerAccount | None:
    """The account this app speaks through when nothing names one — the default first.

    A hand sale goes out through the operator's own Telegram, and until now nothing wrote down
    *which*. `manual_sales.record` left ``offer.seller_account_id`` NULL, and the Sales page
    follows the connected account (`earned_here`/`earned_by`), which deliberately excludes
    exactly that — so a number sold by hand was on no option the page offers, *All Accounts*
    included, and the operator went looking for a sale they had just made and could not find it.

    Same rule and same order as `price_sync.sellers_for` and `list_sellers`, so the account the
    books name is the account `hand_sale_watch` reads the buyer's reply on. ``None`` when the
    app holds no Telegram at all, which stays honest: the sale is still recorded, and NULL goes
    on meaning *"not traceable to an account this app still holds"*.
    """
    return session.scalar(
        select(SellerAccount)
        .where(SellerAccount.authorized.is_(True), SellerAccount.active.is_(True))
        .order_by(SellerAccount.is_default.desc(), SellerAccount.created_at)
    )


def set_default(session: Session, phone: str, *, actor: str = "operator") -> SellerAccount:
    """Make this the account the app speaks through when nothing else is named.

    One transaction, and every other row is cleared inside it — "exactly one default" is an
    invariant a column cannot state on its own, so it is stated here and nowhere else.

    **Any connected account may be chosen, including a paused one.** The default is an
    ordering, not a permission: `sellers_for` still excludes anything unauthorised, paused or
    in a flood wait, and the rest still follow as failover. Refusing to *set* a default on a
    paused account would mean the operator could not say what they want to happen when it
    comes back — which is exactly when they would want to say it.
    """
    row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
    if row is None:
        raise NotFoundError(f"No connected account {phone}.")
    if not row.authorized:
        raise ConflictError(
            "That account is not signed in. Reconnect it before making it the default.",
            code="seller.not_authorized",
        )

    previous = session.scalars(
        select(SellerAccount).where(SellerAccount.is_default.is_(True), SellerAccount.id != row.id)
    ).all()
    for other in previous:
        other.is_default = False
    row.is_default = True

    audit.record(
        session,
        action="seller.default_set",
        actor=actor,
        entity_type="seller",
        entity_id=phone,
        before={"was": [other.phone for other in previous]},
        after={"label": row.label or row.username or phone},
    )
    session.flush()
    return row


def disconnect(session: Session, phone: str, *, actor: str = "operator") -> None:
    """Forget a seller account locally. Does not sign it out at Telegram's end.

    Signing out is reserved for inventory; doing it to the operator's own account by
    accident would be a bad surprise.

    If this was the default, the default moves to the first other connected account — or is
    cleared, so the next account to connect adopts it. A signed-out account holding the flag
    is what made two pages follow an account the operator was no longer, and hide the choice
    because only one account was connected (D56).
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
    if row.is_default:
        row.is_default = False
        session.flush()
        _hand_default_to_a_connected_account(session, actor=actor, reason=f"{phone} disconnected")


def _hand_default_to_a_connected_account(
    session: Session, *, actor: str | None, reason: str
) -> SellerAccount | None:
    """Give the default to the first connected account, in the order the resolvers use."""
    candidate = session.scalar(
        select(SellerAccount)
        .where(SellerAccount.authorized.is_(True))
        .order_by(SellerAccount.created_at)
    )
    if candidate is None:
        return None
    candidate.is_default = True
    audit.record(
        session,
        action="seller.default_moved",
        actor=actor,
        entity_type="seller",
        entity_id=candidate.phone,
        after={"label": candidate.label or candidate.username or candidate.phone},
        note=reason,
    )
    session.flush()
    return candidate


def adopt_default(session: Session, row: SellerAccount, *, actor: str | None = None) -> bool:
    """Make ``row`` the default if no **connected** account holds it. Returns whether it did.

    An unconnected holder is displaced: the flag on a signed-out account is exactly the state
    this exists to end. A connected holder is left alone — the operator chose it.
    """
    holder = session.scalar(select(SellerAccount).where(SellerAccount.is_default.is_(True)))
    if holder is not None and holder.authorized:
        return False
    if holder is not None:
        holder.is_default = False
    row.is_default = True
    audit.record(
        session,
        action="seller.default_moved",
        actor=actor,
        entity_type="seller",
        entity_id=row.phone,
        before={"was": holder.phone if holder else None},
        after={"label": row.label or row.username or row.phone},
        note="the default is a connected account",
    )
    session.flush()
    return True


def repair_default(session: Session) -> str | None:
    """At startup: if the default sits on a signed-out account, move it to a connected one.

    Idempotent and silent when there is nothing to do. This is the migration for the machines
    that disconnected an account before D56 existed — the flag was left behind, and every page
    that followed the default followed nobody.
    """
    holder = session.scalar(select(SellerAccount).where(SellerAccount.is_default.is_(True)))
    if holder is None or holder.authorized:
        return None
    holder.is_default = False
    session.flush()
    moved = _hand_default_to_a_connected_account(
        session, actor="system", reason=f"{holder.phone} is signed out"
    )
    return moved.phone if moved is not None else None


def delete_account(session: Session, phone: str, *, actor: str = "operator") -> dict:
    """Remove a connected account and everything the app recorded through it.

    Disconnect keeps the row for a reconnect; this is the other answer — the account is
    gone from the app. Its scans and conversations, the buyer record read through it, the
    buyer books it read, its sync history and any task still queued for it go with it.
    Sales it took part in stay: a run or an offer is the ledger's fact, and loses only its
    pointer to this account. A channel's posts stay too — a price feed is one record
    however many accounts follow it.

    The Telegram account is untouched. Nothing is signed out, nothing revoked. The session
    file is moved to ``data/quarantine/seller_session/`` rather than destroyed, so a mistake
    costs a reconnect, not an authorisation. Refused while a sale runs through the account.
    """
    from sqlalchemy import delete, update

    from ..domain.phones import mask
    from ..infra.models import (
        AccountConversation,
        BuyerBalanceRow,
        BuyerChannelPost,
        BuyerMessage,
        ConversationScan,
        Offer,
        SellRun,
        SyncRun,
    )

    # Local, like everything else in this block: `selling` reaches back here for `open_seller`,
    # so the two modules only ever see each other inside a call.
    from . import selling

    row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
    if row is None:
        raise NotFoundError(f"No connected account {phone}.")
    live = session.scalar(
        select(SellRun.id)
        .where(
            SellRun.seller_account_id == row.id,
            # `selling.LIVE_RUN_STATES` — the one list, so this refusal and the startup
            # recovery that clears such a run cannot disagree about what "still using it" means.
            SellRun.state.in_(list(selling.LIVE_RUN_STATES)),
        )
        .limit(1)
    )
    if live is not None:
        raise ConflictError(
            f"A sale (run {live}) is still using {mask(phone)}. Let it finish, or stop it, "
            "then delete the account."
        )

    scan_ids = list(
        session.scalars(
            select(ConversationScan.id).where(ConversationScan.seller_account_id == row.id)
        )
    )
    removed = {
        "conversations": _purge(
            session,
            delete(AccountConversation).where(AccountConversation.seller_account_id == row.id),
        ),
        "scans": _purge(
            session, delete(ConversationScan).where(ConversationScan.seller_account_id == row.id)
        ),
        "buyer_messages": _purge(
            session, delete(BuyerMessage).where(BuyerMessage.seller_account_id == row.id)
        ),
        "buyer_books": _purge(
            session, delete(BuyerBalanceRow).where(BuyerBalanceRow.seller_account_id == row.id)
        ),
        "sync_runs": _purge(
            session,
            delete(SyncRun).where(SyncRun.target_type == "seller", SyncRun.target_id == phone),
        ),
        "tasks": _retire_tasks(session, phone, scan_ids),
    }
    # Drop every pointer to this account, offers included.
    #
    # `Offer` was missing from this list, and a dangling id is worse than none on SQLite: an
    # INTEGER PRIMARY KEY reuses the rowid of a deleted row, so the next account connected
    # after this one can be handed the same id — and silently inherit its predecessor's
    # sales. NULL is the honest value. It means "earned through an account this app no longer
    # holds", which is exactly what happened, and what the Buyers and Sales pages now say.
    #
    # The sale itself stays, as the docstring above promises. It loses only the pointer.
    for model in (BuyerChannelPost, SellRun, Offer):
        session.execute(
            update(model).where(model.seller_account_id == row.id).values(seller_account_id=None)
        )
    session.delete(row)
    session.flush()

    session_file = _retire_session_files(phone)
    audit.record(
        session,
        action="seller.deleted",
        actor=actor,
        entity_type="seller",
        entity_id=phone,
        after={"phone_masked": mask(phone), "removed": removed, "session_file": session_file},
        note="the Telegram session was not revoked; the session file was quarantined, not "
        "destroyed",
    )
    log.info("seller.deleted", phone=mask(phone), removed=removed, session_file=session_file)
    return {"deleted": phone, "removed": removed, "session_file": session_file}


def _purge(session: Session, statement) -> int:
    return int(session.execute(statement).rowcount or 0)


def _retire_tasks(session: Session, phone: str, scan_ids: list[int]) -> int:
    """Mark what is still queued for this account dead, so the worker never dials for an
    account that no longer exists. The same soft-cancel the scan uses: a task is never
    deleted, only closed with its reason."""
    from ..domain.states import TaskState
    from ..infra.models import Task

    count = 0
    for task in session.scalars(
        select(Task).where(
            Task.kind.in_(["seller_sync", "seller_history_sync", "seller_conversation_scan"]),
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    ):
        payload = task.payload or {}
        scan_id = payload.get("scan_id")
        mine = payload.get("phone") == phone or (isinstance(scan_id, int) and scan_id in scan_ids)
        if not mine:
            continue
        task.withdraw("account deleted")
        count += 1
    return count


def _retire_session_files(phone: str) -> str:
    """Move the session out of the sellers directory, and drop the cached photo.

    Moved, not deleted: the auth key inside a session file *is* an authorisation, and the
    one rule of this codebase is that such a thing is destroyed exactly once, on a confirmed
    sale, by one call site — not as a side effect of tidying a screen. Quarantine keeps it
    inert and recoverable. Returns ``quarantined`` · ``absent`` · ``left_in_place`` (a
    client still had the file open — Windows refuses the move; the row is gone regardless).
    """
    from contextlib import suppress
    from pathlib import Path

    from ..config import get_settings

    with suppress(OSError):
        seller_photo_path(phone).unlink(missing_ok=True)
    source = Path(seller_session_path(phone))
    if not source.exists():
        return "absent"
    target_dir = get_settings().quarantine_dir / "seller_session"
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        for suffix in ("", "-journal"):
            path = Path(f"{source}{suffix}")
            if path.exists():
                path.replace(target_dir / f"{phone}-{stamp}.session{suffix}")
    except OSError as exc:
        log.warning("seller.session_file_kept", phone=phone, error=str(exc)[:200])
        return "left_in_place"
    return "quarantined"


async def cancel_login(login_id: str) -> None:
    pending = _pending.pop(login_id, None)
    if pending is not None:
        await _discard(pending)


def pending_count() -> int:
    return len(_pending)
