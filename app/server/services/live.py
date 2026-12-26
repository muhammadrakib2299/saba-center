"""Live events for the browser, read off the database and pushed as they happen.

The worker runs in its own task and writes what it learns to the tables; the browser polled
those tables on timers — prices every two minutes, runs every five seconds — and every screen
was correct without anything faster (**ARCHITECTURE §9**). What was missing was latency: a
channel post the server had read within a minute could be two minutes old on the Prices page.

This is the smallest thing that closes that gap. A ``GET /events`` stream (server-sent events,
one direction, cookie-authenticated like everything else) that reads the same tables every
two seconds *from a cursor* and forwards what is new:

* ``price.updated`` — a history row whose price differs from the last one this stream saw
  for that buyer × country;
* ``price.alert`` — a new alert row;
* ``sale.recorded`` — a new sale row;
* ``run.finished`` — a run that ended since the last read;

and, since **D63**, the facts the profile, Sales, Buyers and Inventory screens wait on:

* ``record.updated`` — the buyer record moved: a message or a post stored, or a stored bubble
  re-read after the buyer edited it;
* ``sale.updated`` — a sale on the books changed state: verified, refused or blocked, whether
  a person clicked or the record pass read the buyer's own words (a backdated stamp counts:
  the *state* is compared, never the clock);
* ``seller.updated`` — a connected account was health-checked, scanned, or had its record
  topped up;
* ``account.updated`` — an inventory row changed (a verification, a sale, a fate, a sweep);
* ``books.updated`` — a buyer's own books were read again;
* ``sync.finished`` — a sync run ended.

The browser treats every one of them as **cache invalidation plus a note**, never as truth
(the same rule the WebSocket design gave itself, **API.md §7**): a ``price.updated`` refetches
the prices, it does not patch a cell. If the stream drops, the timers are still there and the
screen stays correct. No command travels this way — every action is an HTTP request with an
audit trail.

Two reasons this is a poll of the database and not a bus: the writer and the reader are
separate processes when the worker runs apart from the server (**OPERATIONS §3**), and a bus
would have to be built, tested and documented on top of tables that already carry every fact.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.phones import mask
from ..infra.db import in_parts, session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    Account,
    Buyer,
    BuyerBalanceRow,
    BuyerChannelPost,
    BuyerCountryPrice,
    BuyerMessage,
    BuyerPriceHistory,
    PriceAlert,
    Sale,
    SellerAccount,
    SellRun,
    SyncRun,
)

log = get_logger("live")

#: How often the stream re-reads the tables. The channel pass that writes prices runs every
#: sixty seconds; two seconds is well inside "as it happens" and costs four cheap queries.
POLL_SECONDS = 2.0
#: A comment line, so a proxy or a browser that has heard nothing does not close the socket.
PING_SECONDS = 15.0
#: How often a quiet stream looks up from its wait to see whether the server is stopping. The
#: poll interval is fine for the browser; it is not fine for Ctrl+C, which every open stream
#: keeps waiting until it notices (bugs.md §1).
WAKE_SECONDS = 0.25

#: Set when the server starts shutting down; every stream ends at its next look. A
#: ``threading.Event`` rather than an ``asyncio.Event``: it is set from the server's loop and
#: read from whichever loop a stream runs on, and the tests run more than one.
_closing = threading.Event()


def close_streams() -> None:
    """End every open stream at its next look — the server is shutting down.

    uvicorn's graceful shutdown waits for every open connection to finish before it stops the
    application, and this stream used to finish only when the *browser* hung up. With a tab
    open, Ctrl+C printed *"Waiting for connections to close"* and waited for ever, and a second
    Ctrl+C could not break it either: on Python 3.12 the forced path still waits for every
    connection to drop (bugs.md §1). ``serving.Server.shutdown`` calls this before uvicorn starts
    waiting. The browser's EventSource reconnects by itself once the app is back.
    """
    _closing.set()


def reopen_streams() -> None:
    """A server is starting in this process, so streams may run again. Called at start-up, so a
    process that serves twice — the tests do — does not inherit the last one's shutdown."""
    _closing.clear()


