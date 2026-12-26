"""Keeping prices current without being asked.

Two intake paths, both through the operator's own connected account:

* **Ask.** Send the buyer its price command (`/list`, `/cap`) and read the reply. Hourly,
  and before any run.
* **Listen.** Read new posts from each buyer's price channel. NewOne publishes there,
  with the quantity it still wants — which is the size of the opportunity, not just its
  price.

Both end in the same parser and the same table, so a buyer that publishes both ways is not
a special case.

Three rules, and each one exists because getting it wrong is expensive:

* **A failed parse never overwrites a good price** (**B29**). The old value stays, flagged,
  and the raw line goes to review.
* **Nothing here can sell anything.** It sends a price command and reads text. The dialogue
  interpreter, the classifier and settlement are all somewhere else.
* **A stale price is reported, not hidden.** The matrix shows the age; routing refuses a
  price older than the window rather than quietly using it.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

if TYPE_CHECKING:  # a mini-app buyer's order row, imported for the annotation only
    from ..infra.miniapp import Order

from ..domain.buyer_messages import EventKind, parse_event
from ..domain.errors import ConflictError
from ..domain.price_parsers import PriceQuote, as_one_list, parse_price_list
from ..domain.states import Capacity, SellerRole, SyncRunStatus, Transport
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    AccountConversation,
    Buyer,
    BuyerChannel,
    BuyerCountryPrice,
    PriceAlert,
    SellerAccount,
    SyncRun,
)
from ..infra.telegram import Message, PinnedPeer, VerifyOutcome
from ..infra.telegram.gateway import FloodWait
from . import app_settings, pricing, sync_runs
from .sellers import SellerBusyError, open_seller

log = get_logger("price_sync")

#: NewOne's own ``error_code`` for an account its app has never registered: *"A referral is
#: required to register"*. Seen 2026-11-18 on the operator's second account.
_NOT_REGISTERED = "referral_required"

#: How long to wait for a bot to answer a price command. They reply in seconds; a longer
#: wait just holds the worker.
REPLY_TIMEOUT_S = 45

#: After the first message of a price answer, keep collecting until the bot has been quiet this
#: long. A list that outgrows Telegram's one-message cap arrives as two messages a fraction of a
#: second apart; the opening one alone is half a list (**review P1**).
REPLY_QUIET_S = 2.0

#: Telegram's limit for one message, in characters. It was counted in UTF-16 units, where a flag
#: is four and not two, until TG-LioN's list was seen to come in one message of 4,228 of them
#: (2026-12-26): a whole list was taken for cut at every pass. A reply whose last message reaches
#: the cap was almost certainly cut there and continued in another.
TELEGRAM_MESSAGE_CAP = 4096

#: How close to the cap still counts as "cut here". A list that genuinely ends a little under the
#: cap would be swept as complete; the margin keeps a near-cap answer from delisting on a tail we
#: may not have in hand.
NEAR_CAP_MARGIN = 128


def _note_command_silent(buyer_key: str) -> None:
    """Record that a price command was asked and said nothing at all this pass (**review P2**).

    The answered-but-unreadable case records its zero inside ``_ingest``, in the ingest's own
    transaction; this is the other way a feed dies — no reply — where there is no ingest to ride
    along with, so it takes a session of its own. Both leave the same mark: a feed being asked,
    reading nothing, that the bell can tell from a channel that is merely quiet.
    """
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == buyer_key))
        if buyer is not None:
            pricing.record_feed_health(session, buyer, "command", 0)


def _looks_truncated(messages: list) -> bool:
    """Did this answer end at Telegram's one-message cap — i.e. is there probably more we did
    not get? If so the delisting sweep must be skipped: a country missing from half a list has
    not stopped being bought (**review P1**)."""
    tail = next((m for m in reversed(messages) if m.text), None)
    return tail is not None and len(tail.text) >= TELEGRAM_MESSAGE_CAP - NEAR_CAP_MARGIN


#: How far back to read a channel on each pass — a **time** bound, not a message count.
#: `CHANNEL_LOOKBACK = 40` lost history: a channel posting sixty times a day dropped posts
#: between hourly passes. **Seven days** — the window a freshly connected account migrates on
#: its first sync — is generous enough to survive a missed pass and small enough that a restart
#: does not re-read a year. The limit is only an upper safety bound.
CHANNEL_LOOKBACK_DAYS = 7
CHANNEL_LOOKBACK_LIMIT = 500

#: The near-realtime channel pass reads only what is new since the last parsed post, so it can
#: run every half-minute without replaying the whole 7-day, 500-message window each time. The
#: overlap makes a post on the boundary impossible to miss; the small limit caps the fetch to a
#: single page. The first read of a channel and every hourly full pass still take the window.
CHANNEL_INCREMENTAL_OVERLAP_S = 180
CHANNEL_INCREMENTAL_LIMIT = 120

#: The payout list — "We buy from you" — is the *Sell* side of a buyer's price menu
#: (TG-Lion: `/list` → "Select price list type: Sell | Buy"). We press it by label.
#:
#: *Sell Account* is deliberately not here. It looks like the same word and it is a
#: different thing: on TG-Lion's main menu it opens the sell dialogue and the bot answers
#: "Send phone number", so a price refresh that pressed it left the bot waiting for an
#: account. Observed 2026-08-25 — it is how the old `/start` price command failed.
_PRICE_BUTTON_ALIASES = ("sell", "we buy from you")


def _price_button(message: Message) -> str | None:
    """The button that opens the payout list, spelled exactly as the bot spells it.

    A press is matched on the literal label (Telethon's ``Message.click(text=…)`` and the
    fake both compare strings), so this returns the bot's own text rather than a guess: a
    menu labelled *We buy from you* must be pressed with *that*, not with "Sell".
    """
    for button in message.buttons:
        if button.strip().lower() in _PRICE_BUTTON_ALIASES:
            return button
    return None


#: Told each buyer as a pass comes to it: how many are done, of how many, and which is next.
Progress = Callable[[int, int, str], None]


@dataclass
class SyncReport:
    asked: list[str] = field(default_factory=list)
    listened: list[str] = field(default_factory=list)
    balances: list[str] = field(default_factory=list)
    """Buyers whose own books (balance, account id, counts) we mirrored this pass."""
    updated: int = 0
    parsed: int = 0
    unreadable: int = 0
    delisted: int = 0
    """Countries a buyer's own complete list no longer carries — they stopped buying."""
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    passed_over: list[str] = field(default_factory=list)
    """Accounts the price pass could not read through before the one it read through, and why.
    Not the pass's errors: the prices are the same whoever reads them, and a pass that read
    every buyer through the second account was graded *done with a problem* for the first one,
    on the first sync's screen too, about an account that was not the one being connected (the
    second review of the setup work)."""
    nothing_to_read: str | None = None
    """Why there is nothing here for this account to read, now or on another try: no buyer it
    knows has a command for it. The first sync's step is done then, not *skipped*."""
    declined: str | None = None
    """Set by :meth:`decline` when the whole pass did not happen. A note in ``skipped`` is a
    buyer or channel passed over *while the pass worked*; the worker logs only this as a skip."""

    def decline(self, reason: str) -> SyncReport:
        """The pass is not happening, and why. The reason goes into ``skipped`` as well, where
        every screen that shows a report already reads it."""
        self.skipped.append(reason)
        self.declined = reason
        return self

    def as_dict(self) -> dict:
        return {
            "asked": self.asked,
            "listened": self.listened,
            "balances": self.balances,
            "parsed": self.parsed,
            "updated": self.updated,
            "unreadable": self.unreadable,
            "skipped": self.skipped,
            "errors": self.errors,
            # Only when it happened, so every report that did its work reads exactly as it did.
            **({"passed_over": self.passed_over} if self.passed_over else {}),
            **({"nothing_to_read": self.nothing_to_read} if self.nothing_to_read else {}),
            **({"declined": self.declined} if self.declined else {}),
        }


