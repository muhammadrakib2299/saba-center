"""Working from the hub (**H-32**; D219, D227, D228): accounts in, results and the log out.

The same turn sends what this desktop imported up to the hub (`hub_upload`, H-36, D235) when
*Send imports to the hub* is on, whether or not it works from the hub.

With *Work from the hub* on (Site Settings, off by default), a team member's desktop, once a
minute while the vault is open:

1. **registers its delivery key** with the hub (once, and again if the key changes);
2. **renews** the leases it holds -- a lease the hub says is *lost* (it ran out, it was revoked)
   is not worked here any more: its account is **held**, out of the sellable pool, with the
   hub's reason (its files are kept: deleting a session copy cannot be undone);
3. **takes a lease** on each account assigned to this computer and still free (a few a turn);
4. **fetches each new lease's file** -- ciphertext and the data key sealed to this computer --
   opens it with this PC's delivery key, and hands the account's files to the importer through
   ``deliveries/hub/<lease>/`` (an ``import_path`` task, verified as every import is); the folder
   is removed once the import has read it, since what it holds is readable;
5. **reports results**: an account sold here completes its lease *done*; one set aside as banned,
   dead, deleted or frozen completes it *gone*;
6. **empties its outbox** into the hub's log (``POST /hub/v1/events``), in order, numbered from
   one, kept until the hub acknowledges it.

The person's own sign-in is used -- a bound token (D210): the hub refuses any other. A desktop on
the server (``server_mode``) never works from the hub: center manages, the desktop works (D219).
"""

from __future__ import annotations

import base64
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.phones import normalise_phone
from ..domain.states import AccountDisposition, Availability, TaskState
from ..infra import delivery_key
from ..infra import hub_client as hub
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, HubLease, HubOutboxEvent, SettingRow, Task, User
from . import app_settings, audit

log = get_logger("hub_mode")

SETTING = "work_from_the_hub"
#: What this PC last told the hub its delivery key was, and the outbox's acknowledged sequence.
KEY_SENT = "hub.delivery_key_sent"
ACKED = "hub.outbox_acked"
#: Leases taken in one turn, so one turn stays short.
LEASES_A_TURN = 10
#: Events sent in one batch: the hub's most.
EVENTS_A_BATCH = 500
#: An account set aside with one of these fates is *gone* to the hub.
GONE = frozenset(
    {
        AccountDisposition.BANNED,
        AccountDisposition.DEAD,
        AccountDisposition.DELETED,
        AccountDisposition.FROZEN,
    }
)


def enabled() -> bool:
    if get_settings().server_mode:
        return False
    try:
        return bool(app_settings.value(SETTING))
    except Exception:  # an unreadable switch is off
        return False


def _setting(session: Session, key: str) -> str | None:
    row = session.get(SettingRow, key)
    return str(row.value) if row is not None and row.value is not None else None


def _keep(session: Session, key: str, value: str) -> None:
    row = session.get(SettingRow, key)
    if row is None:
        session.add(SettingRow(key=key, value=value, updated_by="hub_mode"))
    else:
        row.value = value


# ------------------------------------------------------------------ the outbox


def _next_seq(session: Session) -> int:
    """The next number for an event: one more than any this computer has ever used.

    The table cannot be asked alone. SQLite numbers a row one above the highest row *that is
    there*, and what the hub has acknowledged is deleted: after the outbox empties, the next
    event would take a number the hub already holds, be passed over as sent, and never go.
    """
    acked = int(_setting(session, ACKED) or 0)
    held = session.scalar(select(func.max(HubOutboxEvent.seq))) or 0
    return max(acked, int(held)) + 1


def emit(session: Session, kind: str, *, subject: str | None = None, **data: Any) -> None:
    """An event for the hub's log, written here first (D191). Never a secret: callers pass ids
    and states, never a number in full, a session or a password."""
    session.flush()
    session.add(HubOutboxEvent(seq=_next_seq(session), type=kind, subject=subject, data=data))
    session.flush()