@dataclass
class Cursor:
    """Where one stream has read up to. Opened at connect, so nothing old is replayed."""

    history_id: int = 0
    alert_id: int = 0
    sale_id: int = 0
    runs_after: datetime = field(default_factory=utcnow)
    last_price: dict[tuple[int, str], int] = field(default_factory=dict)
    buyers: dict[int, str] = field(default_factory=dict)
    # D63 — the screens follow the connected account.
    record_mark: tuple[int, int, int, int] = (0, 0, 0, 0)
    """``(newest message id, unreconciled messages, newest post id, posts)`` — a stored bubble
    the buyer edited keeps its id and clears ``reconciled_at``, so the count is what moves."""
    sale_marks: dict[int, tuple[str | None, str | None, str | None]] = field(default_factory=dict)
    """Per recent sale: ``(verified_at, rejected_at, blocked_at)`` as strings. Compared, not
    clocked, because the record pass stamps a sale with the buyer's own message time, which
    can be hours before this stream opened."""
    seller_marks: dict[int, tuple[str | None, str | None, str | None]] = field(default_factory=dict)
    """Per connected account: ``(last_check_at, dialogs_at, history_synced_at)``."""
    accounts_after: datetime = field(default_factory=utcnow)
    balance_id: int = 0
    syncs_after: datetime = field(default_factory=utcnow)
    at: datetime = field(default_factory=utcnow)
    """When the stream last looked. Carried in the position so an old one can be told."""


# ---------------------------------------------------------------- a position, and resuming
#
# A frame carried no `id:` and a stream began at *now*, so a program that lost its
# connection for ten seconds came back to a stream that knew nothing of them (review §7
# item 4). A position is the cursor's counters written out; a stream opened with one carries
# on from it.

#: How old a position may be and still be carried on from. A day of everything, replayed in
#: one look, is not a stream — and a caller away that long reads the tables.
RESUME_WINDOW = timedelta(days=1)

#: The kinds of event that are found by **comparing** two looks rather than by reading a log:
#: a sale's dates are the buyer's own message times, which can be hours before the moment
#: they were written, so nothing on the row says when it changed. What changed while a
#: caller was away cannot be replayed for these; a resumed stream's hello names them, and the
#: caller reads those two lists once.
NOT_REPLAYED = ("sale.updated", "seller.updated")

_POSITION_VERSION = "1"
_POSITION_FIELDS = 11


def _ms(moment: datetime) -> int:
    return round(moment.timestamp() * 1000)