def sellers_for(session: Session, role: SellerRole) -> list[SellerAccount]:
    """Connected, active accounts whose role covers ``role``, **the default first**, skipping
    any in a flood-wait cooldown. An ordered list — so a second account is failover and
    load-spreading rather than decoration, which is all ``active_seller`` (the first row) ever
    gave.

    The order used to be ``created_at`` alone, which made the *oldest* connected account the
    one everything spoke through — a default decided by the order the operator happened to
    connect them in, and never stated anywhere. `seller_accounts.is_default` is that choice
    made explicit; `created_at` remains the tie-break, so an installation where nobody has
    chosen behaves exactly as it did.

    The default changes **who is asked first, not who is eligible**: the four rules below are
    unchanged, so a default that is paused or unreachable is skipped like any other and the
    rest still answer.
    """
    now = utcnow()
    return list(
        session.scalars(
            select(SellerAccount)
            .where(
                SellerAccount.authorized.is_(True),
                SellerAccount.active.is_(True),
                or_(
                    SellerAccount.cooldown_until.is_(None),
                    SellerAccount.cooldown_until <= now,
                ),
                SellerAccount.role.in_([role, SellerRole.BOTH]),
            )
            .order_by(SellerAccount.is_default.desc(), SellerAccount.created_at)
        )
    )


def seller_choices(
    session: Session, role: SellerRole
) -> list[tuple[SellerAccount, bool, str | None]]:
    """Every connected account and whether it can do ``role`` right now, with the reason.

    `sellers_for` returns only the able ones, which is right for choosing and wrong for
    *showing*: a picker built from it silently omits the account the operator is looking for,
    and "it is not in the list" is the one answer a screen must never give. Same four rules,
    in the same order, each able to say why.

    Ordered like `sellers_for` — the default first — so the head of this list is the one a run
    with no explicit choice would use.
    """
    now = utcnow()
    rows = list(
        session.scalars(
            select(SellerAccount).order_by(
                SellerAccount.is_default.desc(), SellerAccount.created_at
            )
        )
    )
    out: list[tuple[SellerAccount, bool, str | None]] = []
    for row in rows:
        if not row.authorized:
            out.append((row, False, "not signed in — reconnect it in Telegram accounts"))
        elif not row.active:
            out.append((row, False, "paused"))
        elif row.role not in (role, SellerRole.BOTH):
            out.append((row, False, f"its role is {row.role}, which does not cover {role}"))
        elif row.cooldown_until is not None and row.cooldown_until > now:
            out.append((row, False, "in a flood-wait cooldown"))
        else:
            out.append((row, True, None))
    return out


def active_seller(session: Session, role: SellerRole = SellerRole.PRICES) -> SellerAccount | None:
    """The first account able to do ``role`` — what a single-account setup has always used."""
    rows = sellers_for(session, role)
    return rows[0] if rows else None


