"""Clearing a cloud password we do not hold (**D59**).

Four of the six *Waiting* accounts on the operator's machine were TG GET refusals for a
password: the buyer signed in with our code and Telegram asked it for the account's cloud
(two-step) password, which the sidecar said did not exist and which nobody here holds. The
readiness check for exactly this (**R2**) stayed green, because ``twofa_present`` was only
ever written by the importer. Verification now asks Telegram (``has_cloud_password``), and
this module is the way out.

Telegram's own procedure, from the account's own signed-in session: ``account.resetPassword``
starts a seven-day timer (any device that knows the password can decline it meanwhile); asked
again after the date, it removes the password. The account waits as *Waiting · twofa_reset*
with the date, the hourly sweep asks again on the day, and only Telegram's *ok* puts it back —
sellable, and re-verified.

Never destructive to the credential: the session stays signed in throughout, nothing is
logged out, and cancelling is one call. What it removes is somebody else's password on an
account that is ours to sell, which is the same argument as **D57**.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError
from ..domain.states import AccountDisposition, Availability, TaskState
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Task
from ..infra.telegram import get_gateway
from ..infra.telegram.gateway import iso_utc
from . import audit, inventory

log = get_logger("twofa")

#: What a Waiting row parked here is waiting for (`accounts.waiting_kind`).
WAITING_KIND = "twofa_reset"

#: Telegram's timer, when it gives no date.
DEFAULT_WAIT = timedelta(days=7)

#: How long a refused reset waits before it is asked again, when Telegram names no date.
RETRY_WAIT = timedelta(days=1)

#: What Telegram says when the account itself is frozen. There is no typed error for it —
#: Telethon raises the server's own sentence — so the sentence is what this matches on.
#:
#: It is a **verdict, not a failure**: a frozen account will refuse this call for as long as it
#: is frozen, and asking again is the one thing that cannot help. On this installation it cost
#: 17 dead tasks and 32 clicks across 19 accounts, one of them clicked six times, because a
#: dead task is silent and the button that produced it looks identical afterwards.
FROZEN_MARKERS = ("frozen account", "frozen accounts", "frozen_method_invalid")


def is_frozen_refusal(error: BaseException | str) -> bool:
    """Is this Telegram saying *the account is frozen* rather than *the call went wrong*?"""
    text = str(error).lower()
    return any(marker in text for marker in FROZEN_MARKERS)


def queue_reset(session: Session, account: Account, *, reason: str) -> bool:
    """One open reset task per account. Says whether this call created it."""
    from ..worker import enqueue

    open_task = session.scalar(
        select(Task).where(
            Task.kind == "reset_cloud_password",
            Task.account_id == account.id,
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    )
    if open_task is not None:
        return False
    enqueue(
        session,
        "reset_cloud_password",
        {"phone": account.phone, "reason": reason},
        account_id=account.id,
    )
    return True


def request_reset(session: Session, phone: str, *, actor: str) -> Task:
    """The drawer's button: ask Telegram to remove the password, now, as a task."""
    from ..worker import enqueue

    account = inventory.get_account(session, phone)
    if account.availability is Availability.SOLD:
        raise ConflictError("A sold account is not ours to touch.")
    if not account.twofa_present:
        raise ConflictError("Telegram lists no cloud password on this account.")
    audit.record(
        session,
        action="account.cloud_password_reset_requested",
        actor=actor,
        entity_type="account",
        entity_id=phone,
        after={"password_stored": account.twofa_password_enc is not None},
    )
    return enqueue(
        session,
        "reset_cloud_password",
        {"phone": account.phone, "reason": "asked for from the drawer"},
        account_id=account.id,
    )