def _renumber_stale(session: Session, acked: int) -> None:
    """Events written under a number the hub had already acknowledged (before `_next_seq`):
    never sent, and never to be. Each is given a new number, in its old order."""
    stale = list(
        session.scalars(
            select(HubOutboxEvent).where(HubOutboxEvent.seq <= acked).order_by(HubOutboxEvent.seq)
        )
    )
    for row in stale:
        kept = (row.type, row.subject, row.data, row.created_at)
        session.delete(row)
        session.flush()
        session.add(
            HubOutboxEvent(
                seq=_next_seq(session),
                type=kept[0],
                subject=kept[1],
                data=kept[2],
                created_at=kept[3],
            )
        )
        session.flush()


def flush(session: Session, token: str) -> int:
    """The outbox sent, in order, a batch at a time; what the hub keeps is let go here."""
    acked = int(_setting(session, ACKED) or 0)
    _renumber_stale(session, acked)
    rows = list(
        session.scalars(
            select(HubOutboxEvent)
            .where(HubOutboxEvent.seq > acked)
            .order_by(HubOutboxEvent.seq)
            .limit(EVENTS_A_BATCH)
        )
    )
    if not rows:
        return 0
    events = [
        {
            "seq": row.seq,
            "type": row.type,
            "ts": row.created_at.isoformat(),
            "subject": row.subject,
            "data": row.data or {},
        }
        for row in rows
    ]
    held = hub.send_events(token, events)
    if held > acked:
        _keep(session, ACKED, str(held))
        for row in rows:
            if row.seq <= held:
                session.delete(row)
    return max(0, held - acked)


# ------------------------------------------------------------------ whose sign-in


def _token(session: Session) -> str | None:
    """A bound access token of somebody signed in here, refreshed if it ran out."""
    from ..infra import center as gateway
    from . import auth, center_keepalive

    for user_id in sorted(auth.signed_in_people()):
        user = session.get(User, user_id)
        if user is None or user.center_linked_at is None:
            continue
        try:
            token = center_keepalive.token_for(user)
        except Exception:
            continue
        if token and gateway.is_bound(token):
            return token
    return None


# ------------------------------------------------------------------ a turn


def _inbox() -> Path:
    return get_settings().data_dir.parent / "deliveries" / "hub"


#: What a lease the hub ended holds here: anything that could still go on to be sold --
#: verified or not yet, locked or not. Never what is set aside (its disposition is why) or
#: sold. The state it had is written into the hold, and the lift restores it: lifted to
#: *sellable* always, an account never verified was put up for sale (the reviews of
#: H-INTAKE-4, 2026-12-01).
_HOLDABLE = frozenset(
    {
        Availability.SELLABLE,
        Availability.OFFERED,
        Availability.UNVERIFIED,
        Availability.LOCKED_2FA,
    }
)
#: How the hold says what the account was: `… [was unverified]`.
_WAS = re.compile(r" \[was ([a-z_0-9]+)\]$")


def _account_for(
    session: Session, phone: str | None, *, with_deleted: bool = False
) -> Account | None:
    """The account this computer has under a delivered number, in the importer's form (B1)."""
    number = normalise_phone(phone or "")
    if not number:
        return None
    query = select(Account).where(Account.phone == number)
    if not with_deleted:
        query = query.where(Account.deleted_at.is_(None))
    return session.scalar(query)


def _hold(session: Session, phone: str, why: str) -> None:
    from . import inventory

    account = _account_for(session, phone)
    if account is None or account.availability not in _HOLDABLE:
        return
    was = f" [was {account.availability.value}]"
    reason = f"{why[: 300 - len(was)]}{was}"
    inventory.set_availability(session, account, Availability.HELD, reason=reason, actor="hub")


#: How a hold this computer put on an account whose lease the hub ended begins.
HUB_HOLD = "The hub ended this computer's lease: "


def _lost(session: Session, lease: HubLease, why: str) -> None:
    lease.state, lease.ended_at, lease.note = "lost", utcnow(), why[:300]
    if lease.phone:
        _hold(session, lease.phone, f"{HUB_HOLD}{why}"[:300])
    _clear_folder(lease)
    emit(
        session,
        "hub.lease_lost",
        subject=lease.account_id,
        lease_id=lease.lease_id,
        reason=why[:200],
    )


