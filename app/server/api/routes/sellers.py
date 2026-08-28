"""Connecting the operator's own Telegram accounts, and what they can reach.

The login code is typed by the operator and used once. It is never stored, never logged and
never written to the database — the backend holds it only for the moment it takes Telegram
to accept it.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...domain.errors import ConflictError, NotFoundError
from ...domain.phones import mask
from ...domain.states import SellerRole
from ...infra.db import utcnow
from ...infra.models import Buyer, BuyerChannel, SellerAccount, Task
from ...services import audit
from ...services import buyers as buyers_service
from ...services import conversations as conversations_service
from ...services import sellers as sellers_service
from ...services import sync_runs as sync_runs_service
from ...worker import enqueue
from ..deps import db_session, require_operator
from ..schemas import (
    AccountConversationOut,
    AddBuyerFromDialogRequest,
    ConversationReadOut,
    ConversationScanCancelOut,
    ConversationScanOut,
    ConversationScanRequest,
    DialogOut,
    FirstSyncOut,
    Page,
    SellerCodeRequest,
    SellerLoginOut,
    SellerOut,
    SellerPasswordRequest,
    SellerPatch,
    SellerStartRequest,
    SyncRunOut,
    TaskOut,
    TaskStateOut,
)

router = APIRouter(prefix="/sellers", tags=["sellers"])


def _to_out(row: SellerAccount) -> SellerOut:
    return SellerOut.from_row(row, now=utcnow())


def _require(session: Session, phone: str) -> SellerAccount:
    row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
    if row is None:
        raise NotFoundError(f"No connected account {mask(phone)}.")
    return row


@router.get("", response_model=list[SellerOut])
def list_sellers(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[SellerOut]:
    return [_to_out(row) for row in sellers_service.list_sellers(session)]


@router.post("/login/start", response_model=SellerLoginOut)
async def start(payload: SellerStartRequest, _: str = Depends(require_operator)) -> SellerLoginOut:
    """Ask Telegram to send a login code to that number's own Telegram app."""
    return SellerLoginOut(**await sellers_service.start_login(payload.phone))


@router.post("/login/code", response_model=SellerLoginOut)
async def submit_code(
    payload: SellerCodeRequest, _: str = Depends(require_operator)
) -> SellerLoginOut:
    return SellerLoginOut(**await sellers_service.submit_code(payload.login_id, payload.code))


@router.post("/login/password", response_model=SellerLoginOut)
async def submit_password(
    payload: SellerPasswordRequest, _: str = Depends(require_operator)
) -> SellerLoginOut:
    """Only when the account has a cloud password. Also used once and discarded."""
    return SellerLoginOut(
        **await sellers_service.submit_password(payload.login_id, payload.password)
    )


@router.post("/login/{login_id}/cancel", response_model=dict)
def cancel(login_id: str, _: str = Depends(require_operator)) -> dict:
    sellers_service.cancel_login(login_id)
    return {"cancelled": login_id}


@router.get("/{phone}/dialogs", response_model=list[DialogOut])
async def dialogs(phone: str, _: str = Depends(require_operator)) -> list[DialogOut]:
    """Bots, channels and groups this account can already reach.

    This is how a new buyer is added without hunting for a peer id: the account is already
    in the chat, so the id is already known and can be pinned directly (**B13**).
    """
    return [DialogOut(**row) for row in await sellers_service.list_dialogs(phone)]


@router.post("/{phone}/attach", response_model=dict)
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


#: What a first synchronisation does, in the order the operator is shown it. Three real
#: tasks — nothing here is a decorative step that waits on a timer.
FIRST_SYNC_KINDS = (
    "seller_sync",
    "seller_conversation_scan",
    "sync_prices_all",
    "sync_buyer_books",
)


def _task_states(session: Session, ids: list[int]) -> list[TaskStateOut]:
    rows = {row.id: row for row in session.scalars(select(Task).where(Task.id.in_(ids))).all()}
    out: list[TaskStateOut] = []
    for task_id in ids:
        row = rows.get(task_id)
        if row is None:
            continue
        out.append(
            TaskStateOut(
                id=row.id,
                kind=row.kind,
                state=str(row.state),
                error=row.last_error,
            )
        )
    return out