async def sync_all(
    *, actor: str = "scheduler", channels_only: bool = False, progress: Progress | None = None
) -> SyncReport:
    """One pass over every active buyer: read the channels, and (unless ``channels_only``) ask
    the bots.

    ``progress`` is told each buyer as the pass comes to it — how many are done, of how many,
    and which is being asked — for the first sync's screen, which drew one *Working…* for the
    whole pass with no buyer named (the setup review's S5).

    ``channels_only`` is the near-realtime path: channels are a cheap read of recent history and
    a buyer like NewOne posts prices there continuously, so they are re-read every couple of
    minutes. The bots are asked only on the hourly pass — pinging a bot every two minutes is a
    rate-limit risk for a price that barely moves within the hour (N17).

    Recorded as a ``sync_runs`` row, and resilient to a dead seller: the price-capable
    accounts are tried in order until one answers ``whoami``, so a second connected account is
    genuine failover. The run records which account it read through.
    """
    report = SyncReport()
    next_run = utcnow() + timedelta(seconds=int(app_settings.value("price_refresh_seconds")))

    with session_scope() as session:
        sellers = sellers_for(session, SellerRole.PRICES)
        targets = _price_targets(session)
        routes = _routes(session, [t["peer_id"] for t in targets if t.get("peer_id")])
        run_id = sync_runs.start(
            session,
            kind="price_sync",
            target_type="seller" if sellers else "all",
            target_id=sellers[0].phone if sellers else None,
        ).id
        # Only the account. `open_seller` derives the session file from the vault, which is
        # the same rule §189 established here and is now enforced in one place instead of
        # being repeated at every opener.
        seller_choices = [(s.id, s.phone) for s in sellers]

    if not seller_choices:
        report.decline("no Telegram account is connected — prices cannot be pulled without one")
        with session_scope() as session:
            sync_runs.finish(
                session, run_id, status=SyncRunStatus.COMPLETED, skipped=1, next_run_at=next_run
            )
        return report

    client = None
    used_phone: str | None = None
    used_seller_id: int | None = None
    # An account somebody else is using is not an account that failed. Tracked apart from
    # `errors` because the two end the pass differently — see below.
    busy: list[str] = []
    for seller_id, phone in seller_choices:
        candidate = None
        try:
            candidate = await open_seller(phone)
            who = await candidate.whoami()
            if who.outcome is VerifyOutcome.ALIVE:
                client, used_phone, used_seller_id = candidate, phone, seller_id
                break
            _note_cooldown(seller_id, who.retry_after_s)
            report.errors.append(f"seller {phone}: {who.detail or who.outcome.value}")
        except SellerBusyError:
            busy.append(phone)
        except Exception as exc:  # try the next account rather than failing the whole pass
            report.errors.append(f"seller {phone}: {exc}")
        finally:
            # Given back whatever its answer was, and when there was none: left open, the account
            # reads *in use* to everything until the app is started again.
            if candidate is not None and candidate is not client:
                with contextlib.suppress(Exception):
                    await candidate.close()

    if client is None:
        # **Busy is not broken** (**D74**). Since the lanes, a price pass and a selling run go
        # on at the same time, and with one connected account they want the same session file.
        # The run wins — it holds the account for its whole length — and the pass comes back on
        # its own clock a minute later.
        #
        # Ending that as FAILED would put a red row on the Sync runs page every minute of every
        # run and log an outage that is not one. The old scheduler hid the collision by never
        # letting these two run together; the collision is now deliberate, so the reporting has
        # to tell "in use" from "unreachable" — they need opposite reactions from an operator.
        all_busy = bool(busy) and not report.errors
        if all_busy:
            report.decline(
                f"{', '.join(busy)} is in use by another task — the prices are read on the "
                "next pass"
            )
            with session_scope() as session:
                sync_runs.finish(
                    session,
                    run_id,
                    status=SyncRunStatus.COMPLETED,
                    discovered=len(seller_choices),
                    skipped=len(busy),
                    next_run_at=next_run,
                )
            log.info("price_sync.seller_busy", phones=",".join(busy))
            return report

        report.decline("no connected account could be reached to pull prices")
        with session_scope() as session:
            sync_runs.finish(
                session,
                run_id,
                status=SyncRunStatus.FAILED,
                discovered=len(seller_choices),
                failed=len(seller_choices),
                error="; ".join(report.errors) or "no seller reachable",
                next_run_at=next_run,
            )
        log.warning("price_sync.no_seller_reachable", tried=len(seller_choices))
        return report

    # The accounts tried before the one read through are not this pass's errors: they are said
    # apart, and the pass is graded by what it read.
    report.passed_over, report.errors = report.errors, []

    # **A fallback asks only the buyers its account knows** (2026-11-18). When the first account
    # is busy — a run holds it for the run's whole length (D74) — the pass reads through the
    # next one, and asking *every* buyer through it cold-opens chats that account never had:
    # BOT - STAR could not even be addressed (no access hash for its id) and NewOne's app
    # answered `referral_required`, two warnings and a red Sync runs row each time a run
    # overlapped the hour. The books pass already asked only along a route; this is the same
    # rule, for the fallback only. A buyer it skips is asked through the first account on the
    # next pass, and the first account still asks every buyer, as it always has.
    failover = used_seller_id != seller_choices[0][0]
    try:
        for done, target in enumerate(targets):
            if progress is not None:
                progress(done, len(targets), target["display"] or target["key"])
            # Listen first, ask second, because the answer to a direct question outranks a
            # headline. A channel is a stream of announcements going back months — TG-Lion
            # posted Kazakhstan at 1$ in August and now pays 0.70 — so replaying the window
            # after the command answered would quietly restore prices the buyer has since
            # changed. Asking last means the buyer's own complete list has the final word,
            # and the channel only fills in what the list does not carry.
            for channel in target["channels"]:
                await _listen(
                    client,
                    target,
                    channel,
                    report,
                    actor=actor,
                    incremental=channels_only,
                    seller_id=used_seller_id,
                )
            if not channels_only:
                if failover and not _knows(routes, used_seller_id, target):
                    report.skipped.append(
                        f"{target['key']}: not asked through {used_phone}, which has never "
                        "talked to it — the first account asks it on the next pass"
                    )
                    continue
                if target.get("transport") == Transport.MINI_APP:
                    await _ask_mini_app(client, target, report, actor=actor, failover=failover)
                else:
                    await _ask(client, target, report, actor=actor)
    except FloodWait as exc:
        # Telegram told this account to wait, at a send or a press. Asking the next buyer through
        # it walks into the same wait, so the pass ends here: the wait goes on the account, the
        # run is closed with what it read, and the worker puts the task back past Telegram's own
        # figure. It was filed as the buyer's error until 2026-12-26 (``todo.md`` §27).
        _note_cooldown(used_seller_id, exc.retry_after_s)
        with session_scope() as session:
            sync_runs.finish(
                session,
                run_id,
                status=SyncRunStatus.FAILED,
                discovered=len(targets),
                processed=len(report.asked) + len(report.listened),
                updated=report.updated,
                failed=1,
                error=f"Telegram asked this account to wait {exc.retry_after_s} s before "
                "every buyer was asked",
                next_run_at=next_run,
            )
        raise
    except asyncio.CancelledError:
        # Stopped at its ceiling (`worker.CEILING_SECONDS`): a send has no deadline of its own.
        # The run is closed with what it had read, rather than left *running* on the account's
        # Sync history for good.
        with session_scope() as session:
            sync_runs.finish(
                session,
                run_id,
                status=SyncRunStatus.FAILED,
                discovered=len(targets),
                processed=len(report.asked) + len(report.listened),
                updated=report.updated,
                failed=1,
                error="stopped at its time limit before every buyer was asked",
                next_run_at=next_run,
            )
        raise
    finally:
        await client.close()

    with session_scope() as session:
        run = session.get(SyncRun, run_id)
        if run is not None and used_phone:
            run.target_id = used_phone
        sync_runs.finish(
            session,
            run_id,
            status=SyncRunStatus.FAILED if report.errors else SyncRunStatus.COMPLETED,
            discovered=len(targets),
            processed=len(report.asked) + len(report.listened) + len(report.balances),
            updated=report.updated,
            failed=len(report.errors),
            error="; ".join(report.errors) if report.errors else None,
            next_run_at=next_run,
        )

    log.info("price_sync.done", seller=used_phone, **report.as_dict())
    return report


