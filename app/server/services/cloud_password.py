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

from sqlalchemy import and_, case, not_, or_, select
from sqlalchemy.orm import Session

from ..domain.errors import BuyersNumberError, ConflictError, NoExitError
from ..domain.states import AccountDisposition, Availability, Liveness, TaskState
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Task
from ..infra.telegram import account_frozen
from ..infra.telegram.gateway import iso_utc
from . import audit, inventory, outcomes

log = get_logger("twofa")

#: What a Waiting row parked here is waiting for (`accounts.waiting_kind`).
WAITING_KIND = "twofa_reset"

#: Telegram's timer, when it gives no date.
DEFAULT_WAIT = timedelta(days=7)

#: How long a refused reset waits before it is asked again, when Telegram names no date.
RETRY_WAIT = timedelta(days=1)


def _note(account: Account, said: str) -> None:
    """Append one dated line to the row, in the shape every other note on it uses.

    The selling path has written its buyers' own sentences here since §158; this path wrote
    nothing, so an account that left *Active* for a week and came back explained itself
    only in the audit trail and the task table — neither of which is a column on Inventory.

    Appended, never assigned: `importing` destroyed an operator's own note that way once
    (§198), and the rule that came out of it holds everywhere.
    """
    line = f"{utcnow():%Y-%m-%d %H:%M}Z — Cloud password: {' '.join(said.split())}"
    account.notes = f"{account.notes.rstrip()}\n{line}" if account.notes else line


def _queue_clear(session: Session, account: Account, *, actor: str) -> bool:
    """Clear the account's own data, now that Telegram has let it go. Says whether it queued.

    **On the *ok*, not on arrival**, and that is the operator's own call. A number parked in
    *2FA Waiting* has not come back yet: the next attempt may be refused again, or answered
    with a freeze, and photos, contacts and chats do not come back once cleared. On the *ok*
    the account is about to be offered, so the clear is the last step before it goes out.

    The drawer's own :func:`scrubbing.queue`, not a second path to the same work: it dedupes
    against an unfinished clear, writes the audit line, and refuses the states a clear must
    never touch.

    **A clear that cannot be queued never un-does the reset.** Telegram has already removed
    the password by the time this runs; a `ConflictError` here — the account was taken into a
    sale between the two — is a fact to log, not a reason to fail a task whose real work is
    done and whose retry would ask Telegram to remove a password that is already gone.
    """
    from . import scrubbing

    try:
        scrubbing.queue(session, account.phone, actor=actor)
    except ConflictError as exc:
        log.info("twofa.clear_not_queued", phone=account.phone, reason=str(exc))
        return False
    return True


def found_at_verification(session: Session, account: Account, *, actor: str) -> bool:
    """The dial that proved the account signs in also found a password nobody here holds.

    Verification has just parked the row as ``locked_2fa`` (**D84**). Two things are owed at
    that moment and neither should wait for a person: the **row says so** — one dated line
    in the shape every other note on it uses — and the **reset starts now**, through the
    sweep's own door, rather than up to an hour later when the sweep next runs. The sweep
    stays as the safety net; this is the common case arriving on time.

    Nothing dials here. Says whether a reset was queued: ``False`` when the switch is off or
    one is already open.
    """
    if not automatic():
        queued, said = False, "found at verification; the automatic reset is switched off"
    elif queue_reset(session, account, reason="found at verification"):
        queued, said = True, "found at verification; reset queued"
    else:
        # Why not, in the check's own words. This read *a reset is already queued* whatever
        # the reason, and on the owner's PC fifty rows said so with no reset queued for any
        # of them (2026-11-29): the hourly sweep is what starts it then.
        decision = reset_eligibility(session, account)
        queued = False
        said = (
            "found at verification; a reset is already queued"
            if decision["status"] == "already_active"
            else f"found at verification; no reset queued yet: {decision['reason']}"
        )
    _note(account, said)
    audit.record(
        session,
        action="account.cloud_password_found",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        after={"reset_queued": queued, "automatic": automatic()},
    )
    log.info("twofa.found_at_verification", phone=account.phone, reset_queued=queued)
    return queued


def _another_task(session: Session, account: Account, *, but: str) -> Task | None:
    """A task queued or running for this account that is neither of kind ``but`` nor the task
    asking.

    Two tasks never dial one account, so a reset or a removal is not queued beside another
    task of the account's. But the one that asks is not *another*: both are queued from inside
    the verification that found the password, and the reset from inside the removal whose
    password Telegram refused, and each of those is a task running on that very account. Asked
    without this, every one of them refused itself, and the reset and the removal were left
    for the hourly sweep: an hour, for a number that could be on sale in seconds (the owner's
    import of 2026-11-29 parked fifty, and half an hour on none had a reset queued).

    The task asking has finished its own dial and given the account's lease back by then, and
    what it queues waits its turn on the account like any other (**B23**).
    """
    from ..worker import current_task_id

    others = select(Task).where(
        Task.account_id == account.id,
        Task.kind != but,
        Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
    )
    asking = current_task_id()
    if asking is not None:
        others = others.where(Task.id != asking)
    return session.scalar(others.limit(1))