def _moment(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def token(cursor: Cursor) -> str:
    """Where ``cursor`` is, as a string a caller can hold and hand back.

    Counters and clock readings, in a fixed order, and nothing else: it travels to the caller
    and comes back in a header, so it carries no phone, no name and no price.
    """
    return ".".join(
        str(int(part))
        for part in (
            _POSITION_VERSION,
            cursor.history_id,
            cursor.alert_id,
            cursor.sale_id,
            cursor.balance_id,
            cursor.record_mark[0],
            cursor.record_mark[1],
            cursor.record_mark[2],
            _ms(cursor.runs_after),
            _ms(cursor.accounts_after),
            _ms(cursor.syncs_after),
            _ms(cursor.at),
        )
    )


def _read_position(position: str | None) -> list[int] | None:
    parts = (position or "").strip().split(".")
    if len(parts) != _POSITION_FIELDS + 1 or parts[0] != _POSITION_VERSION:
        return None
    if not all(part.isdigit() and len(part) <= 19 for part in parts):
        return None
    return [int(part) for part in parts[1:]]


def resume(session: Session, position: str | None) -> tuple[Cursor, bool]:
    """A cursor standing where ``position`` says, and whether it could be carried on from.

    A position that is not one, is older than :data:`RESUME_WINDOW`, or is ahead of this
    database (another installation's, or one from before a restore) is no use: the stream
    then starts at *now*, as it always did, and says so.
    """
    numbers = _read_position(position)
    fresh = open_cursor(session)
    if numbers is None:
        return fresh, False
    history, alert, sale, balance, message, to_apply, post, runs, accounts, syncs, at = numbers
    now = utcnow()
    try:
        looked_at = _moment(at)
        moments = [_moment(runs), _moment(accounts), _moment(syncs)]
    except (OverflowError, OSError, ValueError):
        return fresh, False
    if looked_at < now - RESUME_WINDOW or looked_at > now + timedelta(minutes=5):
        return fresh, False
    ahead = (
        history > fresh.history_id
        or alert > fresh.alert_id
        or sale > fresh.sale_id
        or balance > fresh.balance_id
        or message > fresh.record_mark[0]
        or post > fresh.record_mark[2]
    )
    if ahead:
        return fresh, False

    cursor = Cursor(
        history_id=history,
        alert_id=alert,
        sale_id=sale,
        balance_id=balance,
        runs_after=moments[0],
        accounts_after=moments[1],
        syncs_after=moments[2],
        at=looked_at,
        buyers=fresh.buyers,
        record_mark=(message, to_apply, post, 0),
        # Compared, not logged (`NOT_REPLAYED`): these start from how things stand now.
        sale_marks=fresh.sale_marks,
        seller_marks=fresh.seller_marks,
    )
    # Each price as it stood at the position — the newest history row at or before it — so a
    # move made while away is reported from what it moved *from*.
    newest = (
        select(func.max(BuyerPriceHistory.id))
        .where(BuyerPriceHistory.id <= history)
        .group_by(BuyerPriceHistory.buyer_id, BuyerPriceHistory.country_iso)
    )
    for row in session.scalars(select(BuyerPriceHistory).where(BuyerPriceHistory.id.in_(newest))):
        cursor.last_price[(row.buyer_id, row.country_iso)] = row.price_cents
    return cursor, True


def _max_id(session: Session, column) -> int:
    return int(session.scalar(select(func.max(column))) or 0)


def open_cursor(session: Session) -> Cursor:
    cursor = Cursor(
        history_id=_max_id(session, BuyerPriceHistory.id),
        alert_id=_max_id(session, PriceAlert.id),
        sale_id=_max_id(session, Sale.id),
    )
    cursor.buyers = {row.id: row.key for row in session.scalars(select(Buyer))}
    for row in session.scalars(select(BuyerCountryPrice)):
        cursor.last_price[(row.buyer_id, row.country_iso)] = row.price_cents
    cursor.record_mark = _record_mark(session)
    cursor.sale_marks = _sale_marks(session)
    cursor.seller_marks = _seller_marks(session)
    cursor.balance_id = _max_id(session, BuyerBalanceRow.id)
    return cursor


#: How far back a sale is watched for a state change. Reconciliation verifies or refuses a
#: sale on the buyer's word within its window — an hour, a day at most — and a person's click
#: lands on something recent; a sale older than this that moves is caught by the timers.
SALE_WATCH = timedelta(days=30)


#: The kinds of buyer message that are *work to do* until they are applied — the same ones the
#: reconciler reads the record for (`reconciliation._RECORD_KINDS`).
_TO_APPLY = ("sold", "received", "rejected", "blocked", "frozen", "deleted")


def _record_mark(session: Session) -> tuple[int, int, int, int]:
    """Where the record stands: the newest message, how many are waiting to be applied, the
    newest channel post. Asked every two seconds for every open tab, so each part is a lookup
    and none is a read of the table (review **W5**).

    *Waiting to be applied* used to be every incoming message with no ``reconciled_at`` — and
    a message with nothing in it to apply never gets one, so that was a count of nearly the
    whole table, growing for ever. It is the classified ones now, which is what the question
    meant (a message put back to be read again is one of those) and what
    ``ix_buyer_messages_to_apply`` holds.

    The fourth place was a count of every channel post, kept so a *deleted* post would move
    the mark. Posts are only ever added or edited in place, and both of those already move
    it; the place stays so the mark's shape is what it was, and is always zero.
    """
    return (
        _max_id(session, BuyerMessage.id),
        int(
            session.scalar(
                select(func.count(BuyerMessage.id)).where(
                    BuyerMessage.reconciled_at.is_(None),
                    BuyerMessage.outgoing.is_(False),
                    BuyerMessage.event_kind.in_(_TO_APPLY),
                )
            )
            or 0
        ),
        _max_id(session, BuyerChannelPost.id),
        0,
    )


def _stamp(value) -> str | None:
    return value.isoformat() if value is not None else None


def _sale_marks(session: Session) -> dict[int, tuple[str | None, str | None, str | None]]:
    since = utcnow() - SALE_WATCH
    # The four columns, not the rows: this is a month of sales, read every two seconds.
    return {
        sale_id: (_stamp(verified), _stamp(rejected), _stamp(blocked))
        for sale_id, verified, rejected, blocked in session.execute(
            select(Sale.id, Sale.verified_at, Sale.rejected_at, Sale.blocked_at).where(
                Sale.sold_at >= since
            )
        )
    }


def _seller_marks(session: Session) -> dict[int, tuple[str | None, str | None, str | None]]:
    return {
        row.id: (_stamp(row.last_check_at), _stamp(row.dialogs_at), _stamp(row.history_synced_at))
        for row in session.scalars(select(SellerAccount))
    }


def poll(session: Session, cursor: Cursor) -> list[dict]:
    """Everything new since the cursor, oldest first. Moves the cursor."""
    events: list[dict] = []
    buyers = cursor.buyers

    for row in session.scalars(
        select(BuyerPriceHistory)
        .where(BuyerPriceHistory.id > cursor.history_id)
        .order_by(BuyerPriceHistory.id)
    ):
        key = (row.buyer_id, row.country_iso)
        before = cursor.last_price.get(key)
        if before != row.price_cents:
            events.append(
                {
                    "type": "price.updated",
                    "buyer": buyers.get(row.buyer_id, "?"),
                    "country": row.country_iso,
                    "price_cents": row.price_cents,
                    "from_cents": before,
                    "source": row.source,
                    "at": row.seen_at.isoformat(),
                }
            )
        cursor.last_price[key] = row.price_cents
        cursor.history_id = row.id

    for row in session.scalars(
        select(PriceAlert).where(PriceAlert.id > cursor.alert_id).order_by(PriceAlert.id)
    ):
        events.append(
            {
                "type": "price.alert",
                "id": row.id,
                "buyer": buyers.get(row.buyer_id, "?"),
                "country": row.country_iso,
                "code": row.code,
                "detail": row.detail,
                "from_cents": row.from_cents,
                "to_cents": row.to_cents,
            }
        )
        cursor.alert_id = row.id

    for row in session.scalars(select(Sale).where(Sale.id > cursor.sale_id).order_by(Sale.id)):
        events.append(
            {
                "type": "sale.recorded",
                "id": row.id,
                "buyer": buyers.get(row.buyer_id, "?"),
                "country": row.account_country_iso,
                "phone_masked": mask(row.account_phone),
                "price_cents": row.price_cents,
                "source": row.source,
                "at": row.sold_at.isoformat(),
            }
        )
        cursor.sale_id = row.id

    finished = session.scalars(
        select(SellRun).where(SellRun.ended_at > cursor.runs_after).order_by(SellRun.ended_at)
    ).all()
    for run in finished:
        events.append(
            {
                "type": "run.finished",
                "run_id": run.id,
                "buyer": buyers.get(run.buyer_id, "?"),
                "state": str(run.state),
                "dry_run": bool(run.dry_run),
                "sold": run.sold,
                "failed": run.failed,
                "earned_cents": run.earned_cents,
            }
        )
        cursor.runs_after = max(cursor.runs_after, run.ended_at)

    # --- D63: the record, the books, the sellers, the accounts, the syncs ---------------
    mark = _record_mark(session)
    if mark != cursor.record_mark:
        events.append(
            {
                "type": "record.updated",
                "messages": max(0, mark[0] - cursor.record_mark[0]),
                "posts": max(0, mark[2] - cursor.record_mark[2]),
                "reread": mark[1] > cursor.record_mark[1] and mark[0] == cursor.record_mark[0],
                "at": utcnow().isoformat(),
            }
        )
        cursor.record_mark = mark

    marks = _sale_marks(session)
    changed = [sid for sid, state in marks.items() if cursor.sale_marks.get(sid) != state]
    if changed:
        rows = {
            row.id: row
            for part in in_parts(changed)
            for row in session.scalars(select(Sale).where(Sale.id.in_(part)))
        }
        for sid in changed:
            row = rows.get(sid)
            if row is None or sid not in cursor.sale_marks:
                # A sale this stream has not seen before is `sale.recorded`, above.
                continue
            before = cursor.sale_marks[sid]
            after = marks[sid]
            state = (
                "verified"
                if after[0] and after[0] != before[0]
                else "rejected"
                if after[1] and after[1] != before[1]
                else "blocked"
                if after[2] and after[2] != before[2]
                else "pending"
            )
            events.append(
                {
                    "type": "sale.updated",
                    "id": row.id,
                    "buyer": buyers.get(row.buyer_id, "?"),
                    "phone_masked": mask(row.account_phone),
                    "state": state,
                    "price_cents": row.price_cents,
                    "at": utcnow().isoformat(),
                }
            )
    cursor.sale_marks = marks

    sellers = _seller_marks(session)
    for seller_id, state in sellers.items():
        before = cursor.seller_marks.get(seller_id)
        if before == state:
            continue
        row = session.get(SellerAccount, seller_id)
        what = (
            "history"
            if before is not None and state[2] != before[2]
            else "scanned"
            if before is not None and state[1] != before[1]
            else "checked"
        )
        events.append(
            {
                "type": "seller.updated",
                "phone_masked": mask(row.phone) if row is not None else "?",
                "what": what,
                "at": utcnow().isoformat(),
            }
        )
    cursor.seller_marks = sellers

    moved, newest = session.execute(
        select(func.count(Account.id), func.max(Account.updated_at)).where(
            Account.updated_at > cursor.accounts_after
        )
    ).one()
    if moved:
        events.append({"type": "account.updated", "count": int(moved), "at": newest.isoformat()})
        cursor.accounts_after = max(cursor.accounts_after, newest)

    for row in session.scalars(
        select(BuyerBalanceRow)
        .where(BuyerBalanceRow.id > cursor.balance_id)
        .order_by(BuyerBalanceRow.id)
    ):
        events.append(
            {
                "type": "books.updated",
                "buyer": buyers.get(row.buyer_id, "?"),
                "balance_cents": row.balance_cents,
                "at": row.fetched_at.isoformat() if row.fetched_at else utcnow().isoformat(),
            }
        )
        cursor.balance_id = row.id

    for run in session.scalars(
        select(SyncRun)
        .where(SyncRun.finished_at > cursor.syncs_after)
        .order_by(SyncRun.finished_at)
    ):
        events.append(
            {
                "type": "sync.finished",
                "kind": run.kind,
                "target": str(run.target_id or ""),
                "status": str(run.status),
                "updated": run.updated,
                "at": run.finished_at.isoformat(),
            }
        )
        cursor.syncs_after = max(cursor.syncs_after, run.finished_at)

    cursor.at = utcnow()
    return events


def encode(event: dict, position: str | None = None) -> bytes:
    """One SSE frame. The type rides in the ``event:`` line and again in the JSON.

    ``position`` is the frame's ``id:`` — where a stream that got this far may carry on from.
    A browser's EventSource keeps the last one it saw and sends it back as ``Last-Event-ID``
    when it reconnects by itself.
    """
    name = f"id: {position}\n" if position else ""
    return f"{name}event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n".encode()


def _open(position: str | None = None) -> tuple[Cursor, bool]:
    with session_scope() as session:
        if position is None:
            return open_cursor(session), False
        return resume(session, position)


def _poll(cursor: Cursor) -> list[dict]:
    with session_scope() as session:
        return poll(session, cursor)


async def stream(
    is_disconnected: Callable[[], Awaitable[bool]],
    still_allowed: Callable[[], bool] | None = None,
    last_event_id: str | None = None,
) -> AsyncIterator[bytes]:
    """The body of ``GET /events``: a hello, then every new fact, pinging in the quiet.

    ``last_event_id`` is a position a caller was given on an earlier stream (the ``id:`` of
    a frame). The stream carries on from it rather than from *now*, so what happened while
    the caller was away arrives first. Delivery is **at least once**: every frame of a look
    but the last carries the position from *before* that look, so a caller cut off part-way
    through holds a position that sends the whole look again.

    It ends when the browser leaves, when the server starts shutting down (:func:`close_streams`)
    — or when ``still_allowed`` says the caller who opened it no longer may. That is asked on
    every poll, in a thread because it reads the database: a stream authorised once, at connect,
    went on through a sign-out elsewhere, a revoked key or a locked screen (bugs.md §6). If the
    question cannot be answered the stream ends — the browser reconnects through the front door.
    """
    cursor, resumed = await asyncio.to_thread(_open, last_event_id)
    hello: dict = {
        "type": "hello",
        "at": utcnow().isoformat(),
        "poll_seconds": POLL_SECONDS,
        # Whether this stream carried on from the position it was given. False for a new
        # stream, and for a position that was no use — too old, not ours, not a position.
        "resumed": resumed,
    }
    if resumed:
        hello["not_replayed"] = list(NOT_REPLAYED)
    yield encode(hello, token(cursor))
    quiet = 0.0
    while True:
        if _closing.is_set() or await is_disconnected():
            return
        if still_allowed is not None:
            try:
                allowed = await asyncio.to_thread(still_allowed)
            except Exception as exc:
                log.warning("live.auth_check_failed", error=str(exc)[:160])
                allowed = False
            if not allowed:
                return
        before = token(cursor)
        try:
            events = await asyncio.to_thread(_poll, cursor)
        except Exception as exc:  # a failed read is a missed beat, not a closed stream
            log.warning("live.poll_failed", error=str(exc)[:160])
            events = []
        after = token(cursor)
        for number, event in enumerate(events, start=1):
            # Only the last frame of a look claims the look. Cut off before it, a caller
            # holds the position from before, and the whole look is sent again.
            yield encode(event, after if number == len(events) else before)
        if events:
            quiet = 0.0
        else:
            quiet += POLL_SECONDS
            if quiet >= PING_SECONDS:
                quiet = 0.0
                yield b": ping\n\n"
        await _rest(POLL_SECONDS)


async def _rest(seconds: float) -> None:
    """Wait out the quiet between polls, looking up every ``WAKE_SECONDS`` — so a server that
    has started stopping is never kept waiting on this stream for longer than that."""
    deadline = time.monotonic() + seconds
    while not _closing.is_set():
        left = deadline - time.monotonic()
        if left <= 0:
            return
        await asyncio.sleep(min(left, WAKE_SECONDS))


# ------------------------------------------------------------------ read-only price stream (D205)

#: Alert codes that are purely about a buyer's published price list and never contain
#: account phone numbers, offer ids or receipts.
_PUBLIC_PRICE_ALERT_CODES = frozenset({"price_drop", "delisted", "short_list"})


def poll_prices(
    session: Session,
    cursor: Cursor,
    *,
    countries: frozenset[str] | None = None,
    buyers: frozenset[str] | None = None,
) -> list[dict]:
    """Read-only price updates since ``cursor`` (**D205**).

    Emits only ``price.updated`` and public market ``price.alert`` frames — never sales, runs,
    accounts, sellers or balance rows — so a remote caller holding ``prices.read`` receives
    live market prices and nothing about the installation's stock or books.
    """
    from ..domain.phones import country_name, dial_code_for
    from .pricing import _cents_to_usd

    events: list[dict] = []
    buyer_keys = cursor.buyers

    for row in session.scalars(
        select(BuyerPriceHistory)
        .where(BuyerPriceHistory.id > cursor.history_id)
        .order_by(BuyerPriceHistory.id)
    ):
        key = (row.buyer_id, row.country_iso)
        before = cursor.last_price.get(key)
        buyer_key = buyer_keys.get(row.buyer_id, "?")
        matches = (countries is None or row.country_iso in countries) and (
            buyers is None or buyer_key.lower() in buyers
        )
        if matches and before != row.price_cents:
            events.append(
                {
                    "type": "price.updated",
                    "buyer": buyer_key,
                    "country": row.country_iso,
                    "country_name": country_name(row.country_iso),
                    "dial_code": dial_code_for(row.country_iso),
                    "price_cents": row.price_cents,
                    "price_usd": _cents_to_usd(row.price_cents),
                    "from_cents": before,
                    "from_usd": _cents_to_usd(before) if before is not None else None,
                    "capacity": row.capacity,
                    "qty_wanted": row.qty_wanted,
                    "source": row.source,
                    "at": row.seen_at.isoformat(),
                }
            )
        cursor.last_price[key] = row.price_cents
        cursor.history_id = row.id

    for row in session.scalars(
        select(PriceAlert).where(PriceAlert.id > cursor.alert_id).order_by(PriceAlert.id)
    ):
        cursor.alert_id = row.id
        if row.code not in _PUBLIC_PRICE_ALERT_CODES:
            continue
        buyer_key = buyer_keys.get(row.buyer_id, "?")
        if countries is not None and (not row.country_iso or row.country_iso not in countries):
            continue
        if buyers is not None and buyer_key.lower() not in buyers:
            continue
        events.append(
            {
                "type": "price.alert",
                "id": row.id,
                "buyer": buyer_key,
                "country": row.country_iso,
                "code": row.code,
                "detail": row.detail,
                "from_cents": row.from_cents,
                "to_cents": row.to_cents,
                "at": row.created_at.isoformat() if row.created_at else utcnow().isoformat(),
            }
        )

    cursor.at = utcnow()
    return events


def _open_price_stream(
    position: str | None,
    *,
    countries: list[str] | None,
    buyers: list[str] | None,
    include_snapshot: bool,
    max_age_hours: int,
) -> tuple[Cursor, bool, dict | None]:
    from . import pricing

    with session_scope() as session:
        cursor, resumed = (
            (open_cursor(session), False) if position is None else resume(session, position)
        )
        snapshot = (
            pricing.realtime_prices(
                session,
                countries=countries,
                buyers=buyers,
                max_age_hours=max_age_hours,
            )
            if include_snapshot
            else None
        )
        return cursor, resumed, snapshot


def _poll_prices(
    cursor: Cursor,
    *,
    countries: frozenset[str] | None,
    buyers: frozenset[str] | None,
) -> list[dict]:
    with session_scope() as session:
        return poll_prices(session, cursor, countries=countries, buyers=buyers)


async def price_stream(
    is_disconnected: Callable[[], Awaitable[bool]],
    *,
    still_allowed: Callable[[], bool] | None = None,
    last_event_id: str | None = None,
    countries: list[str] | None = None,
    buyers: list[str] | None = None,
    include_snapshot: bool = True,
    max_age_hours: int = 6,
) -> AsyncIterator[bytes]:
    """Read-only SSE stream of real-time buyer price updates (**D205**)."""
    country_set = frozenset(countries) if countries else None
    buyer_set = frozenset(b.lower() for b in buyers) if buyers else None
    cursor, resumed, snapshot = await asyncio.to_thread(
        _open_price_stream,
        last_event_id,
        countries=countries,
        buyers=buyers,
        include_snapshot=include_snapshot,
        max_age_hours=max_age_hours,
    )
    pos = token(cursor)
    hello: dict = {
        "type": "hello",
        "stream": "prices.realtime",
        "at": utcnow().isoformat(),
        "poll_seconds": POLL_SECONDS,
        "resumed": resumed,
        "countries": sorted(country_set) if country_set else None,
        "buyers": sorted(buyer_set) if buyer_set else None,
    }
    yield encode(hello, pos)
    if snapshot is not None:
        yield encode({"type": "snapshot", **snapshot}, pos)

    quiet = 0.0
    while True:
        if _closing.is_set() or await is_disconnected():
            return
        if still_allowed is not None:
            try:
                allowed = await asyncio.to_thread(still_allowed)
            except Exception as exc:
                log.warning("live.price_auth_check_failed", error=str(exc)[:160])
                allowed = False
            if not allowed:
                return
        before = token(cursor)
        try:
            events = await asyncio.to_thread(
                _poll_prices, cursor, countries=country_set, buyers=buyer_set
            )
        except Exception as exc:
            log.warning("live.price_poll_failed", error=str(exc)[:160])
            events = []
        after = token(cursor)
        for number, event in enumerate(events, start=1):
            yield encode(event, after if number == len(events) else before)
        if events:
            quiet = 0.0
        else:
            quiet += POLL_SECONDS
            if quiet >= PING_SECONDS:
                quiet = 0.0
                yield b": ping\n\n"
        await _rest(POLL_SECONDS)
