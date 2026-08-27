"""Classify conversation metadata — pure, no I/O, no Telegram imports.

The gateway adapter hands over :class:`~app.server.infra.telegram.gateway.DialogMeta`;
this module turns it into the domain vocabulary. Rules, in the order they must apply:

* a bot is a user first → ``bot``;
* any other user → ``person``;
* a megagroup answers yes to both "group" and "channel" → ``supergroup`` (not channel);
* a broadcast channel → ``channel``;
* a basic group → ``group``;
* anything unsupported or ambiguous → ``unknown``.

The scan workflow below is a separate background workflow from import: an import never
fails because a conversation scan fails, and each scan is one account — an account-level
failure cannot touch any other account.
"""

from __future__ import annotations

from collections import Counter
from contextlib import suppress

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError, NotFoundError
from ..domain.states import ConversationScanStatus, ConversationType
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, AccountConversation, ConversationScan
from ..infra.telegram import get_gateway
from ..infra.telegram.gateway import DialogMeta

log = get_logger(__name__)

#: The same bound the verification snapshot uses — enough for every purpose the counts serve.
DIALOG_LIMIT = 500

#: How long one account is leased for a scan. Two Telegram clients on one session corrupt
#: it (**B23**), so the scan borrows the verification lease for the same reason.
SCAN_LEASE_SECONDS = 120


def classify(meta: DialogMeta) -> ConversationType:
    """One conversation's type, from the adapter-neutral metadata alone."""
    if meta.is_bot:
        return ConversationType.BOT
    if meta.is_user:
        return ConversationType.PERSON
    if meta.is_supergroup:
        return ConversationType.SUPERGROUP
    if meta.is_channel:
        return ConversationType.CHANNEL
    if meta.is_group:
        return ConversationType.GROUP
    return ConversationType.UNKNOWN


def classify_many(metas: list[DialogMeta]) -> list[tuple[DialogMeta, ConversationType]]:
    """Classify a scan's worth of dialogs, preserving their order for per-item progress."""
    return [(meta, classify(meta)) for meta in metas]


def counts(classified: list[tuple[DialogMeta, ConversationType]]) -> dict[str, int]:
    """The aggregate the scan row stores, keyed by ``ConversationType.value``."""
    tally: Counter[str] = Counter()
    for _meta, kind in classified:
        tally[kind.value] += 1
    return {
        "total": len(classified),
        "person": tally["person"],
        "bot": tally["bot"],
        "group": tally["group"],
        "supergroup": tally["supergroup"],
        "channel": tally["channel"],
        "unknown": tally["unknown"],
    }


# ------------------------------------------------------------ the scan workflow


def latest_scan(session: Session, account_id: int) -> ConversationScan | None:
    return session.scalar(
        select(ConversationScan)
        .where(ConversationScan.account_id == account_id)
        .order_by(ConversationScan.id.desc())
        .limit(1)
    )


def _active_scan(session: Session, account_id: int) -> ConversationScan | None:
    return session.scalar(
        select(ConversationScan)
        .where(
            ConversationScan.account_id == account_id,
            ConversationScan.status.in_(
                [ConversationScanStatus.PENDING, ConversationScanStatus.RUNNING]
            ),
        )
        .order_by(ConversationScan.id.desc())
        .limit(1)
    )


def create_scan(session: Session, account_id: int) -> ConversationScan:
    """A new PENDING scan row. Refuses when one is already running for the account.

    This single-active-scan rule is the task-level idempotency: a double click gets a 409
    instead of a second task, and a worker retry reuses the same ``scan_id``.
    """
    if _active_scan(session, account_id) is not None:
        raise ConflictError("A conversation scan is already running for this account.")
    scan = ConversationScan(account_id=account_id, status=ConversationScanStatus.PENDING)
    session.add(scan)
    session.flush()
    return scan


