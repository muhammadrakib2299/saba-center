"""The buyer record: ninety days of what the buyers said, kept with the real dates.

A freshly connected account arrives with months of history the app used to ignore: every
receipt, verdict and price list a buyer's bot ever sent it, and every post in the buyers'
price channels. The operator asked for that history to be *migrated* — read once, stored as
a record, and kept topped up — so the first sync reads the last ninety days
(``TGSELL_BUYER_HISTORY_DAYS``) and a job reads what is new since, every five minutes (**D63**).

What is stored, and what is not:

* **Bot conversations** — only with a buyer's own bot, only along an **observed route** (the
  account's conversation scan saw that bot), never by cold-opening a chat. Each message is
  annotated with what it *is* (``parse_event``: sold, received, frozen …) so the record can
  be searched by meaning, not just by text.
* **Channel posts** — each post of a buyer's price channel the account follows, with the
  prices it carried parsed alongside; those prices also land in ``buyer_price_history`` under
  their **posted** date, so a country's price line runs back ninety days instead of starting
  the day the app first read the channel.
* Nothing else. Not a person, not a group, not an inventory account's chats (**D39**).

Nothing here decides anything: reconciliation, prices and routing keep reading what they read
today. This is the record they can be pointed at next.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.buyer_messages import parse_balance, parse_event
from ..domain.price_parsers import parse_price_list
from ..domain.states import SyncRunStatus
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    AccountConversation,
    Buyer,
    BuyerChannel,
    BuyerChannelPost,
    BuyerMessage,
    BuyerPriceHistory,
    SellerAccount,
)
from ..infra.telegram import Message, PinnedPeer, VerifyOutcome
from ..infra.telegram.gateway import FloodWait
from . import buyers as buyers_service
from . import sync_runs

log = get_logger("buyer_history")

#: Upper safety bounds on one read. Telethon pages a hundred at a time and only starts
#: pausing between pages past three thousand, so this is the largest read that stays quick.
HISTORY_MESSAGE_LIMIT = 3000
HISTORY_POST_LIMIT = 3000
#: A top-up re-reads a little before the last stored message, so a late edit or a message
#: that landed while the previous read was in flight is never missed.
INCREMENTAL_OVERLAP = timedelta(minutes=30)
INCREMENTAL_LIMIT = 500
#: A top-up asks Telegram only for what came after a message already on record — its own
#: ``min_id`` cursor — less this many, so the last few stored bubbles are read again and an
#: edit among them (a receipt turned into a refusal, **D62**) is seen. One request every five
#: minutes per chat, instead of five pages of a chat the record already holds (**D63**).
EDIT_LOOKBACK = 50
#: Prices read off a channel post carry this source in ``buyer_price_history``: they are
#: stamped with the post's own date, unlike the pass-time ``channel`` rows the price table
#: writes.
POST_PRICE_SOURCE = "channel_post"
#: A chat busier than one read is paged *back* from the oldest stored message, a page at a
#: time, until the window floor. Found on the first live import (2026-08-29): the second
#: account's TG-Lion chat filled the 3,000-message read in eighteen days, not ninety. Every
#: page lands before the next is asked for, so an interrupted read carries on from where it
#: stopped; the cap is a hard stop against a runaway, never a target.
BACKFILL_PAGE = 100
BACKFILL_MAX_PAGES = 400


@dataclass
class HistoryReport:
    phone: str
    days: int
    buyers: list[str] = field(default_factory=list)
    channels: list[str] = field(default_factory=list)
    messages_stored: int = 0
    posts_stored: int = 0
    prices_recorded: int = 0
    pages: int = 0
    """Older pages fetched to reach the window floor, beyond the first read of each chat."""
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    declined: str | None = None
    """Set by :meth:`decline` when nothing was read at all. ``skipped`` alone is not that: the
    worker logs only this as a skip (bugs.md §3)."""
    wait_s: int | None = None
    """Telegram's own figure, in seconds, when it asked for a wait and the pass ended there.

    What was read before it is on record, the chats after it were not dialled, and none of
    that is an error: whoever ran the pass runs it again once the wait is over, and it carries
    on from where it stopped (``worker._wait_out``)."""
    busy: bool = False
    """The account was in use by something else, and nothing was read through it."""

    def decline(self, reason: str) -> HistoryReport:
        """Nothing is being read, and why — kept in ``skipped`` too, where the report says it."""
        self.skipped.append(reason)
        self.declined = reason
        return self

    def waits(self, seconds: int, where: str) -> None:
        """Telegram asked for a wait at ``where``: the pass ends there, and says so."""
        self.wait_s = max(1, int(seconds))
        self.skipped.append(
            f"{where}: Telegram asked for a wait of {self.wait_s}s; the read carries on after it"
        )

    def as_dict(self) -> dict:
        return {
            "phone": self.phone,
            "days": self.days,
            "buyers": self.buyers,
            "channels": self.channels,
            "messages_stored": self.messages_stored,
            "posts_stored": self.posts_stored,
            "prices_recorded": self.prices_recorded,
            "pages": self.pages,
            "skipped": self.skipped,
            "errors": self.errors,
            **({"declined": self.declined} if self.declined else {}),
            **({"wait_s": self.wait_s} if self.wait_s is not None else {}),
            **({"busy": True} if self.busy else {}),
        }


# ----------------------------------------------------------------- the pieces


def message_time(message: Message) -> datetime | None:
    """A message's timestamp as an aware UTC datetime, tolerating the adapter's ``str(date)``
    (``2026-08-28 19:11:03+00:00``) and an ISO string alike. ``None`` when unstamped."""
    if not message.at:
        return None
    try:
        stamp = datetime.fromisoformat(message.at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)


def _annotate(
    text: str, buttons: Sequence[str] | None = ()
) -> tuple[str | None, str | None, int | None]:
    """What a buyer's message *is*, from the pure parsers — never a guess.

    The buttons are part of the message, not decoration: BOT - STAR names the offer on one and
    nowhere else, so annotating without them reads its receipt as *no price stated*.
    """
    event = parse_event(text, buttons)
    if event is not None:
        return event.kind.value, event.phone or None, event.price_cents
    if parse_balance(text) is not None:
        return "balance", None, None
    return None, None, None


def store_buyer_messages(
    session: Session,
    *,
    buyer: Buyer,
    seller_id: int,
    peer_id: int,
    messages: list[Message],
    floor: datetime | None = None,
) -> int:
    """Keep the messages of one buyer chat. Returns how many were new — or newly worded.

    Idempotent on ``(seller, peer, message id)``; a message older than ``floor`` is left out.
    An unstamped message (the in-memory fake sends those) is dated now rather than dropped.

    **An edit is new information.** TG GET refuses a number by *editing* its own receipt into
    "rejected due to spam!" seconds to a minute after we signed out (**D62**), and a run's
    first read-back can land in between — storing the receipt, and then skipping the same id
    for ever. A stored bubble whose words have changed is therefore re-read: the text, what it
    means, and ``reconciled_at`` cleared so the record pass applies the new meaning. The
    original wording is not kept; the bubble the buyer shows is the bubble on record.
    """
    if not messages:
        return 0
    ids = [int(m.id) for m in messages]
    existing = {
        row.message_id: row
        for row in session.scalars(
            select(BuyerMessage).where(
                BuyerMessage.seller_account_id == seller_id,
                BuyerMessage.peer_id == peer_id,
                BuyerMessage.message_id.in_(ids),
            )
        )
    }
    already = set(existing)
    stored = 0
    now = utcnow()
    for message in messages:
        if int(message.id) in already:
            row = existing.get(int(message.id))
            text = (message.text or "")[:4000]
            if row is not None and not message.outgoing:
                buttons = [str(b) for b in (message.buttons or ())]
                reworded = bool(text) and text != (row.text or "")
                # A row stored before ``buttons`` existed holds NULL — *never looked at* —
                # and a row read since holds ``[]`` — *looked at, and there were none*. Only
                # a re-read that actually carries labels fills the first in, so the ordinary
                # five-minute top-up does not clear ``reconciled_at`` on every pass and send
                # the whole record round again.
                gained = bool(buttons) and list(row.buttons or []) != buttons
                if reworded or gained:
                    if reworded:
                        row.text = text
                    if gained:
                        row.buttons = buttons
                    row.event_kind, row.event_phone, row.price_cents = _annotate(
                        row.text or "", row.buttons or ()
                    )
                    row.reconciled_at = None
                    stored += 1
            continue
        when = message_time(message) or now
        if floor is not None and when < floor:
            continue
        kind, phone, cents = (None, None, None)
        buttons = [str(b) for b in (message.buttons or ())]
        if not message.outgoing and message.text:
            kind, phone, cents = _annotate(message.text, buttons)
        session.add(
            BuyerMessage(
                buyer_id=buyer.id,
                seller_account_id=seller_id,
                peer_id=peer_id,
                message_id=int(message.id),
                sent_at=when,
                outgoing=bool(message.outgoing),
                text=(message.text or "")[:4000],
                buttons=buttons,
                event_kind=kind,
                event_phone=phone,
                price_cents=cents,
            )
        )
        already.add(int(message.id))
        stored += 1
    return stored


def store_channel_posts(
    session: Session,
    *,
    channel: BuyerChannel,
    seller_id: int | None,
    messages: list[Message],
    floor: datetime | None = None,
) -> tuple[int, int]:
    """Keep the posts of one price channel, each with the prices it carried.

    Returns ``(posts stored, prices recorded)``. Idempotent on ``(channel, message id)``. The
    prices go to ``buyer_price_history`` under the post's own date — the record of what the
    buyer paid *when*, which the price table (one price per country, stamped when read) does
    not keep.
    """
    if not messages:
        return 0, 0
    ids = [int(m.id) for m in messages]
    existing = {
        row.message_id: row
        for row in session.scalars(
            select(BuyerChannelPost).where(
                BuyerChannelPost.channel_id == channel.id,
                BuyerChannelPost.message_id.in_(ids),
            )
        )
    }
    already = set(existing)
    posts = prices = 0
    now = utcnow()
    for message in messages:
        if int(message.id) in already:
            # A post edited in place — a price corrected on the same bubble — is re-read the
            # same way an edited bot message is (D62): new words, new quotes, new history rows
            # under the moment the edit was seen.
            row = existing.get(int(message.id))
            text = (message.text or "")[:4000]
            if row is None or not text or text == (row.text or ""):
                continue
            quotes = parse_price_list(text).quotes
            row.text = text
            row.quotes = [
                {
                    "country_iso": q.country_iso,
                    "dial_code": q.dial_code,
                    "price_cents": q.price_cents,
                    "capacity": q.capacity.value,
                    "qty_wanted": q.qty_wanted,
                }
                for q in quotes
            ]
            row.quote_count = len(quotes)
            for quote in quotes:
                session.add(
                    BuyerPriceHistory(
                        buyer_id=channel.buyer_id,
                        country_iso=quote.country_iso,
                        price_cents=quote.price_cents,
                        capacity=quote.capacity.value,
                        qty_wanted=quote.qty_wanted,
                        source=POST_PRICE_SOURCE,
                        seen_at=now,
                    )
                )
                prices += 1
            posts += 1
            continue
        when = message_time(message) or now
        if floor is not None and when < floor:
            continue
        quotes = parse_price_list(message.text or "").quotes if message.text else []
        session.add(
            BuyerChannelPost(
                channel_id=channel.id,
                buyer_id=channel.buyer_id,
                seller_account_id=seller_id,
                message_id=int(message.id),
                posted_at=when,
                text=(message.text or "")[:4000],
                quotes=[
                    {
                        "country_iso": q.country_iso,
                        "dial_code": q.dial_code,
                        "price_cents": q.price_cents,
                        "capacity": q.capacity.value,
                        "qty_wanted": q.qty_wanted,
                    }
                    for q in quotes
                ],
                quote_count=len(quotes),
            )
        )
        for quote in quotes:
            session.add(
                BuyerPriceHistory(
                    buyer_id=channel.buyer_id,
                    country_iso=quote.country_iso,
                    price_cents=quote.price_cents,
                    capacity=quote.capacity.value,
                    qty_wanted=quote.qty_wanted,
                    source=POST_PRICE_SOURCE,
                    seen_at=when,
                )
            )
            prices += 1
        already.add(int(message.id))
        posts += 1
    return posts, prices


# ------------------------------------------------------------------ one account


def _seen_peers(session: Session, seller_id: int) -> set[int]:
    """The peer ids this account's conversation scan has recorded — its observed routes."""
    return {
        int(peer)
        for peer in session.scalars(
            select(AccountConversation.external_conversation_id)
            .where(
                AccountConversation.seller_account_id == seller_id,
                AccountConversation.external_conversation_id.is_not(None),
            )
            .distinct()
        )
    }


