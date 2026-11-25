"""Keeping a connected account honest: a cheap ``whoami`` every 15 minutes.

Nothing re-checked a seller account before this. ``last_check_at`` was written once, at
connect, so an account signed out from another device read *connected · checked 4m ago* until
the next hourly price pull failed — and that failure was then reported against the **buyer**,
not the account that caused it. A single ``whoami`` per account (one call, a few hundred bytes)
turns that memory of the connect click into a fact.

Reading a chat list every quarter-hour would cost a full ``dialogs()`` enumeration per account
for data that changes weekly, and Telegram answers that with flood waits — so the 15-minute
pass is *health*, and the conversation scan stays on demand or every few hours. The three
rules of account verification apply here too: an unreachable account is never demoted (a proxy
outage is not death), a flood wait defers rather than retries, and one client per session.
"""

from __future__ import annotations

from contextlib import suppress
from datetime import timedelta

from sqlalchemy import func, or_, select

from ..domain.states import SyncRunStatus
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import SellerAccount
from ..infra.telegram import AccountSnapshot, VerifyOutcome, VerifyResult
from ..infra.vault import atomic_write_bytes
from . import audit, sync_runs
from .sellers import open_seller, seller_photo_path

log = get_logger("seller_health")

HEALTH_INTERVAL = timedelta(minutes=15)

#: What an account Telegram no longer knows is told, wherever that is found out.
SIGNED_OUT = "Signed out at Telegram's end — reconnect this account to use it."


def due_sellers(session) -> list[SellerAccount]:
    """Authorised accounts that are not in a flood-wait cooldown right now."""
    now = utcnow()
    return list(
        session.scalars(
            select(SellerAccount)
            .where(
                SellerAccount.authorized.is_(True),
                or_(
                    SellerAccount.cooldown_until.is_(None),
                    SellerAccount.cooldown_until <= now,
                ),
            )
            .order_by(SellerAccount.created_at)
        )
    )


def _store_snapshot(row: SellerAccount, snapshot: AccountSnapshot) -> None:
    """Keep the account's face and chat counts. Never raises: a photo that will not download
    must not turn a healthy check into a failure (the same rule verification keeps)."""
    now = utcnow()
    if snapshot.scanned:
        row.dialogs = dict(snapshot.dialogs)
        row.dialogs_at = now
    photo_path = seller_photo_path(row.phone)
    try:
        if snapshot.photo:
            atomic_write_bytes(photo_path, snapshot.photo)
            row.has_photo = True
        else:
            photo_path.unlink(missing_ok=True)
            row.has_photo = False
        row.photo_at = now
    except OSError as exc:  # pragma: no cover - disk error only
        log.info("seller_health.photo_not_stored", phone=row.phone, detail=str(exc)[:120])