def request_cancel(session: Session, phone: str, *, actor: str) -> Task:
    from ..worker import enqueue

    account = inventory.get_account(session, phone)
    if account.waiting_kind != WAITING_KIND:
        raise ConflictError("No cloud-password reset is pending for this account.")
    audit.record(
        session,
        action="account.cloud_password_reset_cancel_requested",
        actor=actor,
        entity_type="account",
        entity_id=phone,
    )
    return enqueue(
        session,
        "cancel_cloud_password_reset",
        {"phone": account.phone},
        account_id=account.id,
    )


async def _open(phone: str, owner: str):
    from . import verification

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        if account.availability is Availability.SOLD:
            raise ConflictError("A sold account is not ours to touch.")
        if not verification._acquire_lease(session, account, owner):
            raise ConflictError(f"{phone} is already leased by {account.lease_owner}.")
        credential = verification.build_credential(session, account)
    return await get_gateway().account_session(credential)


def _release(phone: str) -> None:
    from . import verification

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        if account is not None:
            verification._release_lease(account)


async def reset_task(phone: str, *, owner: str, reason: str) -> dict:
    """Ask Telegram once, and give every answer somewhere to go.

    ``ok`` clears the flag and puts the account back · ``wait`` parks it with Telegram's date ·
    ``retry`` parks it with the date Telegram named for the next attempt · **a frozen account
    is filed as frozen**, because that answer will not change by being asked again.

    The last two are §222. Before it, ``retry`` audited a line and left the account
    ``locked_2fa`` — where the hourly sweep would ask again within the hour, ignoring the date
    Telegram had just given — and a frozen account raised, burned three attempts, died silently
    and left the button looking exactly as it had before.
    """
    client = await _open(phone, owner)
    try:
        outcome = await client.reset_cloud_password()
    except Exception as exc:
        if not is_frozen_refusal(exc):
            raise
        # Telegram's own verdict on the account, which is the same argument **D69** already
        # accepted for `dead` and `banned`: a fate the operator would otherwise have to read
        # off a dead task and apply by hand.
        with session_scope() as session:
            account = inventory.get_account(session, phone)
            _file_frozen(session, account, str(exc), actor=owner)
        log.info("twofa.reset_frozen", phone=phone)
        return {"phone": phone, "state": "frozen", "until": None}
    finally:
        await client.close()
        _release(phone)

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        if outcome.state == "ok":
            account.twofa_present = False
            # A password we held, if any, is gone with the reset.
            account.twofa_password_enc = None
            account.updated_at = utcnow()
            if account.availability in (Availability.QUARANTINED, Availability.LOCKED_2FA):
                inventory.set_availability(
                    session,
                    account,
                    Availability.SELLABLE,
                    reason="the cloud password was reset",
                    actor=owner,
                )
            from ..worker import enqueue

            enqueue(
                session,
                "verify_account",
                {"phone": phone},
                idempotency_key=f"verify:{phone}:{utcnow():%Y%m%d%H%M}",
                account_id=account.id,
            )
            audit.record(
                session,
                action="account.cloud_password_reset",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={"reason": reason},
            )
            log.info("twofa.reset_done", phone=phone)
        elif outcome.state == "wait":
            until = outcome.until or utcnow() + DEFAULT_WAIT
            park(session, account, until, actor=owner)
            log.info("twofa.reset_waiting", phone=phone, until=until)
        else:
            audit.record(
                session,
                action="account.cloud_password_reset_refused",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={"retry_at": iso_utc(outcome.until), "reason": reason},
            )
            # A refusal with a date is a wait like any other, and parking it is what stops the
            # hourly sweep asking again inside the hour against the date Telegram just named.
            until = outcome.until or utcnow() + RETRY_WAIT
            park(session, account, until, actor=owner)
            log.info("twofa.reset_refused", phone=phone, retry_at=until)
    return {"phone": phone, "state": outcome.state, "until": iso_utc(outcome.until)}