def _reachable(session: Session, seller_id: int) -> tuple[list[tuple], list[tuple]]:
    """The buyer bots and price channels this account has an observed route to."""
    seen = _seen_peers(session, seller_id)
    buyers = [
        (b.id, b.key, int(b.peer_id))
        for b in buyers_service.list_buyers(session)
        if b.peer_id and int(b.peer_id) in seen
    ]
    channels = [
        (c.id, c.buyer_id, key, int(c.channel_peer_id), c.title)
        for c, key in session.execute(
            select(BuyerChannel, Buyer.key)
            .join(Buyer, Buyer.id == BuyerChannel.buyer_id)
            .where(BuyerChannel.active.is_(True), BuyerChannel.channel_peer_id.is_not(None))
        ).all()
        if int(c.channel_peer_id) in seen
    ]
    return buyers, channels


def _last_message_at(session: Session, seller_id: int, peer_id: int) -> datetime | None:
    return session.scalar(
        select(func.max(BuyerMessage.sent_at)).where(
            BuyerMessage.seller_account_id == seller_id, BuyerMessage.peer_id == peer_id
        )
    )


def _last_post_at(session: Session, channel_id: int) -> datetime | None:
    return session.scalar(
        select(func.max(BuyerChannelPost.posted_at)).where(
            BuyerChannelPost.channel_id == channel_id
        )
    )