def held_found_at_verification(session: Session, account: Account, *, actor: str) -> bool:
    """The dial proved the account signs in, a cloud password stands, and **we hold it** (todo §29).

    Every buyer refuses or stops for two-step even when the password is stored here, so a held
    password is removed right away under the same automatic switch that starts seven-day resets
    for unheld ones. Until it is gone, readiness holds the number back.

    Nothing dials here. Says whether a removal was queued: ``False`` when the switch is off or
    one is already open.
    """
    if not automatic():
        log.info("twofa.held_found_at_verification", phone=account.phone, removal_queued=False)
        return False
    queued = queue_removal(session, account, reason="held password found at verification")
    if queued:
        _note(account, "held password found at verification; removal queued")
        audit.record(
            session,
            action="account.cloud_password_removal_queued",
            actor=actor,
            entity_type="account",
            entity_id=account.phone,
            after={"automatic": True},
        )
    log.info("twofa.held_found_at_verification", phone=account.phone, removal_queued=queued)
    return queued


def _decrypt_held_password(account: Account) -> str | None:
    """Return the held cloud password in clear for Telegram, or ``None`` if absent/empty."""
    if account.twofa_password_enc is None:
        return None
    from ..infra.secrets import secret_box

    raw = secret_box.decrypt(
        account.twofa_password_enc,
        table="accounts",
        column="twofa",
        row=account.phone,
    )
    if not raw:
        return None
    text = raw.decode("utf-8").strip()
    return text or None


def _waits_for_its_reset(account: Account) -> bool:
    """Set aside by this module's own reset (:func:`park`), and by nothing since."""
    return (
        account.disposition is AccountDisposition.WAITING and account.waiting_kind == WAITING_KIND
    )


def _set_aside_since(session: Session, account: Account) -> dict | None:
    """What the door asked, asked again when the job runs. The answer for a number that was set
    aside meanwhile, or ``None`` when the job may go on.

    A job can run a day after it was queued: Telegram puts a removal off, and a locked vault or
    an account in use holds any task back. By then the number can be **with a buyer**, or a
    buyer may have it (**D98**, **D140**). The password can be the buyer's own, and the end of
    the job would put the number back in stock. So it is refused as any dial of a buyer's
    number is, which the worker files as an answer and does not try again.

    Or a person, or a buyer's reply, **set it aside**. A password that is gone does not undo
    that, and the end of the job used to: *set aside* became *not checked yet*, and the check
    after it put the number on sale (2026-12-26). Once it is released, the hourly pass asks for
    the removal or the reset again by itself.
    """
    from . import possession

    who = possession.with_a_buyer(session, account)
    if who is not None:
        raise BuyersNumberError(f"{who}. Its cloud password is not ours to touch.")
    if account.availability is not Availability.QUARANTINED or _waits_for_its_reset(account):
        return None
    said = f"{account.phone} was set aside after this was asked for, and it is left there."
    log.info("twofa.set_aside_since", phone=account.phone)
    return {
        "phone": account.phone,
        "state": "set_aside",
        "until": None,
        "skipped": True,
        "reason": said,
    }


