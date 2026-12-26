"""Connecting the operator's own Telegram accounts, and what they can reach.

The login code is typed by the operator and used once. It is never stored, never logged and
never written to the database — the backend holds it only for the moment it takes Telegram
to accept it.
"""

from __future__ import annotations

import contextlib

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...domain.errors import ConflictError, NotFoundError, ValidationError
from ...domain.phones import mask
from ...domain.states import SellerRole, TaskState
from ...infra.db import utcnow
from ...infra.models import (
    AccountConversation,
    AuditEvent,
    Buyer,
    BuyerBalanceRow,
    BuyerChannel,
    ConversationScan,
    SellerAccount,
    Task,
)
from ...services import audit, chat_export
from ...services import buyer_history as history_service
from ...services import buyers as buyers_service
from ...services import conversation_export as export_service
from ...services import conversations as conversations_service
from ...services import sellers as sellers_service
from ...services import sync_runs as sync_runs_service
from ...services.seller_health import SIGNED_OUT
from ...worker import declined_because, enqueue
from ..deps import db_session, require_operator, require_permission
from ..downloads import attachment
from ..schemas import (
    AccountConversationOut,
    AddBuyerFromDialogRequest,
    BuyerChannelPostOut,
    BuyerMessageOut,
    ChatMessageOut,
    ConversationReadOut,
    ConversationScanCancelOut,
    ConversationScanOut,
    ConversationScanRequest,
    DialogOut,
    FirstSyncOut,
    FirstSyncRequest,
    FromCenterOut,
    FromCenterPassOut,
    HistorySyncRequest,
    Page,
    PassProgressOut,
    QueuedTaskOut,
    SellerBuyerBalance,
    SellerCodeRequest,
    SellerDeleteOut,
    SellerHistoryOut,
    SellerLoginOut,
    SellerOut,
    SellerPasswordRequest,
    SellerPatch,
    SellerReachOut,
    SellerResendRequest,
    SellerStartRequest,
    SyncRunOut,
    TaskOut,
    TaskStateOut,
)

router = APIRouter(prefix="/sellers", tags=["sellers"])


def _reaches(session: Session, row: SellerAccount) -> list[SellerReachOut]:
    """The buyers this account has an observed route to — its scan saw the buyer's bot — and
    how many of each buyer's price feeds it follows. Observed, never assumed."""
    seen = {
        int(peer)
        for peer in session.scalars(
            select(AccountConversation.external_conversation_id)
            .where(
                AccountConversation.seller_account_id == row.id,
                AccountConversation.external_conversation_id.is_not(None),
            )
            .distinct()
        )
    }
    if not seen:
        return []
    feeds: dict[int, int] = {}
    for channel in session.scalars(select(BuyerChannel).where(BuyerChannel.active.is_(True))):
        if channel.channel_peer_id and int(channel.channel_peer_id) in seen:
            feeds[channel.buyer_id] = feeds.get(channel.buyer_id, 0) + 1
    return [
        SellerReachOut(
            key=buyer.key,
            display_name=buyer.display_name,
            bot_handle=buyer.bot_handle,
            active=bool(buyer.active),
            price_feeds=feeds.get(buyer.id, 0),
        )
        for buyer in buyers_service.list_buyers(session)
        if buyer.peer_id and int(buyer.peer_id) in seen
    ]


def _seller_balances(session: Session, row: SellerAccount) -> tuple[int, list[SellerBuyerBalance]]:
    """Calculates the current balances held with buyer bots through this connected Telegram session."""
    balance_rows = session.execute(
        select(BuyerBalanceRow, Buyer)
        .join(Buyer, Buyer.id == BuyerBalanceRow.buyer_id)
        .where(BuyerBalanceRow.seller_account_id == row.id)
        .order_by(BuyerBalanceRow.fetched_at.desc())
    ).all()
    seen: set[int] = set()
    items: list[SellerBuyerBalance] = []
    total = 0
    for b_row, buyer in balance_rows:
        if b_row.buyer_id in seen:
            continue
        seen.add(b_row.buyer_id)
        bal = int(b_row.balance_cents or 0)
        total += bal
        items.append(
            SellerBuyerBalance(
                buyer_key=buyer.key,
                buyer_name=buyer.display_name,
                balance_cents=bal,
                account_id=b_row.account_id,
                fetched_at=b_row.fetched_at,
            )
        )
    return total, items


def _to_out(session: Session, row: SellerAccount) -> SellerOut:
    tot_bal, bal_items = _seller_balances(session, row)
    return SellerOut.from_row(
        row,
        now=utcnow(),
        conversations_total=conversations_service.count_for_owner(
            session, seller_account_id=row.id
        ),
        buyers_reached=_reaches(session, row),
        history=history_service.counts_for(session, row),
        total_balance_cents=tot_bal,
        buyer_balances=bal_items,
    )


def _require(session: Session, phone: str) -> SellerAccount:
    row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
    if row is None:
        raise NotFoundError(f"No connected account {mask(phone)}.")
    return row