def _last_message_id(session: Session, seller_id: int, peer_id: int) -> int | None:
    value = session.scalar(
        select(func.max(BuyerMessage.message_id)).where(
            BuyerMessage.seller_account_id == seller_id, BuyerMessage.peer_id == peer_id
        )
    )
    return int(value) if value is not None else None


def _last_post_id(session: Session, channel_id: int) -> int | None:
    value = session.scalar(
        select(func.max(BuyerChannelPost.message_id)).where(
            BuyerChannelPost.channel_id == channel_id
        )
    )
    return int(value) if value is not None else None


def _after(last_id: int | None) -> int | None:
    """Where a top-up starts: a little before the newest stored message, or nowhere."""
    if last_id is None:
        return None
    return max(0, last_id - EDIT_LOOKBACK) or None


def _as_messages(rows, peer_id: int) -> list[Message]:
    """``read()`` hands back what a person reads; the record keeps what the bot said. The same
    message in the narrower shape ``store_*`` takes."""
    return [
        Message(
            id=int(row.id),
            peer_id=peer_id,
            text=row.text or "",
            at=row.at or "",
            outgoing=bool(row.outgoing),
            buttons=tuple(getattr(row, "buttons", ()) or ()),
        )
        for row in rows
    ]


def _oldest_stored(
    session: Session,
    *,
    seller_id: int | None = None,
    peer_id: int | None = None,
    channel_id: int | None = None,
) -> tuple[int, datetime] | None:
    """The oldest row on record for one chat — ``(message id, when)`` — or ``None``."""
    if channel_id is not None:
        stmt = (
            select(BuyerChannelPost.message_id, BuyerChannelPost.posted_at)
            .where(BuyerChannelPost.channel_id == channel_id)
            .order_by(BuyerChannelPost.posted_at.asc(), BuyerChannelPost.message_id.asc())
        )
    else:
        stmt = (
            select(BuyerMessage.message_id, BuyerMessage.sent_at)
            .where(BuyerMessage.seller_account_id == seller_id, BuyerMessage.peer_id == peer_id)
            .order_by(BuyerMessage.sent_at.asc(), BuyerMessage.message_id.asc())
        )
    row = session.execute(stmt.limit(1)).first()
    return (int(row[0]), row[1]) if row is not None else None