def _file_frozen(session: Session, account: Account, sentence: str, *, actor: str) -> None:
    """Telegram refuses this call on a frozen account: file the fate, with its own words.

    ``AccountDisposition.FROZEN`` already means exactly this — *"Refused as frozen … or
    Telegram's own account freeze"* — so the tab, the filter and the Status column need no new
    word, and the account leaves the 2FA worklist it can never come out of on its own.
    """
    note = f"{utcnow():%Y-%m-%d %H:%M}Z — Telegram: {sentence.strip()}"
    account.notes = f"{account.notes.rstrip()}\n{note}" if account.notes else note
    inventory.set_availability(
        session,
        account,
        Availability.QUARANTINED,
        reason="Telegram refuses a cloud-password reset on a frozen account",
        disposition=AccountDisposition.FROZEN,
        actor=actor,
    )
    audit.record(
        session,
        action="account.cloud_password_reset_refused",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        after={"verdict": "frozen", "telegram": sentence.strip()[:300]},
    )


def automatic() -> bool:
    """Is the app allowed to start a reset on its own? (Site Settings → Selling.)"""
    from . import app_settings

    return bool(app_settings.value("clear_cloud_passwords_automatically"))


def sweep(session: Session, *, limit: int = 25) -> dict:
    """**Start** the reset for every account stuck behind a cloud password we do not hold.

    The missing first step, and the whole of §222. Everything after it already ran itself —
    Telegram's date parks the account, `possession.sweep` asks again on the day, an *ok* puts it
    back sellable and re-verifies it — but *nothing started it*. An account that verification
    had just found a password on sat in ``locked_2fa`` until a person opened its drawer and
    clicked, which on this installation meant five accounts that had *never* been started down
    the path at all, and then 32 clicks across 19 accounts once they were.

    Nothing dials here: each account gets its own task, exactly as the possession sweep does.

    Self-limiting by construction. An account leaves ``locked_2fa`` the moment its reset is
    parked, completed or filed as frozen, so a number can only be picked up here once per
    outcome — there is no retry counter to keep, and no way for this to spin.
    """
    if not automatic():
        return {"queued": [], "skipped": "switched off"}

    candidates = session.scalars(
        select(Account)
        .where(
            Account.deleted_at.is_(None),
            Account.availability == Availability.LOCKED_2FA,
            Account.twofa_present.is_(True),
            # A password we *hold* is not this problem: the account can be signed into, and
            # `R2`'s gap is about the ones nobody here has.
            Account.twofa_password_enc.is_(None),
        )
        .order_by(Account.id)
        .limit(limit)
    ).all()

    queued: list[str] = []
    for account in candidates:
        if queue_reset(session, account, reason="the hourly sweep found a password in the way"):
            queued.append(account.phone)
    if queued:
        log.info("twofa.sweep", queued=len(queued))
    return {"queued": queued, "skipped": ""}


def park(session: Session, account: Account, until: datetime, *, actor: str) -> None:
    """Waiting · twofa_reset, until the date Telegram named. The sweep asks again then."""
    inventory.set_availability(
        session,
        account,
        Availability.QUARANTINED,
        reason=(
            f"cloud-password reset requested; Telegram completes it at {until:%Y-%m-%d %H:%M} UTC"
        ),
        disposition=AccountDisposition.WAITING,
        actor=actor,
        until=until,
        kind=WAITING_KIND,
    )


async def cancel_task(phone: str, *, owner: str) -> dict:
    client = await _open(phone, owner)
    try:
        await client.cancel_cloud_password_reset()
    finally:
        await client.close()
        _release(phone)
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        if account.waiting_kind == WAITING_KIND:
            # Back to where a password-bearing account belongs: locked, not sellable.
            inventory.set_availability(
                session,
                account,
                Availability.LOCKED_2FA if account.twofa_present else Availability.SELLABLE,
                reason="the cloud-password reset was cancelled",
                actor=owner,
            )
        audit.record(
            session,
            action="account.cloud_password_reset_cancelled",
            actor=owner,
            entity_type="account",
            entity_id=phone,
        )
    return {"phone": phone, "state": "cancelled"}
