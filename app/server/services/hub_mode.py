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
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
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


def _hold(session: Session, phone: str, why: str) -> None:
    from . import inventory

    account = session.scalar(select(Account).where(Account.phone == phone))
    if account is None or account.availability is Availability.SOLD:
        return
    if account.availability is Availability.HELD and account.held_reason == why:
        return
    inventory.set_availability(session, account, Availability.HELD, reason=why, actor="hub")


def _lost(session: Session, lease: HubLease, why: str) -> None:
    lease.state, lease.ended_at, lease.note = "lost", utcnow(), why[:300]
    if lease.phone:
        _hold(session, lease.phone, f"The hub ended this computer's lease: {why}"[:300])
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


def _renew(session: Session, token: str) -> dict[str, int]:
    live = list(session.scalars(select(HubLease).where(HubLease.state == "live")))
    if not live:
        return {"renewed": 0, "lost": 0}
    answer = hub.renew(token, [lease.lease_id for lease in live])
    renewed = {each["lease_id"]: each for each in answer.get("renewed") or []}
    lost = 0
    for lease in live:
        if lease.lease_id in renewed:
            lease.expires_at = _when(renewed[lease.lease_id].get("expires_at"))
        else:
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
        phone = next(
            (name[: -len(".session")] for name, _ in files if name.endswith(".session")), None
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


def _settle_imports(session: Session) -> int:
    """Imports that finished: their readable folder removed, the account named."""
    done = 0
    for lease in session.scalars(
        select(HubLease).where(HubLease.task_id.is_not(None), HubLease.imported_at.is_(None))
    ):
        task = session.get(Task, lease.task_id)
        if task is None or task.state not in (TaskState.DONE, TaskState.FAILED, TaskState.DEAD):
            continue
        _clear_folder(lease)
        if task.state is TaskState.DONE:
            lease.imported_at = utcnow()
            emit(
                session,
                "hub.account_received",
                subject=lease.account_id,
                lease_id=lease.lease_id,
                tail=(lease.phone or "")[-4:],
            )
        else:
            lease.note = "The import did not finish: see Imports."
        done += 1
    return done


def _report(session: Session, token: str) -> int:
    """Sold, or gone: the lease completed with the fencing number it was given."""
    reported = 0
    for lease in list(
        session.scalars(
            select(HubLease).where(HubLease.state == "live", HubLease.phone.is_not(None))
        )
    ):
        account = session.scalar(select(Account).where(Account.phone == lease.phone))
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
            report.update(_work(session, token))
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
    report.update(_renew(session, token))
    report["taken"] = _take(session, token)
    session.flush()
    report["fetched"] = _fetch(session, token)
    report["imported"] = _settle_imports(session)
    report["completed"] = _report(session, token)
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