async def _backfill(
    client,
    *,
    peer_id: int,
    kind: str,
    floor: datetime,
    oldest,
    store,
    label: str,
    report: HistoryReport,
) -> int:
    """Page older than the oldest stored message until the window floor, storing as it goes.

    ``oldest`` reads the edge from the database each time, so the loop advances on what was
    actually stored — a re-run after an interruption simply continues. It stops at the floor,
    at an empty page, or at a page that brought nothing older (never spins), and on the first
    error, which is recorded rather than raised: the pages already stored are kept.

    **A wait Telegram names is not an error** (``report.wait_s``). A busy chat is where one is
    met: thirty pages or so, read one after the other, and Telegram asks for half a minute.
    The pages stored are kept and the caller ends its pass (``sync_seller_history``).
    """
    stored = 0
    for _ in range(BACKFILL_MAX_PAGES):
        edge = oldest()
        if edge is None or edge[1] <= floor:
            break
        try:
            page = await client.read(peer_id, kind, limit=BACKFILL_PAGE, before_id=edge[0])
        except FloodWait as exc:
            report.waits(exc.retry_after_s, label)
            break
        except Exception as exc:
            report.errors.append(f"{label}: {exc}")
            break
        if not page:
            break
        messages = _as_messages(page, peer_id)
        if all(int(m.id) >= edge[0] for m in messages):
            break
        report.pages += 1
        stored += store(messages)
        if any((message_time(m) or utcnow()) < floor for m in messages):
            break
    return stored