async def sync_buyer_books(
    *, actor: str = "scheduler", progress: Progress | None = None, phone: str | None = None
) -> SyncReport:
    """Mirror every connected account's own books with each buyer it can reach.

    Unlike prices — which are the same whoever reads them, so one account suffices — a balance is
    *per operator account*: a buyer keeps a separate id and balance for each of the operator's
    Telegram accounts. So this connects each account in turn and asks only the buyers that
    account has an observed route to (its scan saw the bot), never cold-messaging a buyer from an
    account that does not know it. Runs hourly and once on connect; the operator's own accounts
    are durable, so a couple of commands per account per hour is cheap.

    ``phone`` reads through that one account alone: the first sync's books are the new
    account's. Run over every account, its step was graded by the others — *Failed* with
    another account's number when a run held that one, *Done* when another account read and
    this one had no route at all (the second review of the setup work). Alone, an account in
    use is waited for, as the history step waits for it: the worker puts the task back.

    An account in use is not a failure in the hourly pass either (**D74**, as ``sync_all``):
    it is said in ``skipped``, and a pass whose every account was in use declines.
    """
    report = SyncReport()

    with session_scope() as session:
        sellers = [(s.id, s.phone) for s in sellers_for(session, SellerRole.PRICES)]
        buyers = [t for t in _price_targets(session) if t.get("peer_id")]
        targets = [t for t in buyers if t.get("balance_command")]
        # Asking only along an observed route keeps a freshly connected account from
        # cold-opening a chat with a buyer.
        routes = _routes(session, [t["peer_id"] for t in buyers])
        if phone is not None:
            sellers = [(seller_id, p) for seller_id, p in sellers if p == phone]
            why = next(
                (
                    reason
                    for row, able, reason in seller_choices(session, SellerRole.PRICES)
                    if row.phone == phone and not able
                ),
                "it is no longer connected here",
            )

    if phone is not None and not sellers:
        return report.decline(f"this account's books cannot be read now: {why}")
    if phone is not None and routes & {
        (seller_id, target["peer_id"]) for seller_id, _phone in sellers for target in buyers
    }:
        # It knows buyers, and none of them tells a balance. *Skipped* kept the first sync amber
        # for good, and each *Try again* read 500 chats once more for nothing (§27).
        asked_here = {
            target["peer_id"]
            for target in targets
            for s, _ in sellers
            if (s, target["peer_id"]) in routes
        }
        if not asked_here:
            report.nothing_to_read = "None of the buyers in this account's chats tells a balance"
            return report
    if not sellers or not targets:
        return report.decline("no connected account, or no buyer exposes an account command")

    # Each buyer this pass asks, through each account that knows it: the screen's *n of m*.
    asking = [
        (seller_id, target)
        for seller_id, _phone in sellers
        for target in targets
        if (seller_id, target["peer_id"]) in routes
    ]
    if phone is not None and not asking:
        report.skipped.append("no buyer's bot is in this account's chats yet")
    asked = 0
    busy: list[str] = []
    for seller_id, seller_phone in sellers:
        try:
            client = await open_seller(seller_phone)
        except SellerBusyError:
            if phone is not None:
                raise  # the worker's to put back until the account is free
            busy.append(seller_phone)
            continue
        except Exception as exc:
            report.errors.append(f"seller {seller_phone}: {exc}")
            continue
        try:
            who = await client.whoami()
            if who.outcome is not VerifyOutcome.ALIVE:
                report.errors.append(f"seller {seller_phone}: {who.detail or who.outcome.value}")
                continue
            for target in targets:
                if (seller_id, target["peer_id"]) not in routes:
                    continue
                if progress is not None:
                    progress(asked, len(asking), target["display"] or target["key"])
                asked += 1
                await _ask_balance(client, target, report, seller_account_id=seller_id)
        except FloodWait as exc:
            # This account's wait: its other buyers are not asked through it now. The first
            # sync's own pass waits it out; the hour's goes on to the next account.
            _note_cooldown(seller_id, exc.retry_after_s)
            if phone is not None:
                raise
            report.errors.append(f"seller {seller_phone}: {exc}")
        finally:
            await client.close()

    if busy:
        in_use = (
            f"{', '.join(busy)} is in use by another task — the books are read on the next pass"
        )
        if len(busy) == len(sellers):
            report.decline(in_use)
        else:
            report.skipped.append(in_use)
        log.info("buyer_books.seller_busy", phones=",".join(busy))
    log.info("buyer_books.done", actor=actor, **report.as_dict())
    return report


def _routes(session: Session, peers: list[int]) -> set[tuple[int, int]]:
    """Every ``(seller account, buyer bot)`` pair with an *observed route* between them.

    A route is the buyer's bot appearing in that account's own scanned chats. It is what tells
    an account that knows a buyer from one that would be cold-opening a chat with it — and,
    for a bot, one Telethon can address at all: a bare id carries no access hash until the
    account has seen the bot (*"Could not find the input entity for PeerUser(…)"*).
    """
    if not peers:
        return set()
    return {
        (row[0], row[1])
        for row in session.execute(
            select(
                AccountConversation.seller_account_id,
                AccountConversation.external_conversation_id,
            )
            .where(AccountConversation.external_conversation_id.in_(peers))
            .distinct()
        ).all()
        if row[0] is not None
    }


def _knows(routes: set[tuple[int, int]], seller_id: int | None, target: dict) -> bool:
    """May ``seller_id`` ask this buyer on a fallback pass?

    Yes when it has a route to the buyer — and also when **no** account has one, which is
    what an installation whose chats were never scanned looks like: knowing nothing is not a
    reason to stop asking. No only when another account is known to talk to the buyer and
    this one is not. A buyer with no pinned bot is let through; `_ask` says what is missing.
    """
    peer = target.get("peer_id")
    if not peer:
        return True
    known = {seller for seller, routed in routes if routed == peer}
    return not known or seller_id in known


def _price_targets(session: Session) -> list[dict]:
    """Every active buyer with its price command and its price channels."""
    targets: list[dict] = []
    for buyer in session.scalars(select(Buyer).where(Buyer.active.is_(True))):
        channels = list(
            session.scalars(
                select(BuyerChannel).where(
                    BuyerChannel.buyer_id == buyer.id, BuyerChannel.active.is_(True)
                )
            )
        )
        priced = session.scalar(
            select(BuyerCountryPrice.buyer_id)
            .where(BuyerCountryPrice.buyer_id == buyer.id)
            .limit(1)
        )
        targets.append(
            {
                "key": buyer.key,
                "display": buyer.display_name,
                "peer_id": buyer.peer_id,
                # Never given a price, and no run may sell to it: see `_not_an_answer`.
                "new": priced is None and not buyer.live_runs_enabled,
                # How this buyer is asked at all. A mini-app buyer has no price *command*
                # and never will — its list lives behind its own API (**D20**, **[Q13]**) —
                # so the pass dispatches on this rather than skipping it as unconfigured,
                # which is what it did every hour until now.
                "transport": buyer.transport,
                "command": (buyer.commands or {}).get("prices"),
                "balance_command": (
                    (buyer.commands or {}).get("settings")
                    or (buyer.commands or {}).get("account")
                    or (buyer.commands or {}).get("balance")
                ),
                "channels": [
                    {
                        "peer_id": c.channel_peer_id,
                        "title": c.title,
                        "id": c.id,
                        "last_post_at": c.last_post_at,
                        # The public name, when the channel has one. A public channel can be
                        # read without joining it — but only by name, because a bare id needs
                        # an access hash the account only has after seeing the channel.
                        "handle": c.invite_or_handle or "",
                        # When it is worth dialling again, after a read it refused.
                        "retry_after_at": c.retry_after_at,
                    }
                    for c in channels
                    if c.channel_peer_id
                ],
            }
        )
    return targets


