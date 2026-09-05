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
* ``run.finished`` — a run that ended since the last read.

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
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.phones import mask
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Buyer, BuyerCountryPrice, BuyerPriceHistory, PriceAlert, Sale, SellRun

log = get_logger("live")

#: How often the stream re-reads the tables. The channel pass that writes prices runs every
#: sixty seconds; two seconds is well inside "as it happens" and costs four cheap queries.
POLL_SECONDS = 2.0
#: A comment line, so a proxy or a browser that has heard nothing does not close the socket.
PING_SECONDS = 15.0


@dataclass
class Cursor:
    """Where one stream has read up to. Opened at connect, so nothing old is replayed."""

    history_id: int = 0
    alert_id: int = 0
    sale_id: int = 0
    runs_after: datetime = field(default_factory=utcnow)
    last_price: dict[tuple[int, str], int] = field(default_factory=dict)
    buyers: dict[int, str] = field(default_factory=dict)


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
    return cursor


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

    return events


def encode(event: dict) -> bytes:
    """One SSE frame. The type rides in the ``event:`` line and again in the JSON."""
    return f"event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n".encode()


def _open() -> Cursor:
    with session_scope() as session:
        return open_cursor(session)


def _poll(cursor: Cursor) -> list[dict]:
    with session_scope() as session:
        return poll(session, cursor)


async def stream(is_disconnected) -> AsyncIterator[bytes]:
    """The body of ``GET /events``: a hello, then every new fact, pinging in the quiet."""
    cursor = await asyncio.to_thread(_open)
    yield encode({"type": "hello", "at": utcnow().isoformat(), "poll_seconds": POLL_SECONDS})
    quiet = 0.0
    while True:
        if await is_disconnected():
            return
        try:
            events = await asyncio.to_thread(_poll, cursor)
        except Exception as exc:  # a failed read is a missed beat, not a closed stream
            log.warning("live.poll_failed", error=str(exc)[:160])
            events = []
        for event in events:
            yield encode(event)
        if events:
            quiet = 0.0
        else:
            quiet += POLL_SECONDS
            if quiet >= PING_SECONDS:
                quiet = 0.0
                yield b": ping\n\n"
        await asyncio.sleep(POLL_SECONDS)