@router.get("", response_model=list[SellerOut])
def list_sellers(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[SellerOut]:
    return [_to_out(session, row) for row in sellers_service.list_sellers(session)]


@router.post(
    "/login/start",
    response_model=SellerLoginOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
async def start(payload: SellerStartRequest, _: str = Depends(require_operator)) -> SellerLoginOut:
    """Ask Telegram to send a login code to that number's own Telegram app."""
    return SellerLoginOut(**await sellers_service.start_login(payload.phone))


@router.post(
    "/login/resend",
    response_model=SellerLoginOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
async def resend(
    payload: SellerResendRequest, _: str = Depends(require_operator)
) -> SellerLoginOut:
    """Ask Telegram to try the next delivery channel on the active phone sign-in."""
    return SellerLoginOut(**await sellers_service.resend_code(payload.login_id))


@router.post(
    "/login/qr/start",
    response_model=SellerLoginOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
async def start_qr(_: str = Depends(require_operator)) -> SellerLoginOut:
    """Open an official Telegram QR login token for scanning on mobile Telegram."""
    return SellerLoginOut(**await sellers_service.start_qr_login())


@router.get(
    "/login/qr/{login_id}",
    response_model=SellerLoginOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
async def qr_status(login_id: str, _: str = Depends(require_operator)) -> SellerLoginOut:
    """Poll an active Telegram QR sign-in for confirmation, 2FA, or expiry."""
    return SellerLoginOut(**await sellers_service.poll_qr_login(login_id))


@router.post(
    "/login/code",
    response_model=SellerLoginOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
async def submit_code(
    payload: SellerCodeRequest, _: str = Depends(require_operator)
) -> SellerLoginOut:
    return SellerLoginOut(**await sellers_service.submit_code(payload.login_id, payload.code))


@router.post(
    "/login/password",
    response_model=SellerLoginOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
async def submit_password(
    payload: SellerPasswordRequest, _: str = Depends(require_operator)
) -> SellerLoginOut:
    """Only when the account has a cloud password. Also used once and discarded."""
    return SellerLoginOut(
        **await sellers_service.submit_password(payload.login_id, payload.password)
    )


@router.get(
    "/from-center",
    response_model=FromCenterOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def from_center(_: str = Depends(require_operator)) -> FromCenterOut:
    """What the member's connections on center came to on this PC (D259): the accounts that
    wait for their cloud password, and what the last pass did."""
    from ...services import shared_connections

    waiting = [
        {"phone": w.phone, "login_id": w.login_id, "hint": w.hint}
        for w in shared_connections.awaiting_password.values()
        if w.login_id in sellers_service._pending
    ]
    return FromCenterOut(
        awaiting_password=waiting,
        last_pass=FromCenterPassOut(**shared_connections.last_pass),
    )


@router.post(
    "/from-center/now",
    response_model=QueuedTaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def from_center_now(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> QueuedTaskOut:
    """Ask center now, rather than at the next ten minutes (D259)."""
    from ...config import get_settings

    if get_settings().server_mode:
        raise ConflictError("center has them already: this is for a PC.")
    task = enqueue(session, "bring_connections", {})
    return QueuedTaskOut(task_id=task.id)


@router.post(
    "/login/{login_id}/cancel",
    response_model=dict,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
async def cancel(login_id: str, _: str = Depends(require_operator)) -> dict:
    await sellers_service.cancel_login(login_id)
    return {"cancelled": login_id}


@router.get("/{phone}/dialogs", response_model=list[DialogOut])
async def dialogs(phone: str, _: str = Depends(require_operator)) -> list[DialogOut]:
    """Bots, channels and groups this account can already reach.

    This is how a new buyer is added without hunting for a peer id: the account is already
    in the chat, so the id is already known and can be pinned directly (**B13**).
    """
    return [DialogOut(**row) for row in await sellers_service.list_dialogs(phone)]


@router.get("/{phone}/reachable", response_model=list[DialogOut])
def reachable(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[DialogOut]:
    """The same bots, channels and groups as ``/dialogs`` — read from the latest scan.

    ``/dialogs`` dials Telegram and enumerates up to 500 conversations. The hourly scan
    already wrote every one of them down, so the screen that only wants to *look* reads
    this; ``/dialogs`` stays for the operator who asks for a live re-read, and for the
    connect flow, which has no scan yet.
    """
    row = _require(session, phone)
    return [
        DialogOut(**item) for item in conversations_service.reachable_from_scan(session, row.id)
    ]


@router.post(
    "/{phone}/attach",
    response_model=dict,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def attach(
    phone: str,
    payload: AddBuyerFromDialogRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Turn a chat this account is already in into a buyer, or a price channel for one.

    A buyer added this way starts **inactive with live runs off** and no markers: it can be
    dry-run and taught, and it cannot sell anything until someone reviews a transcript.
    """
    seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
    if seller is None or not seller.authorized:
        raise NotFoundError(f"{phone} is not connected.")

    if payload.kind in ("channel", "group"):
        if not payload.buyer_key:
            raise ConflictError("Say which buyer this channel publishes prices for.")
        buyer = buyers_service.get_buyer(session, payload.buyer_key)
        existing = session.scalar(
            select(BuyerChannel).where(
                BuyerChannel.buyer_id == buyer.id,
                BuyerChannel.channel_peer_id == payload.peer_id,
            )
        )
        if existing is not None:
            return {"status": "already_attached", "buyer": buyer.key, "channel": existing.id}
        channel = BuyerChannel(
            buyer_id=buyer.id,
            channel_peer_id=payload.peer_id,
            title=payload.title[:160],
            invite_or_handle=payload.username or "",
            joined=True,
            active=True,
        )
        session.add(channel)
        session.flush()
        return {"status": "channel_attached", "buyer": buyer.key, "channel": channel.id}

    # A bot becomes a buyer.
    existing = session.scalar(select(Buyer).where(Buyer.peer_id == payload.peer_id))
    if existing is not None:
        return {"status": "already_a_buyer", "buyer": existing.key}

    known = buyers_service.seed_for_peer(payload.peer_id)
    if known is not None:
        # A bot the app knows, deleted here before and met again in a chat list. It was added with
        # no script and no markers, as a bot nobody had ever seen (2026-12-26).
        buyer = buyers_service.create_buyer(
            session,
            {
                "key": known.key,
                "display_name": known.display_name,
                "short_name": known.short_name,
                "bot_handle": known.bot_handle,
                "active": False,
            },
        )
        return {"status": "buyer_added", "buyer": buyer.key, "peer_id": buyer.peer_id}

    key = (payload.username or payload.title or f"buyer{payload.peer_id}").lower()
    key = (
        "".join(ch if ch.isalnum() else "_" for ch in key).strip("_")[:40]
        or f"buyer{payload.peer_id}"
    )
    if session.scalar(select(Buyer).where(Buyer.key == key)):
        key = f"{key}_{payload.peer_id % 10000}"

    buyer = Buyer(
        key=key,
        display_name=payload.title or key,
        bot_handle=f"@{payload.username}" if payload.username else "",
        peer_id=payload.peer_id,
        peer_pinned_at=utcnow(),
        commands={
            "start": "/start",
            **({"prices": payload.prices_command} if payload.prices_command else {}),
        },
        active=False,
        live_runs_enabled=False,
        notes="Added from a connected account's chat list. No markers yet: every reply will "
        "classify as unknown until someone teaches it, which is safe and sells nothing.",
    )
    session.add(buyer)
    session.flush()
    return {"status": "buyer_added", "buyer": buyer.key, "peer_id": buyer.peer_id}


# -- one account, managed --------------------------------------------------------


#: What a first synchronisation does, in the order the operator is shown it. Real tasks, every
#: one — nothing here is a decorative step that waits on a timer. The history read sits
#: after the scan because the scan is what records the account's routes to the buyers and
#: attaches the price feeds it already follows (**D38**); the history is read along those.
FIRST_SYNC_KINDS = (
    "seller_sync",
    "seller_conversation_scan",
    "seller_history_sync",
    "sync_prices_all",
    "sync_buyer_books",
)


#: What an account check found, for a report that does not say it in words: one recorded before
#: the check kept its sentence, or an account deleted while it was being checked.
_CHECK_FOUND = {
    "unreachable": "Could not reach Telegram",
    "dead": SIGNED_OUT,
    "banned": "Telegram has banned this account.",
    "needs_2fa": (
        "Telegram is asking this account for its cloud password — reconnect it and enter the "
        "password."
    ),
    "gone": "The account is no longer connected here.",
}

#: The report keys that hold what a pass read: some of them filled is some of the work done.
_READ = {
    "seller_history_sync": ("buyers", "channels"),
    "sync_prices_all": ("asked", "listened", "balances"),
    "sync_buyer_books": ("balances",),
}

#: Why a pass that met no problem read nothing, when its report has no note of its own.
_NOTHING_READ = {
    "sync_prices_all": "No buyer's prices could be read yet",
    "sync_buyer_books": "No buyer's books could be read through this account yet",
}


def _outcome(row: Task) -> tuple[str | None, str | None, int]:
    """What an ended first-sync task did — ``(outcome, note, problems)`` — from its own report.

    The state says only that a task ended. Each of these handlers ends *done* without the work
    in hand: the account check turns a failure to connect into *unreachable*, the history and
    price passes decline when nothing is reachable yet, a price pass notes each buyer it could
    not ask and goes on, and the scan answers a dead session. The screen drew *Done* for every
    one, and the toast said *prices current* over an empty Prices page (the setup review's S2).
    """
    if row.state in (TaskState.DEAD, TaskState.FAILED):
        return "failed", row.last_error, 0
    if row.state is not TaskState.DONE:
        return None, None, 0
    result = row.result if isinstance(row.result, dict) else {}
    errors = [str(error) for error in result.get("errors") or [] if str(error).strip()]

    declined = declined_because(result)
    if declined is not None:
        # A pass that tried every account and reached none declines too, with each account's
        # reason in its errors: that is a failure, not nothing to do yet.
        return ("failed" if errors else "skipped"), declined, len(errors)

    if row.kind == "seller_sync":
        found = str(result.get("outcome") or "")
        if found == "alive":
            return "ok", None, 0
        return "failed", str(result.get("detail") or _CHECK_FOUND.get(found, found)), 0

    if row.kind == "seller_conversation_scan":
        if result.get("session_dead"):
            return "failed", _CHECK_FOUND["dead"], 0
        linked = result.get("linked")
        # Read, and worth saying when no buyer was among the chats: the history, prices and books
        # read along the routes the scan finds, so that is why they read nothing.
        if isinstance(linked, dict) and linked.get("buyers_reached") == []:
            return "ok", "No buyer's bot is in this account's chats yet", 0
        return "ok", None, 0

    if result.get("nothing_to_read"):
        return "ok", str(result["nothing_to_read"]), 0

    read = _READ.get(row.kind)
    if read is None:
        return ("partial", errors[0], len(errors)) if errors else ("ok", None, 0)
    did = any(result.get(key) for key in read)
    if errors:
        return ("partial" if did else "failed"), errors[0], len(errors)
    if not did:
        notes = [str(note) for note in result.get("skipped") or [] if str(note).strip()]
        return "skipped", notes[0] if notes else _NOTHING_READ.get(row.kind), 0
    return "ok", None, 0


def _running(row: Task) -> tuple[PassProgressOut | None, int | None]:
    """A running task's progress, as its pass writes it, and how long this try has run.

    *Getting buyer prices* was one *Working…* for as long as the pass took, naming no buyer and
    no time, so a person could not tell a slow bot from a stuck screen (the setup review's S5).
    """
    if row.state is not TaskState.LEASED:
        return None, None
    raw = row.result.get("progress") if isinstance(row.result, dict) else None
    progress = None
    if isinstance(raw, dict) and isinstance(raw.get("total"), int) and raw["total"] > 0:
        progress = PassProgressOut(
            done=int(raw.get("done") or 0),
            total=int(raw["total"]),
            current=str(raw.get("current") or ""),
        )
    started = row.started_at
    return progress, (max(0, int((utcnow() - started).total_seconds())) if started else None)


def _task_states(session: Session, ids: list[int]) -> list[TaskStateOut]:
    rows = {row.id: row for row in session.scalars(select(Task).where(Task.id.in_(ids))).all()}
    out: list[TaskStateOut] = []
    for task_id in ids:
        row = rows.get(task_id)
        if row is None:
            continue
        outcome, note, problems = _outcome(row)
        progress, running_s = _running(row)
        out.append(
            TaskStateOut(
                id=row.id,
                kind=row.kind,
                state=str(row.state),
                error=row.last_error,
                outcome=outcome,
                note=note,
                problems=problems,
                progress=progress,
                running_s=running_s,
            )
        )
    return out


@router.post(
    "/{phone}/first-sync",
    response_model=FirstSyncOut,
    status_code=202,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def start_first_sync(
    phone: str,
    payload: FirstSyncRequest | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> FirstSyncOut:
    """Everything a freshly connected account needs, queued in one go.

    Connecting an account and then leaving it inert until someone finds the Sync button was
    the gap: the account was authorised, and the app still knew none of its chats and none of
    its buyers' prices. ``FIRST_SYNC_KINDS`` are the things that make it useful, and they are the
    same tasks the scheduler runs on its own clock — this only brings them forward. The screen
    draws one line for each of them (``firstSync.ts``, whose node tests read the tuple).

    ``kinds`` runs some of them again: the screen's *Try again* sends the steps that did not do
    their work (the setup review's S7). Its toast used to send the person to the card's *Sync
    now*, which runs the account check alone.
    """
    row = _require(session, phone)
    wanted = list(FIRST_SYNC_KINDS)
    if payload is not None and payload.kinds:
        unknown = sorted(set(payload.kinds) - set(FIRST_SYNC_KINDS))
        if unknown:
            raise ValidationError(f"Not a step of the first sync: {', '.join(unknown)}.")
        wanted = [kind for kind in FIRST_SYNC_KINDS if kind in payload.kinds]

    tasks = []
    # The check takes the account's photo and not its chat list. The sign-in has just walked the
    # list, the scan below walks it again and writes the same counts on the card, and a third
    # walk inside a minute was the likeliest way to a flood wait (the setup review's S10).
    if "seller_sync" in wanted:
        tasks.append(enqueue(session, "seller_sync", {"phone": phone, "chats": False}))

    # A scan may already be queued or running — the hourly pass queues one for every account,
    # and the operator may have got there first. That task is as good as one queued here, so the
    # sync follows it. This comment said so before the code did: the step was dropped, and its
    # stage waited for the whole sync with the bar short of full (the setup review's S9).
    # The steps after it wait for it (`worker._after_the_scan`): the queue runs them in this
    # order only until the scan is put back past a flood wait, and then they ran first and read
    # nothing (the setup review's S6).
    after: dict = {}
    if "seller_conversation_scan" in wanted:
        scan, running = conversations_service.seller_scan_to_follow(session, row.id)
        tasks.append(
            running
            or enqueue(
                session,
                "seller_conversation_scan",
                {"scan_id": scan.id, "store_details": True},
            )
        )
        after = {"after_scan": scan.id}

    # The buyer record: ninety days of bot conversations and price-channel posts, read after
    # the scan so the account's routes to the buyers — and the feeds it follows — exist.
    if "seller_history_sync" in wanted:
        tasks.append(enqueue(session, "seller_history_sync", {"phone": phone, **after}))

    if "sync_prices_all" in wanted:
        tasks.append(enqueue(session, "sync_prices_all", {**after}))
    # Last, so the conversation scan above has stored this account's routes to the buyers before
    # we try to read its books through them. Through this account alone: over every account,
    # the step was graded by the others (the second review of the setup work).
    if "sync_buyer_books" in wanted:
        tasks.append(enqueue(session, "sync_buyer_books", {"phone": phone, **after}))
    session.flush()

    audit.record(
        session,
        action="seller.first_sync_requested",
        entity_type="seller_account",
        entity_id=row.id,
        after={
            "phone_masked": mask(phone),
            "tasks": [task.id for task in tasks],
            "kinds": wanted,
        },
    )
    return FirstSyncOut(tasks=_task_states(session, [task.id for task in tasks]))


#: How many first-sync requests the newest one is looked for among: a start and its retries.
_LATEST_LOOKBACK = 20


@router.get("/{phone}/first-sync/latest", response_model=FirstSyncOut)
def latest_first_sync(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> FirstSyncOut:
    """This account's newest first sync, as it stands: for the screens that open it again.

    The ids lived only in the dialog that started the sync, so closing it — the ✕, a click on
    the dimmed page, Escape — lost the progress for good, with the sync still running and the
    number refused if connected again (the setup review's S4). The request's audit row names its
    tasks. A *Try again* writes one naming only the steps it ran again, so each stage is the task
    most recently queued for it, back to the newest request that ran every step.
    """
    row = _require(session, phone)
    events = session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.action == "seller.first_sync_requested",
            AuditEvent.entity_type == "seller_account",
            AuditEvent.entity_id == str(row.id),
        )
        .order_by(AuditEvent.id.desc())
        .limit(_LATEST_LOOKBACK)
    ).all()
    newest: dict[str, int] = {}
    for event in events:
        after = event.after or {}
        ids = [task_id for task_id in after.get("tasks") or [] if isinstance(task_id, int)]
        kinds = dict(session.execute(select(Task.id, Task.kind).where(Task.id.in_(ids))).all())
        for task_id in ids:
            if task_id in kinds:
                newest.setdefault(kinds[task_id], task_id)
        # A request that ran every step is where this sync began; an older one is another sync.
        # (A row written before retries existed names no kinds, and ran every step.)
        if set(after.get("kinds") or FIRST_SYNC_KINDS) >= set(FIRST_SYNC_KINDS):
            break
    ids = [newest[kind] for kind in FIRST_SYNC_KINDS if kind in newest]
    return FirstSyncOut(
        tasks=_task_states(session, ids), requested_at=events[0].at if events else None
    )


@router.get("/{phone}/first-sync", response_model=FirstSyncOut)
def first_sync_status(
    phone: str,
    tasks: str = "",
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> FirstSyncOut:
    """Where those exact tasks got to. `tasks` is the comma-separated list POST returned."""
    _require(session, phone)
    ids = [int(part) for part in tasks.split(",") if part.strip().isdigit()]
    return FirstSyncOut(tasks=_task_states(session, ids) if ids else [])


@router.get("/{phone}", response_model=SellerOut)
def get_seller(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> SellerOut:
    return _to_out(session, _require(session, phone))


@router.patch(
    "/{phone}",
    response_model=SellerOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def patch_seller(
    phone: str,
    payload: SellerPatch,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> SellerOut:
    """Rename it, change its role, or pause/resume it — the three things the operator owns
    about a connected account. `active` is the pause switch, which had no handle at all."""
    row = _require(session, phone)
    changed: dict = {}
    if payload.label is not None:
        row.label = payload.label
        changed["label"] = payload.label
    if payload.role is not None:
        row.role = SellerRole(payload.role)
        changed["role"] = payload.role
    if payload.active is not None:
        row.active = payload.active
        changed["active"] = payload.active
    if payload.is_default:
        # Through the service, because "exactly one default" is a rule about *other* rows and
        # this route only holds one. It audits separately — which account stopped being the
        # default is worth reading back, and `seller.updated` has nowhere to put it.
        sellers_service.set_default(session, row.phone, actor=actor)
        changed["is_default"] = True
    if changed:
        audit.record(
            session,
            action="seller.updated",
            actor=actor,
            entity_type="seller",
            entity_id=phone,
            after=changed,
        )
    session.flush()
    return _to_out(session, row)


@router.post(
    "/{phone}/sync",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def sync_seller_now(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """Re-check this account now — a health check that dials Telegram, so it is a task."""
    _require(session, phone)
    return TaskOut.model_validate(enqueue(session, "seller_sync", {"phone": phone}))


@router.get("/{phone}/sync-runs", response_model=Page[SyncRunOut])
def seller_sync_runs(
    phone: str,
    kind: str = "",
    exclude: str = "",
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Page[SyncRunOut]:
    """This account's synchronisation history — health checks, price pulls and scans it fed.

    ``kind`` and ``exclude`` are comma-separated run kinds, so a screen can ask for the runs
    that are *about this account* without paging through the price cron that merely used it.
    """
    _require(session, phone)
    rows, total = sync_runs_service.page(
        session,
        target_type="seller",
        target_id=phone,
        kinds=[part for part in kind.split(",") if part.strip()],
        exclude_kinds=[part for part in exclude.split(",") if part.strip()],
        page=page,
        page_size=page_size,
    )
    return Page[SyncRunOut](
        items=[SyncRunOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


# -- the buyer record, per connected account (D39) --------------------------------


@router.get("/{phone}/history", response_model=SellerHistoryOut)
def seller_history(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> SellerHistoryOut:
    """What is on record for this account: its buyer conversations and the posts of the price
    channels it follows — how many, from whom, and how far back."""
    row = _require(session, phone)
    return SellerHistoryOut(**history_service.summary(session, row))


@router.get("/{phone}/history/messages", response_model=Page[BuyerMessageOut])
def seller_history_messages(
    phone: str,
    buyer: str | None = None,
    q: str | None = None,
    kind: str | None = None,
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Page[BuyerMessageOut]:
    """The buyer-bot conversations on record for this account, newest first. `kind` filters
    on what a message was read as — `sold`, `received`, `frozen` …"""
    row = _require(session, phone)
    rows, total = history_service.page_messages(
        session, row.id, buyer_key=buyer, q=q, kind=kind, page=page, page_size=page_size
    )
    return Page[BuyerMessageOut](
        items=[
            BuyerMessageOut(
                id=message.id,
                buyer_key=owner.key,
                buyer_name=owner.display_name,
                peer_id=message.peer_id,
                message_id=message.message_id,
                sent_at=message.sent_at,
                outgoing=message.outgoing,
                text=message.text,
                event_kind=message.event_kind,
                event_phone=message.event_phone,
                price_cents=message.price_cents,
            )
            for message, owner in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/{phone}/history/posts", response_model=Page[BuyerChannelPostOut])
def seller_history_posts(
    phone: str,
    buyer: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Page[BuyerChannelPostOut]:
    """The price-channel posts on record from the channels this account follows, newest
    first, each with the prices it carried."""
    row = _require(session, phone)
    rows, total = history_service.page_posts(
        session, row.id, buyer_key=buyer, q=q, page=page, page_size=page_size
    )
    return Page[BuyerChannelPostOut](
        items=[
            BuyerChannelPostOut(
                id=post.id,
                channel_id=post.channel_id,
                buyer_key=owner.key,
                buyer_name=owner.display_name,
                channel_title=channel.title or "",
                message_id=post.message_id,
                posted_at=post.posted_at,
                text=post.text,
                quotes=list(post.quotes or []),
                quote_count=post.quote_count,
            )
            for post, channel, owner in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.post(
    "/{phone}/history-sync",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def start_history_sync(
    phone: str,
    payload: HistorySyncRequest | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """Read this account's buyer conversations and price-channel posts now — the configured
    window (90 days) the first time, only what is new after. A task, because it dials."""
    _require(session, phone)
    body: dict = {"phone": phone}
    if payload is not None and payload.days:
        body["days"] = payload.days
    task = enqueue(session, "seller_history_sync", body)
    audit.record(
        session,
        action="seller.history_sync_requested",
        entity_type="seller_account",
        entity_id=phone,
        after={"phone_masked": mask(phone), "days": body.get("days"), "task": task.id},
    )
    return TaskOut.model_validate(task)


@router.get("/{phone}/photo")
def seller_photo(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> FileResponse:
    """The account's own profile photo, as the last health check saw it. 404 is a real
    answer the card draws: plenty of accounts have none, and *no photo* differs from
    *never looked*."""
    row = _require(session, phone)
    path = sellers_service.seller_photo_path(phone)
    if not row.has_photo or not path.is_file():
        raise NotFoundError(f"{mask(phone)} has no stored profile photo.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# -- the conversation scan, for a connected account -------------------------------


@router.post(
    "/{phone}/conversation-scan",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def start_seller_conversation_scan(
    phone: str,
    payload: ConversationScanRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """Classify what this account's chats are — metadata only, never message content. A
    second request while one is running gets a 409, not a second task."""
    row = _require(session, phone)
    scan = conversations_service.create_seller_scan(session, row.id)
    task = enqueue(
        session,
        "seller_conversation_scan",
        {"scan_id": scan.id, "store_details": payload.store_details},
    )
    audit.record(
        session,
        action="seller_conversation_scan.requested",
        entity_type="conversation_scan",
        entity_id=scan.id,
        after={"phone_masked": mask(phone), "store_details": payload.store_details},
    )
    return TaskOut.model_validate(task)


@router.post(
    "/{phone}/conversation-scan/rescan",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def rescan_seller_conversations(
    phone: str,
    payload: ConversationScanRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    row = _require(session, phone)
    scan = conversations_service.create_seller_scan(session, row.id)
    task = enqueue(
        session,
        "seller_conversation_scan",
        {"scan_id": scan.id, "store_details": payload.store_details},
    )
    audit.record(
        session,
        action="seller_conversation_scan.rescan",
        entity_type="conversation_scan",
        entity_id=scan.id,
        after={"phone_masked": mask(phone), "store_details": payload.store_details},
    )
    return TaskOut.model_validate(task)


@router.get("/{phone}/conversation-scan", response_model=ConversationScanOut)
def latest_seller_conversation_scan(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ConversationScanOut:
    row = _require(session, phone)
    scan = conversations_service.latest_seller_scan(session, row.id)
    if scan is None:
        raise NotFoundError(f"No conversation scan for {mask(phone)} yet.")
    return ConversationScanOut.model_validate(scan)


@router.post(
    "/{phone}/conversation-scan/cancel",
    response_model=ConversationScanCancelOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def cancel_seller_conversation_scan(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ConversationScanCancelOut:
    row = _require(session, phone)
    scan, task_id = conversations_service.cancel_seller_scan(session, row.id)
    audit.record(
        session,
        action="seller_conversation_scan.cancelled",
        entity_type="conversation_scan",
        entity_id=scan.id,
        after={"phone_masked": mask(phone), "task_id": task_id},
    )
    return ConversationScanCancelOut(scan_id=scan.id, task_id=task_id, status=scan.status.value)


@router.get("/{phone}/conversations", response_model=Page[AccountConversationOut])
def seller_conversations(
    phone: str,
    q: str | None = None,
    type: str | None = Query(default=None, alias="type"),
    scan_id: int | None = None,
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Page[AccountConversationOut]:
    """Paged, searchable, type-filterable — a connected account can hold hundreds of chats."""
    row = _require(session, phone)
    rows, total = conversations_service.page_seller_conversations(
        session, row.id, scan_id=scan_id, q=q, ctype=type, page=page, page_size=page_size
    )
    return Page[AccountConversationOut](
        items=[AccountConversationOut.model_validate(r) for r in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/{phone}/conversations/{conversation_id}/messages", response_model=ConversationReadOut)
async def read_seller_conversation(
    phone: str,
    conversation_id: int,
    response: Response,
    limit: int = Query(50, ge=1, le=100),
    before: int | None = Query(None, ge=1),
    q: str = Query("", max_length=200),
    _: str = Depends(require_operator),
) -> ConversationReadOut:
    """One page of that chat, read live from Telegram and shown — never stored.

    The only place message content passes through the API. `no-store` so no cache keeps
    what the database deliberately does not; `before` pages older by message id; `q` is
    Telegram's own search, not ours.
    """
    response.headers["Cache-Control"] = "no-store"
    result = await sellers_service.read_conversation(
        phone, conversation_id, limit=limit, before_id=before, query=q
    )
    return ConversationReadOut(**result)


@router.post(
    "/{phone}/conversations/{conversation_id}/messages",
    response_model=ChatMessageOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
async def send_seller_conversation_message(
    phone: str,
    conversation_id: int,
    request: Request,
    _: str = Depends(require_operator),
) -> ChatMessageOut:
    """Send text, reply, or upload an image/video/document into a Telegram chat live through this account."""
    content_type = request.headers.get("content-type", "")
    text = ""
    reply_to = None
    file_bytes = None
    file_name = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        text = str(form.get("text") or "")
        reply_to_raw = form.get("reply_to")
        if reply_to_raw:
            with contextlib.suppress(ValueError):
                reply_to = int(reply_to_raw)
        upload = form.get("file")
        if upload and hasattr(upload, "read"):
            file_bytes = await upload.read()
            file_name = getattr(upload, "filename", "attachment")
    else:
        body = await request.json()
        text = str(body.get("text") or "")
        reply_to = body.get("reply_to")

    if not text and not file_bytes:
        raise ValidationError("Message text or a file is required.")

    message = await sellers_service.send_conversation_message(
        phone,
        conversation_id,
        text=text,
        file_bytes=file_bytes,
        file_name=file_name,
        reply_to=reply_to,
    )
    return ChatMessageOut(
        id=message.id,
        at=message.at,
        outgoing=message.outgoing,
        sender=message.sender,
        text=message.text,
        media=message.media,
        media_label=message.media_label,
        service=message.service,
        reply_to=message.reply_to,
        edited=message.edited,
    )


# -- one chat's history, as a file ---------------------------------------------------


async def _export_chat(phone: str, conversation_id: int, days: int | None, fmt: str) -> Response:
    export = await sellers_service.export_conversation(phone, conversation_id, days=days, fmt=fmt)
    body, media_type = chat_export.render(export, fmt)
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": attachment(chat_export.filename(export, fmt)),
            "Cache-Control": "no-store",
        },
    )


@router.get("/{phone}/conversations/{conversation_id}/export.txt")
async def export_seller_conversation_txt(
    phone: str,
    conversation_id: int,
    days: int | None = Query(None, ge=1, le=3650),
    _: str = Depends(require_operator),
) -> Response:
    """The chat's last ``days`` days (the server's default is 90), **read live from
    Telegram** a hundred messages at a time back to the window, and written as the drawer
    shows it — a header, a line per day, ``[HH:MM] Who: text``, times in UTC.

    The only other place message content passes through the API, and it passes the same way
    as the page read: ``no-store``, nothing lands in a table, the audit log records that a
    read happened and how many lines. Capped at ``TGSELL_CHAT_EXPORT_MAX_MESSAGES``; a file
    the cap cut short says so at its foot.
    """
    return await _export_chat(phone, conversation_id, days, "txt")


@router.get("/{phone}/conversations/{conversation_id}/export.json")
async def export_seller_conversation_json(
    phone: str,
    conversation_id: int,
    days: int | None = Query(None, ge=1, le=3650),
    _: str = Depends(require_operator),
) -> Response:
    """The same read, every field of every message — with the window, and whether the cap
    cut it short."""
    return await _export_chat(phone, conversation_id, days, "json")


# -- the export: every conversation, as a file --------------------------------------


def _export(session: Session, phone: str, scan_id: int | None, fmt: str) -> Response:
    """Every row of the scan — the latest by default — in one of three shapes. Metadata
    only, like the table it reads; the audit log records that a file was made and how big,
    never what was in it."""
    row = _require(session, phone)
    rows = conversations_service.all_conversations(
        session, seller_account_id=row.id, scan_id=scan_id
    )
    scan = (
        session.get(ConversationScan, rows[0].scan_id)
        if rows
        else conversations_service.latest_seller_scan(session, row.id)
    )
    context = export_service.ExportContext(
        phone=phone,
        generated_at=utcnow(),
        label=row.label,
        username=row.username,
        telegram_user_id=row.telegram_user_id,
        scan_id=scan.id if scan is not None else None,
        scanned_at=(scan.finished_at or scan.started_at) if scan is not None else None,
    )
    body, media_type = export_service.render(rows, context, fmt)
    audit.record(
        session,
        action="seller.conversations_exported",
        entity_type="seller_account",
        entity_id=phone,
        after={
            "phone_masked": mask(phone),
            "format": fmt,
            "rows": len(rows),
            "scan_id": context.scan_id,
        },
    )
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": attachment(export_service.filename(context, fmt)),
            "Cache-Control": "no-store",
        },
    )


@router.get("/{phone}/conversations/export.xlsx")
def export_seller_conversations_xlsx(
    phone: str,
    scan_id: int | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Response:
    """An Excel workbook: a *Summary* sheet, every conversation on *All*, and a sheet per
    kind — People · Bots · Groups · Channels. Names in any script, dates as dates, ids as
    ids, links clickable. The shape a person opens."""
    return _export(session, phone, scan_id, "xlsx")


@router.get("/{phone}/conversations/export.csv")
def export_seller_conversations_csv(
    phone: str,
    scan_id: int | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Response:
    """The same rows as UTF-8 CSV with a byte-order mark, so Excel reads the names right.
    Formula-injection guarded."""
    return _export(session, phone, scan_id, "csv")


@router.get("/{phone}/conversations/export.json")
def export_seller_conversations_json(
    phone: str,
    scan_id: int | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Response:
    """The same rows with their types intact — booleans, nulls, ISO-8601 dates — plus the
    account and the scan they came from. The shape a program reads."""
    return _export(session, phone, scan_id, "json")


# -- forgetting an account, two ways --------------------------------------------


@router.post(
    "/{phone}/disconnect",
    response_model=dict,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def disconnect(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict:
    """Forget the account locally, keeping its record for a reconnect. The Telegram session
    itself is not revoked — signing out is reserved for inventory, and doing it to your own
    account by accident would be a bad surprise."""
    sellers_service.disconnect(session, phone, actor=actor)
    return {"disconnected": phone}


@router.delete(
    "/{phone}",
    response_model=SellerDeleteOut,
    dependencies=[Depends(require_permission("sellers.manage"))],
)
def delete_seller(
    phone: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> SellerDeleteOut:
    """Delete the account and everything recorded through it — scans and conversations,
    the buyer record, the buyer books, sync history, queued tasks. Sales stay. Telegram is
    not signed out; the session file is quarantined, not destroyed. 409 while a sale runs
    through the account."""
    return SellerDeleteOut(**sellers_service.delete_account(session, phone, actor=actor))