async def _ask(client, target: dict, report: SyncReport, *, actor: str) -> None:
    command, peer_id = target["command"], target["peer_id"]
    if not command:
        report.skipped.append(f"{target['key']}: no price command configured")
        return
    if not peer_id:
        report.skipped.append(f"{target['key']}: no pinned peer id")
        return

    peer = PinnedPeer(peer_id=peer_id, handle="")
    try:
        sent = await client.send(peer, command)
        replies = await client.await_reply(peer, sent.id, REPLY_TIMEOUT_S, quiet_s=REPLY_QUIET_S)
    except FloodWait:
        raise  # the account's, not this buyer's: the pass ends through it (`sync_all`)
    except Exception as exc:
        if isinstance(exc, ValueError):
            # Telethon's word for a bot this account has never opened: a bare id is no address.
            _not_an_answer(target, str(exc), report)
        else:
            report.errors.append(f"{target['key']}: {exc}")
        log.warning("price_sync.ask_failed", buyer=target["key"], error=str(exc))
        return

    # Some buyers answer a price command with a menu before the list. TG-Lion's `/list`
    # replies "Select price list type: Sell | Buy"; the payout list only comes after we
    # press the Sell button. Detect a relevant inline button and press it, then read the
    # bot's next message as the price list.
    list_replies = list(replies)
    try:
        for prompt in replies:
            label = _price_button(prompt)
            if label is None:
                continue
            clicked = await client.click(peer, prompt.id, label)
            if clicked is not None:
                list_replies = [clicked]
            else:
                # The click produced nothing; read whatever follows the prompt.
                list_replies = await client.await_reply(
                    peer, prompt.id, REPLY_TIMEOUT_S, quiet_s=REPLY_QUIET_S
                )
            break
    except FloodWait:
        raise
    except Exception as exc:
        # Guarded as the send above is. A read after the press that went unanswered (S5) is this
        # buyer's problem: left to rise, it ended the pass, left the other buyers unasked and
        # its run *running* on the Sync history.
        report.errors.append(f"{target['key']}: {exc}")
        log.warning("price_sync.ask_failed", buyer=target["key"], error=str(exc))
        return

    text = "\n".join(m.text for m in list_replies if m.text)
    if not text.strip():
        _no_reply(target, command, report)
        _note_command_silent(target["key"])
        return

    # It answered. Anything we said about its silence is history.
    _retire_no_reply(target["key"])

    # A price *command* returns the buyer's whole list, so a country's absence from it
    # means they have stopped buying — worth recording. A channel post or a paste is not
    # that evidence and never sweeps.
    #
    # Unless the answer ends at Telegram's one-message cap: then the list was almost certainly
    # cut there and the rest is a message we may not have in hand even after the quiet period
    # (a slow continuation can land after the timeout). Reading that as the *whole* list would
    # delist every country on the missing tail with a false "no longer bought" (**review P1**),
    # so the sweep is skipped — the prices we did read are still ingested and updated.
    truncated = _looks_truncated(list_replies)
    if truncated:
        log.warning(
            "price_sync.reply_near_cap",
            buyer=target["key"],
            characters=len(text),
            messages=len(list_replies),
        )
    before = report.parsed
    _ingest(target["key"], text, "command", report, actor=actor, full_list=not truncated)
    if report.parsed == before:
        # The bot answered and none of it was a price. That is how TG-Lion sat at "never"
        # for a day: `/start` returned the main menu, which contains no `$` at all, so
        # there was nothing to parse *and* nothing to complain about. Silence about an
        # answer we did not understand is worse than a wrong price — say so.
        event = parse_event(text)
        if event is not None and event.kind is EventKind.UNAVAILABLE:
            # Its own reason, and not a wrong command: down, or its channel not joined.
            _not_an_answer(target, f"no prices — {event.detail}", report)
            return
        report.errors.append(
            f"{target['key']}: {command} was answered, but no line in the reply was a "
            f"price — check the command and the button label. First line: "
            f"{text.strip().splitlines()[0][:80]!r}"
        )
        return
    report.asked.append(target["key"])


async def _ask_mini_app(
    client, target: dict, report: SyncReport, *, actor: str, failover: bool = False
) -> None:
    """Read a mini-app buyer's own order book — price, capacity and its rules in one call.

    This is what **D20** was waiting for. Until now this buyer had no price *command*, so the
    hourly pass skipped it by name (*"no price command configured"*) and its prices came only
    from a channel that publishes 44 countries as prose with no capacity at all. Its order
    book carries **194**, each with the quantity still wanted.

    The credential is minted here and dropped here: `requestWebView` through the operator's
    own connected account, straight into the port, and the session is closed in a `finally`
    whatever happens (**T10**).
    """
    peer_id = target["peer_id"]
    if not peer_id:
        report.skipped.append(f"{target['key']}: no pinned peer id")
        return

    from ..infra.miniapp import MiniAppError, get_miniapp

    peer = PinnedPeer(peer_id=peer_id, handle="", kind="bot")
    try:
        init_data = await client.mini_app_init_data(peer)
    except FloodWait:
        raise  # the account's, not this buyer's: the pass ends through it (`sync_all`)
    except Exception as exc:
        report.errors.append(f"{target['key']}: could not open its app — {exc}")
        log.warning("price_sync.miniapp_launch_failed", buyer=target["key"], error=str(exc))
        return

    app = None
    try:
        app = await get_miniapp().open(init_data=init_data)
        membership = await app.membership()
        orders = await app.orders()
    except MiniAppError as exc:
        # An app that does not know this account, read on a fallback pass, is a buyer this
        # account cannot ask — not a failure (see `sync_all`). Through the first account it
        # stays an error: then nobody is reading this buyer, and the operator has to act.
        if failover and getattr(exc, "error_code", "") == _NOT_REGISTERED:
            report.skipped.append(
                f"{target['key']}: this account is not registered with their app (it wants a "
                "referral to join) — the first account reads it on the next pass"
            )
            log.info("price_sync.miniapp_not_registered", buyer=target["key"])
            return
        report.errors.append(f"{target['key']}: {exc.message}")
        log.warning(
            "price_sync.miniapp_failed",
            buyer=target["key"],
            error_code=getattr(exc, "error_code", ""),
        )
        return
    except Exception as exc:
        report.errors.append(f"{target['key']}: {exc}")
        return
    finally:
        if app is not None:
            await app.close()

    # The buyer can shut its own door: the app opens on *"Join to continue"* until the
    # required channels are joined. Prices may still read while it is shut, so this is said
    # rather than raised — but it is said in the words the operator has to act on, because a
    # run that reaches a closed door has already picked an account to sell.
    if not membership.is_member:
        missing = ", ".join(c.url or str(c.channel_id) for c in membership.missing) or "a channel"
        report.skipped.append(
            f"{target['key']}: their app wants you to join {missing} before it will sell"
        )

    if not orders:
        report.errors.append(
            f"{target['key']}: its app answered with no orders at all — nothing was changed"
        )
        return

    quotes = [_quote_from_order(order) for order in _best_per_country(orders)]
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == target["key"]))
        if buyer is None:  # pragma: no cover - deleted mid-pass
            return
        result = pricing.ingest_quotes(session, buyer, quotes, source="orders", actor=actor)

    report.parsed += result.parsed
    report.updated += result.updated
    report.delisted += len(result.delisted)

    # Their own risk flag, which is **[Q15]** arriving as a boolean instead of a status word
    # we could never read off the channel. It is reported and not yet acted on: the price is
    # true, and refusing to record a true price would be the worse mistake.
    risky = sorted(o.country_iso.upper() for o in orders if o.high_freeze_risk)
    if risky:
        report.skipped.append(
            f"{target['key']}: they flag freeze risk on {', '.join(risky)} — sell those elsewhere"
        )
    report.asked.append(target["key"])