def _clear_folder(lease: HubLease) -> None:
    if lease.folder:
        shutil.rmtree(lease.folder, ignore_errors=True)
        lease.folder = None


def _running(session: Session, kind: str) -> bool:
    """Is a task of ``kind`` running now? (H-INTAKE-10: two renewals at once, from two tasks,
    would each mark lost what the other's turn had just completed.)"""
    return (
        session.scalar(
            select(func.count())
            .select_from(Task)
            .where(Task.kind == kind, Task.state == TaskState.LEASED)
        )
        or 0
    ) > 0


def _renew(session: Session, token: str) -> dict[str, int]:
    live = list(session.scalars(select(HubLease).where(HubLease.state == "live")))
    if not live:
        return {"renewed": 0, "lost": 0}
    answer = hub.renew(token, [lease.lease_id for lease in live])
    renewed = {each["lease_id"]: each for each in answer.get("renewed") or []}
    gone: list[str] = []
    for lease in live:
        if lease.lease_id in renewed:
            lease.expires_at = _when(renewed[lease.lease_id].get("expires_at"))
        else:
            gone.append(lease.lease_id)
    lost = 0
    if gone:
        # Read again, past what this turn began with: a lease the hub no longer renews because
        # it was completed or given back a moment ago is not lost (H-INTAKE-10).
        session.commit()
        for lease in session.scalars(
            select(HubLease).where(HubLease.lease_id.in_(gone), HubLease.state == "live")
        ):
            _lost(session, lease, "it ran out or was revoked")
            lost += 1
    return {"renewed": len(renewed), "lost": lost}


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _take(session: Session, token: str) -> int:
    held = set(session.scalars(select(HubLease.account_id).where(HubLease.state == "live")))
    taken = 0
    for item in hub.assignments(token):
        if taken >= LEASES_A_TURN:
            break
        account_id = str(item.get("account_id") or "")
        if not account_id or account_id in held:
            continue
        if item.get("assigned_by") == "import":
            # This computer imported it and sent it up (H-36, D235): its files are here
            # already, and it is never fetched back.
            continue
        mine = item.get("lease")
        if item.get("state") != "available" and not mine:
            continue
        try:
            granted = mine or hub.lease(token, account_id)
        except hub.HubRefused as refused:
            log.info("hub_mode.lease_refused", account=account_id, code=refused.code)
            continue
        if session.get(HubLease, str(granted["lease_id"])) is not None:
            continue
        session.add(
            HubLease(
                lease_id=str(granted["lease_id"]),
                account_id=account_id,
                fencing=int(granted["fencing"]),
                state="live",
                expires_at=_when(granted.get("expires_at")),
            )
        )
        emit(
            session,
            "hub.lease_taken",
            subject=account_id,
            lease_id=str(granted["lease_id"]),
            fencing=int(granted["fencing"]),
        )
        # Kept now: the hub has granted it, and the database is not held locked while the
        # next account's lease is asked for over the network.
        session.commit()
        taken += 1
    return taken


def _b64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _open(answer: dict[str, Any]) -> list[tuple[str, bytes]]:
    """The account's files from the hub's answer: the sealed key opened with this PC's delivery
    key, the stored file with it."""
    from ...hub.sealing import decrypt_file, sealed_kid, unbundle, unseal

    sealed = _b64(str(answer["key"]))
    keys = {delivery_key.key_id(): delivery_key.private_key()}
    if sealed_kid(sealed) not in keys:
        raise ValueError("sealed to another key of this computer")
    data_key = unseal(sealed, keys)
    plain = decrypt_file(_b64(str(answer["file"])), data_key, account=str(answer["account_id"]))
    return unbundle(plain)


