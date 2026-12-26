"""One feed for everything that wants a person's attention.

The operator should not have to visit six screens to find out whether anything is wrong.
This gathers what is already known — nothing here computes a new fact, it only collects the
ones the rest of the system has already established — and hands back a single ordered list.

Two rules:

* **Every item names the screen that fixes it.** A notification you cannot act on is a
  worry with no exit, and the operator learns to ignore the bell.
* **Severity is about money and irreversibility, not volume.** An account sold and still
  signed in outranks nine stale prices, because one of them is a door left open.

Read state lives in the browser, not here: which of these the operator has already glanced
at is a per-person, per-machine convenience, not a fact about the business worth storing in
an append-only database.

Two kinds of item since **D65** (§170), told apart by ``kind``:

* A **state** is standing: *fifty-nine numbers could not become accounts*, *thirteen tasks
  gave up*. It is true until somebody fixes it and it belongs on the page that fixes it; the
  bell lists the warning-or-worse ones quietly and never counts them as new, because a count
  that climbs from 59 to 60 on every import is the same worry with a new number, not news.
  An ``info`` state — money inside its window — is the Dashboard's, not the bell's.
* An **event** is news: *a run finished*, *TG GET refused two accounts*, *TG-LioN credited
  $3.40*, *an import took in fourteen*. It has a time, it is listed for two days, and reading
  it once is reading it. This is what the operator opens the bell for.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urlencode

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from ..domain.states import Availability, Liveness, OfferState, RunState, Verdict
from ..infra.db import in_parts, utcnow
from ..infra.models import (
    Account,
    AuditEvent,
    Buyer,
    BuyerCountryPrice,
    ImportRun,
    Offer,
    PriceAlert,
    PriceFeedHealth,
    Proxy,
    Sale,
    SellerAccount,
    SellRun,
    Task,
)
from . import ledger
from .price_history import UNSTATED
from .proxies import IN_USE
from .reconciliation import RECONSTRUCTED
from .selling import booked_by_run

#: Highest first. A feed sorted by time alone buries the one thing that matters.
SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}

#: How old the scheduler's heartbeat may be before the worker is reported quiet. The tick
#: is twenty seconds; five minutes is fifteen missed ticks, not a slow one.
WORKER_SILENT_AFTER = timedelta(minutes=5)

#: How far back the news reaches. Two days covers "what happened while I slept" and a
#: weekend; older than that it is the Activity log's, not the bell's.
NEWS_WINDOW = timedelta(hours=48)
#: The most news one feed carries, newest first.
NEWS_LIMIT = 30

#: How many backups in a row may fail to arrive before the bell says so. One slow backup is
#: not news; three intervals with nothing written is a schedule that has stopped (**W1**).
BACKUPS_MISSED_BEFORE_NOTICE = 3
#: The least room a backup disk should have, counted in sets the size of the newest one.
BACKUP_SETS_OF_ROOM = 3
#: Where a backup notice sends the operator: Site Settings, where the schedule, the switch,
#: *Back up now* and the list of copies all are.
BACKUP_SCREEN = "/settings?tab=backup"


@dataclass
class Notice:
    key: str
    """Stable across polls, so the browser can remember what has been read."""
    severity: str
    title: str
    detail: str
    to: str
    """The screen that can act on it."""
    at: datetime | None = None
    count: int = 0
    meta: dict = field(default_factory=dict)
    phones: list[str] = field(default_factory=list)
    """The numbers a notice about accounts is about, so it can be checked against a row rather
    than believed. Also written into `detail`, which is what the bell and the Dashboard show."""
    kind: str = "state"
    """``state`` — standing until fixed; ``event`` — news with a time (D65)."""
    alert_ids: list[int] = field(default_factory=list)
    """The price alerts a notice stands for, so reading the notice can acknowledge them (§259).

    The bell's *read* has lived in the browser since D65 — which of these someone has glanced at
    is a per-person convenience — and that is still right for everything else. A price cut is
    the exception: nothing on any screen could close one, so a notice the operator had read for
    days still stood, and so did the alert under it that the schedule page's guard will read."""

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
            "to": self.to,
            "at": self.at,
            "count": self.count,
            "phones": list(self.phones),
            "kind": self.kind,
            "alert_ids": list(self.alert_ids),
        }


def _unique(phones) -> list[str]:
    """Each number once, in the order given — three offers on one number are one account."""
    seen: list[str] = []
    for phone in phones:
        if phone and phone not in seen:
            seen.append(phone)
    return seen


def _named(phones: list[str], limit: int = 4) -> str:
    """The numbers themselves. *"2 account(s) are being held"* sent the operator to a page to
    find out which two; the notice now says, and the page is for acting on them."""
    shown = [f"+{p}" for p in phones[:limit]]
    rest = len(phones) - len(shown)
    return ", ".join(shown) + (f" and {rest} more" if rest > 0 else "")


def _runs_screen(run_ids) -> str:
    """The run console, when every offer came out of one run; the board of runs otherwise.

    These notices opened ``/sell``, which the web app redirects to an unfiltered Inventory: the
    operator landed on a page with no offer on it. An offer is read where it was made.
    """
    runs = set(run_ids)
    if len(runs) == 1 and None not in runs:
        return f"/runs?run={runs.pop()}"
    return "/runs"


def _inventory_for(session: Session, phones: list[str]) -> str:
    """Inventory on every tab these accounts are on — and on the row itself when it is one.

    Inventory opens on *Sellable* unless a tab is named, and a sold or held account is not on
    it: a link to the bare page was a link to somewhere the account could not be found.
    """
    tabs = sorted(
        {
            str(availability)
            for part in in_parts(phones)
            for availability in session.scalars(
                select(Account.availability)
                .where(Account.phone.in_(part), Account.deleted_at.is_(None))
                .distinct()
            )
            if availability is not None
        }
    )
    query = [("availability", tab) for tab in tabs]
    if len(phones) == 1:
        query.append(("q", phones[0]))
    return "/inventory" + (f"?{urlencode(query)}" if query else "")


def _dead_feeds(
    session: Session, now: datetime, window: timedelta
) -> list[tuple[str, int, datetime | None]]:
    """Asked price feeds that are returning nothing — the dead ``/cap`` a live channel hides
    (**review P2**). A feed qualifies when it is still being asked (checked within the window),
    read nothing on its last pass, and has read a list before (``best_count``), and its buyer is
    active. Returns ``(display_name, best_count, last_ok_at)`` for each, worst (longest-dead,
    then widest gap) first."""
    found: list[tuple[str, int, datetime | None]] = []
    for health in session.scalars(
        select(PriceFeedHealth).where(
            PriceFeedHealth.last_parsed == 0, PriceFeedHealth.best_count > 0
        )
    ):
        if now - health.last_checked_at > window:
            continue  # not being asked any more (command removed, buyer paused): not this alarm
        buyer = session.get(Buyer, health.buyer_id)
        if buyer is None or not buyer.active:
            continue
        found.append((buyer.display_name, health.best_count, health.last_ok_at))
    # Longest-silent first; a feed that never once read (no last_ok_at) sorts to the top.
    found.sort(key=lambda row: (row[2] is not None, row[2] or now, -row[1]))
    return found