def _best_per_country(orders: list[Order]) -> list[Order]:
    """One country, one price — and it is the **best** one, not the last one read.

    A country is not always one order. Barbados carried two on 2026-09-09, at $0.50 and
    $0.40, and the price table holds one row per buyer and country. Writing them in the order
    they arrived left the $0.40 standing, so the matrix would have routed Barbados on a price
    ten cents under what this buyer was actually offering, and nothing anywhere would have
    said so.

    Better means higher-paying; a tie goes to the one with more capacity left, because that is
    the one a batch can actually be sold into.

    **Among the orders that still want something** (review P6). Price came first on its own,
    so an order at $0.50 with nothing left beat one at $0.40 wanting fifty: the country was
    written *Full* and routing stopped sending stock to a buyer with an open order for it. An
    order with nothing left is not an offer. Only when every order for a country is full does
    the country read *Full* — at the dearest figure, as before.
    """

    def rank(order: Order) -> tuple[bool, int, int]:
        return (order.capacity > 0, order.price_cents, order.capacity)

    best: dict[str, Order] = {}
    for order in orders:
        current = best.get(order.country_iso)
        if current is None or rank(order) > rank(current):
            best[order.country_iso] = order
    return list(best.values())


def _quote_from_order(order: Order) -> PriceQuote:
    """One order row as a quote the price table already understands.

    ``capacity`` is the count they still want, so **zero means full** — and a full country
    writes the capacity row that stops routing sending stock at it. Every row published a
    positive number on 2026-09-09, which is exactly why the zero case has to be written down
    now rather than discovered on the day it happens.
    """
    return PriceQuote(
        country_iso=order.country_iso,
        dial_code=order.dial_code,
        price_cents=order.price_cents,
        capacity=Capacity.OPEN if order.capacity > 0 else Capacity.FULL,
        qty_wanted=order.capacity,
        # Carried, not dropped. It is the only field in the order book that decides whether a
        # number may be *sent*, and for this buyer a refusal deletes the account — so it goes
        # onto the price row and the pre-flight reads it there, the same way capacity does.
        required_prefix=order.required_prefix,
        raw=order.raw,
    )


def _note_cooldown(seller_id: int, retry_after_s: int | None) -> None:
    """Write a flood wait onto the account, so the next pass does not walk into it again.

    Only ``seller_health`` ever persisted ``cooldown_until``. The price path met the same wait
    every sixty seconds, blocked on it, and left nothing behind -- so ``sellers_for``, which has
    always filtered on that column, had nothing to filter on and the next pass tried the same
    account again immediately.
    """
    if not retry_after_s:
        return
    with session_scope() as session:
        row = session.get(SellerAccount, seller_id)
        if row is not None:
            row.cooldown_until = utcnow() + timedelta(seconds=int(retry_after_s))
            log.warning("price_sync.seller_cooldown", seller=row.phone, seconds=retry_after_s)


def _not_an_answer(target: dict, why: str, report: SyncReport) -> None:
    """A buyer that gave no prices: an error, unless it is new and has never given any.

    One error marks the whole pass FAILED. Three buyers were added on 2026-12-26 that answer
    nothing until their channel is joined, and every pass of every hour would have been red for
    them, beside four buyers that had just updated. Nothing has stopped working when it has never
    worked: it is said as a skip, with its reason. A reply that was not understood is still an
    error for a new buyer too, because that is a wrong command, which somebody can put right, and
    so is a wait or a silence of Telegram's own.
    """
    notes = report.skipped if target.get("new") else report.errors
    notes.append(f"{target['key']}: {why}")


def _no_reply(target: dict, command: str, report: SyncReport) -> None:
    """A bot that says nothing is only a failure when nothing else is speaking for it.

    BOT - STAR stopped answering ``/cap`` on 2026-08-10 and was asked ninety more times with no
    reply at all. Nothing was lost — its price channel carried 59 countries current to the hour
    the whole time — but every pass put the silence in ``report.errors``, and one error marks
    the whole run FAILED. Three runs a day went red for a buyer whose prices were fine, beside
    three buyers that had just updated. A run that cries wolf is one nobody reads, and the next
    real outage goes unread with it (SESSION §188).

    So: with a live channel it is a **skip**, said plainly, with one deduped alert that retires
    itself the moment the bot speaks. With no channel it is still an error, because then the
    silence really does mean no prices.
    """
    if not target.get("channels"):
        _not_an_answer(target, f"no reply to {command}", report)
        return
    report.skipped.append(
        f"{target['key']}: no reply to {command} — its price channel is carrying the prices"
    )
    _raise_no_reply(target["key"], command)


def _raise_no_reply(buyer_key: str, command: str) -> None:
    """One open alert per buyer, not one per pass — the discipline ``parse_failed`` uses."""
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == buyer_key))
        if buyer is None:  # pragma: no cover - deleted mid-pass
            return
        already = session.scalar(
            select(PriceAlert.id).where(
                PriceAlert.buyer_id == buyer.id,
                PriceAlert.code == "no_reply",
                PriceAlert.acknowledged_at.is_(None),
            )
        )
        if already is None:
            session.add(
                PriceAlert(
                    buyer_id=buyer.id,
                    code="no_reply",
                    detail=(
                        f"{buyer.display_name} has not answered {command}; its prices are "
                        f"coming from its channel"
                    ),
                )
            )