def _fetch(session: Session, token: str) -> int:
    from ..worker import enqueue

    waiting = list(
        session.scalars(
            select(HubLease).where(
                HubLease.state == "live", HubLease.folder.is_(None), HubLease.task_id.is_(None)
            )
        )
    )
    started = 0
    for lease in waiting:
        try:
            answer = hub.file(token, lease.lease_id)
        except hub.HubRefused as refused:
            if refused.code == "PREPARING":
                continue
            if refused.code == "LEASE_ENDED" or refused.status in (403, 404):
                _lost(session, lease, refused.message)
            continue
        try:
            files = _open(answer)
        except (ValueError, KeyError) as error:
            # Sealed to a key this PC no longer holds, or not a file at all: the key is sent
            # again next turn, and the hub seals the lease's key to it afresh.
            log.warning("hub_mode.file_unopened", lease=lease.lease_id, error=type(error).__name__)
            row = session.get(SettingRow, KEY_SENT)
            if row is not None:
                session.delete(row)
            continue
        folder = _inbox() / lease.lease_id
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in files:
            # A bundle's names are the importer's (`<number>.session`, `<number>.json`): a name
            # that is anything else, or would leave the folder, is not written.
            if "/" in name or "\\" in name or name.startswith(".") or not name:
                continue
            (folder / name).write_bytes(data)
        # The importer's form of the number (B1): `+90...` or `.SESSION` from another sender
        # found no account under the name as sent, and the lease was never completed.
        phone = next(
            (
                normalise_phone(name[: -len(".session")])
                for name, _ in files
                if name.lower().endswith(".session")
            ),
            None,
        )
        task = enqueue(
            session,
            "import_path",
            {
                "source_path": str(folder),
                "note": "From the hub",
                "verify_after": True,
                "check_proxies": True,
                "scan_conversations": True,
            },
        )
        lease.folder, lease.task_id, lease.phone = str(folder), task.id, phone
        started += 1
    return started


#: Why a delivery goes back to the hub's staff: the reason they read in review.
NOT_IMPORTED = "The computer it was leased to could not import it: the import did not finish."
SET_ASIDE = (
    "The computer it was leased to could not take it into stock: the importer set it aside "
    "(a session without its sidecar, or one that failed its checks)."
)


def _settle_imports(session: Session, token: str) -> int:
    """Imports that finished: their readable folder removed, and then one of two ends.

    The account is in this computer's stock: it is named to the hub, and a hold this computer
    put on it when an earlier lease of it ended is lifted -- the hub has granted it here again
    (H-INTAKE-4: it stayed held for ever, leased and renewed, never sold). Or it is not -- the
    import failed, or the importer set the files aside: the lease is given back for the hub's
    staff to review, where it was renewed for ever with nobody told (H-INTAKE-3).
    """
    done = 0
    now = utcnow()
    for lease in list(
        session.scalars(
            select(HubLease).where(
                HubLease.state.in_(("live", "lost")),
                HubLease.task_id.is_not(None),
                HubLease.imported_at.is_(None),
            )
        )
    ):
        task = session.get(Task, lease.task_id)
        if task is None or task.state not in (TaskState.DONE, TaskState.FAILED, TaskState.DEAD):
            continue
        if task.state is not TaskState.DONE and _ended_just_now(task, now):
            # A cancelled import is DEAD at once, and finishes the pair it is on after: its
            # account may still arrive (the review of H-INTAKE-3). Looked at again next turn.
            continue
        _clear_folder(lease)
        account = _in_stock(session, lease.phone)
        if lease.state == "lost":
            # The hub ended the lease while its files were being imported: what arrived is not
            # this computer's to sell, as it is not for any lease the hub ended (`_lost`) --
            # unless the hub has since granted it here again, and a newer lease works it.
            if account is not None and not _worked_by_a_newer_lease(session, lease):
                _hold(session, account.phone, f"{HUB_HOLD}it ended while the files were imported")
            lease.imported_at = now
            continue
        if account is None:
            why = SET_ASIDE if task.state is TaskState.DONE else NOT_IMPORTED
            if _give_back(session, token, lease, why):
                done += 1
            continue
        _lift_the_hubs_hold(session, lease, account)
        lease.imported_at = utcnow()
        emit(
            session,
            "hub.account_received",
            subject=lease.account_id,
            lease_id=lease.lease_id,
            tail=(lease.phone or "")[-4:],
        )
        done += 1
    return done