def _window(floor: datetime, last: datetime | None, first_limit: int) -> tuple[datetime, int]:
    """Where to read from and how much: the whole window the first time, a short overlap
    after that."""
    if last is None or last < floor:
        return floor, first_limit
    return max(floor, last - INCREMENTAL_OVERLAP), INCREMENTAL_LIMIT


async def sync_seller_history(
    phone: str,
    *,
    days: int | None = None,
    actor: str = "scheduler",
    rescan: str | None = None,
    progress: Callable[[int, int, str], None] | None = None,
) -> HistoryReport:
    """Bring one connected account's buyer record up to date — the full window the first time,
    only what is new after. Recorded as a ``sync_runs`` row on the account.

    ``rescan`` names **one** buyer whose chat is read in full instead of incrementally: the
    ``min_id`` cursor is ignored and the whole window is paged again. A top-up asks only for
    what came *after* the last stored message, which is right for a five-minute poll and wrong
    the day the parser learns something new — BOT - STAR's receipts go back to 2026-08-10, and
    the buttons carrying their prices can never arrive for any of them, because none of those
    messages will ever be after the cursor again (SESSION §189).

    Storing is idempotent and now fills in rather than duplicates, so a re-read is safe to
    repeat: ``store_buyer_messages`` adds the buttons a stored row lacks, re-annotates it and
    clears ``reconciled_at`` only when the meaning actually changed. Scoped to one buyer on
    purpose — this is the expensive read, and doing all four at once is how a five-minute job
    becomes a five-minute outage.

    ``progress`` is told each buyer and channel as the read comes to it — how many are done, of
    how many, and which — for the first sync's screen, where a busy account's first read of
    thousands of messages a chat sat under one *Working…* (the setup review's S5).

    **A wait ends the pass; it does not fail it** (the owner's installed app, 2026-11-29). A
    freshly connected account's TG-Lion chat held 11,706 messages in ninety days. About thirty
    pages in, Telegram asked for 26 seconds; the pass wrote that down as TG-Lion's error and
    went on to the next chat, into the same wait — five more *errors* in the same second,
    *Done · 6 problems*, and nothing to bring it back. Each *Try again* read another three
    thousand of TG-Lion's messages and stopped the same way, and five passes in three buyers
    had no message on record. Now the pass stops at the wait with ``wait_s`` on its report:
    what was read is kept, the chats after it are not dialled, and whoever ran it runs it again
    once the wait is over (the worker puts the task back, as it has for a scan since the setup
    review's S6). ``store_*`` and ``_backfill`` read their place from the record, so the next
    pass carries on from the page this one stopped at.

    That wait is the read's own — Telegram limits how fast history is asked for, and the buyers
    went on answering the same account inside it — so it is not written on the account: a
    pause there has the first sync's price step find no account to ask through. A wait on the
    account itself is another matter, and is written down: at the connect (``open_seller``
    does) or when the account is asked who it is. An account in use is ``busy``, not an error
    either: a run holds it (**D74**), and the read comes back when it is free."""
    from .sellers import SellerBusyError, _note_flood_wait, open_seller

    days = int(days or get_settings().buyer_history_days)
    report = HistoryReport(phone=phone, days=days)

    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        if seller is None or not seller.authorized:
            return report.decline("the account is not connected")
        seller_id = seller.id
        buyers, channels = _reachable(session, seller_id)
        names = dict(session.execute(select(Buyer.key, Buyer.display_name)).all())
        run_id = sync_runs.start(
            session, kind="buyer_history", target_type="seller", target_id=phone
        ).id

    if not buyers and not channels:
        report.decline(
            "no buyer bot or price channel is reachable from this account yet — "
            "scan its conversations first"
        )
        with session_scope() as session:
            sync_runs.finish(session, run_id, status=SyncRunStatus.COMPLETED, skipped=1)
        return report

    floor = utcnow() - timedelta(days=days)
    reading = 0

    def came_to(label: str) -> None:
        nonlocal reading
        if progress is not None:
            progress(reading, len(buyers) + len(channels), label)
        reading += 1

    client = None
    try:
        client = await open_seller(phone)
        who = await client.whoami()
        if who.outcome is not VerifyOutcome.ALIVE and who.retry_after_s:
            # Telegram's wait on the account itself, as the price pass reads it
            # (`price_sync._note_cooldown`): written on the account, so what chooses an account
            # passes over this one until it is over.
            report.waits(who.retry_after_s, "the account")
            _note_flood_wait(phone, report.wait_s or 0, on_the_card=False)
        elif who.outcome is not VerifyOutcome.ALIVE:
            report.errors.append(f"seller {phone}: {who.detail or who.outcome.value}")
        else:
            for buyer_id, key, peer_id in buyers:
                came_to(names.get(key) or key)
                full = rescan is not None and key == rescan
                with session_scope() as session:
                    if full:
                        # The whole window, and no cursor: this read exists precisely to see
                        # messages the record already holds.
                        since, limit = floor, HISTORY_MESSAGE_LIMIT
                        after_id = None
                    else:
                        since, limit = _window(
                            floor,
                            _last_message_at(session, seller_id, peer_id),
                            HISTORY_MESSAGE_LIMIT,
                        )
                        after_id = _after(_last_message_id(session, seller_id, peer_id))
                try:
                    messages = await client.history(
                        PinnedPeer(peer_id=peer_id, kind="bot"),
                        limit=limit,
                        since=since,
                        after_id=after_id,
                    )
                except FloodWait as exc:  # every chat after this one would meet it too
                    report.waits(exc.retry_after_s, key)
                    break
                except Exception as exc:  # one chat failing must not lose the others
                    report.errors.append(f"{key}: {exc}")
                    continue

                def _store_messages(
                    batch: list[Message], *, buyer_id: int = buyer_id, peer_id: int = peer_id
                ) -> int:
                    with session_scope() as session:
                        buyer = session.get(Buyer, buyer_id)
                        if buyer is None:  # pragma: no cover - deleted mid-pass
                            return 0
                        return store_buyer_messages(
                            session,
                            buyer=buyer,
                            seller_id=seller_id,
                            peer_id=peer_id,
                            messages=batch,
                            floor=floor,
                        )

                def _oldest_message(*, peer_id: int = peer_id) -> tuple[int, datetime] | None:
                    with session_scope() as session:
                        return _oldest_stored(session, seller_id=seller_id, peer_id=peer_id)

                report.messages_stored += _store_messages(messages)
                report.messages_stored += await _backfill(
                    client,
                    peer_id=peer_id,
                    kind="bot",
                    floor=floor,
                    oldest=_oldest_message,
                    store=_store_messages,
                    label=key,
                    report=report,
                )
                if report.wait_s is not None:
                    break  # part read: the next pass pages on from its oldest message
                report.buyers.append(key)

            for channel_id, _buyer_id, key, peer_id, title in channels:
                if report.wait_s is not None:
                    break
                came_to(title or f"{names.get(key) or key}'s channel")
                with session_scope() as session:
                    since, limit = _window(
                        floor, _last_post_at(session, channel_id), HISTORY_POST_LIMIT
                    )
                    after_id = _after(_last_post_id(session, channel_id))
                try:
                    messages = await client.history(
                        PinnedPeer(peer_id=peer_id, kind="channel"),
                        limit=limit,
                        since=since,
                        after_id=after_id,
                    )
                except FloodWait as exc:
                    report.waits(exc.retry_after_s, f"{key} channel {title or peer_id}")
                    break
                except Exception as exc:
                    report.errors.append(f"{key} channel {title or peer_id}: {exc}")
                    continue

                def _store_posts(batch: list[Message], *, channel_id: int = channel_id) -> int:
                    with session_scope() as session:
                        row = session.get(BuyerChannel, channel_id)
                        if row is None:  # pragma: no cover - detached mid-pass
                            return 0
                        posts, prices = store_channel_posts(
                            session, channel=row, seller_id=seller_id, messages=batch, floor=floor
                        )
                    report.prices_recorded += prices
                    return posts

                def _oldest_post(*, channel_id: int = channel_id) -> tuple[int, datetime] | None:
                    with session_scope() as session:
                        return _oldest_stored(session, channel_id=channel_id)

                report.posts_stored += _store_posts(messages)
                report.posts_stored += await _backfill(
                    client,
                    peer_id=peer_id,
                    kind="channel",
                    floor=floor,
                    oldest=_oldest_post,
                    store=_store_posts,
                    label=f"{key} channel {title or peer_id}",
                    report=report,
                )
                if report.wait_s is not None:
                    break
                report.channels.append(f"{key}:{title or peer_id}")
    except SellerBusyError:
        # A run holds the account (**D74**). Waiting, not failed: it was written down as an
        # error here, and the Sync history showed a red row for an account that was selling.
        report.busy = True
        report.skipped.append("the account is in use by another task; read when it is free")
    except FloodWait as exc:
        # At the connect, where `open_seller` has already written it on the account.
        report.waits(exc.retry_after_s, "the account")
    except Exception as exc:  # the session itself could not be opened
        report.errors.append(f"seller {phone}: {exc}")
    finally:
        if client is not None:
            with suppress(Exception):
                await client.close()

    read_something = bool(report.buyers or report.channels)
    # Stopped by a wait, or never started for an account in use: the pass is run again, and is
    # graded then. Closed here as a scan that met a wait is (`worker._seller_conversation_scan`):
    # completed, what it did not reach skipped, and no red row for an outage that is not one.
    waiting = report.wait_s is not None or report.busy
    reached = len(report.buyers) + len(report.channels)
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        # Partial success still moves the clock: what was read is on record. A pass that is
        # waiting has not ended, and the one that carries it on moves the clock.
        if seller is not None and not waiting and (read_something or not report.errors):
            seller.history_synced_at = utcnow()
        sync_runs.finish(
            session,
            run_id,
            status=SyncRunStatus.FAILED
            if report.errors and not read_something and not waiting
            else SyncRunStatus.COMPLETED,
            discovered=len(buyers) + len(channels),
            processed=reached,
            updated=report.messages_stored + report.posts_stored,
            skipped=max(1, len(buyers) + len(channels) - reached - len(report.errors))
            if waiting
            else 0,
            failed=len(report.errors),
            error="; ".join(report.errors) if report.errors else None,
        )

    log.info("buyer_history.synced", **report.as_dict())
    return report