def _retire_no_reply(buyer_key: str) -> None:
    """Acknowledge the open silence alert, now that the bot has answered."""
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == buyer_key))
        if buyer is None:  # pragma: no cover - deleted mid-pass
            return
        retired = 0
        for alert in session.scalars(
            select(PriceAlert).where(
                PriceAlert.buyer_id == buyer.id,
                PriceAlert.code == "no_reply",
                PriceAlert.acknowledged_at.is_(None),
            )
        ):
            alert.acknowledged_at = utcnow()
            retired += 1
        if retired:
            log.info("prices.no_reply_retired", buyer=buyer_key, retired=retired)


#: How long a channel that refused a read is left alone. Long enough that a removed channel
#: costs one request an hour instead of sixty, short enough that being re-added is noticed the
#: same morning. A flood wait is not this: Telegram names its own length (`_wait_asked_for`).
CHANNEL_BACKOFF = timedelta(hours=1)


def _channel_in_backoff(channel: dict, target: dict, report: SyncReport) -> bool:
    """Whether this channel is still waiting out a failure, and should not be dialled."""
    until = channel.get("retry_after_at")
    if until is None or until <= utcnow():
        return False
    report.skipped.append(
        f"{target['key']} channel {channel['title'] or channel['peer_id']}: "
        f"waiting until {until:%H:%M} before trying again"
    )
    return True


def _channel_failed(channel: dict, target: dict, exc: Exception, report: SyncReport) -> None:
    """One unreachable channel is a partial result, not a failed run.

    The other buyers updated. Marking the whole pass FAILED because one feed is gone is the
    same dishonesty as §188's silent bot from a different direction -- and a run that cries
    wolf is one nobody reads. It is recorded as a skip, written onto the channel so a screen
    can say why, and backed off so the request is not repeated every sixty seconds against
    something that will never answer.

    Except a flood wait, which is backed off for exactly as long as Telegram asked. It used to
    get the hour too: on 2026-10-08 a freshly connected account's first sync met *"A wait of 15
    seconds is required (caused by GetHistoryRequest)"* on both price channels, and the
    every-minute channel read then passed over them both for the next hour — prices an hour
    stale over a fifteen-second wait. A wait is Telegram saying *when*, not *never*.
    """
    label = channel["title"] or channel["peer_id"]
    detail = str(exc)[:300]
    report.skipped.append(f"{target['key']} channel {label}: {detail}")
    log.warning("price_sync.channel_unreadable", buyer=target["key"], channel=label, error=detail)
    wait = _wait_asked_for(exc)
    with session_scope() as session:
        row = session.get(BuyerChannel, channel["id"])
        if row is not None:
            row.last_error = detail
            # Not restarted by a pass that never dialled: only a real attempt sets the clock.
            row.retry_after_at = utcnow() + (
                timedelta(seconds=wait) if wait is not None else CHANNEL_BACKOFF
            )


def _wait_asked_for(exc: Exception) -> int | None:
    """Telegram's own figure in seconds, when ``exc`` is it asking us to wait — else ``None``.

    Two shapes carry it. The gateway's :class:`FloodWait` names it ``retry_after_s``, and is what
    a channel read raises since the seller session carries Telegram's waits on (the setup
    review's S6). Telethon's own ``FloodWaitError`` (and its slow-mode and premium kin) names it
    ``seconds``: ``history()`` used to pass it through, and this module does not import
    Telethon, so that figure is still read off the attribute rather than the class.
    """
    if isinstance(exc, FloodWait):
        return max(1, exc.retry_after_s)
    seconds = getattr(exc, "seconds", None)
    return seconds if isinstance(seconds, int) and seconds > 0 else None


async def _ask_balance(
    client, target: dict, report: SyncReport, *, seller_account_id: int | None = None
) -> None:
    """Read the buyer's own books through one connected account and mirror them, tagged with that
    account — TG GET's ``/account``, TG-Lion's ``/settings``. It is the buyer's word on our
    balance, account id and counts; never authoritative for our ledger (**D24**), it is what the
    Buyers card shows so the operator can eyeball whether the two agree. A buyer with no such
    command (NewOne, BOT-STAR) is skipped in silence — nothing to read, nothing to complain about.
    """
    command, peer_id = target.get("balance_command"), target["peer_id"]
    if not command or not peer_id:
        return
    peer = PinnedPeer(peer_id=peer_id, handle="")
    try:
        sent = await client.send(peer, command)
        replies = await client.await_reply(peer, sent.id, REPLY_TIMEOUT_S)
    except FloodWait:
        raise
    except Exception as exc:
        report.errors.append(f"{target['key']} balance: {exc}")
        log.warning("price_sync.balance_failed", buyer=target["key"], error=str(exc))
        return

    text = "\n".join(m.text for m in replies if m.text)
    if not text.strip():
        return

    from .reconciliation import record_balance

    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == target["key"]))
        if buyer is None:  # pragma: no cover - the buyer was deleted mid-pass
            return
        mirrored = record_balance(
            session, buyer, text, source="balance", seller_account_id=seller_account_id
        )
    if mirrored is not None:
        report.balances.append(target["key"])


def _record_posts(channel_id: int, seller_id: int | None, messages: list[Message]) -> None:
    """Keep the posts just read as the channel's own record (**D39**).

    A storage failure never turns a price read into a failed pass: the table is the
    deliverable, the record is kept beside it.
    """
    if not messages:
        return
    from . import buyer_history

    try:
        with session_scope() as session:
            row = session.get(BuyerChannel, channel_id)
            if row is not None:
                buyer_history.store_channel_posts(
                    session, channel=row, seller_id=seller_id, messages=messages
                )
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("price_sync.posts_not_recorded", channel=channel_id, error=str(exc)[:160])


def _when_each_country_was_posted(messages: list[Message]) -> dict[str, datetime]:
    """For each country in a window of posts, the date of the newest post that prices it.

    The window is read as one list, which keeps the last post per country — so that post's
    date is when the buyer *said* the price the list ends up with. It goes with the list so a
    post from before the bot's own answer does not replace that answer (review **P3**), and
    is used for nothing else: the price is still stamped with when it was read.

    A post with no date says nothing here; neither does one that prices nothing.
    """
    from .buyer_history import message_time

    said: dict[str, datetime] = {}
    for message in messages:
        when = message_time(message)
        if when is None or not message.text:
            continue
        for quote in parse_price_list(message.text).quotes:
            if when >= said.get(quote.country_iso, when):
                said[quote.country_iso] = when
    return said