def collect(session: Session) -> list[dict]:
    """Everything currently worth a person's attention, worst first."""
    now = utcnow()
    out: list[Notice] = []

    # -- money that can still be lost ---------------------------------------
    #
    # Both checks below are stated in terms of **D29**, which changed what "normal" is. The
    # sign-out now happens on the buyer's *receipt*, hours before the credit, so a healthy
    # completed sale reads `verdict = unknown, signed_out = true` with a pending sale row.
    # Written against the old rule these two alerts inverted: the designed happy path fired
    # a critical, and the state that really is dangerous fired nothing.

    # Dangerous: the buyer is holding the account (it acknowledged the number) and we have
    # not signed out. Neither buyer credits an account it cannot take over, so this is money
    # sitting still — and it is *not* keyed on a `sold` verdict, because that verdict is
    # eighteen hours away.
    #
    # Two conditions below say "and this is a sale we can still do something about".
    #
    # A **reconstructed** offer is not. It records a hand-over somebody already completed —
    # `reconciliation` writes it from the buyer's own chat, months after the fact and often
    # from another machine — and it names no credential this installation can revoke. It can
    # also never clear: nothing sets `signed_out` on a row reconciliation wrote, so once TG
    # GET's *"you have an active session you haven't logged out from"* set
    # `sign_out_required` on it (the BLOCKED branch of `_apply`), the alarm was permanent.
    # On the operator's own database that was **168 critical alerts, every one a sale the
    # buyer had already paid for** — 168 of 168 carrying a verified sale row, 0 of 168 naming
    # an account still held. The same shape as §108: a reconstructed record read as a live
    # fact.
    #
    # A **verified** sale is not either. Whatever became of the session, the money landed —
    # so the harm this notice names, *"will not pay until our session is gone"*, did not
    # happen. Its mirror image, a sign-out with no sale at all, is the next notice down.
    #
    # Nor a **refusal**. A buyer that took the number and handed it back — "rejected due to
    # spam!" — is not waiting for our sign-out: the sale is void and the account is set aside
    # (**D62**). Nor an attempt a later offer finished: a sign-out that failed once and was
    # then re-offered and settled is superseded, not still owed — and until D62 that row was
    # this notice's second permanent alarm.
    still_held = session.scalars(
        select(Offer.account_phone)
        .where(
            Offer.signed_out.is_(False),
            Offer.dry_run.is_(False),
            Offer.sign_out_required.is_(True),
            Offer.source != RECONSTRUCTED,
            Offer.state != OfferState.ABORTED,
            or_(Offer.verdict.is_(None), Offer.verdict != Verdict.REJECTED),
            ~select(Sale.id)
            .where(Sale.offer_id == Offer.id, Sale.verified_at.is_not(None))
            .exists(),
            ~select(Account.id)
            .where(
                Account.phone == Offer.account_phone,
                Account.sold_offer_id.is_not(None),
                Account.sold_offer_id != Offer.id,
            )
            .exists(),
            or_(Offer.handover_ack_at.is_not(None), Offer.verdict == Verdict.SOLD),
        )
        .order_by(Offer.id.desc())
    ).all()
    still_held = _unique(still_held)
    if still_held:
        out.append(
            Notice(
                key="sold_not_signed_out",
                severity="critical",
                title="Handed over, but still signed in",
                detail=(
                    f"{len(still_held)} account(s) are being held by a buyer that will not "
                    f"pay until our session is gone — {_named(still_held)}. Settle them, or "
                    "the sale never lands."
                ),
                to=_inventory_for(session, still_held),
                count=len(still_held),
                phones=list(still_held),
            )
        )

    # Dangerous: a credential was destroyed and there is no sale row to show for it. The
    # test is the *sale*, not the verdict — that is what `reconcile_internal` has always
    # checked, and the two used to disagree.
    orphan_signouts = session.scalars(
        select(Offer.account_phone)
        .where(
            Offer.signed_out.is_(True),
            ~select(Sale.id).where(Sale.offer_id == Offer.id).exists(),
        )
        .order_by(Offer.id.desc())
    ).all()
    orphan_signouts = _unique(orphan_signouts)
    if orphan_signouts:
        out.append(
            Notice(
                key="signed_out_no_sale",
                severity="critical",
                title="Signed out without a sale",
                detail=(
                    f"{len(orphan_signouts)} account(s) were destroyed and no sale was "
                    f"recorded against them — {_named(orphan_signouts)}. This should always "
                    "be zero."
                ),
                to=_inventory_for(session, orphan_signouts),
                count=len(orphan_signouts),
                phones=list(orphan_signouts),
            )
        )

    # Sales still inside the buyer's verification window: the money is not ours yet.
    unverified = session.execute(
        select(func.count(Sale.id), func.coalesce(func.sum(ledger.net_sql()), 0)).where(
            Sale.verified_at.is_(None),
            Sale.rejected_at.is_(None),
            Sale.verification_deadline_at.is_not(None),
            Sale.verification_deadline_at > now,
        )
    ).one()
    if unverified[0]:
        out.append(
            Notice(
                key="awaiting_verification",
                severity="info",
                title="Money not yet confirmed",
                detail=(
                    f"{unverified[0]} sale(s) worth ${unverified[1] / 100:.2f} are inside "
                    "the buyer's verification window."
                ),
                to="/sales",
                count=int(unverified[0]),
            )
        )

    # Past the window with no credit: the buyer's own clock ran out and nothing landed. Until
    # §170 this was the Sales tile's *overdue* count and nothing in the feed — the one pending
    # state that is a person's to act on, not a wait.
    #
    # **The worklist** (**D142**, the owner, 2026-11-18). A *blocked* sale — the buyer would not
    # verify while a session was live, and named a new deadline — counts once that deadline has
    # passed too: stuck all the same, and it was on no list at all. The numbers ride on the
    # notice, and the words name the action that now exists: *Mark refused*, on the sale.
    stuck = (
        Sale.verified_at.is_(None),
        Sale.rejected_at.is_(None),
        Sale.verification_deadline_at.is_not(None),
        Sale.verification_deadline_at <= now,
    )
    overdue = session.execute(
        select(func.count(Sale.id), func.coalesce(func.sum(ledger.net_sql()), 0)).where(*stuck)
    ).one()
    if overdue[0]:
        stuck_phones = _unique(
            session.scalars(
                select(Sale.account_phone)
                .where(*stuck)
                .order_by(Sale.verification_deadline_at, Sale.id)
                .limit(50)
            )
        )
        out.append(
            Notice(
                key="sales_overdue",
                severity="warning",
                title="Money past the buyer's window",
                detail=(
                    f"{overdue[0]} sale(s) worth ${overdue[1] / 100:.2f} are past the window the "
                    "buyer named and no credit came — "
                    f"{_named(stuck_phones)}. Ask the buyer; if it will not pay, open the sale "
                    "on Sales and press Mark refused."
                ),
                to="/sales",
                count=int(overdue[0]),
                phones=stuck_phones,
            )
        )

    # -- work waiting on a person -------------------------------------------
    # The one question the unreachable ladder puts to a person (§260): a week of misses,
    # still in the pool. One notice for all of them — the decision is one decision — naming
    # the numbers, and the Inventory screen that answers it.
    from . import unreachable

    week = unreachable.proposal(session, now=now)
    if week:
        days = unreachable.PROPOSE_AFTER.days
        out.append(
            Notice(
                key="unreachable_week",
                severity="warning",
                title="Accounts Telegram has not answered for a week",
                detail=(
                    f"{len(week)} account(s) have not reached Telegram in {days} days of "
                    "retries. Decide whether they are dead — nothing is marked without you."
                ),
                to="/inventory?review=unreachable",
                count=len(week),
                phones=_unique(account.phone for account in week),
            )
        )

    # A number for sale that a buyer already has (**D263**): a run could offer it again. Found by
    # the app, and moved only by a person.
    from . import with_a_buyer

    theirs = with_a_buyer.proposal(session)
    if theirs:
        out.append(
            Notice(
                key="for_sale_with_a_buyer",
                severity="warning",
                title="A buyer already has a number that is for sale"
                if len(theirs) == 1
                else f"Buyers already have {len(theirs)} numbers that are for sale",
                detail=(
                    "The books say so, by a sale or by the buyer's own chat. Set them aside, or "
                    "say that the buyer does not have them. Nothing is moved without you."
                ),
                to="/inventory?review=with-a-buyer",
                count=len(theirs),
                phones=_unique(found.account.phone for found in theirs),
            )
        )

    flagged = session.execute(
        select(Offer.account_phone, Offer.run_id)
        .where(Offer.state == OfferState.NEEDS_ATTENTION)
        .order_by(Offer.id.desc())
    ).all()
    needs_attention = [phone for phone, _ in flagged]
    if needs_attention:
        out.append(
            Notice(
                key="offers_need_attention",
                severity="warning",
                title="Offers flagged during a run",
                detail=(
                    f"{len(needs_attention)} offer(s) stopped and asked for a human: "
                    f"{_named(_unique(needs_attention))}."
                ),
                to=_runs_screen(run_id for _, run_id in flagged),
                count=len(needs_attention),
                phones=_unique(needs_attention),
            )
        )

    # An `unknown` verdict on an offer the buyer *acknowledged* is not an unread reply —
    # under D29 that is what a completed hand-over looks like, and the receipt was read
    # perfectly well. Counting those trained the operator to ignore this number.
    unread = session.execute(
        select(Offer.account_phone, Offer.run_id)
        .where(
            Offer.verdict == Verdict.UNKNOWN,
            Offer.reviewed_at.is_(None),
            Offer.handover_ack_at.is_(None),
        )
        .order_by(Offer.id.desc())
    ).all()
    unknown_replies = [phone for phone, _ in unread]
    if unknown_replies:
        out.append(
            Notice(
                key="unknown_replies",
                severity="warning",
                title="Replies nobody has read",
                detail=(
                    f"{len(unknown_replies)} reply(ies) matched no known phrase — "
                    f"{_named(_unique(unknown_replies))}. Each one sold nothing and taught "
                    "the classifier nothing."
                ),
                to=_runs_screen(run_id for _, run_id in unread),
                count=len(unknown_replies),
                phones=_unique(unknown_replies),
            )
        )

    # In **numbers**, not files — the count §104 settled on after the same quarantine was
    # reported as 22 files in two places and 11 numbers in a third. A refused pair leaves two
    # rows here, so counting rows put "296 artefact(s)" in this feed beside a rail badge
    # reading 144 about the one quarantine. `open_quarantine_count` is what /health, the
    # Imports page and `cli stats` already use; imported here rather than at module scope
    # because `importing` is a heavy module and this is the only line that needs it.
    from .importing import open_quarantine_count

    quarantined = open_quarantine_count(session)
    if quarantined:
        out.append(
            Notice(
                key="quarantine",
                severity="warning",
                title="Files that could not become accounts",
                # "number(s)", because that is what is now being counted. Saying "artefact"
                # over a count of numbers is how the two readings drifted apart in the first
                # place.
                detail=f"{quarantined} number(s) could not become accounts.",
                to="/imports",
                count=quarantined,
            )
        )

    # -- prices ---------------------------------------------------------------
    from .pricing import RECEIPT_BELOW_LIST

    # Only the codes the bell has a notice for. The others wait on their own -- a delisting for
    # its country to come back (D67), a short list for a whole one (§259), a bot's silence for
    # its next answer -- and asked for here as well, they filled the fifty: a buyer that dropped
    # fifty countries at once pushed every line that could not be read out of the window.
    alerts = list(
        session.scalars(
            select(PriceAlert)
            .where(
                PriceAlert.acknowledged_at.is_(None),
                PriceAlert.code.in_(("price_drop", RECEIPT_BELOW_LIST, "parse_failed")),
            )
            .order_by(PriceAlert.created_at.desc())
            .limit(50)
        )
    )

    drops = [a for a in alerts if a.code == "price_drop"]
    # A receipt under the list it was sold from (**D141**) is its own notice, not a line that
    # could not be read: every code but `price_drop` used to land in *unreadable*.
    under = [a for a in alerts if a.code == RECEIPT_BELOW_LIST]
    # *Unreadable* is the one code that means it, named rather than left over. Left over, it took
    # every code nobody had excluded yet: on 2026-11-29 center's bell said "27 line(s) looked like
    # prices and were not understood" over 24 *delisted* alerts and 3 *parse_failed*.
    unreadable = [a for a in alerts if a.code == "parse_failed"]
    if drops:
        worst = min(drops, key=lambda a: (a.to_cents or 0) - (a.from_cents or 0))
        out.append(
            Notice(
                key="price_drops",
                severity="warning",
                title="A buyer cut its price",
                detail=(
                    f"{len(drops)} drop(s), worst: {(worst.country_iso or '??').upper()} "
                    f"fell to ${(worst.to_cents or 0) / 100:.2f}."
                ),
                to="/prices",
                at=drops[0].created_at,
                count=len(drops),
                alert_ids=[alert.id for alert in drops],
            )
        )
    if under:
        worst = min(under, key=lambda a: (a.to_cents or 0) - (a.from_cents or 0))
        out.append(
            Notice(
                key="receipts_below_list",
                severity="warning",
                title="A buyer's receipt was under its list",
                detail=(
                    f"{len(under)} receipt(s) named less than the buyer listed when the number "
                    f"went; worst: {(worst.country_iso or '??').upper()} "
                    f"${(worst.to_cents or 0) / 100:.2f} against ${(worst.from_cents or 0) / 100:.2f}."
                ),
                # The sale is where a receipt is read against what was paid; the alert itself is
                # acknowledged by reading this notice, as a price cut's is.
                to="/sales",
                at=under[0].created_at,
                count=len(under),
                alert_ids=[alert.id for alert in under],
            )
        )
    if unreadable:
        out.append(
            Notice(
                key="unreadable_prices",
                severity="warning",
                title="Price lines that could not be read",
                detail=(
                    f"{len(unreadable)} line(s) looked like prices and were not understood. "
                    "The old prices were kept."
                ),
                to="/prices",
                at=unreadable[0].created_at,
                count=len(unreadable),
            )
        )

    # A price older than the refresh window routes stock on stale information.
    from . import app_settings

    window = timedelta(seconds=int(app_settings.value("price_refresh_seconds")) * 3)
    stale_buyers: list[str] = []
    for buyer in session.scalars(select(Buyer).where(Buyer.active.is_(True))):
        newest = session.scalar(
            select(func.max(BuyerCountryPrice.observed_at)).where(
                BuyerCountryPrice.buyer_id == buyer.id
            )
        )
        if newest is None and not buyer.live_runs_enabled:
            # Added, and never priced yet: nothing has gone stale. Its card says *no prices*. Three
            # such buyers would fill the three names below, over one whose prices really are old.
            continue
        if newest is None or (now - newest) > window:
            stale_buyers.append(buyer.display_name)
    if stale_buyers:
        out.append(
            Notice(
                key="stale_prices",
                severity="warning",
                title="Prices have gone stale",
                detail=f"No fresh list from {', '.join(stale_buyers[:3])}"
                + (f" and {len(stale_buyers) - 3} more" if len(stale_buyers) > 3 else "")
                + ". Routing refuses a price older than the window.",
                to="/prices",
                count=len(stale_buyers),
            )
        )

    # A feed that is being asked and has stopped answering — the dead `/cap` a live channel hides
    # (review P2). `stale_prices` above reads the newest price of *any* source, and a price
    # channel is stamped on every pass, so a command that has returned nothing for days never
    # trips it. This reads the per-source health instead: a feed checked within the window whose
    # last pass parsed nothing, against a list it has read before. One notice for all of them.
    dead_feeds = _dead_feeds(session, now, window)
    if dead_feeds:
        named = ", ".join(
            f"{name} (0 of {best}{f' since {since:%d %b}' if since else ''})"
            for name, best, since in dead_feeds[:3]
        )
        out.append(
            Notice(
                key="price_feed_dead",
                severity="warning",
                title="A price feed has gone quiet",
                detail=(
                    f"{named}"
                    + (f" and {len(dead_feeds) - 3} more" if len(dead_feeds) > 3 else "")
                    + ". The command is being asked and returning no prices — the old prices "
                    "are kept, and routing is working from them."
                ),
                to="/prices",
                count=len(dead_feeds),
            )
        )

    # -- the machinery --------------------------------------------------------
    # "Connected" is authorised; "active" is a separate, deliberate pause. Distinguish the
    # two so a paused account is never reported as "not connected" — and point both at the
    # page that fixes them, Profile, not Settings (the seller half moved there in §48).
    authorized_sellers = (
        session.scalar(
            select(func.count(SellerAccount.id)).where(SellerAccount.authorized.is_(True))
        )
        or 0
    )
    active_sellers = (
        session.scalar(
            select(func.count(SellerAccount.id)).where(
                SellerAccount.authorized.is_(True), SellerAccount.active.is_(True)
            )
        )
        or 0
    )
    # Signed out at Telegram's end, which is not the same as *none connected*: this one was
    # working, and nobody here asked for it to stop. Said for each such account, also while
    # another still works. An account a person disconnected is inactive, and is not one.
    signed_out = session.scalars(
        select(SellerAccount)
        .where(
            SellerAccount.authorized.is_(False),
            SellerAccount.active.is_(True),
            SellerAccount.last_error.is_not(None),
        )
        .order_by(SellerAccount.created_at)
    ).all()
    if signed_out:
        names = ", ".join(f"+{row.phone}" for row in signed_out)
        out.append(
            Notice(
                key="seller_signed_out",
                severity="critical",
                title="A connected Telegram account is signed out"
                if len(signed_out) == 1
                else f"{len(signed_out)} connected Telegram accounts are signed out",
                detail=(
                    f"Telegram has ended the session of {names}. Until it is connected again, no "
                    "prices are read and nothing is offered through it. Open it in Profile and "
                    "press Reconnect."
                ),
                to="/profile",
                count=len(signed_out),
            )
        )
    elif not authorized_sellers:
        out.append(
            Notice(
                key="no_seller",
                severity="warning",
                title="No Telegram account is connected",
                detail="Prices cannot be pulled and nothing can be offered until one is.",
                to="/profile",
                count=1,
            )
        )
    if authorized_sellers and not active_sellers:
        out.append(
            Notice(
                key="sellers_all_paused",
                severity="warning",
                title="Every connected account is paused",
                detail=(
                    "Accounts are connected but all paused, so no prices are being pulled "
                    "and nothing can be offered. Resume one to start."
                ),
                to="/profile",
                count=authorized_sellers,
            )
        )

    # The other account an empty app is missing (todo.md §9): the proxy account. Every imported
    # account dials Telegram through an exit built from one — kookeey's or NodeMaven's, whichever
    # its file names — and with neither anywhere (not connected on *Connects → Proxy*, and no
    # kookeey identity in the process environment) none of them can be dialled. The same kind of
    # fact as the notice above: true on a fresh install, fixed on the page it points at, and
    # gone the moment either account is in. It counted kookeey's alone until 2026-11-25, and
    # said this beside a connected NodeMaven account.
    from . import proxy_provider

    if not proxy_provider.connected_providers():
        out.append(
            Notice(
                key="no_proxy_account",
                severity="warning",
                title="No proxy account is connected",
                detail=(
                    "Imported accounts dial Telegram through exits built from a kookeey or "
                    "NodeMaven account, so none can be verified or sold until one is connected."
                ),
                to="/profile?tab=proxy",
                count=1,
            )
        )

    # A proxy account with no balance left (2026-11-09: "if don't have balance then also notify
    # to add balance in proxy account"). Every dial through it is refused, and at an import's
    # probe or the health scan the refusal reads like a bad password. Read from what the last
    # balance check found — the scheduled one, or the Proxy tab's — never from the provider's
    # API here, and an account nobody has read yet is not news.
    from . import provider_accounts

    for provider, said, words in provider_accounts.balance_warnings():
        name = proxy_provider.PROVIDER_NAMES.get(provider, provider)
        empty = said == "empty"
        out.append(
            Notice(
                key=f"proxy_balance_{provider}",
                severity="critical" if empty else "warning",
                title=f"{name} has no balance left" if empty else f"{name} is running low",
                detail=(
                    f"{words}. Add balance on {name}'s own site — until then every exit through "
                    "it is refused, and its accounts read unreachable."
                    if empty
                    else f"{words}. Add balance on {name}'s own site before it runs out."
                ),
                to="/profile?tab=proxy",
                count=1,
            )
        )

    # In use only: in service, which is the flag the sweep dials by, less a saved spare nothing
    # dials through yet — the same set `breaker_open` judges, so the bell and the breaker can
    # never disagree. A number Telegram refused leaves its exit row behind (**D41**) and 157
    # such leftovers once sat beside 97 accounts: measured against 254, every exit in use could
    # be dead and this would still read "warning". That is the sixteen-hour silence of §64,
    # rebuilt out of rubbish — and a healthy spare on *Connects → Proxy* would rebuild it again.
    # An exit nothing has retired yet — a fresh install, every fixture in
    # `test_outage_is_announced` — is in service and counts.
    #
    # **Counted, never read** (D264). An import gives every account an exit of its own where
    # the provider varies the credential, and each is `unknown` until its first check: after
    # the owner's import of 40,000 (2026-12-23) the two lists below were 40,000 rows built
    # into objects to be counted — four seconds of the one process that also does the
    # dialling, every minute on every page. The database counts them, in one statement.
    from .proxies import NOT_CONNECTED, provider_of
    from .proxy_provider import PROVIDER_NAMES

    waits = and_(Proxy.health == "unknown", Proxy.last_code == NOT_CONNECTED)
    total_exits, dead_exits, untested = session.execute(
        select(
            func.count(Proxy.id),
            func.coalesce(func.sum(case((Proxy.health == "dead", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Proxy.health == "unknown", 1), else_=0)), 0),
        ).where(IN_USE)
    ).one()
    if dead_exits:
        out.append(
            Notice(
                key="dead_exits",
                severity="critical" if dead_exits == total_exits else "warning",
                title="An exit is not answering",
                detail=(
                    f"{dead_exits} of {total_exits} exit(s) are down. "
                    "Every Telegram connection leaves through one of these."
                ),
                to="/profile?tab=proxy",
                count=dead_exits,
            )
        )

    # An exit nobody has been able to test is not a working exit, and it used to be silent:
    # the scheduled check runs at startup, when the vault is always locked, so it could only
    # manage a bare TCP probe and recorded `unknown`. Nothing looked for that, and a total
    # outage sat behind a green dashboard for sixteen hours (**R5**).
    #
    # An exit whose password is a provider's placeholder, with the proxy account that fills it
    # in not connected here, is not dialled at all (bugs.md, 2026-11-18). It is no more proved
    # than one checked against a locked vault, and unlocking is not what it needs: it is said
    # apart, with the account it waits for. Asked by host, which is what names the provider:
    # the hosts of one provider are few, whatever the number of exits on them.
    by_provider: dict[str, int] = {}
    for host, count in session.execute(
        select(Proxy.host, func.count(Proxy.id)).where(waits, IN_USE).group_by(Proxy.host)
    ):
        provider = provider_of(host)
        by_provider[provider] = by_provider.get(provider, 0) + count
    waiting = sum(by_provider.values())
    unproven_exits = untested - waiting
    nothing_works = untested + dead_exits == total_exits
    for provider, count in sorted(by_provider.items()):
        name = PROVIDER_NAMES.get(provider, provider)
        out.append(
            Notice(
                key=f"exits_wait_for_{provider}",
                severity="critical" if nothing_works else "warning",
                title=f"Exits wait for a {name} account",
                detail=(
                    f"{count} exit(s) go through {name} and need a {name} account this app can "
                    "use to fill in their passwords, so nothing is dialled through them. Connect "
                    "it on Connects → Proxy and their accounts are checked again."
                ),
                to="/profile?tab=proxy",
                count=count,
            )
        )

    if unproven_exits:
        # Nothing is *proved* to work: unproven and dead together account for every exit in
        # use.
        out.append(
            Notice(
                key="unproven_exits",
                severity="critical" if nothing_works else "warning",
                title="An exit has never been tested with its credentials",
                detail=(
                    f"{unproven_exits} of {total_exits} exit(s) were only checked for a "
                    "connection, not a sign-in — the vault was locked when the check ran. "
                    "Unlock the app and check the exits; until then their health is unknown, "
                    "not good."
                ),
                to="/profile?tab=proxy",
                count=unproven_exits,
            )
        )

    # A settings file in the project folder — `.env`, or `env`, `.env.txt` — is read by nobody
    # (**D101**), and the operator may still believe in it: on 2026-10-07 an `env` left this
    # machine's kookeey identity unused while a dozen imported accounts failed on
    # `auth_failed`, without a word. `start.bat` says it at every start; this says it for as
    # long as the file is there. By the names of what it holds, never a value; and nothing is
    # taken out of it.
    from ..preflight import leftover_settings

    leftovers = leftover_settings()
    if leftovers:
        files = " and ".join(path.name for path, _ in leftovers)
        names = sorted({name for _, held in leftovers for name in held})
        shown = ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")
        out.append(
            Notice(
                key="settings_file_not_read",
                severity="warning",
                title="A settings file in the project folder is not read",
                detail=(
                    f"{files} holds {len(names)} setting(s) — {shown} — and none of them is "
                    "in effect: settings are kept in the app. Set the ones you still want on "
                    "Site Settings (the proxy account on Connects → Proxy), then delete the "
                    "file. Nothing was taken from it."
                ),
                to="/settings",
                count=len(names),
            )
        )

    # The counterpart in the inventory. An unreachable verify deliberately never demotes an
    # account — a proxy outage must not turn the whole stock dead in one sweep — so `alive`
    # stands on a dial that never arrived. Readiness shows that per account; this says it once,
    # loudly, because the operator's question is "can I sell today", not "what is account 7".
    stale_verifications = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None),
                Account.verify_result == "unreachable",
                Account.liveness == Liveness.ALIVE,
            )
        )
        or 0
    )
    if stale_verifications:
        out.append(
            Notice(
                key="verification_stale",
                severity="critical",
                title="Accounts look alive but the last dial never arrived",
                detail=(
                    f"{stale_verifications} account(s) still read as alive from an earlier "
                    "check, and their most recent verification could not reach Telegram. They "
                    "are not sellable until a dial succeeds — fix the exit, then re-verify."
                ),
                to="/inventory",
                count=stale_verifications,
            )
        )

    dead_tasks = list(
        session.scalars(
            # Acknowledged ones are gone from here for good. `dead` is terminal, so without
            # that a notice the operator has seen, understood and accepted counted for ever —
            # and retrying is no exit for work that will fail again the same way.
            # Counted in full: the list on Lanes shows every one, and a bell that stopped at
            # twenty told the operator a number the page beside it contradicted.
            select(Task)
            .where(Task.state == "dead", Task.acknowledged_at.is_(None))
            .order_by(Task.updated_at.desc(), Task.id.desc())
        )
    )
    if dead_tasks:
        # The number each task was about, where it was about one: a sweep that keeps
        # failing on the same two accounts reads as "13 tasks" without them.
        task_phones: list[str] = []
        for task in dead_tasks:
            phone = str((task.payload or {}).get("phone") or "")
            if phone and phone not in task_phones:
                task_phones.append(phone)
        latest = dead_tasks[0]
        latest_phone = str((latest.payload or {}).get("phone") or "")
        out.append(
            Notice(
                key="dead_tasks",
                severity="warning",
                title="Background work gave up",
                detail=(
                    f"{len(dead_tasks)} task(s) failed past their retries. "
                    f"Latest: {latest.kind}"
                    + (f" for +{latest_phone}" if latest_phone else "")
                    + "."
                    + (f" Accounts: {_named(task_phones)}." if task_phones else "")
                ),
                # Lanes lists them, with Retry where the server will retry and Dismiss.
                to="/settings?tab=lanes",
                at=latest.updated_at,
                count=len(dead_tasks),
                phones=task_phones,
            )
        )

    # -- a program is waiting for a person ------------------------------------
    #
    # A key cannot start a live run by itself (**D108**); it asks, and the ask waits here
    # for half an hour. Above the hygiene notices because somebody — a program, and whoever
    # set it going — is waiting on the answer, and after that half hour there is none.
    from . import approvals

    asks = approvals.waiting(session)
    if asks:
        newest = asks[-1]
        out.append(
            Notice(
                key="approvals_waiting",
                severity="warning",
                title=(
                    "A program is waiting for your answer"
                    if len(asks) == 1
                    else f"{len(asks)} requests from programs are waiting for your answer"
                ),
                detail=newest.summary
                + (f" And {len(asks) - 1} more." if len(asks) > 1 else "")
                + " Approve or refuse it; unanswered, it lapses.",
                # The API keys page lists them, with Approve and Refuse (a page of its own
                # since 2026-11-19, D178; it was a tab of App settings).
                to="/api-keys",
                at=newest.created_at,
                count=len(asks),
            )
        )

    # -- inventory hygiene ----------------------------------------------------
    twofa_gap = session.scalar(
        select(func.count(Account.id)).where(
            Account.deleted_at.is_(None),
            Account.twofa_present.is_(True),
            Account.twofa_password_enc.is_(None),
            # A wall session cannot take the reset this notice asks for (§240).
            Account.twofa_wall.is_(False),
            Account.availability == Availability.SELLABLE,
        )
    )
    if twofa_gap:
        out.append(
            Notice(
                key="twofa_gap",
                severity="warning",
                title="Sellable stock with a 2FA gap",
                detail=(
                    f"{twofa_gap} sellable account(s) have two-step verification set and no "
                    "stored password. A buyer that asks will refuse mid-sale; the hourly 2FA "
                    "sweep moves them to 2FA Waiting and starts the reset."
                ),
                # The list it means, not the page it is on: `has_2fa` has been a filter since
                # P0 and the notice sent the operator to an unfiltered *Active*.
                to="/inventory?availability=sellable&has_2fa=true",
                count=twofa_gap,
            )
        )

    # The scheduler writes a heartbeat every tick (D61). One that is five minutes old means
    # nothing periodic is happening — no price read, no reconciliation, no sweep — and until
    # now that was an absence nobody could see rather than a fact with a date.
    from .. import jobs

    beat = jobs.last_heartbeat(session)
    if beat is not None and now - beat > WORKER_SILENT_AFTER:
        minutes = int((now - beat).total_seconds() // 60)
        out.append(
            Notice(
                key="worker_silent",
                severity="critical",
                title="The worker has gone quiet",
                detail=(
                    f"The scheduler's last heartbeat was {minutes} minutes ago. Nothing periodic "
                    "— prices, reconciliation, the sweeps — is running until it is back. "
                    "Restart the app, or check the log for worker.crash."
                ),
                to="/settings?tab=schedule",
                count=1,
            )
        )

    out.extend(_backups(session, now))
    out.extend(_hub_anchors(session))
    out.extend(_hub_alerts(session))
    out.extend(_update_ready(session))

    out.sort(key=lambda n: (SEVERITY_ORDER.get(n.severity, 9), -(n.count or 0)))
    return [notice.as_dict() for notice in out] + [
        notice.as_dict() for notice in news(session, now)
    ]


def _update_ready(session: Session) -> list[Notice]:
    """A newer Saba Center downloaded and checked, waiting to be installed (the owner,
    2026-11-29): standing until it is. App settings has *Restart to update*; the app also
    installs it the next time it is closed."""
    from .updates import state

    kept = state(session)
    if kept is None:
        return []
    return [
        Notice(
            key="update_ready",
            severity="info",
            title=f"Saba Center {kept['version']} is ready",
            detail=(
                "Restart to update on App settings, or it installs the next time you close the "
                "app. Your data is kept."
            ),
            to="/settings",
            count=1,
        )
    ]


def _hub_alerts(session: Session) -> list[Notice]:
    """The hub's unseen alerts (H-40), as the last look found them: standing until seen."""
    from .hub_alerts import last

    kept = last(session)
    count = int((kept or {}).get("count") or 0)
    if count <= 0:
        return []
    newest = str((kept or {}).get("newest") or "")
    return [
        Notice(
            key="hub_alerts",
            severity="warning",
            title=f"The hub has {count} alert{'s' if count != 1 else ''} nobody has seen",
            detail=newest or "Open the Hub's Alerts to see them.",
            to="/hub/alerts",
            count=count,
        )
    ]


def _hub_anchors(session: Session) -> list[Notice]:
    """The hub's log rewritten after it was anchored (H-41): standing until somebody looks."""
    from .hub_anchors import changed

    try:
        days = [anchor.day for anchor in changed(session)]
    except Exception:  # the table is new; a copy not yet migrated has none
        return []
    if not days:
        return []
    return [
        Notice(
            key=f"hub_anchor_changed:{days[0]}",
            severity="critical",
            title="The hub's log was changed after it was anchored",
            detail=f"The hub now says something else for {', '.join(days[:5])} than it said then. "
            "Check the hub's database and who could reach it.",
            to="/hub/log",
            count=len(days),
        )
    ]


# ----------------------------------------------------------------------- the backups


def _ago(delta: timedelta) -> str:
    """An age the way a person says it: minutes, then hours, then days."""
    minutes = int(delta.total_seconds() // 60)
    if minutes < 60:
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} hour{'' if hours == 1 else 's'}"
    return f"{hours // 24} days"


def _backups(session: Session, now: datetime) -> list[Notice]:
    """Is there a copy, is it recent, and is there room for the next one (**W1**).

    A backup that stopped arriving was an ageing date on a Settings panel and nothing else,
    so the day it was needed was the day it was found to be three weeks old. Every cause
    reads the same from here, because the question is asked of the folder and not of the
    task: the vault was locked, the disk was full, the second disk was unplugged, the task
    died, the switch was left off — in each, the newest file is old, or there is none.
    """
    from .. import jobs
    from . import app_settings, backup

    folder = backup.look()
    if not folder.reachable:
        return [
            Notice(
                key="backup_folder_unreachable",
                severity="critical",
                title="The backup folder is not there",
                detail=(
                    f"Backups are written to {folder.path}, and it cannot be read "
                    f"({folder.problem}). If it is on another disk, connect it. Nothing is "
                    "being backed up until it is back."
                ),
                to=BACKUP_SCREEN,
                count=1,
            )
        ]

    every = timedelta(seconds=float(app_settings.value("backup_interval_seconds")))
    late = every * BACKUPS_MISSED_BEFORE_NOTICE
    if not jobs.enabled("backup"):
        why = "Backups are switched off: Settings → Site Settings → Backup turns them back on."
    else:
        why = (
            "A backup is skipped while the app is locked, and fails when its disk is full. "
            "Run one now from Settings; if it fails, the task says why."
        )

    out: list[Notice] = []
    if folder.newest_at is None:
        born = session.scalar(
            select(func.min(AuditEvent.at)).where(AuditEvent.action == "vault.initialised")
        )
        # An installation made a minute ago is not late: its first backup follows the first
        # unlock by a tick. One whose making is not on the record is given no such grace.
        if born is None or now - born > late:
            out.append(
                Notice(
                    key="backup_missing",
                    severity="critical",
                    title="There is no backup",
                    detail=(
                        f"{folder.path} holds no backup, so a dead disk today would take "
                        f"every account and the whole sales ledger with it. {why}"
                    ),
                    to=BACKUP_SCREEN,
                    count=1,
                )
            )
        return out

    age = now - folder.newest_at
    if age > late:
        out.append(
            Notice(
                key="backup_stale",
                severity="warning",
                title="The newest backup is old",
                detail=(
                    f"The newest backup in {folder.path} was written {_ago(age)} ago, and "
                    f"one is due every {_ago(every).removeprefix('1 ')}. {why}"
                ),
                to=BACKUP_SCREEN,
                at=folder.newest_at,
                count=1,
            )
        )

    try:
        free = shutil.disk_usage(folder.path).free
    except OSError:  # pragma: no cover - the folder went away between two looks
        return out
    if free < BACKUP_SETS_OF_ROOM * folder.newest_set_bytes:
        out.append(
            Notice(
                key="backup_disk_low",
                severity="warning",
                title="The backup disk is nearly full",
                detail=(
                    f"The disk holding {folder.path} has {_megabytes(free)} free, and a "
                    f"backup takes {_megabytes(folder.newest_set_bytes)}. When there is no "
                    "room, a backup is skipped. Free some space, or keep fewer: Settings → "
                    "Site Settings → Backup."
                ),
                to=BACKUP_SCREEN,
                count=1,
            )
        )
    return out


def _megabytes(size: int) -> str:
    return f"{size / (1 << 20):.1f} MB"


# ------------------------------------------------------------------------- the news


def _money(cents: int | None) -> str:
    return f"${(cents or 0) / 100:.2f}"


def _folder(path: str) -> str:
    """The last part of a source path — the delivery's name, not the operator's disk."""
    return path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or path


def news(session: Session, now: datetime | None = None) -> list[Notice]:
    """What happened in the last two days, newest first (D65).

    Every item is read out of a table that already carries the time — a run's ``ended_at``, a
    sale's ``verified_at`` or ``rejected_at``, an import's ``finished_at``, the audit row a
    Telegram refusal wrote, a price alert's ``created_at`` — so this invents nothing and needs
    no table of its own. The key is the fact's own identity, so reading it once is reading
    it; a per-buyer item whose count grows comes back, which is what a growing thing wants.
    """
    now = now or utcnow()
    since = now - NEWS_WINDOW
    out: list[Notice] = []
    buyers = {row.id: row for row in session.scalars(select(Buyer))}

    # -- runs: what each one offered and actually booked ------------------------------
    runs = session.scalars(
        select(SellRun)
        .where(
            SellRun.dry_run.is_(False),
            SellRun.ended_at.is_not(None),
            SellRun.ended_at >= since,
        )
        .order_by(SellRun.ended_at.desc())
        .limit(NEWS_LIMIT)
    ).all()
    # The same count the board and the console print — a refused sale is not booked (§271).
    booked = booked_by_run(session, [run.id for run in runs])
    for run in runs:
        buyer = buyers.get(run.buyer_id)
        name = buyer.display_name if buyer else "a buyer"
        count, cents = booked.get(run.id, (0, 0))
        parts = [
            f"{run.offered} offered",
            f"{count} booked" + (f" ({_money(cents)})" if cents else ""),
        ]
        if run.failed:
            parts.append(f"{run.failed} failed")
        if run.unknown:
            parts.append(f"{run.unknown} unread")
        if run.duplicate:
            parts.append(f"{run.duplicate} duplicate")
        stop = {"manual": "stopped by hand", "error": "stopped on an error"}.get(
            run.stop_reason or ""
        )
        if stop:
            parts.append(stop)
        failed = run.state == RunState.FAILED
        out.append(
            Notice(
                key=f"run:{run.id}",
                severity="warning" if failed or run.failed else "info",
                title=f"Run #{run.id} to {name} {'failed' if failed else 'finished'}",
                detail=" · ".join(parts) + ".",
                to=f"/inventory?run={run.id}",
                at=run.ended_at,
                count=int(run.offered or 0),
                kind="event",
            )
        )

    # -- imports ------------------------------------------------------------------------
    for delivery in session.scalars(
        select(ImportRun)
        .where(ImportRun.finished_at.is_not(None), ImportRun.finished_at >= since)
        .order_by(ImportRun.finished_at.desc())
        .limit(NEWS_LIMIT)
    ):
        parts = [f"{delivery.imported} imported"]
        if delivery.duplicates_skipped:
            parts.append(f"{delivery.duplicates_skipped} already held")
        if delivery.quarantined:
            parts.append(f"{delivery.quarantined} could not become accounts")
        detail = (
            f"{_folder(delivery.source_path)}: {delivery.found_pairs} pair(s) — "
            + ", ".join(parts)
            + "."
        )
        if delivery.error:
            detail += f" Failed: {delivery.error[:120]}"
        out.append(
            Notice(
                key=f"import:{delivery.id}",
                severity="warning" if delivery.quarantined or delivery.error else "info",
                title=f"Import finished — {delivery.imported} taken in",
                detail=detail,
                to="/imports",
                at=delivery.finished_at,
                count=int(delivery.imported or 0),
                kind="event",
            )
        )

    # -- refusals and credits, one item per buyer ---------------------------------------
    refused: dict[int, list[Sale]] = {}
    for sale in session.scalars(
        select(Sale)
        .where(Sale.rejected_at.is_not(None), Sale.rejected_at >= since)
        # Newest first; two refusals in the same second read in the order they were booked.
        .order_by(Sale.rejected_at.desc(), Sale.id.asc())
    ):
        refused.setdefault(sale.buyer_id, []).append(sale)
    for buyer_id, sales in refused.items():
        buyer = buyers.get(buyer_id)
        name = buyer.display_name if buyer else "A buyer"
        phones = _unique(sale.account_phone for sale in sales)
        out.append(
            Notice(
                key=f"refused:{buyer.key if buyer else buyer_id}",
                severity="warning",
                title=f"{name} refused {len(sales)} account(s) after the hand-over",
                detail=f"{_named(phones)} — the sale is void and the account is set aside.",
                to="/sales",
                at=sales[0].rejected_at,
                count=len(sales),
                phones=phones,
                kind="event",
            )
        )

    credited: dict[int, list[Sale]] = {}
    for sale in session.scalars(
        select(Sale)
        .where(Sale.verified_at.is_not(None), Sale.verified_at >= since)
        .order_by(Sale.verified_at.desc(), Sale.id.asc())
    ):
        credited.setdefault(sale.buyer_id, []).append(sale)
    for buyer_id, sales in credited.items():
        buyer = buyers.get(buyer_id)
        name = buyer.display_name if buyer else "A buyer"
        # What was credited is the sale's net (**B19**): a credit that differed from its receipt
        # is a correction on the row, never written into `price_cents`.
        cents = sum(
            ledger.net_cents(session, sale) for sale in sales if sale.price_source != UNSTATED
        )
        unpriced = sum(1 for sale in sales if sale.price_source == UNSTATED)
        if cents:
            title = f"{name} credited {_money(cents)}"
            detail = f"{len(sales)} sale(s) verified" + (
                f", {unpriced} of them with no amount named." if unpriced else "."
            )
        else:
            title = f"{name} confirmed {len(sales)} sale(s)"
            detail = (
                "No amount named — this buyer confirms on a button; they read *Not stated* "
                "on the Sales page."
            )
        out.append(
            Notice(
                key=f"credited:{buyer.key if buyer else buyer_id}",
                severity="info",
                title=title,
                detail=detail,
                to="/sales",
                at=sales[0].verified_at,
                count=len(sales),
                kind="event",
            )
        )

    # -- numbers Telegram refused (D41, amended by D69) -----------------------------------
    gone = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.action == "account.rejected", AuditEvent.at >= since)
        .order_by(AuditEvent.at.desc(), AuditEvent.id.asc())
        .limit(200)
    ).all()
    if gone:
        phones = _unique(str(row.entity_id or "") for row in gone)
        reasons: dict[str, int] = {}
        for row in gone:
            reason = str((row.after or {}).get("reason") or "refused")
            reasons[reason] = reasons.get(reason, 0) + 1
        words = {"dead_session": "no authorisation", "banned_account": "banned"}
        said = ", ".join(
            f"{count} {words.get(reason, reason.replace('_', ' '))}"
            for reason, count in reasons.items()
        )
        out.append(
            Notice(
                key="left_inventory",
                severity="warning",
                title=f"{len(phones)} number(s) cannot be sold — Telegram refused them",
                detail=(
                    f"{_named(phones)}: {said}. Each is set aside under its fate with Telegram's "
                    "own words on the row, and its pair is still in the vault."
                ),
                # Where the numbers are, which since **D69** is the Inventory page rather than
                # the Imports one: a refusal no longer deletes the row, so there is a row to
                # open, read and re-verify if the number is ever registered again.
                to="/inventory?disposition=dead",
                at=gone[0].at,
                count=len(phones),
                phones=phones,
                kind="event",
            )
        )

    # -- price cuts, weighed by whether we hold stock there ---------------------------------
    from ..domain.phones import country_name

    stock: dict[str, int] = {
        str(iso): int(count)
        for iso, count in session.execute(
            select(Account.country_iso, func.count(Account.id))
            .where(Account.deleted_at.is_(None), Account.availability == Availability.SELLABLE)
            .group_by(Account.country_iso)
        ).all()
        if iso
    }
    for alert in session.scalars(
        select(PriceAlert)
        .where(PriceAlert.code == "price_drop", PriceAlert.created_at >= since)
        .order_by(PriceAlert.created_at.desc(), PriceAlert.id.desc())
        .limit(NEWS_LIMIT)
    ):
        buyer = buyers.get(alert.buyer_id)
        iso = (alert.country_iso or "").lower()
        held = stock.get(iso, 0)
        out.append(
            Notice(
                key=f"price_drop:{alert.id}",
                severity="warning" if held else "info",
                title=(
                    f"{buyer.display_name if buyer else 'A buyer'} cut "
                    f"{country_name(iso) or iso.upper()} {_money(alert.from_cents)} → "
                    f"{_money(alert.to_cents)}"
                ),
                detail=f"{held} sellable there." if held else "No stock there.",
                to="/prices",
                at=alert.created_at,
                count=1,
                kind="event",
                alert_ids=[alert.id],
            )
        )

    # -- receipts under the list the number went at (**D141**) ---------------------------
    from .pricing import RECEIPT_BELOW_LIST

    for alert in session.scalars(
        select(PriceAlert)
        .where(PriceAlert.code == RECEIPT_BELOW_LIST, PriceAlert.created_at >= since)
        .order_by(PriceAlert.created_at.desc(), PriceAlert.id.desc())
        .limit(NEWS_LIMIT)
    ):
        buyer = buyers.get(alert.buyer_id)
        iso = (alert.country_iso or "").lower()
        out.append(
            Notice(
                key=f"receipt_below_list:{alert.id}",
                severity="warning",
                title=(
                    f"{buyer.display_name if buyer else 'A buyer'} receipted "
                    f"{country_name(iso) or iso.upper()} at {_money(alert.to_cents)}, listed "
                    f"{_money(alert.from_cents)}"
                ),
                detail=alert.detail,
                to="/sales",
                at=alert.created_at,
                count=1,
                kind="event",
                alert_ids=[alert.id],
            )
        )

    out.extend(_ai_brief_news(session, since))

    out.sort(key=lambda n: n.at or since, reverse=True)
    return out[:NEWS_LIMIT]


def _ai_brief_news(session: Session, since: datetime) -> list[Notice]:
    """The day's brief, when the schedule wrote it (D221): its first line, and the dashboard."""
    from .ai.store import brief

    kept = brief(session)
    if not kept or kept.get("made_by") != "schedule" or not kept.get("text"):
        return []
    try:
        made = datetime.fromisoformat(str(kept["made_at"]))
    except (KeyError, ValueError):
        return []
    if made.tzinfo is None and since.tzinfo is not None:
        made = made.replace(tzinfo=since.tzinfo)
    if made < since:
        return []
    lines = (line.strip(" -*\u2022") for line in str(kept["text"]).splitlines())
    first = next((line for line in lines if line), "")
    return [
        Notice(
            key=f"ai_brief:{kept.get('day')}",
            severity="info",
            title="Today's brief is ready",
            detail=first[:200],
            to="/dashboard",
            at=made,
            count=1,
            kind="event",
        )
    ]