async def sync_all_history(*, actor: str = "scheduler") -> dict:
    """The top-up, every five minutes (**D63**): every connected, active account, in turn."""
    with session_scope() as session:
        phones = [
            row.phone
            for row in session.scalars(
                select(SellerAccount)
                .where(
                    SellerAccount.authorized.is_(True),
                    SellerAccount.active.is_(True),
                    or_(
                        SellerAccount.cooldown_until.is_(None),
                        SellerAccount.cooldown_until <= utcnow(),
                    ),
                )
                .order_by(SellerAccount.created_at)
            )
        ]
    # Every account has its turn, whatever the one before it met: Telegram's limit on reading is
    # an account's own. One it stopped is carried on by running this pass again past the longest
    # wait named (`wait_s`, which the worker reads), and the accounts already read are a short
    # top-up then. One in use is left for the next pass: put back for it, this would read every
    # other account again each ninety seconds for as long as a run held that one.
    reports = [(await sync_seller_history(phone, actor=actor)).as_dict() for phone in phones]
    waits = [int(r["wait_s"]) for r in reports if r.get("wait_s")]
    return {
        "accounts": len(phones),
        "messages_stored": sum(r["messages_stored"] for r in reports),
        "posts_stored": sum(r["posts_stored"] for r in reports),
        "errors": [e for r in reports for e in r["errors"]],
        "skipped": [f"{r['phone']}: {note}" for r in reports for note in r["skipped"]],
        **({"wait_s": max(waits)} if waits else {}),
    }