@router.post("/{phone}/first-sync", response_model=FirstSyncOut, status_code=202)
def start_first_sync(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> FirstSyncOut:
    """Everything a freshly connected account needs, queued in one go.

    Connecting an account and then leaving it inert until someone finds the Sync button was
    the gap: the account was authorised, and the app still knew none of its chats and none of
    its buyers' prices. These are the three things that make it useful, and they are the same
    three tasks the scheduler runs on its own clock — this only brings them forward.
    """
    row = _require(session, phone)
    tasks = [enqueue(session, "seller_sync", {"phone": phone})]

    # A scan may already be running if the operator got there first; that task is as good as
    # one queued here, so reuse it rather than refusing the whole first sync.
    try:
        scan = conversations_service.create_seller_scan(session, row.id)
        tasks.append(
            enqueue(
                session, "seller_conversation_scan", {"scan_id": scan.id, "store_details": True}
            )
        )
    except ConflictError:
        pass

    tasks.append(enqueue(session, "sync_prices_all", {}))
    # Last, so the conversation scan above has stored this account's routes to the buyers before
    # we try to read its books through them.
    tasks.append(enqueue(session, "sync_buyer_books", {}))
    session.flush()

    audit.record(
        session,
        action="seller.first_sync_requested",
        entity_type="seller_account",
        entity_id=row.id,
        after={"phone_masked": mask(phone), "tasks": [task.id for task in tasks]},
    )
    return FirstSyncOut(tasks=_task_states(session, [task.id for task in tasks]))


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
    return _to_out(_require(session, phone))


@router.patch("/{phone}", response_model=SellerOut)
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
    return _to_out(row)


@router.post("/{phone}/sync", response_model=TaskOut, status_code=202)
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
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Page[SyncRunOut]:
    """This account's synchronisation history — health checks, price pulls and scans it fed."""
    _require(session, phone)
    rows, total = sync_runs_service.page(
        session, target_type="seller", target_id=phone, page=page, page_size=page_size
    )
    return Page[SyncRunOut](
        items=[SyncRunOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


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


@router.post("/{phone}/conversation-scan", response_model=TaskOut, status_code=202)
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


@router.post("/{phone}/conversation-scan/rescan", response_model=TaskOut, status_code=202)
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


@router.post("/{phone}/conversation-scan/cancel", response_model=ConversationScanCancelOut)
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


@router.get("/{phone}/conversations/export.csv")
def export_seller_conversations_csv(
    phone: str,
    scan_id: int | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
):
    """The classified conversations, as a spreadsheet — metadata only, never content."""
    import csv
    import io

    from fastapi.responses import StreamingResponse

    row = _require(session, phone)
    rows, _total = conversations_service.page_seller_conversations(
        session, row.id, scan_id=scan_id, page=1, page_size=200
    )

    def safe(value: object) -> str:
        text = "" if value is None else str(value)
        return "'" + text if text[:1] in ("=", "+", "-", "@") else text

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "conversation_type",
            "title",
            "username",
            "external_conversation_id",
            "is_archived",
            "is_pinned",
            "last_activity_at",
        ]
    )
    for item in rows:
        writer.writerow(
            [
                item.conversation_type.value,
                safe(item.title),
                safe(item.username),
                item.external_conversation_id or "",
                "yes" if item.is_archived else "",
                "yes" if item.is_pinned else "",
                item.last_activity_at.isoformat() if item.last_activity_at else "",
            ]
        )
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="seller-conversations-{phone}.csv"'},
    )


@router.delete("/{phone}", response_model=dict)
def disconnect(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Forget the account locally. The Telegram session itself is not revoked — signing out
    is reserved for inventory, and doing it to your own account by accident would be a
    bad surprise."""
    sellers_service.disconnect(session, phone)
    return {"disconnected": phone}