def removal_eligibility(session: Session, account: Account) -> dict:
    """Shared conservative check for removing a standing cloud password with the held one."""
    from . import possession

    now = utcnow()

    def blocked(reason: str) -> dict:
        return {"status": "blocked", "reason": reason, "task_id": None, "task_state": None}

    if account.liveness in (Liveness.BANNED, Liveness.DEAD) or account.disposition in (
        AccountDisposition.BANNED,
        AccountDisposition.DEAD,
        AccountDisposition.DELETED,
    ):
        return blocked(
            "Telegram marked this account banned or dead; removing the password cannot restore it."
        )
    if account.disposition is AccountDisposition.FROZEN:
        return blocked(
            "Frozen accounts must remain quarantined; removing the password cannot clear a freeze."
        )
    if account.availability is Availability.SOLD:
        return blocked("Sold accounts are not eligible for password removal.")
    if account.availability is Availability.OFFERED:
        return blocked("An account currently offered to a buyer cannot have its password removed.")
    who = possession.with_a_buyer(session, account)
    if who is not None:
        return blocked(f"{who}. Its cloud password is not ours to remove.")
    if account.twofa_wall:
        return blocked(
            "This session was saved at the cloud-password wall and never signed in; it cannot "
            "remove its password from inside the session."
        )
    if not account.twofa_present:
        return blocked("No cloud password is set on this account.")
    if account.twofa_password_enc is None:
        return blocked("No cloud password is stored here — use the seven-day reset instead.")
    if account.liveness is not Liveness.ALIVE:
        return blocked(
            "A verified, signed-in Telegram session is required before removing the cloud password."
        )
    if account.availability not in (Availability.SELLABLE, Availability.LOCKED_2FA):
        return blocked(
            f"An account in {account.availability.value} state is not eligible for password removal."
        )
    open_removal = session.scalar(
        select(Task).where(
            Task.kind == "remove_cloud_password",
            Task.account_id == account.id,
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    )
    if open_removal is not None:
        return {
            "status": "already_active",
            "reason": "A cloud-password removal task is already queued or running.",
            "task_id": open_removal.id,
            "task_state": open_removal.state.value,
        }
    if not account.dialable:
        return blocked("The account has no usable Telegram session credentials.")
    if account.proxy_id is None:
        return blocked(NoExitError.for_phone(account.phone).message)
    if account.lease_until is not None and account.lease_until > now:
        return blocked("Another operation currently holds this account; retry after it finishes.")
    conflicting_task = _another_task(session, account, but="remove_cloud_password")
    if conflicting_task is not None:
        return blocked("Another account task is queued or running; retry after it finishes.")
    return {"status": "eligible", "reason": None, "task_id": None, "task_state": None}


def queue_removal(session: Session, account: Account, *, reason: str) -> bool:
    """Queue held-password removal if eligible; idempotent across open tasks."""
    from ..worker import enqueue

    if removal_eligibility(session, account)["status"] != "eligible":
        return False
    enqueue(
        session,
        "remove_cloud_password",
        {"phone": account.phone, "reason": reason},
        account_id=account.id,
    )
    return True


def request_removal(session: Session, phone: str, *, actor: str) -> Task:
    """Drawer / operator button: remove the standing cloud password using the held one."""
    from ..worker import enqueue

    account = inventory.get_account(session, phone)
    decision = removal_eligibility(session, account)
    if decision["status"] == "already_active":
        if decision["task_id"] is not None:
            task = session.get(Task, decision["task_id"])
            if task is not None:
                return task
        raise ConflictError(decision["reason"])
    if decision["status"] != "eligible":
        raise ConflictError(decision["reason"])
    audit.record(
        session,
        action="account.cloud_password_removal_requested",
        actor=actor,
        entity_type="account",
        entity_id=phone,
    )
    return enqueue(
        session,
        "remove_cloud_password",
        {"phone": account.phone, "reason": "asked for by an operator"},
        account_id=account.id,
    )


async def remove_task(phone: str, *, owner: str, reason: str) -> dict:
    """Remove a standing cloud password immediately using the held password.

    ``ok`` / ``none`` clears ``twofa_present`` and ``twofa_password_enc``, queues re-verification
    (and automatic clearing when enabled). ``wrong_password`` drops the wrong stored blob, parks
    the account in ``locked_2fa``, and queues the seven-day reset when automatic is on. ``retry``
    defers the task cleanly past Telegram's wait via :class:`worker.NotYet`.
    """
    from ..worker import NotYet
    from . import possession

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        if account.availability is Availability.SOLD:
            raise ConflictError("A sold account is not ours to touch.")
        aside = _set_aside_since(session, account)
        if aside is not None:
            return aside
        if not account.twofa_present:
            return {"phone": phone, "state": "none", "until": None}
        password = _decrypt_held_password(account)
        if not password:
            # No usable held password on the row — fall back to 2FA Waiting / reset.
            account.twofa_password_enc = None
            if account.availability is Availability.SELLABLE:
                inventory.set_availability(
                    session,
                    account,
                    Availability.LOCKED_2FA,
                    reason="stored cloud password was empty — moved to 2FA Waiting",
                    actor=owner,
                )
            return {"phone": phone, "state": "wrong_password", "until": None}

    try:
        client = await _open(phone, owner)
    except Exception as exc:
        from . import verification

        verification.release_lease_held_by(phone, owner)
        if not possession.session_revoked(exc):
            raise
        with session_scope() as session:
            account = inventory.get_account(session, phone)
            from ..worker import enqueue

            enqueue(
                session,
                "verify_account",
                {"phone": phone},
                idempotency_key=f"verify:{phone}:{utcnow():%Y%m%d%H}",
                account_id=account.id,
            )
        log.warning("twofa.remove_session_revoked", phone=phone, error=str(exc)[:160])
        return {"phone": phone, "state": "revoked", "until": None}
    try:
        outcome = await client.remove_cloud_password(password)
    except Exception as exc:
        if not account_frozen(exc):
            raise
        with session_scope() as session:
            account = inventory.get_account(session, phone)
            outcomes.file_telegram_freeze(session, account, str(exc), actor=owner)
        log.info("twofa.remove_frozen", phone=phone)
        return {"phone": phone, "state": "frozen", "until": None}
    finally:
        await client.close()
        _release(phone)

    if outcome.state == "retry":
        until = outcome.until or utcnow() + RETRY_WAIT
        with session_scope() as session:
            account = inventory.get_account(session, phone)
            _note(
                account,
                f"Telegram asked to wait before removing the held password; retrying after "
                f"{until:%d %b %H:%M}Z",
            )
            audit.record(
                session,
                action="account.cloud_password_removal_deferred",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={"retry_at": iso_utc(until), "reason": reason},
            )
        log.info("twofa.remove_deferred", phone=phone, retry_at=until)
        raise NotYet(
            f"Telegram asked to wait before removing the cloud password (until {until:%H:%M} UTC)",
            until=until,
        )

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        if outcome.state in ("ok", "none"):
            account.twofa_present = False
            account.twofa_password_enc = None
            account.updated_at = utcnow()
            if account.availability is Availability.LOCKED_2FA or _waits_for_its_reset(account):
                inventory.set_availability(
                    session,
                    account,
                    Availability.UNVERIFIED,
                    reason="cloud password removed — re-verifying before it can sell",
                    actor=owner,
                )
            from ..worker import enqueue
            from . import scrubbing

            enqueue(
                session,
                "verify_account",
                {"phone": phone},
                idempotency_key=f"verify:{phone}:{utcnow():%Y%m%d%H%M}",
                account_id=account.id,
            )
            cleared = (
                _queue_clear(session, account, actor=owner) if scrubbing.automatic() else False
            )
            audit.record(
                session,
                action="account.cloud_password_removed",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={"state": outcome.state, "reason": reason, "clear_queued": cleared},
            )
            said = (
                "removed with the held password; re-verifying"
                if outcome.state == "ok"
                else "none set on Telegram; cleared flag and re-verifying"
            )
            _note(account, said + (", clearing data" if cleared else ""))
            log.info("twofa.remove_done", phone=phone, state=outcome.state, clear_queued=cleared)
        else:
            # wrong_password: the stored password did not match Telegram; drop it and fall back
            # to the seven-day reset path.
            account.twofa_password_enc = None
            account.updated_at = utcnow()
            if account.availability in (Availability.SELLABLE, Availability.UNVERIFIED):
                inventory.set_availability(
                    session,
                    account,
                    Availability.LOCKED_2FA,
                    reason="held cloud password was refused by Telegram — falling back to 7-day reset",
                    actor=owner,
                )
            reset_queued = False
            if automatic():
                reset_queued = queue_reset(
                    session, account, reason="held cloud password was refused by Telegram"
                )
            _note(
                account,
                "held password refused by Telegram; cleared and moved to 2FA Waiting"
                + ("; 7-day reset queued" if reset_queued else ""),
            )
            audit.record(
                session,
                action="account.cloud_password_wrong",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={"reason": reason, "reset_queued": reset_queued},
            )
            log.warning("twofa.remove_wrong_password", phone=phone, reset_queued=reset_queued)
    return {"phone": phone, "state": outcome.state, "until": iso_utc(outcome.until)}


def password_step_said(*, held: bool) -> str:
    """What the row says when Telegram stopped the session at the password step. A function of
    its own so the browser's note reader can be held to the exact words (`notes.ts`)."""
    return "Telegram: the session stopped at the password step. " + (
        "The password is held — the session can be finished with it; nothing was reset."
        if held
        else "No password is held here, so it cannot be signed in, and Telegram's reset "
        "needs a signed-in session. Parked in 2FA Waiting."
    )


def stopped_at_password_step(session: Session, account: Account, *, actor: str) -> None:
    """Telegram said the session stopped at the cloud-password step (todo.md §2a).

    It used to be filed **dead** — Telethon reports every 401 as "not authorised" — and is now
    parked in 2FA Waiting instead, which is where the operator decided it belongs. Nothing dials
    and nothing is reset here: Telegram's seven-day reset needs a signed-in session, which this
    is not. The row says which of the two cases it is, because they want different people:
    with no password here it is a wall, and with the password held it can be finished with it.
    """
    held = account.twofa_password_enc is not None
    _note(account, password_step_said(held=held))
    audit.record(
        session,
        action="account.password_step",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        after={"password_held": held},
    )
    log.info("twofa.stopped_at_password_step", phone=account.phone, password_held=held)


def park_gap_rows(session: Session, *, limit: int = 25, actor: str = "scheduler") -> list[str]:
    """A ``sellable`` row carrying a password nobody holds is moved to ``locked_2fa``.

    Belt and braces under **D84**: verification no longer writes that combination, and the
    migration that came with it repaired the rows already written. This is for whatever
    else might write it — a fact about *state*, so it runs whether or not the reset is
    automatic. On the operator's laptop 29 rows had been through this state; none were left
    in it by the time it was fixed, because 24 had died and five had been found by a buyer.
    """
    rows = session.scalars(
        select(Account)
        .where(
            Account.deleted_at.is_(None),
            Account.availability == Availability.SELLABLE,
            Account.twofa_present.is_(True),
            Account.twofa_password_enc.is_(None),
            # A session saved at the cloud-password wall is parked by nothing here: the way
            # out of 2FA Waiting is the seven-day reset, and it was never signed in, so
            # moving it there would only put it in a queue it can never leave (§240).
            Account.twofa_wall.is_(False),
        )
        .order_by(Account.id)
        .limit(limit)
    ).all()
    parked: list[str] = []
    for account in rows:
        inventory.set_availability(
            session,
            account,
            Availability.LOCKED_2FA,
            reason="a cloud password stands on it that nobody here holds",
            actor=actor,
        )
        _note(account, "found on the row; moved to 2FA Waiting")
        parked.append(account.phone)
    if parked:
        log.info("twofa.parked_gap_rows", count=len(parked))
    return parked


def _due_reask_decision(session: Session, account: Account, now: datetime) -> dict:
    """The gate for the day-seven re-ask the possession sweep makes (review I1).

    The second ask is a dial and nothing more: the account's first-request preconditions
    (LOCKED_2FA, the cloud-password gap) are long behind it, and the terminal fates are checked
    before this is reached. So this shares only the dial-safety checks with the first request —
    a reset not already queued or running, a session to dial, an exit to dial through (review
    T2), a free lease, no other task in the way — and clears the account for the reset otherwise.
    """

    def blocked(reason: str) -> dict:
        return {"status": "blocked", "reason": reason, "task_id": None, "task_state": None}

    open_reset = session.scalar(
        select(Task).where(
            Task.kind == "reset_cloud_password",
            Task.account_id == account.id,
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    )
    if open_reset is not None:
        # The ask is already back in the queue — the sweep ran twice before the task leased, or
        # an operator pressed the button. One open reset per account, due or not (§222).
        return {
            "status": "already_active",
            "reason": "A cloud-password reset task is already queued or running.",
            "task_id": open_reset.id,
            "task_state": open_reset.state.value,
        }
    if account.twofa_wall:
        return blocked(
            "This session was saved at the cloud-password wall and never signed in; it cannot request a reset."
        )
    if not account.dialable:
        return blocked("The account has no usable Telegram session credentials.")
    if account.proxy_id is None:
        # Review T2: a reset leaves from this machine's own IP without an exit. The sweep would
        # otherwise re-queue a dial Telegram refuses, every hour, for every such account.
        return blocked(NoExitError.for_phone(account.phone).message)
    if account.lease_until is not None and account.lease_until > now:
        return blocked("Another operation currently holds this account; retry after it finishes.")
    conflicting_task = _another_task(session, account, but="reset_cloud_password")
    if conflicting_task is not None:
        return blocked("Another account task is queued or running; retry after it finishes.")
    return {"status": "eligible", "reason": None, "task_id": None, "task_state": None}


def a_reset_is_coming():
    """Accounts whose seven-day reset is running, or that the hourly sweep asks one for.

    For the report of an import, which promised it to every number in 2FA Waiting (review of
    2026-12-26). A session saved at the password wall cannot ask for one, and a number that
    has waited there since its import was never dialled, which :func:`reset_eligibility` asks
    for first.
    """
    return or_(
        and_(
            Account.availability == Availability.QUARANTINED,
            Account.waiting_kind == WAITING_KIND,
        ),
        and_(
            Account.availability == Availability.LOCKED_2FA,
            Account.liveness == Liveness.ALIVE,
            Account.twofa_present.is_(True),
            Account.twofa_password_enc.is_(None),
            Account.twofa_wall.is_(False),
        ),
    )


def reset_eligibility(session: Session, account: Account) -> dict:
    """Return the shared, conservative decision used by previews and both queue paths."""
    from . import possession

    now = utcnow()

    def blocked(reason: str) -> dict:
        return {"status": "blocked", "reason": reason, "task_id": None, "task_state": None}

    if account.liveness in (Liveness.BANNED, Liveness.DEAD) or account.disposition in (
        AccountDisposition.BANNED,
        AccountDisposition.DEAD,
        AccountDisposition.DELETED,
    ):
        return blocked(
            "Telegram marked this account banned or dead; a password reset cannot restore it."
        )
    if account.disposition is AccountDisposition.FROZEN:
        return blocked(
            "Frozen accounts must remain quarantined; a password reset cannot clear a freeze."
        )
    if account.availability is Availability.SOLD:
        return blocked("Sold accounts are not eligible for a reset.")
    if account.availability is Availability.OFFERED:
        return blocked("An account currently offered to a buyer cannot be reset.")
    who = possession.with_a_buyer(session, account)
    if who is not None:
        # The password can be the buyer's own, set after it took the number (**D140**). A buyer
        # that may have it is asked about too, not only one the books name (**D98**).
        return blocked(f"{who}. Its cloud password is not ours to reset.")
    if account.waiting_kind == WAITING_KIND:
        # ``park`` set this: the account is Waiting · twofa_reset until the date Telegram named
        # (``waiting_until``). Two situations wear that one state. While the date is still ahead
        # the timer is running and a second ask would only start another — leave it alone. Once
        # the date has passed the account is *due*, and this is exactly the day-seven ask the
        # possession sweep makes to finish the reset. Until 2026-11-12 this branch answered both
        # the same way, so the second ask was refused as a duplicate of the wait it was meant to
        # end and the account waited past its date for ever (review I1).
        if account.waiting_until is None or account.waiting_until > now:
            return {
                "status": "already_active",
                "reason": "Telegram's cloud-password reset is already waiting; do not start another timer.",
                "task_id": None,
                "task_state": None,
            }
        # Due. The lock-state preconditions below (LOCKED_2FA, the cloud-password gap) are behind
        # this account — it is quarantined and waiting, not locked — so only a reset already in
        # flight, or a reason the dial itself cannot go out, may stop the second ask. The
        # terminal fates (banned, dead, frozen, sold, offered) were checked above.
        return _due_reask_decision(session, account, now)

    open_reset = session.scalar(
        select(Task).where(
            Task.kind == "reset_cloud_password",
            Task.account_id == account.id,
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    )
    if open_reset is not None:
        return {
            "status": "already_active",
            "reason": "A cloud-password reset task is already queued or running.",
            "task_id": open_reset.id,
            "task_state": open_reset.state.value,
        }

    if account.twofa_wall:
        return blocked(
            "This session was saved at the cloud-password wall and never signed in; it cannot request a reset."
        )
    if account.waiting_kind:
        return blocked(
            f"This account is already waiting for {account.waiting_kind}, not a cloud-password reset."
        )
    if account.availability is not Availability.LOCKED_2FA:
        return blocked(
            "The account is not in the 2FA Waiting state; refresh and verify it before retrying."
        )
    if account.liveness is not Liveness.ALIVE:
        return blocked(
            "A verified, signed-in Telegram session is required before a reset can be requested."
        )
    if (
        not account.twofa_present
        or account.twofa_password_enc is not None
        or not account.cloud_password_gap
    ):
        return blocked("Telegram's cloud-password gap is no longer eligible for reset.")
    if not account.dialable:
        return blocked("The account has no usable Telegram session credentials.")
    if account.proxy_id is None:
        # Review T2: the request is a dial, and it would leave from this machine's own IP. One
        # check here covers the drawer's preview, its button and the hourly sweep.
        return blocked(NoExitError.for_phone(account.phone).message)
    if account.lease_until is not None and account.lease_until > now:
        return blocked("Another operation currently holds this account; retry after it finishes.")

    conflicting_task = _another_task(session, account, but="reset_cloud_password")
    if conflicting_task is not None:
        return blocked("Another account task is queued or running; retry after it finishes.")
    return {"status": "eligible", "reason": None, "task_id": None, "task_state": None}


def queue_reset(session: Session, account: Account, *, reason: str) -> bool:
    """Queue only a currently eligible account; idempotent across the timer and task state."""
    from ..worker import enqueue

    if reset_eligibility(session, account)["status"] != "eligible":
        return False
    enqueue(
        session,
        "reset_cloud_password",
        {"phone": account.phone, "reason": reason},
        account_id=account.id,
    )
    return True


def request_reset(session: Session, phone: str, *, actor: str) -> Task:
    """The drawer's button or workflow: ask Telegram to remove the password, as a task.

    **One open reset per account, however many times the button is pressed.** `queue_reset`
    beside it — the hourly sweep's door — has checked for an open task since §222; this one
    did not, and on 2026-09-15 the operator pressed it a second time because the first had
    given no sign of landing (it was queued behind four clears, which is a separate fault).
    Two open resets on one number is not a harmless duplicate: each is a seven-day timer
    started at Telegram, and the second would run against an account the first had already
    cleared.

    Scoped to **open** work only, the same distinction `scrubbing.queue` documents: a reset
    that has finished or died is no longer in the way, so the button works again.
    """
    from ..worker import enqueue

    account = inventory.get_account(session, phone)
    decision = reset_eligibility(session, account)
    if decision["status"] == "already_active":
        if decision["task_id"] is not None:
            task = session.get(Task, decision["task_id"])
            if task is not None:
                return task
        raise ConflictError(decision["reason"])
    if decision["status"] != "eligible":
        raise ConflictError(decision["reason"])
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
        {"phone": account.phone, "reason": "asked for by an operator"},
        account_id=account.id,
    )


def request_cancel(session: Session, phone: str, *, actor: str) -> Task:
    from ..worker import enqueue

    account = inventory.get_account(session, phone)
    if account.waiting_kind != WAITING_KIND:
        raise ConflictError("No cloud-password reset is pending for this account.")
    inventory.refuse_a_buyers_number(account)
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
    return await verification.open_account(credential, actor=owner)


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
    from . import possession

    with session_scope() as session:
        aside = _set_aside_since(session, inventory.get_account(session, phone))
        if aside is not None:
            return aside

    try:
        client = await _open(phone, owner)
    except Exception as exc:
        # The lease `_open` took is given back whatever failed the connect: nothing is
        # dialling. Only if it is ours — when `_open` was refused because somebody else holds
        # the account, clearing the row would hand their lease away (**B23**).
        from . import verification

        verification.release_lease_held_by(phone, owner)
        if not possession.session_revoked(exc):
            raise
        # Telegram revoked the key while we connected (review T6). No reset can be asked
        # through a session that is gone, now or at the next two attempts: verification is
        # what files a dead session (**D41**), and it takes the row out of the sweep's reach.
        with session_scope() as session:
            account = inventory.get_account(session, phone)
            from ..worker import enqueue

            enqueue(
                session,
                "verify_account",
                {"phone": phone},
                idempotency_key=f"verify:{phone}:{utcnow():%Y%m%d%H}",
                account_id=account.id,
            )
        log.warning("twofa.session_revoked", phone=phone, error=str(exc)[:160])
        return {"phone": phone, "state": "revoked", "until": None}
    try:
        outcome = await client.reset_cloud_password()
    except Exception as exc:
        if not account_frozen(exc):
            raise
        # Telegram's own verdict on the account, which is the same argument **D69** already
        # accepted for `dead` and `banned`: a fate the operator would otherwise have to read
        # off a dead task and apply by hand.
        with session_scope() as session:
            account = inventory.get_account(session, phone)
            outcomes.file_telegram_freeze(session, account, str(exc), actor=owner)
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
            # The reset completing does **not** make the number sellable — the operator's rule
            # of 2026-10-08: *"7-day reset completion alone must never make an account sellable;
            # a successful post-reset login, health and readiness check is required"*. The
            # session is signed in (the reset was run through it), but a proved health check is
            # what promotes stock, so the account lands UNVERIFIED and the `verify_account`
            # below does the promoting — to SELLABLE only if it is alive, and to quarantined or
            # left unreachable with a reason if it is not. Before this it was set SELLABLE here
            # and verified after, so a crash or a claim in between could leave it sellable on
            # the strength of the timer alone.
            if account.availability is Availability.LOCKED_2FA or _waits_for_its_reset(account):
                inventory.set_availability(
                    session,
                    account,
                    Availability.UNVERIFIED,
                    reason="cloud password reset — re-verifying before it can sell",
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
            cleared = _queue_clear(session, account, actor=owner)
            audit.record(
                session,
                action="account.cloud_password_reset",
                actor=owner,
                entity_type="account",
                entity_id=phone,
                after={"reason": reason, "clear_queued": cleared},
            )
            _note(
                account,
                "removed; re-verifying before it can sell" + (", clearing data" if cleared else ""),
            )
            log.info("twofa.reset_done", phone=phone, clear_queued=cleared)
        elif outcome.state == "wait":
            until = outcome.until or utcnow() + DEFAULT_WAIT
            _park_what_is_still_ours(session, account, until, actor=owner)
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
            _park_what_is_still_ours(session, account, until, actor=owner)
            log.info("twofa.reset_refused", phone=phone, retry_at=until)
    return {"phone": phone, "state": outcome.state, "until": iso_utc(outcome.until)}


def automatic() -> bool:
    """Is the app allowed to start a reset on its own? (Site Settings → Selling.)"""
    from . import app_settings

    return bool(app_settings.value("clear_cloud_passwords_automatically"))


def _held_for_an_answer(session: Session, account: Account) -> bool:
    """Put a number behind a password that a buyer may have in *held*, where a person is asked
    about it (**D98**). Says whether it did.

    Neither a removal nor a reset may start for it. Left here, it would be refused again every
    hour, nobody would be told why it does not move, and 25 of them would fill every pass. After
    a release the pass finds it for sale with its password, and does what it does for any other.
    """
    from . import possession

    if account.availability is not Availability.LOCKED_2FA:
        return False  # it is for sale: it was asked about on its way there
    offer = possession.unanswered_offer(session, account)
    if offer is None:
        return False
    possession.hold_for_an_answer(
        session, account, offer, because="a cloud password is in the way", actor="scheduler"
    )
    return True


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
    parked = park_gap_rows(session, limit=limit)
    if not automatic():
        return {"queued": [], "queued_removals": [], "parked": parked, "skipped": "switched off"}

    # Whom Telegram can be asked for at all comes first. One never proved to sign in, or with
    # no exit, is refused by `queue_reset` and stays here: 25 older ones were the whole pass,
    # every hour, and nobody else's reset was started (``todo.md`` §56.1).
    can_be_asked_for = and_(Account.liveness == Liveness.ALIVE, Account.proxy_id.is_not(None))
    candidates = session.scalars(
        select(Account)
        .where(
            Account.deleted_at.is_(None),
            Account.availability == Availability.LOCKED_2FA,
            Account.twofa_present.is_(True),
            # Unheld passwords go through the seven-day reset path.
            Account.twofa_password_enc.is_(None),
            # And one saved at the wall cannot ask: `queue_reset` refuses it below, so
            # leaving it in here would buy one refused call per account per hour.
            Account.twofa_wall.is_(False),
            # Nor one a buyer has: refused too, and 25 of them would fill every pass (**D140**).
            not_(inventory.is_a_buyers()),
        )
        .order_by(case((can_be_asked_for, 0), else_=1), Account.id)
        .limit(limit)
    ).all()

    queued: list[str] = []
    left_alone: list[str] = []
    for account in candidates:
        if _held_for_an_answer(session, account):
            left_alone.append(account.phone)
        elif queue_reset(session, account, reason="the hourly sweep found a password in the way"):
            queued.append(account.phone)

    held_candidates = session.scalars(
        select(Account)
        .where(
            Account.deleted_at.is_(None),
            Account.availability.in_([Availability.SELLABLE, Availability.LOCKED_2FA]),
            Account.liveness == Liveness.ALIVE,
            Account.twofa_present.is_(True),
            Account.twofa_password_enc.is_not(None),
            Account.twofa_wall.is_(False),
            Account.disposition.is_(None),
            not_(inventory.is_a_buyers()),
        )
        .order_by(Account.id)
        .limit(limit)
    ).all()

    queued_removals: list[str] = []
    for account in held_candidates:
        if _held_for_an_answer(session, account):
            left_alone.append(account.phone)
        elif queue_removal(session, account, reason="the hourly sweep found a held cloud password"):
            queued_removals.append(account.phone)

    if queued or queued_removals or left_alone:
        log.info(
            "twofa.sweep",
            queued=len(queued),
            queued_removals=len(queued_removals),
            left_alone=len(left_alone),
        )
    return {
        "queued": queued,
        "queued_removals": queued_removals,
        "left_alone": left_alone,
        "parked": parked,
        "skipped": "",
    }


def _park_what_is_still_ours(
    session: Session, account: Account, until: datetime, *, actor: str
) -> None:
    """Telegram said *not before that date*: :func:`park`, for a number that is where this job
    found it, or in this reset's own wait.

    One that a person has filed, held back or opened a hand-sale on meanwhile stays there. The
    wait took its place, and when it ended the number was on sale (2026-12-26). The date goes in
    the row's notes, and the hourly pass asks again once the number is back behind its password.
    """
    if account.availability is Availability.LOCKED_2FA or _waits_for_its_reset(account):
        park(session, account, until, actor=actor)
    else:
        _note(account, _reset_asked(until))


def _reset_asked(until: datetime) -> str:
    return f"reset asked; Telegram completes {until:%d %b %H:%M}Z"


def park(session: Session, account: Account, until: datetime, *, actor: str) -> None:
    """Waiting · twofa_reset, until the date Telegram named. The sweep asks again then.

    The note goes on here rather than at either call site because both of them park — the
    seven-day timer and a refusal carrying its own retry date are the same answer to the
    operator reading the row: *it is waiting, and here is when it stops*.
    """
    _note(account, _reset_asked(until))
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
    from . import possession

    client = await _open(phone, owner)
    try:
        await client.cancel_cloud_password_reset()
    finally:
        await client.close()
        _release(phone)
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        offer = possession.unanswered_offer(session, account)
        if account.waiting_kind == WAITING_KIND and offer is not None:
            # Taking the reset back is no answer about a buyer either (**D98**).
            possession.hold_for_an_answer(
                session,
                account,
                offer,
                because="the cloud-password reset was cancelled",
                actor=owner,
            )
        elif account.waiting_kind == WAITING_KIND:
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