# --------------------------------------------------------------------- reading


def summary(session: Session, seller: SellerAccount) -> dict:
    """What is on record for one account: per buyer and per channel, with the dates."""
    buyers_out: list[dict] = []
    for buyer in buyers_service.list_buyers(session):
        scope = (BuyerMessage.seller_account_id == seller.id, BuyerMessage.buyer_id == buyer.id)
        total, oldest, newest = session.execute(
            select(
                func.count(BuyerMessage.id),
                func.min(BuyerMessage.sent_at),
                func.max(BuyerMessage.sent_at),
            ).where(*scope)
        ).one()
        if not total:
            continue
        kinds = dict(
            session.execute(
                select(BuyerMessage.event_kind, func.count())
                .where(*scope, BuyerMessage.event_kind.is_not(None))
                .group_by(BuyerMessage.event_kind)
            ).all()
        )
        buyers_out.append(
            {
                "key": buyer.key,
                "display_name": buyer.display_name,
                "messages": int(total),
                "sold": int(kinds.get("sold", 0)),
                "received": int(kinds.get("received", 0)),
                "rejected": int(kinds.get("rejected", 0) + kinds.get("frozen", 0)),
                "oldest_at": oldest,
                "newest_at": newest,
            }
        )

    seen = _seen_peers(session, seller.id)
    channels_out: list[dict] = []
    for channel, buyer in session.execute(
        select(BuyerChannel, Buyer).join(Buyer, Buyer.id == BuyerChannel.buyer_id)
    ).all():
        if not channel.channel_peer_id or int(channel.channel_peer_id) not in seen:
            continue
        posts, prices, oldest, newest = session.execute(
            select(
                func.count(BuyerChannelPost.id),
                func.coalesce(func.sum(BuyerChannelPost.quote_count), 0),
                func.min(BuyerChannelPost.posted_at),
                func.max(BuyerChannelPost.posted_at),
            ).where(BuyerChannelPost.channel_id == channel.id)
        ).one()
        channels_out.append(
            {
                "id": channel.id,
                "buyer_key": buyer.key,
                "buyer_name": buyer.display_name,
                "title": channel.title or "",
                "posts": int(posts or 0),
                "prices": int(prices or 0),
                "oldest_at": oldest,
                "newest_at": newest,
            }
        )

    from . import app_settings

    return {
        "phone": seller.phone,
        "days": int(get_settings().buyer_history_days),
        "every_seconds": int(app_settings.value("buyer_history_seconds")),
        "synced_at": seller.history_synced_at,
        "messages": sum(b["messages"] for b in buyers_out),
        "posts": sum(c["posts"] for c in channels_out),
        "buyers": buyers_out,
        "channels": channels_out,
    }