def cancel_scan(session: Session, account_id: int) -> tuple[ConversationScan, int | None]:
    """Soft-cancel the account's active scan and close its row.

    The same soft-cancel shape as the import path: a queued task is marked DEAD so the
    worker never starts it, and the scan row is closed so nothing reads "running" forever.
    A worker already mid-scan holds its own lease and finishes the current call; the scan
    row is still closed because its result is no longer wanted. Already-stored rows from an
    earlier attempt are kept — cancellation never deletes data.
    """
    from ..domain.states import TaskState
    from ..infra.models import Task

    scan = _active_scan(session, account_id)
    if scan is None:
        raise ConflictError("No conversation scan is running for this account.")

    task_id: int | None = None
    for task in session.scalars(
        select(Task).where(
            Task.kind == "conversation_scan",
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    ):
        if int((task.payload or {}).get("scan_id", -1)) == scan.id:
            task.state = TaskState.DEAD
            task.lease_owner = None
            task.lease_until = None
            task.last_error = "cancelled by operator"
            task_id = task.id
            break

    scan.status = ConversationScanStatus.CANCELLED
    scan.finished_at = utcnow()
    scan.error = "cancelled by operator"
    log.info("conversation_scan.cancelled", scan_id=scan.id, task_id=task_id)
    return scan, task_id


def list_conversations(
    session: Session, account_id: int, *, scan_id: int | None = None, limit: int = 200
) -> list[AccountConversation]:
    stmt = select(AccountConversation).where(AccountConversation.account_id == account_id)
    if scan_id is not None:
        stmt = stmt.where(AccountConversation.scan_id == scan_id)
    return list(
        session.scalars(stmt.order_by(AccountConversation.id.desc()).limit(min(limit, 500)))
    )


def _safe_error(exc: Exception) -> str:
    text = str(exc).strip().replace("\n", " ") or type(exc).__name__
    return text[:500] if len(text) > 500 else text


def _mark_running(scan_id: int) -> None:
    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        if scan is None:  # pragma: no cover - the task payload always names a real scan
            return
        scan.status = ConversationScanStatus.RUNNING
        scan.error = None
        scan.started_at = scan.started_at or utcnow()


def _mark_failed(scan_id: int, exc: Exception) -> None:
    message = _safe_error(exc)
    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        if scan is None:  # pragma: no cover - defensive
            return
        scan.status = ConversationScanStatus.FAILED
        scan.error = message
        scan.finished_at = utcnow()
    log.error("conversation_scan.failed", scan_id=scan_id, error=message)


def _store_results(
    scan_id: int,
    classified: list[tuple[DialogMeta, ConversationType]],
    *,
    store_details: bool,
) -> None:
    tally = counts(classified)
    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        assert scan is not None
        scan.total_conversations = tally["total"]
        scan.person_count = tally["person"]
        scan.bot_count = tally["bot"]
        scan.group_count = tally["group"]
        scan.supergroup_count = tally["supergroup"]
        scan.channel_count = tally["channel"]
        scan.unknown_count = tally["unknown"]
        scan.status = ConversationScanStatus.COMPLETED
        scan.finished_at = utcnow()
        scan.error = None
        if store_details:
            # Idempotent detail storage: a retried task reuses the same scan_id, so its
            # previous rows are replaced wholesale — never duplicated.
            session.execute(
                delete(AccountConversation).where(AccountConversation.scan_id == scan_id)
            )
            for meta, kind in classified:
                session.add(
                    AccountConversation(
                        account_id=scan.account_id,
                        scan_id=scan_id,
                        external_conversation_id=meta.peer_id,
                        conversation_type=kind,
                        title=meta.title,
                        username=meta.username,
                        is_archived=meta.is_archived,
                        is_pinned=meta.is_pinned,
                        last_activity_at=meta.last_activity_at,
                    )
                )


async def run_scan(scan_id: int, *, store_details: bool = False, owner: str = "worker") -> dict:
    """Execute one conversation scan: open the account, iterate dialogs, classify, store.

    One account at a time, so a failure here is a failure of this scan only. The client is
    always closed, and the account lease always released.
    """
    from .verification import _acquire_lease, _release_lease, build_credential

    client = None
    account_id: int | None = None
    _mark_running(scan_id)
    try:
        with session_scope() as session:
            scan = session.get(ConversationScan, scan_id)
            if scan is None:
                raise NotFoundError(f"No conversation scan with id {scan_id}.")
            account = session.get(Account, scan.account_id)
            if account is None or account.deleted_at is not None:
                raise NotFoundError("The account for this scan no longer exists.")
            if not _acquire_lease(session, account, owner, seconds=SCAN_LEASE_SECONDS):
                raise ConflictError(f"{account.phone} is already in use by {account.lease_owner}.")
            credential = build_credential(session, account)
            account_id = account.id

        client = await get_gateway().account_session(credential)
        metas = await client.dialogs(limit=DIALOG_LIMIT)
        classified = classify_many(metas)
        _store_results(scan_id, classified, store_details=store_details)
        tally = counts(classified)
        log.info("conversation_scan.done", scan_id=scan_id, **tally)
        return {"scan_id": scan_id, "total": tally["total"], "counts": tally}
    except Exception as exc:
        _mark_failed(scan_id, exc)
        raise
    finally:
        if client is not None:
            with suppress(Exception):
                await client.close()
        if account_id is not None:
            with session_scope() as session:
                account = session.get(Account, account_id)
                if account is not None:
                    _release_lease(account)
