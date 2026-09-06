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
from ..domain.states import Availability, ConversationScanStatus, ConversationType
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, AccountConversation, ConversationScan, SellerAccount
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


def _owner_clause(account_id: int | None, seller_account_id: int | None):
    """Restrict a scan query to one owner — exactly one of the two is ever passed."""
    if seller_account_id is not None:
        return ConversationScan.seller_account_id == seller_account_id
    return ConversationScan.account_id == account_id


def latest_scan(session: Session, account_id: int) -> ConversationScan | None:
    return session.scalar(
        select(ConversationScan)
        .where(ConversationScan.account_id == account_id)
        .order_by(ConversationScan.id.desc())
        .limit(1)
    )


def latest_seller_scan(session: Session, seller_account_id: int) -> ConversationScan | None:
    return session.scalar(
        select(ConversationScan)
        .where(ConversationScan.seller_account_id == seller_account_id)
        .order_by(ConversationScan.id.desc())
        .limit(1)
    )


def _active_scan(
    session: Session, *, account_id: int | None = None, seller_account_id: int | None = None
) -> ConversationScan | None:
    return session.scalar(
        select(ConversationScan)
        .where(
            _owner_clause(account_id, seller_account_id),
            ConversationScan.status.in_(
                [ConversationScanStatus.PENDING, ConversationScanStatus.RUNNING]
            ),
        )
        .order_by(ConversationScan.id.desc())
        .limit(1)
    )


def create_scan(session: Session, account_id: int) -> ConversationScan:
    """A new PENDING scan row for an inventory account. Refuses when one is already running.

    This single-active-scan rule is the task-level idempotency: a double click gets a 409
    instead of a second task, and a worker retry reuses the same ``scan_id``.
    """
    if _active_scan(session, account_id=account_id) is not None:
        raise ConflictError("A conversation scan is already running for this account.")
    scan = ConversationScan(account_id=account_id, status=ConversationScanStatus.PENDING)
    session.add(scan)
    session.flush()
    return scan


def create_seller_scan(session: Session, seller_account_id: int) -> ConversationScan:
    """The same, for one of the operator's own connected accounts."""
    if _active_scan(session, seller_account_id=seller_account_id) is not None:
        raise ConflictError("A conversation scan is already running for this account.")
    scan = ConversationScan(
        seller_account_id=seller_account_id, status=ConversationScanStatus.PENDING
    )
    session.add(scan)
    session.flush()
    return scan