def _in_stock(session: Session, phone: str | None) -> Account | None:
    """The account a hub delivery became here, if it did: found by the number, not deleted."""
    return _account_for(session, phone)


#: How long a failed or cancelled import is left before its lease is given back.
SETTLE_GRACE = timedelta(minutes=2)


def _ended_just_now(task: Task, now: datetime) -> bool:
    ended = task.finished_at or task.updated_at
    return ended is not None and now - ended < SETTLE_GRACE


#: Why a lease taken in stock before is given back: nothing here holds its number any more.
NOT_IN_STOCK = (
    "The computer it was leased to does not hold it: the importer set it aside, or it was "
    "removed there."
)


def _imported_and_gone(session: Session, token: str) -> int:
    """Leases whose import ended before the account's presence was checked (every lease fetched
    before the review of H-INTAKE-3, 2026-12-01). One with no account here at all, deleted or
    not, is given back for review rather than renewed for ever; one whose account still carries
    the hold of an earlier lost lease has it lifted, as a new lease's import does now. A lease
    whose number was never read (a `.SESSION` name before then) is left: nothing says it is not
    here."""
    gone = 0
    for lease in list(
        session.scalars(
            select(HubLease).where(
                HubLease.state == "live",
                HubLease.imported_at.is_not(None),
                HubLease.phone.is_not(None),
            )
        )
    ):
        account = _account_for(session, lease.phone, with_deleted=True)
        if account is None:
            if _give_back(session, token, lease, NOT_IN_STOCK):
                gone += 1
        elif account.deleted_at is None:
            _lift_the_hubs_hold(session, lease, account)
    return gone


def _worked_by_a_newer_lease(session: Session, lease: HubLease) -> bool:
    return (
        session.scalar(
            select(HubLease.lease_id).where(
                HubLease.account_id == lease.account_id,
                HubLease.state == "live",
                HubLease.lease_id != lease.lease_id,
            )
        )
        is not None
    )


def _restored(reason: str) -> Availability:
    """What a hold of the hub's puts back: the state written into it. Offered was an offer the
    hold ended, so *sellable*; a hold written before the state was (2026-12-01), *unverified*,
    and verification decides -- never straight to sale."""
    found = _WAS.search(reason)
    was = (
        Availability(found.group(1))
        if found and found.group(1) in Availability._value2member_map_
        else None
    )
    if was is Availability.OFFERED:
        return Availability.SELLABLE
    if was in _HOLDABLE:
        return was
    return Availability.UNVERIFIED


def _lift_the_hubs_hold(session: Session, lease: HubLease, account: Account) -> None:
    """Undo the hold a lost lease put on it, now that the hub has granted the account here again.

    Not onto the market while a buyer may have the number: the lease can end in the middle of an
    offer, after the login code went. That is a question for a person (**D98**), and the hold that
    asks it is not the hub's, so no later turn lifts it."""
    from . import inventory, possession

    if account.availability is not Availability.HELD:
        return
    if not (account.held_reason or "").startswith(HUB_HOLD):
        return  # a person's hold, or another rule's: not the hub's to lift
    back_to = _restored(account.held_reason or "")
    offer = (
        possession.unanswered_offer(session, account) if back_to is Availability.SELLABLE else None
    )
    if offer is not None:
        possession.hold_for_an_answer(
            session,
            account,
            offer,
            because="The hub granted this computer a new lease of it",
            actor="hub",
            ends_the_hold=True,
        )
        return
    inventory.set_availability(
        session,
        account,
        back_to,
        reason="The hub granted this computer a new lease of it.",
        actor="hub",
    )
    emit(session, "hub.hold_lifted", subject=lease.account_id, lease_id=lease.lease_id)