async def _listen(
    client,
    target: dict,
    channel: dict,
    report: SyncReport,
    *,
    actor: str,
    incremental: bool = False,
    seller_id: int | None = None,
) -> None:
    if _channel_in_backoff(channel, target, report):
        return

    # `kind` matters: without it Telethon reads a bare id as a *user* and a channel read fails
    # against a cold entity cache. The column is literally `channel_peer_id`, so we always knew.
    peer = PinnedPeer(peer_id=channel["peer_id"], handle=channel.get("handle", ""), kind="channel")
    # The near-realtime pass reads only what is new since the last parsed post; the first read
    # of a channel (no ``last_post_at`` yet) and the hourly full pass replay the whole window.
    last_post = channel.get("last_post_at")
    if incremental and last_post is not None:
        since = last_post - timedelta(seconds=CHANNEL_INCREMENTAL_OVERLAP_S)
        limit = CHANNEL_INCREMENTAL_LIMIT
    else:
        since = utcnow() - timedelta(days=CHANNEL_LOOKBACK_DAYS)
        limit = CHANNEL_LOOKBACK_LIMIT
    try:
        messages = await client.history(peer, limit=limit, since=since)
    except Exception as exc:
        _channel_failed(channel, target, exc, report)
        return

    # Every post read is also kept, post by post with its real date — the channel's record,
    # which the price table below deliberately flattens to one price per country.
    _record_posts(channel["id"], seller_id, messages)

    # The whole window, oldest first, read as **one** list.
    #
    # Both observed channels post a single country per message — `+964 | 🇮🇶 | Iraq | 1.4$` —
    # so stopping at the newest post that parsed recorded one country and called the channel
    # read: NewOne had 25 countries on offer and one row in the table.
    #
    # Joining the posts rather than ingesting them one by one matters for a second reason.
    # A channel is months of price *changes*, and replaying them as separate lists walks each
    # country through its own history — one write and one "price fell 38%" alert per step,
    # for moves that happened weeks ago. Parsing the window as a single list keeps the last
    # post per country and nothing else, so each country is written once and only a genuine
    # change since the previous pass is worth reporting.
    #
    # An announcement or a gift post between price posts costs nothing: it yields no prices,
    # and a channel never sweeps for delisting, so it cannot blank the table either.
    text = as_one_list(message.text for message in messages if message.text)
    if not text.strip():
        return

    before = report.parsed
    _ingest(
        target["key"],
        text,
        "channel",
        report,
        actor=actor,
        quiet=True,
        said_at=_when_each_country_was_posted(messages),
    )
    if report.parsed == before:
        return

    report.listened.append(f"{target['key']}:{channel['title'] or channel['peer_id']}")
    with session_scope() as session:
        row = session.get(BuyerChannel, channel["id"])
        if row is not None:
            row.last_parsed_at = utcnow()
            row.last_post_at = utcnow()
            # It answered. The notice about it retires itself, like `parse_failed` before it.
            row.last_error = None
            row.retry_after_at = None


def _ingest(
    buyer_key: str,
    text: str,
    source: str,
    report: SyncReport,
    *,
    actor: str,
    quiet: bool = False,
    full_list: bool = False,
    said_at: dict[str, datetime] | None = None,
) -> None:
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == buyer_key))
        if buyer is None:  # pragma: no cover - the buyer was deleted mid-pass
            return
        result = pricing.ingest_price_list(
            session,
            buyer,
            text,
            source=source,
            actor=actor,
            full_list=full_list,
            said_at=said_at,
        )
        # How many prices the *asked* feed returned this pass, in the same transaction as the
        # ingest. The bell reads this to catch a command that is being asked and has gone quiet
        # behind a live channel — the dead `/cap` the newest-price notice cannot see (review P2).
        # A channel or a paste is passive, not a feed we ask, so its health is not tracked.
        if source == "command":
            pricing.record_feed_health(session, buyer, "command", result.parsed)

    report.parsed += result.parsed
    report.updated += result.updated
    report.unreadable += len(result.unparsed)
    report.delisted += len(result.delisted)
    if result.delisted and not quiet:
        log.warning(
            "price_sync.delisted",
            buyer=buyer_key,
            countries=",".join(sorted(result.delisted)),
        )
    if result.unparsed and not quiet:
        log.warning(
            "price_sync.unreadable",
            buyer=buyer_key,
            count=len(result.unparsed),
            first=result.unparsed[0][:120],
        )


async def sync_one(buyer_key: str, *, actor: str = "operator") -> SyncReport:
    """Ask a single buyer now. What the Prices screen's refresh button calls."""
    report = SyncReport()

    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == buyer_key))
        if buyer is None:
            raise ConflictError(f"No buyer {buyer_key!r}.")
        seller = active_seller(session)
        if seller is None:
            raise ConflictError(
                "Connect a Telegram account first — prices are pulled through your own account."
            )
        target = {
            "key": buyer.key,
            "display": buyer.display_name,
            "peer_id": buyer.peer_id,
            "transport": buyer.transport,
            "command": (buyer.commands or {}).get("prices"),
            "channels": [],
        }
        seller_id, seller_phone = seller.id, seller.phone
        buyer_transport = buyer.transport

    client = await open_seller(seller_phone)
    try:
        # The same dispatch the hourly pass makes. Without it the Prices screen's refresh
        # button would answer *"no price command configured"* for the one buyer whose prices
        # do not come from a command — the button being the place an operator goes precisely
        # because a price looks wrong.
        if buyer_transport == Transport.MINI_APP:
            await _ask_mini_app(client, target, report, actor=actor)
        else:
            await _ask(client, target, report, actor=actor)
    except FloodWait as exc:
        # Written on the account, as the hourly pass writes it, and said to who pressed.
        _note_cooldown(seller_id, exc.retry_after_s)
        raise
    finally:
        await client.close()
    return report


def staleness(session: Session) -> dict:
    """How old the freshest price for each buyer is — what the header shows."""

    out: dict[str, int | None] = {}
    now = utcnow()
    for buyer in session.scalars(select(Buyer).where(Buyer.active.is_(True))):
        newest = session.scalar(
            select(BuyerCountryPrice.observed_at)
            .where(BuyerCountryPrice.buyer_id == buyer.id)
            .order_by(BuyerCountryPrice.observed_at.desc())
            .limit(1)
        )
        out[buyer.key] = int((now - newest).total_seconds()) if newest else None
    return out


def due_for_refresh(session: Session, *, max_age: timedelta | None = None) -> list[str]:
    max_age = max_age or timedelta(seconds=int(app_settings.value("price_refresh_seconds")))
    return [
        key
        for key, age in staleness(session).items()
        if age is None or age > max_age.total_seconds()
    ]