def counts_for(session: Session, seller: SellerAccount) -> dict:
    """The two numbers a card shows: messages on record, and posts on record from the
    channels this account follows."""
    messages = (
        session.scalar(
            select(func.count(BuyerMessage.id)).where(BuyerMessage.seller_account_id == seller.id)
        )
        or 0
    )
    seen = list(_seen_peers(session, seller.id))
    posts = 0
    if seen:
        posts = (
            session.scalar(
                select(func.count(BuyerChannelPost.id))
                .join(BuyerChannel, BuyerChannel.id == BuyerChannelPost.channel_id)
                .where(BuyerChannel.channel_peer_id.in_(seen))
            )
            or 0
        )
    return {"messages": int(messages), "posts": int(posts)}


def page_messages(
    session: Session,
    seller_id: int,
    *,
    buyer_key: str | None = None,
    q: str | None = None,
    kind: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[tuple[BuyerMessage, Buyer]], int]:
    base = (
        select(BuyerMessage, Buyer)
        .join(Buyer, Buyer.id == BuyerMessage.buyer_id)
        .where(BuyerMessage.seller_account_id == seller_id)
    )
    if buyer_key:
        base = base.where(Buyer.key == buyer_key)
    if kind:
        base = base.where(BuyerMessage.event_kind == kind)
    if q and q.strip():
        base = base.where(BuyerMessage.text.like(f"%{q.strip()}%"))
    total = session.scalar(select(func.count()).select_from(base.order_by(None).subquery())) or 0
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows = session.execute(
        base.order_by(BuyerMessage.sent_at.desc(), BuyerMessage.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return [(m, b) for m, b in rows], int(total)


def page_posts(
    session: Session,
    seller_id: int,
    *,
    buyer_key: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[tuple[BuyerChannelPost, BuyerChannel, Buyer]], int]:
    seen = list(_seen_peers(session, seller_id))
    if not seen:
        return [], 0
    base = (
        select(BuyerChannelPost, BuyerChannel, Buyer)
        .join(BuyerChannel, BuyerChannel.id == BuyerChannelPost.channel_id)
        .join(Buyer, Buyer.id == BuyerChannelPost.buyer_id)
        .where(BuyerChannel.channel_peer_id.in_(seen))
    )
    if buyer_key:
        base = base.where(Buyer.key == buyer_key)
    if q and q.strip():
        base = base.where(BuyerChannelPost.text.like(f"%{q.strip()}%"))
    total = session.scalar(select(func.count()).select_from(base.order_by(None).subquery())) or 0
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows = session.execute(
        base.order_by(BuyerChannelPost.posted_at.desc(), BuyerChannelPost.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return [(p, c, b) for p, c, b in rows], int(total)