async def check_one(
    phone: str, *, snapshot: bool = False, chats: bool = True, actor: str = "scheduler"
) -> str:
    """One account's health check: ``whoami``, and — only when asked, or the first time —
    a snapshot. Returns the :class:`VerifyOutcome` value, and records the result on the row.

    **The 15-minute sweep is ``whoami`` only.** A snapshot enumerates up to 500 dialogs, and
    doing that every quarter-hour for data that changes weekly is exactly what earns a flood
    wait (**§49 E**). The face and counts refresh on connect, on demand (*Sync now*), and once
    automatically the first time an account is checked — never on the routine cadence.

    ``chats=False`` takes the photo and leaves the counts to a scan that is about to read the
    same chats: the first sync's (the setup review's S10).
    """
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if row is None:
            return "gone"
        # Take the more expensive snapshot on demand, or once if it has never been taken.
        want_snapshot = snapshot or row.dialogs_at is None

    client = None
    snapshot_result: AccountSnapshot | None = None
    try:
        client = await open_seller(phone)
        result = await client.whoami()
        if result.outcome is VerifyOutcome.ALIVE and want_snapshot:
            snapshot_result = await client.snapshot(chats=chats)
    except Exception as exc:
        result = VerifyResult(VerifyOutcome.UNREACHABLE, detail=str(exc)[:300])
    finally:
        if client is not None:
            with suppress(Exception):
                await client.close()

    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if row is None:
            return "gone"
        now = utcnow()
        row.last_check_at = now

        if result.outcome is VerifyOutcome.ALIVE:
            row.last_error = None
            row.cooldown_until = None
            if result.identity is not None:
                row.telegram_user_id = result.identity.user_id or row.telegram_user_id
                if result.identity.username:
                    row.username = result.identity.username
            if snapshot_result is not None:
                _store_snapshot(row, snapshot_result)
        elif result.outcome in (
            VerifyOutcome.DEAD,
            VerifyOutcome.BANNED,
            VerifyOutcome.NEEDS_2FA,
        ):
            # The auth key is gone — the account genuinely is no longer connected. This is the
            # state the page needs to surface honestly, rather than reading "connected" until
            # a price pull fails hours later. A session Telegram stopped at the password step is
            # not connected either; it used to arrive here as *dead* (todo.md §2a), and now says
            # what the operator has to do.
            row.authorized = False
            row.last_error = (
                "Telegram is asking this account for its cloud password — reconnect it and "
                "enter the password."
                if result.outcome is VerifyOutcome.NEEDS_2FA
                else SIGNED_OUT
            )
            audit.record(
                session,
                action="seller.deauthorized",
                actor=actor,
                entity_type="seller",
                entity_id=phone,
                after={"reason": result.outcome.value, "detail": result.detail[:200]},
            )
        elif result.outcome is VerifyOutcome.UNREACHABLE:
            # Never demote on a network/proxy failure — a transient outage is not a sign-out.
            row.last_error = f"Could not reach Telegram: {result.detail}"[:300]
            if result.retry_after_s:
                row.cooldown_until = now + timedelta(seconds=result.retry_after_s)
        return result.outcome.value


async def sweep(*, actor: str = "scheduler") -> dict:
    """One health pass over every connected account, recorded as a ``sync_runs`` row."""
    with session_scope() as session:
        due = due_sellers(session)
        phones = [row.phone for row in due]
        total_authorized = (
            session.scalar(
                select(func.count(SellerAccount.id)).where(SellerAccount.authorized.is_(True))
            )
            or 0
        )
        run_id = sync_runs.start(session, kind="seller_health", target_type="all").id

    updated = failed = 0
    for phone in phones:
        outcome = await check_one(phone, actor=actor)
        if outcome == "alive":
            updated += 1
        elif outcome in ("dead", "banned", "needs_2fa", "unreachable", "gone"):
            failed += 1

    with session_scope() as session:
        sync_runs.finish(
            session,
            run_id,
            status=SyncRunStatus.COMPLETED,
            discovered=total_authorized,
            processed=len(phones),
            updated=updated,
            skipped=max(0, total_authorized - len(phones)),
            failed=failed,
            next_run_at=utcnow() + HEALTH_INTERVAL,
        )

    log.info("seller_health.swept", checked=len(phones), updated=updated, failed=failed)
    return {"checked": len(phones), "updated": updated, "failed": failed}


async def sync_one_seller(phone: str, *, actor: str = "operator", chats: bool = True) -> dict:
    """ "Sync now" for one card: a health check recorded as a per-account ``sync_runs`` row, so
    the account's own Sync history shows it (the 15-minute sweep records one aggregate run).

    ``chats=False`` is the first sync's check: the photo, and not the chat list, which the login
    has just read and the scan after it reads again (:func:`check_one`)."""
    with session_scope() as session:
        run_id = sync_runs.start(
            session, kind="seller_health", target_type="seller", target_id=phone
        ).id

    outcome = await check_one(phone, snapshot=True, chats=chats, actor=actor)
    alive = outcome == "alive"

    with session_scope() as session:
        # What the check found, in the sentence it wrote on the account, kept with the task: the
        # first sync's screen says it under *Checking the account* (the setup review's S2), and
        # the account's own error can change by the next check.
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        detail = row.last_error if row is not None and not alive else None
        sync_runs.finish(
            session,
            run_id,
            # An unreachable exit is transient, not a failure of the account.
            status=SyncRunStatus.COMPLETED
            if outcome in ("alive", "unreachable")
            else SyncRunStatus.FAILED,
            discovered=1,
            processed=1,
            updated=1 if alive else 0,
            failed=0 if alive else 1,
            next_run_at=utcnow() + HEALTH_INTERVAL,
        )
    return {"phone": phone, "outcome": outcome, **({"detail": detail} if detail else {})}