def _cancel(session: Session, scan: ConversationScan | None) -> tuple[ConversationScan, int | None]:
    """Soft-cancel a scan and close its row.

    The same soft-cancel shape as the import path: a queued task is marked DEAD so the
    worker never starts it, and the scan row is closed so nothing reads "running" forever.
    A worker already mid-scan finishes the current call; the row is still closed because its
    result is no longer wanted. Already-stored rows are kept — cancellation never deletes data.
    """
    from ..domain.states import TaskState
    from ..infra.models import Task

    if scan is None:
        raise ConflictError("No conversation scan is running for this account.")

    task_id: int | None = None
    for task in session.scalars(
        select(Task).where(
            Task.kind.in_(["conversation_scan", "seller_conversation_scan"]),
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


def cancel_scan(session: Session, account_id: int) -> tuple[ConversationScan, int | None]:
    return _cancel(session, _active_scan(session, account_id=account_id))


def cancel_seller_scan(
    session: Session, seller_account_id: int
) -> tuple[ConversationScan, int | None]:
    return _cancel(session, _active_scan(session, seller_account_id=seller_account_id))


def _owner_rows(*, account_id: int | None = None, seller_account_id: int | None = None):
    """The conversation rows that belong to one owner — exactly one of the two is passed."""
    if seller_account_id is not None:
        return AccountConversation.seller_account_id == seller_account_id
    return AccountConversation.account_id == account_id


def latest_detailed_scan_id(
    session: Session, *, account_id: int | None = None, seller_account_id: int | None = None
) -> int | None:
    """The newest scan that left rows behind for this owner — what *the conversations*
    means when no scan is named.

    Before 2026-08-31 every scan stacked its rows on top of the last scan's, and a listing
    that named no scan returned all of them: four scans of 97 chats read as 388
    conversations. A database from before then can still hold the stack until its next
    rescan clears it, so the default answers from the newest set rather than from all.
    """
    from sqlalchemy import func

    return session.scalar(
        select(func.max(AccountConversation.scan_id)).where(
            _owner_rows(account_id=account_id, seller_account_id=seller_account_id)
        )
    )


def list_conversations(
    session: Session, account_id: int, *, scan_id: int | None = None, limit: int = 200
) -> list[AccountConversation]:
    if scan_id is None:
        scan_id = latest_detailed_scan_id(session, account_id=account_id)
        if scan_id is None:
            return []
    stmt = select(AccountConversation).where(
        AccountConversation.account_id == account_id, AccountConversation.scan_id == scan_id
    )
    return list(
        session.scalars(stmt.order_by(AccountConversation.id.desc()).limit(min(limit, 500)))
    )


def all_conversations(
    session: Session,
    *,
    account_id: int | None = None,
    seller_account_id: int | None = None,
    scan_id: int | None = None,
) -> list[AccountConversation]:
    """Every row of one scan — the latest by default — with no page bound.

    The export reads this. It used to read the paged listing at its page bound and stop
    there, so an account with more chats than a page got a file with a page's worth.
    """
    if scan_id is None:
        scan_id = latest_detailed_scan_id(
            session, account_id=account_id, seller_account_id=seller_account_id
        )
        if scan_id is None:
            return []
    return list(
        session.scalars(
            select(AccountConversation)
            .where(
                _owner_rows(account_id=account_id, seller_account_id=seller_account_id),
                AccountConversation.scan_id == scan_id,
            )
            .order_by(AccountConversation.id)
        )
    )


def page_seller_conversations(
    session: Session,
    seller_account_id: int,
    *,
    scan_id: int | None = None,
    q: str | None = None,
    ctype: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[AccountConversation], int]:
    """Paged, searchable, type-filterable — a connected account can hold hundreds of chats,
    and the account endpoint's limit-only read would make that a scroll."""
    from sqlalchemy import func, or_

    if scan_id is None:
        scan_id = latest_detailed_scan_id(session, seller_account_id=seller_account_id)
        if scan_id is None:
            return [], 0
    base = select(AccountConversation).where(
        AccountConversation.seller_account_id == seller_account_id,
        AccountConversation.scan_id == scan_id,
    )
    if ctype:
        base = base.where(AccountConversation.conversation_type == ctype)
    if q and q.strip():
        needle = f"%{q.strip()}%"
        base = base.where(
            or_(
                AccountConversation.title.like(needle),
                AccountConversation.username.like(needle),
            )
        )
    total = session.scalar(select(func.count()).select_from(base.order_by(None).subquery())) or 0
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows = session.scalars(
        base.order_by(AccountConversation.id.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    return list(rows), total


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
            # The table holds this account's chats *as of the latest scan* — not one copy
            # per scan ever run. Left to accumulate, four scans of 97 chats read as 388
            # conversations on the screen and in the export (2026-08-31). Replacing every
            # row of the owner also keeps a retried task idempotent: the same scan_id's
            # earlier rows go with the rest, never duplicated.
            session.execute(
                delete(AccountConversation).where(
                    _owner_rows(
                        account_id=scan.account_id, seller_account_id=scan.seller_account_id
                    )
                )
            )
            for meta, kind in classified:
                details = meta.details.as_dict()
                details["verified"] = bool(meta.verified)
                session.add(
                    AccountConversation(
                        # One of the two is set on the scan; the row inherits the same owner,
                        # satisfying the one-owner CHECK for an account or a seller alike.
                        account_id=scan.account_id,
                        seller_account_id=scan.seller_account_id,
                        scan_id=scan_id,
                        external_conversation_id=meta.peer_id,
                        conversation_type=kind,
                        title=meta.title,
                        username=meta.username,
                        is_archived=meta.is_archived,
                        is_pinned=meta.is_pinned,
                        last_activity_at=meta.last_activity_at,
                        member_count=meta.participants,
                        unread_count=meta.unread_count,
                        details=details,
                    )
                )


#: Substrings that mark a *revoked* session — the account's auth key is gone, and no retry
#: will bring it back. Seen in the real import test as **[Q17]**: an account that answered
#: `whoami` during verification is already dead by the time the separate conversation-scan
#: task opens its second connection (these fragile, official-api_id sessions do not survive a
#: reconnect). Retrying re-dials and re-stresses a corpse, so it is treated as terminal.
_DEAD_SESSION_MARKERS = (
    "key is not registered",
    "auth key",
    "unregistered",
    "user_deactivated",
    "userdeactivated",
    "session revoked",
    "session_revoked",
    "session_password_needed",
)


def refresh_seller_dialogs(session: Session, scan_id: int) -> dict | None:
    """Write a completed scan's counts onto the connected account's card (D63).

    ``seller_accounts.dialogs`` was a snapshot taken on connect — the Chats · Bots · Groups ·
    Channels · Unread figures — and nothing refreshed it, so a card said *40 unread* about a
    morning long gone. A scan stores every conversation with its type, its archived flag and
    its unread count, which is the same vocabulary; the card follows the newest scan.
    """
    scan = session.get(ConversationScan, scan_id)
    if scan is None or scan.seller_account_id is None:
        return None
    seller = session.get(SellerAccount, scan.seller_account_id)
    if seller is None:
        return None
    rows = session.scalars(
        select(AccountConversation).where(AccountConversation.scan_id == scan_id)
    ).all()
    kinds: Counter[str] = Counter(str(row.conversation_type) for row in rows)
    dialogs = {
        "total": len(rows),
        "private": kinds.get("person", 0),
        "bots": kinds.get("bot", 0),
        "groups": kinds.get("group", 0) + kinds.get("supergroup", 0),
        "channels": kinds.get("channel", 0),
        "archived": sum(1 for row in rows if row.is_archived),
        "unread": sum(int(row.unread_count or 0) for row in rows),
    }
    seller.dialogs = dialogs
    seller.dialogs_at = utcnow()
    return dialogs


def _is_dead_session(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(marker in text for marker in _DEAD_SESSION_MARKERS)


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
            # A sold account belongs to the buyer, and connecting as one would put a fresh
            # authorization on a number they are trying to take sole possession of — the exact
            # condition that makes a buyer refuse to pay (**B7b**).
            #
            # This was the only `account_session()` caller without the guard: `verify_account`
            # refuses a sold account, `read_login_code` refuses one, a run's pre-flight refuses
            # one. A scan queued before a sale and leased after it had nothing to stop it.
            if account.availability is Availability.SOLD:
                raise ConflictError(
                    "That account is sold; scanning it would sign us back in to the buyer's "
                    "account."
                )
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
        if _is_dead_session(exc):
            # Terminal: the session is revoked. Fail once, clearly, and let the worker mark the
            # task done rather than retry a dead account two more times ([Q17]).
            log.info("conversation_scan.session_dead", scan_id=scan_id, detail=str(exc)[:120])
            return {"scan_id": scan_id, "total": 0, "counts": {}, "session_dead": True}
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


def _link_known_chats(scan_id: int, metas: list[DialogMeta]) -> dict:
    """Link what the account can reach to the buyers the app knows (**D38**).

    Runs after the results are stored, in its own transaction, and never turns a finished scan
    into a failed one: the counts are the deliverable, the links are the bonus.
    """
    from . import buyer_links

    try:
        with session_scope() as session:
            scan = session.get(ConversationScan, scan_id)
            seller = (
                session.get(SellerAccount, scan.seller_account_id)
                if scan is not None and scan.seller_account_id is not None
                else None
            )
            if seller is None:
                return {}
            return buyer_links.link_known_chats(session, seller, metas, actor="scan").as_dict()
    except Exception as exc:  # pragma: no cover - defensive; the scan itself is already stored
        log.warning("seller_conversation_scan.link_failed", scan_id=scan_id, error=_safe_error(exc))
        return {"error": _safe_error(exc)}


async def run_seller_scan(
    scan_id: int, *, store_details: bool = False, owner: str = "worker"
) -> dict:
    """Classify one connected account's conversations — the same pipeline as an inventory
    account, opened through the seller session rather than an account credential.

    There is no account lease here (a seller is not inventory): the single worker consumer is
    what keeps two clients off one session file. The client is always closed in ``finally``.
    """
    from .sellers import seller_session_path

    client = None
    _mark_running(scan_id)
    try:
        with session_scope() as session:
            scan = session.get(ConversationScan, scan_id)
            if scan is None:
                raise NotFoundError(f"No conversation scan with id {scan_id}.")
            seller = session.get(SellerAccount, scan.seller_account_id)
            if seller is None or not seller.authorized:
                raise NotFoundError("The connected account for this scan is gone or signed out.")
            phone = seller.phone

        client = await get_gateway().seller_session(phone, seller_session_path(phone))
        metas = await client.dialogs(limit=DIALOG_LIMIT)
        classified = classify_many(metas)
        _store_results(scan_id, classified, store_details=store_details)
        linked = _link_known_chats(scan_id, metas)
        tally = counts(classified)
        log.info("seller_conversation_scan.done", scan_id=scan_id, **tally)
        return {"scan_id": scan_id, "total": tally["total"], "counts": tally, "linked": linked}
    except Exception as exc:
        _mark_failed(scan_id, exc)
        if _is_dead_session(exc):
            log.info(
                "seller_conversation_scan.session_dead", scan_id=scan_id, detail=str(exc)[:120]
            )
            return {"scan_id": scan_id, "total": 0, "counts": {}, "session_dead": True}
        raise
    finally:
        if client is not None:
            with suppress(Exception):
                await client.close()
