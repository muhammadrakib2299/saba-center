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

    A number set aside because a buyer has it is not scanned (**D140**): a scan is a dial.
    """
    from . import inventory

    account = session.get(Account, account_id)
    if account is not None:
        inventory.refuse_a_buyers_number(account)
    if _active_scan(session, account_id=account_id) is not None:
        raise ConflictError("A conversation scan is already running for this account.")
    scan = ConversationScan(account_id=account_id, status=ConversationScanStatus.PENDING)
    session.add(scan)
    session.flush()
    return scan


def create_seller_scan(session: Session, seller_account_id: int) -> ConversationScan:
    """The same, for one of the operator's own connected accounts.

    A scan row with no task behind it says *running* for ever and would refuse every scan
    after it: its task was lost with the app on its last try, or gave up after a day of
    waiting for the account (`worker._execute`). Nothing will finish it, so it is closed here
    and the new one made. This was the first sync's alone (the setup review's S9); the hourly
    pass then skipped the account every hour, and *Rescan* answered 409 (the second review of
    the setup work).
    """
    active = _active_scan(session, seller_account_id=seller_account_id)
    if active is not None:
        if live_task(session, active) is not None:
            raise ConflictError("A conversation scan is already running for this account.")
        active.status = ConversationScanStatus.FAILED
        active.finished_at = utcnow()
        active.error = "No task was left to finish this scan; a new one was started."
        log.warning("seller_conversation_scan.abandoned", scan_id=active.id)
    scan = ConversationScan(
        seller_account_id=seller_account_id, status=ConversationScanStatus.PENDING
    )
    session.add(scan)
    session.flush()
    return scan


def live_task(session: Session, scan: ConversationScan):
    """The queued or running task that fills ``scan``, or ``None`` when no task will.

    The task names its scan in its payload, and the scan row does not name its task, so this
    is the one way from a scan to the work behind it.
    """
    from ..domain.states import TaskState
    from ..infra.models import Task

    for task in session.scalars(
        select(Task).where(
            Task.kind.in_(["conversation_scan", "seller_conversation_scan"]),
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    ):
        if int((task.payload or {}).get("scan_id", -1)) == scan.id:
            return task
    return None


def seller_scan_to_follow(session: Session, seller_account_id: int):
    """A scan of one connected account for a caller that wants one done, not refused.

    Returns ``(scan, task)``: the scan already queued or running for the account and the task
    that fills it, or a new scan and ``None``, for the caller to queue. One scan at a time per
    account (:func:`create_seller_scan`), and the hourly pass queues one for every account, so
    the first sync often finds one there before it (the setup review's S9).

    A scan row with no task behind it is closed and a new one made, as
    :func:`create_seller_scan` does for every caller.
    """
    scan = _active_scan(session, seller_account_id=seller_account_id)
    if scan is not None:
        task = live_task(session, scan)
        if task is not None:
            return scan, task
    return create_seller_scan(session, seller_account_id), None


def _cancel(session: Session, scan: ConversationScan | None) -> tuple[ConversationScan, int | None]:
    """Soft-cancel a scan and close its row.

    The same soft-cancel shape as the import path: a queued task is marked DEAD so the
    worker never starts it, and the scan row is closed so nothing reads "running" forever.
    A worker already mid-scan finishes the current call; the row is still closed because its
    result is no longer wanted. Already-stored rows are kept — cancellation never deletes data.
    """
    if scan is None:
        raise ConflictError("No conversation scan is running for this account.")

    task_id: int | None = None
    task = live_task(session, scan)
    if task is not None:
        task.withdraw("cancelled by operator")
        task_id = task.id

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


#: Newest-touched chat first — the order Telegram itself shows a chat list in, and the one
#: an operator scanning for *the bot I was talking to* expects.
#:
#: It used to be ``id DESC``. Rows are inserted in Telegram's own order, which is already
#: newest-first, so reversing it opened the table on the account's most ancient dead group:
#: page 1 of this account's 89 chats was five conversations last touched in 2020.
#:
#: The null test comes first because a chat with no recorded activity has no place at the
#: top; ``False`` sorts before ``True``, so those trail. ``NULLS LAST`` would say the same
#: thing but is not portable to every SQLite this app has to run on.
_BY_ACTIVITY = (
    AccountConversation.last_activity_at.is_(None),
    AccountConversation.last_activity_at.desc(),
    AccountConversation.id.desc(),
)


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
            .order_by(*_BY_ACTIVITY)
        )
    )


def count_for_owner(
    session: Session, *, account_id: int | None = None, seller_account_id: int | None = None
) -> int:
    """How many conversation rows are stored for this owner right now.

    What ``SellerOut.conversations`` is supposed to mean, and what the delete dialog counts
    when it promises the operator what will go. Reading it off the ``dialogs`` snapshot
    instead let a scan that stored no rows claim *0 scanned conversations* about an account
    holding 89 of them.
    """
    from sqlalchemy import func

    scan_id = latest_detailed_scan_id(
        session, account_id=account_id, seller_account_id=seller_account_id
    )
    if scan_id is None:
        return 0
    return int(
        session.scalar(
            select(func.count())
            .select_from(AccountConversation)
            .where(
                _owner_rows(account_id=account_id, seller_account_id=seller_account_id),
                AccountConversation.scan_id == scan_id,
            )
        )
        or 0
    )


#: A stored conversation type, as the dialog picker's three kinds. A private chat with a
#: person is not something a buyer or a price feed can ever be, so it has no kind here and
#: is skipped — the same rule ``_dialog_kind`` keeps on the live read.
_PICKER_KIND = {
    "bot": "bot",
    "channel": "channel",
    "group": "group",
    "supergroup": "group",
}


def reachable_from_scan(session: Session, seller_account_id: int) -> list[dict]:
    """The bots, channels and groups of the latest scan, in the picker's ``DialogOut`` shape.

    The same answer ``sellers.list_dialogs`` gives, read from the record instead of from
    Telegram. Opening a tab was dialling an account and enumerating up to 500 dialogs — the
    single most flood-wait-prone call in the app, fired by a click — to redraw a list the
    hourly scan had already written down.
    """
    rows = all_conversations(session, seller_account_id=seller_account_id)
    out: list[dict] = []
    for row in rows:
        kind = _PICKER_KIND.get(str(row.conversation_type))
        if kind is None or row.external_conversation_id is None:
            continue
        out.append(
            {
                "peer_id": int(row.external_conversation_id),
                "kind": kind,
                "title": (row.title or "").strip(),
                "username": row.username or None,
                "participants": row.member_count,
                "verified": bool((row.details or {}).get("verified", False)),
            }
        )
    order = {"bot": 0, "channel": 1, "group": 2}
    out.sort(key=lambda d: (order.get(d["kind"], 9), -(d["participants"] or 0), d["title"]))
    return out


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
        # *Groups* means both kinds. Telegram's split between a group and a supergroup is
        # its own history, not a distinction an operator scanning a chat list is making —
        # and the counters everything else shows (`dialogs["groups"]`, the picker's *Group*
        # tab) have always added them together. Filtering on `group` alone answered 13 of
        # the 38 the number beside it promised.
        kinds = ["group", "supergroup"] if ctype == "group" else [ctype]
        base = base.where(AccountConversation.conversation_type.in_(kinds))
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
        base.order_by(*_BY_ACTIVITY).offset((page - 1) * page_size).limit(page_size)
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


def _mark_waiting(scan_id: int) -> None:
    """Back in the queue: the account was busy, and the worker will run the scan again."""
    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        if scan is None:  # pragma: no cover - defensive
            return
        scan.status = ConversationScanStatus.PENDING
        scan.error = None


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
    if rows:
        kinds: Counter[str] = Counter(str(row.conversation_type) for row in rows)
        dialogs = {
            "total": len(rows),
            "private": kinds.get("person", 0),
            "bots": kinds.get("bot", 0),
            "groups": kinds.get("group", 0) + kinds.get("supergroup", 0),
            "channels": kinds.get("channel", 0),
            "archived": sum(1 for row in rows if row.is_archived),
            "unread": sum(int(row.unread_count or 0) for row in rows),
            # How many chats hold anything, beside how much they hold.
            #
            # The sum alone is not a fact anybody can act on: this account's read
            # **47,928**, of which 24,012 were one university department supergroup and
            # 15,304 an archived bus group. *41 chats have something unread* is the same
            # truth at a size a person can hold, and it is what the screen shows (§198).
            "unread_chats": sum(1 for row in rows if int(row.unread_count or 0) > 0),
        }
    elif scan.total_conversations:
        # A scan asked not to keep per-conversation rows still *counted* them, on its own
        # columns. Counting the rows alone wrote seven zeros onto an account with 89 chats
        # every hour, because the hourly rescan is exactly that kind of scan — and those
        # zeros were the Chats · Bots · Groups · Channels on both profile screens, the
        # Conversations tab's badge, the accounts header's total, and the sentence in the
        # delete dialog that promised nothing would be lost.
        #
        # Archived and unread have no column on the scan, so a details-less scan cannot
        # know them; the previous reading is kept rather than replaced by a zero that
        # would read as *nothing is unread*.
        previous = dict(seller.dialogs or {})
        dialogs = {
            "total": int(scan.total_conversations or 0),
            "private": int(scan.person_count or 0),
            "bots": int(scan.bot_count or 0),
            "groups": int(scan.group_count or 0) + int(scan.supergroup_count or 0),
            "channels": int(scan.channel_count or 0),
            "archived": int(previous.get("archived", 0) or 0),
            "unread": int(previous.get("unread", 0) or 0),
            "unread_chats": int(previous.get("unread_chats", 0) or 0),
        }
    else:
        # No rows and nothing counted: the account really has no chats.
        dialogs = dict.fromkeys(
            (
                "total",
                "private",
                "bots",
                "groups",
                "channels",
                "archived",
                "unread",
                "unread_chats",
            ),
            0,
        )
    seller.dialogs = dialogs
    seller.dialogs_at = utcnow()
    return dialogs


def _is_dead_session(exc: Exception) -> bool:
    from . import possession

    # The one function every caller asks first (review T6): it knows the gateway's own word
    # for a key revoked at the connect, which the markers below — Telethon's texts — do not.
    if possession.session_revoked(exc):
        return True
    text = f"{type(exc).__name__} {exc}".lower()
    return any(marker in text for marker in _DEAD_SESSION_MARKERS)


async def run_scan(scan_id: int, *, store_details: bool = False, owner: str = "worker") -> dict:
    """Execute one conversation scan: open the account, iterate dialogs, classify, store.

    One account at a time, so a failure here is a failure of this scan only. The client is
    always closed, and the account lease always released.
    """
    from .verification import _acquire_lease, _release_lease, build_credential, open_account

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

        client = await open_account(credential, actor=owner)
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
    from ..infra.telegram import VerifyOutcome, VerifyResult
    from ..infra.telegram.gateway import FloodWait
    from .sellers import SellerBusyError, _note_flood_wait, note_signed_out, open_seller

    client = None
    phone: str | None = None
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

        client = await open_seller(phone)
        metas = await client.dialogs(limit=DIALOG_LIMIT)
        classified = classify_many(metas)
        _store_results(scan_id, classified, store_details=store_details)
        linked = _link_known_chats(scan_id, metas)
        tally = counts(classified)
        log.info("seller_conversation_scan.done", scan_id=scan_id, **tally)
        return {"scan_id": scan_id, "total": tally["total"], "counts": tally, "linked": linked}
    except SellerBusyError:
        # A run holds the account (D74), and the worker defers this task until it is free —
        # so the scan is waiting, not failed. It used to be written down FAILED, with an
        # ERROR in the log, for a wait its own message calls temporary (2026-11-18).
        _mark_waiting(scan_id)
        log.info("seller_conversation_scan.deferred_busy", scan_id=scan_id)
        raise
    except FloodWait as exc:
        # Telegram named a wait, at the connect or on the chat list itself — the read it is
        # quickest to answer with one. Waiting too, the same way: the worker defers the task
        # past Telegram's figure, and the wait is written on the account so the passes that
        # choose an account pass over it until then. The second half was the connect's alone
        # (`open_seller`), and the chat list's wait was three tries in six seconds and a dead
        # scan (the setup review's S6). The wait only, not its sentence: the sentence stayed
        # on the card as *failing* after the wait had passed and the scan had gone through.
        _mark_waiting(scan_id)
        if phone is not None:
            _note_flood_wait(phone, exc.retry_after_s, on_the_card=False)
        log.info(
            "seller_conversation_scan.deferred_flood_wait",
            scan_id=scan_id,
            seconds=exc.retry_after_s,
        )
        raise
    except Exception as exc:
        _mark_failed(scan_id, exc)
        if _is_dead_session(exc):
            log.info(
                "seller_conversation_scan.session_dead", scan_id=scan_id, detail=str(exc)[:120]
            )
            if phone is not None:
                # This scan asks for the chats and never who the account is, which is where every
                # other reader files it.
                note_signed_out(phone, VerifyResult(VerifyOutcome.DEAD, detail=str(exc)[:200]))
            return {"scan_id": scan_id, "total": 0, "counts": {}, "session_dead": True}
        raise
    finally:
        if client is not None:
            with suppress(Exception):
                await client.close()