def _give_back(session: Session, token: str, lease: HubLease, why: str) -> bool:
    """The lease ended here and the account sent to the hub's review with ``why``. False when
    the hub could not be told now: the lease is left as it is, and asked about next turn."""
    try:
        hub.release(token, lease.lease_id, lease.fencing, review=why)
    except hub.HubRefused as refused:
        if refused.status not in (403, 404) and refused.code != "LEASE_ENDED":
            log.warning(
                "hub_mode.give_back_refused",
                lease=lease.lease_id,
                status=refused.status,
                code=refused.code,
            )
            lease.note = "The import did not take: the hub has not taken the lease back yet."
            return False
        # Not this computer's any more: there is nothing left to give back.
    lease.state, lease.ended_at, lease.note = "released", utcnow(), why[:300]
    emit(
        session,
        "hub.lease_released",
        subject=lease.account_id,
        lease_id=lease.lease_id,
        reason=why[:200],
    )
    return True


def _report(session: Session, token: str) -> int:
    """Sold, or gone: the lease completed with the fencing number it was given."""
    reported = 0
    for lease in list(
        session.scalars(
            select(HubLease).where(HubLease.state == "live", HubLease.phone.is_not(None))
        )
    ):
        account = _account_for(session, lease.phone, with_deleted=True)
        if account is None:
            continue
        if account.availability is Availability.SOLD:
            outcome = "done"
        elif account.availability is Availability.QUARANTINED and account.disposition in GONE:
            outcome = "gone"
        else:
            continue
        try:
            hub.complete(token, lease.lease_id, lease.fencing, outcome)
        except hub.HubRefused as refused:
            if refused.code == "LEASE_ENDED":
                _lost(session, lease, refused.message)
            continue
        lease.state, lease.outcome, lease.ended_at = "completed", outcome, utcnow()
        emit(
            session,
            "hub.lease_completed",
            subject=lease.account_id,
            lease_id=lease.lease_id,
            outcome=outcome,
        )
        reported += 1
    return reported


def renew_once(session: Session) -> dict[str, Any]:
    """The leases renewed and nothing else (H-INTAKE-10): `hub_sync` waits in the housekeeping
    lane, one at a time, behind sweeps and a backup's drain, and a lease lasts ten minutes."""
    if not enabled():
        return {"skipped": "off"}
    if _running(session, "hub_sync"):
        return {"skipped": "the hub's turn is renewing them now"}
    token = _token(session)
    if token is None:
        return {"skipped": "nobody here is signed in with this computer's key"}
    # A refreshed sign-in is kept first, as in `sync_once`.
    session.commit()
    try:
        report = _renew(session, token)
    except hub.HubUnreachable as exc:
        return {"unreachable": str(exc)[:200]}
    except hub.HubRefused as refused:
        log.warning("hub_mode.renew_refused", status=refused.status, code=refused.code)
        return {"refused": f"{refused.status} {refused.code}"}
    session.commit()
    return report


def sync_once(session: Session) -> dict[str, Any]:
    """One turn. What came of it, for the task's result; ``{"skipped": why}`` when nothing ran."""
    from . import hub_offers, hub_upload

    working = enabled()
    # H-36: what this desk imported goes to the hub whether or not it works from it. A desk
    # with nothing to send asks nobody for anything.
    sending = hub_upload.enabled() and hub_upload.has_work(session)
    # Todo §29: spent live offers go up to the hub so other team computers know before offering.
    reporting_offers = (working or hub_upload.enabled()) and hub_offers.has_pending_reports(session)
    if not working and not sending and not reporting_offers:
        # *Off* is both switches off. A desk that sends its imports and has none waiting did
        # its turn: saying *off* for it was a warning in the log for a desk working as asked
        # (`jobs._has_a_turn` no longer queues that minute; this is for one queued just before).
        return {"uploads": "nothing to send"} if hub_upload.enabled() else {"skipped": "off"}
    token = _token(session)
    if token is None:
        return {"skipped": "nobody here is signed in with this computer's key"}
    # A sign-in refreshed just now is kept before anything else is tried: the refresh token
    # is spent once, and a turn that failed after it would leave this computer holding the
    # spent one -- signed out by its own rollback.
    session.commit()

    def fresh() -> str | None:
        """A newer token, when the one a long upload started with has run out."""
        newer = _token(session)
        session.commit()
        return newer

    report: dict[str, Any] = {}
    try:
        # (H-36) The two halves share this session: see the commit between them.
        if working:
            # A refusal in the leases' half stops that half, not the uploads, the offers or the
            # outbox after it: one refused renewal stopped all of them, every turn (H-INTAKE-2).
            try:
                report.update(_work(session, token))
            except hub.HubRefused as refused:
                log.warning("hub_mode.work_refused", status=refused.status, code=refused.code)
                report["refused"] = f"{refused.status} {refused.code}"
            except hub.HubUnreachable as exc:
                # One file that will not come in a minute is the leases' half's trouble, not the
                # uploads' or the outbox's (the review of H-INTAKE-2).
                report["unreachable"] = str(exc)[:200]
        # What the leases' work wrote is kept before anything else is tried: the upload
        # below commits and rolls back as it goes, in this same session, and a lease the hub
        # has already granted or completed must not be forgotten here because a file could
        # not be sent.
        session.commit()
        if sending:
            try:
                report["uploads"] = hub_upload.sweep(session, token, fresh=fresh)
            except Exception as error:  # never a reason for the rest of the turn to stop
                session.rollback()
                log.exception("hub_mode.upload_failed")
                report["uploads"] = {"error": type(error).__name__}
        if reporting_offers:
            try:
                reported = hub_offers.report_pending(session, token)
                if reported:
                    report["offers_reported"] = reported
                session.commit()
            except (hub.HubUnreachable, hub.HubRefused) as exc:
                session.rollback()
                log.info("hub_mode.offers_report_skipped", error=str(exc)[:180])
            except Exception:
                session.rollback()
                log.exception("hub_mode.offers_report_failed")
        if working or hub_upload.enabled():
            try:
                refreshed = hub_offers.refresh_stock_if_due(session, token)
                if refreshed:
                    report["offer_marks"] = refreshed
                session.commit()
            except Exception:
                session.rollback()
                log.exception("hub_mode.offers_refresh_failed")
        session.flush()
        report["sent"] = flush(session, token)
    except hub.HubUnreachable as exc:
        report["unreachable"] = str(exc)[:200]
    except hub.HubRefused as refused:
        report["refused"] = f"{refused.status} {refused.code}"
    return report


def _work(session: Session, token: str) -> dict[str, Any]:
    """Working from the hub: the key, the leases, the files, the results."""
    report: dict[str, Any] = {}
    if _setting(session, KEY_SENT) != delivery_key.key_id():
        hub.set_delivery_key(token, delivery_key.public_key())
        _keep(session, KEY_SENT, delivery_key.key_id())
        audit.record(
            session,
            action="hub.delivery_key_registered",
            actor="hub_mode",
            entity_type="installation",
            entity_id="this",
            after={"key_id": delivery_key.key_id()},
        )
    # Its own task renews them too, every two minutes (H-INTAKE-10); not both at once.
    if not _running(session, "hub_lease_renew"):
        report.update(_renew(session, token))
    report["taken"] = _take(session, token)
    session.flush()
    report["fetched"] = _fetch(session, token)
    report["imported"] = _settle_imports(session, token)
    report["completed"] = _report(session, token)
    report["given_back"] = _imported_and_gone(session, token)
    return report


def status(session: Session) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for state in ("live", "lost", "completed", "released"):
        counts[state] = len(
            list(session.scalars(select(HubLease.lease_id).where(HubLease.state == state)))
        )
    waiting = len(list(session.scalars(select(HubOutboxEvent.seq))))
    return {
        "enabled": enabled(),
        "server_mode": get_settings().server_mode,
        "leases": counts,
        "outbox_waiting": waiting,
        "delivery_key_id": _setting(session, KEY_SENT),
    }


__all__ = ["emit", "enabled", "flush", "status", "sync_once"]
