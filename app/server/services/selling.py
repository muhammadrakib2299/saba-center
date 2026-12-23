"""The selling engine.

P2 builds the whole conversation and stops at the door. `settle()` — the only thing that
can sign an account out — lands in P3 and is refused here.

Shape of one offer, and every step of it is journaled:

    pre-flight (free)  →  dialogue (the buyer's own script)  →  classify  →  record
                                                                            ↓
                                                              settlement, P3 only

Rules enforced in this module:

* **B14** — pre-flight before any message. A failed pre-flight costs nothing; a failed
  offer costs an OTP and a ledger row.
* **B6** — one number, one offer, per buyer, unless the operator explicitly re-offers.
* **B9** — an unrecognised reply changes nothing and goes to the review queue.
* **B25** — the dialogue interpreter has no verb that signs an account out.
* **B13** — every message goes to the buyer's *pinned peer*, never to a handle.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.buyer_messages import BuyerEvent, EventKind, parse_event
from ..domain.classifier import Classification, Marker, classify, rules_version
from ..domain.errors import ConflictError
from ..domain.phones import mask
from ..domain.states import (
    DESTRUCTIVE_VERDICTS,
    TERMINAL_OFFER_STATES,
    AccountDisposition,
    Availability,
    OfferStage,
    OfferState,
    RunState,
    Transport,
    Verdict,
)
from ..infra.db import in_parts, session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    Account,
    Buyer,
    BuyerCountryPrice,
    BuyerMarker,
    CountryCapacity,
    Offer,
    Proxy,
    Sale,
    SaleAdjustment,
    SellRun,
    Transcript,
)
from ..infra.telegram import PinnedPeer, SessionTooYoung, account_frozen, get_gateway
from . import app_settings, audit, ledger, verification
from .inventory import get_account

log = get_logger("selling")


def _e164(phone: str) -> str:
    """The number as a buyer must be given it: ``+`` and the digits.

    The database stores digits without the ``+`` — that is the account's identity (**B1**) —
    and every buyer wants E.164 on the wire. One place converts, so a number can never reach
    a bot in the storage form again.
    """
    return f"+{phone.lstrip('+')}"


def _was_submitted(transcript: list[dict], phone: str) -> bool:
    """Did this number actually reach the buyer?

    Matched on the digits appearing in something we sent, not on equality with the stored
    identity: the wire form carries a ``+`` and a dialogue may wrap the number in words. The
    answer decides whether a failed offer is safe to return to `sellable` or has to be held,
    so it must not be fooled by formatting.
    """
    digits = phone.lstrip("+")
    for entry in transcript or []:
        if entry.get("direction") != "out":
            continue
        text = str(entry.get("text") or "")
        if digits in "".join(ch for ch in text if ch.isdigit()):
            return True
    return False


#: Verdicts that leave the account exactly where it was.
NON_DESTRUCTIVE = frozenset(
    {
        Verdict.FAILED,
        Verdict.REJECTED,
        Verdict.UNKNOWN,
        Verdict.BLOCKED,
        Verdict.COUNTRY_FULL,
        Verdict.REHEARSED,
    }
)

#: The buyer's own word that it is **not** keeping the number. Every other ending, once the
#: login code has gone over, leaves the account somewhere only the buyer knows — see
#: :func:`_hold_an_unconfirmed_handover`. The same five verdicts `owed_sign_out` refuses on.
BUYER_DID_NOT_TAKE_IT = frozenset(
    {
        Verdict.REJECTED,
        Verdict.DUPLICATE,
        Verdict.COUNTRY_FULL,
        Verdict.NEEDS_2FA,
        Verdict.FAILED,
    }
)

#: On the offer when the login code went to the buyer and nothing that followed settled it.
HANDOVER_UNCONFIRMED = "handover.unconfirmed"

#: The run's stop reason after two such hand-overs in a row (**D135**), and its own words.
HANDOVERS_UNCONFIRMED = "handovers_unconfirmed"
STOPPED_ON_UNCONFIRMED_HANDOVERS = (
    "two numbers in a row were handed over with no receipt from the buyer; stopped so no "
    "more are handed over unconfirmed"
)


@dataclass
class OfferOutcome:
    phone: str
    verdict: Verdict
    price_cents: int | None = None
    quoted_price_cents: int | None = None
    verification_seconds: int | None = None
    """How long the buyer said it would take to verify this number — off its own receipt
    where it names one, otherwise the buyer's standing window.

    `run_offers` reads it to decide whether a `sold` reply has a deadline behind it, and read
    it before this field existed: `result.verification_seconds` on an `OfferOutcome` is an
    `AttributeError`, raised the moment `result.price_cents` was positive — which is exactly
    and only the `sold` case the check was written for. The run died there, before
    `settle()`, so the account stayed signed in and every number after it in the batch went
    unoffered."""
    detail: str = ""
    offer_id: int | None = None
    transcript: list[dict] = field(default_factory=list)
    sign_out_required: bool = False
    handover_ack: bool = False
    """The buyer acknowledged this number back to us, so the sign-out is owed whatever the
    verdict says. What makes a run settle without a `sold` classification."""
    spent_with_this_buyer: bool = False
    """A `duplicate` at a buyer whose door is shut on duplicates (**B8**), with no
    acknowledgement behind it — settlement's own words for it are *"the number is spent for
    this buyer, but the account is untouched"*. There is nothing to take through the door and
    nothing for a person to decide, so the offer is finished rather than parked."""
    error: bool = False
    """The offer ended on an exception rather than a verdict — the account's exit would not
    connect, the seller's client threw mid-script. Recorded on the offer, never raised out of
    the run: one account's failure is one account's failure, and a run that dies on it leaves
    every account behind it unoffered and a `running` row nobody can act on."""
    account_fault: bool = False
    """The error was **this number's**, not the machine's — its exit would not carry a sign-in,
    its session is no longer registered, its other devices would not go.

    The distinction is the whole of **D82**. `error` alone cannot carry it: two in a row stops
    the run (**D70**), on the reasoning that *"one account's exit can be down; two in a row is
    the seller's connection or the buyer"*. That reasoning is sound for the machine and wrong
    for the stock — this installation holds **1,064 dead accounts**, so two bad numbers next to
    each other in a batch is the ordinary case, not a signal, and a run over 500 would stop on
    the first pair it met with 498 numbers left unoffered."""
    buyer_unavailable: bool = False
    """The buyer said **it** was not taking anything — a bot under maintenance, or a mini-app
    refusing the seller (not a member of its channel, no permission to add accounts,
    throttled). Not this account's fault and not the next one's, so the run stops on the
    first one rather than walking the selection into the same answer (**D70**)."""
    code_sent: bool = False
    """The login code went to the buyer: the number was handed over, and the buyer can be
    signed in to it. What **D135** counts over — an offer that handed nothing over says
    nothing about whether the buyer is answering hand-overs."""
    unconfirmed: bool = False
    """The code went, no receipt naming this number came, and nothing else settled it: the
    number is held for a person (**D98**, `handover.unconfirmed`). Two in a row stop the run
    (**D135**)."""
    settlement_refused: str | None = None
    """The door's own code when it refused this account *after* the hand-over — `logout_failed`,
    `archive_mismatch`, `account_in_use`. One refusal is this number's story and the run goes
    on. The same refusal twice running is the vault, the exit or the machine, and every
    further number handed over is another live account in the buyer's hands, unpaid — so the
    loop counts these the way it counts errors (2026-11-01 review, §5.9)."""


#: How many numbers in a row may fail to dial before the run calls it the machine.
#:
#: An account fault is skipped rather than fatal (**D82**) — but every number failing is also
#: what a dead proxy pool or a locked vault looks like from inside the loop, and walking 500
#: numbers into that writes 500 aborted offers instead of one stop. Set far above what bad
#: stock produces: the worst real batch on this installation ran 8 dead numbers in a row.
CONSECUTIVE_ACCOUNT_FAULTS = 20


@dataclass
class RunOutcome:
    run_id: int
    buyer_key: str
    dry_run: bool
    offers: list[OfferOutcome] = field(default_factory=list)
    stop_reason: str = "completed"

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for offer in self.offers:
            out[offer.verdict.value] = out.get(offer.verdict.value, 0) + 1
        return out

    @property
    def earned_cents(self) -> int:
        return sum(o.price_cents or 0 for o in self.offers if o.verdict is Verdict.SOLD)


# --------------------------------------------------------------------- markers


def live_markers(session: Session, buyer: Buyer) -> list[Marker]:
    rows = session.scalars(
        select(BuyerMarker).where(
            BuyerMarker.buyer_id == buyer.id,
            BuyerMarker.retired_at.is_(None),
            BuyerMarker.enabled.is_(True),
        )
    ).all()
    return [
        Marker(id=r.id, kind=r.kind, pattern=r.pattern, is_regex=r.is_regex, enabled=r.enabled)
        for r in rows
    ]


def seed_markers(session: Session, buyer: Buyer) -> int:
    """Install the markers derived from that buyer's captured wording.

    A starting point the operator edits — never a hardcoded classifier.
    """
    from ..domain.classifier import DEFAULT_MARKERS

    if live_markers(session, buyer):
        return 0
    added = 0
    for spec in DEFAULT_MARKERS.get(buyer.key, []):
        session.add(
            BuyerMarker(
                buyer_id=buyer.id,
                kind=spec["kind"],
                pattern=spec["pattern"],
                is_regex=bool(spec.get("is_regex")),
                source="captured",
                created_by="system",
            )
        )
        added += 1
    session.flush()
    if added:
        buyer.rules_version = rules_version(live_markers(session, buyer), buyer.dialogue)
    return added


# ------------------------------------------------------------------ pre-flight


#: The second half of a *sold before* skip's sentence (**D140**), after the buyer and the date.
HELD_BACK = "a number already sold is not offered again"


def listed_price(session: Session, buyer_id: int, country_iso: str | None) -> int | None:
    """What this buyer lists for the country now — the figure the Sell preview's *Worth* is
    made of — or ``None`` when it lists none (**D141**).

    A delisted country is no price, as everywhere that routes. Recorded on the offer at
    pre-flight, because TG GET and TG-LioN quote only on the receipt, after the login code has
    gone, and any positive receipt is accepted: without it the price the operator was shown
    is stored nowhere, and a receipt far below it is a sale like any other.
    """
    if not country_iso:
        return None
    row = session.get(BuyerCountryPrice, (buyer_id, country_iso))
    if row is None or row.delisted_at is not None or row.price_cents <= 0:
        return None
    return row.price_cents


def spent_on_the_buyer() -> tuple:
    """**B6**'s question about one offer: did the buyer *see* this number?

    The run's own answer, and since the money audit of 2026-11-18 the only one: a real offer
    (a dry run sends nothing the buyer remembers), that reached a verdict of the buyer's (a
    *full* country reopens, and a run the operator stopped never asked), and that was not
    stopped before contact — a pre-flight stop writes an ``aborted`` row with nothing sent.
    ``readiness`` and ``outcomes`` asked a looser question (every row, aborted ones too), so a
    number stopped once at pre-flight read *every buyer has seen it* there for good while the
    run would still offer it.
    """
    return (
        Offer.dry_run.is_(False),
        Offer.verdict.notin_([Verdict.COUNTRY_FULL, Verdict.STOPPED]),
        Offer.state != OfferState.ABORTED,
    )


def buyers_that_saw(session: Session, phones: list[str]) -> dict[str, set[int]]:
    """Which buyers have already been offered each of these numbers (**B6**), one query.

    By the **number**, as the pre-flight asks — never by the account row. A sale rebuilt from a
    buyer's own chat names the number and, for a number this machine did not hold at the time,
    no account at all; asked by ``account_id`` it was missed, and the *Ready* column went on
    naming the buyer that already had the number as its best.
    """
    out: dict[str, set[int]] = {}
    # In parts: one list of every number in a large inventory is more names than the database
    # takes in a statement (`db.IN_LIST`, D264).
    for part in in_parts(phones):
        for phone, buyer_id in session.execute(
            select(Offer.account_phone, Offer.buyer_id).where(
                Offer.account_phone.in_(part), *spent_on_the_buyer()
            )
        ).all():
            out.setdefault(phone, set()).add(buyer_id)
    return out


def seen_by_a_buyer(phone):
    """:func:`buyers_that_saw` as a condition on a column of numbers: *some buyer saw this one*.

    For a count over a whole inventory, where the numbers cannot be listed in the statement
    (**D264**): ``WHERE seen_by_a_buyer(Account.phone)`` asks the offers table by its own index
    for each row instead. The same rule, from the same place (:func:`spent_on_the_buyer`).
    """
    return exists().where(Offer.account_phone == phone, *spent_on_the_buyer())


@dataclass(frozen=True, slots=True)
class PreflightResult:
    ok: bool
    verdict: Verdict | None = None
    detail: str = ""
    park_until: datetime | None = None
    """Set when the stop is *another device is signed in and Telegram will not let this
    session sign it out before this date* (**D57**). The offer parks the account as Waiting
    until then instead of leaving it sellable-and-refusable."""


@dataclass(frozen=True, slots=True)
class Stop:
    """Why a number will not be offered to this buyer now — the one answer the Sell preview and
    the run's pre-flight both give (**D143**, the owner, 2026-11-18).

    ``kind`` is the stable word a screen branches on (`SkipReason.kind`), ``text`` the sentence
    both say — the preview beside the number, the run on the aborted offer — and ``verdict``
    what the pre-flight records. ``park_until`` is **D57**'s date.
    """

    kind: str
    text: str
    verdict: Verdict
    park_until: datetime | None = None


@dataclass
class Known:
    """What the one check reads about a selection, asked once for all of it (:func:`known_for`).

    The preview asks about up to a thousand numbers and the pre-flight about one. One shape for
    both, so :func:`stop_for` reads nothing itself and the two cannot ask different questions.
    """

    now: datetime
    stale_days: int
    paid: dict[str, Sale]
    """This buyer's paid sale, by number (`ledger.paid_sale`'s question)."""
    elsewhere: dict[str, ledger.SoldBefore]
    """Another buyer's sale it has not refused, by number (**D140**)."""
    offered: set[str]
    """Numbers this buyer has seen (**B6**) — empty on the deliberate re-offer."""
    rehearsing: set[str]
    """Numbers with a rehearsal of this buyer still open — asked of a dry run only."""
    shut: dict[str, CountryCapacity]
    prices: dict[str, BuyerCountryPrice]
    dead_exits: set[int]
    clearing: bool
    """*Clear an account as it joins Active Stock* is on (§261)."""
    clears: dict[str, str]
    offered_elsewhere: dict[str, Any] = field(default_factory=dict)
    """Another team computer already offered or got duplicate from this buyer (todo §29)."""
    sold_elsewhere: dict[str, Any] = field(default_factory=dict)
    """Another team computer already sold this number to another buyer (todo §29 / D140)."""


def known_for(
    session: Session,
    buyer: Buyer,
    accounts: list[Account],
    *,
    dry_run: bool,
    retry_tried: bool,
) -> Known:
    """Everything :func:`stop_for` needs about these accounts and this buyer, in a few queries."""
    from . import hub_offers, scrubbing

    phones = [account.phone for account in accounts]
    isos = sorted({account.country_iso for account in accounts if account.country_iso})
    proxy_ids = sorted({account.proxy_id for account in accounts if account.proxy_id is not None})
    now = utcnow()
    paid: dict[str, Sale] = {}
    rehearsing: set[str] = set()
    if phones:
        paid = {
            sale.account_phone: sale
            for sale in session.scalars(
                select(Sale).where(
                    Sale.buyer_id == buyer.id,
                    Sale.account_phone.in_(phones),
                    Sale.verified_at.is_not(None),
                )
            )
        }
        if dry_run and not retry_tried:
            rehearsing = set(
                session.scalars(
                    select(Offer.account_phone).where(
                        Offer.account_phone.in_(phones),
                        Offer.buyer_id == buyer.id,
                        Offer.dry_run.is_(True),
                        Offer.state.notin_(list(TERMINAL_OFFER_STATES)),
                        Offer.verdict.is_(None),
                    )
                )
            )
    clearing = scrubbing.automatic()
    return Known(
        now=now,
        stale_days=int(app_settings.value("verification_stale_days")),
        paid=paid,
        elsewhere=ledger.sold_before(session, phones, besides_buyer=buyer.id, receipts=False),
        offered=(
            set()
            if retry_tried
            else {
                phone
                for phone, seen in buyers_that_saw(session, phones).items()
                if buyer.id in seen
            }
        ),
        rehearsing=rehearsing,
        shut={
            row.country_iso: row
            for row in session.scalars(
                select(CountryCapacity).where(
                    CountryCapacity.buyer_id == buyer.id, CountryCapacity.country_iso.in_(isos)
                )
            )
            if row.shut(now)
        }
        if isos
        else {},
        prices={
            row.country_iso: row
            for row in session.scalars(
                select(BuyerCountryPrice).where(
                    BuyerCountryPrice.buyer_id == buyer.id, BuyerCountryPrice.country_iso.in_(isos)
                )
            )
        }
        if isos
        else {},
        dead_exits=set(
            session.scalars(select(Proxy.id).where(Proxy.id.in_(proxy_ids), Proxy.health == "dead"))
        )
        if proxy_ids
        else set(),
        clearing=clearing,
        clears=scrubbing.open_clears_for(session, accounts) if clearing else {},
        offered_elsewhere=hub_offers.marks_for_buyer(session, buyer.peer_id, phones),
        sold_elsewhere=hub_offers.sold_elsewhere_for(session, phones, besides_peer=buyer.peer_id),
    )


#: The kinds of the **stable** tier of :func:`stop_for` (the review of the merge of the
#: sell-workflow fixes, 2026-11-18, finding 1): what the number *is* and what this buyer has had
#: of it — still in inventory, still in stock, not sold to this buyer and paid, not already
#: offered to it. They move when something is done to the number (a sale, a hold, an offer,
#: a person's hand), which is the change **B15**'s fingerprint exists to catch: what a queued
#: run's confirmed numbers are held against at its start. Every other kind is the **pre-flight**
#: tier — a verification gone stale, Telegram's wait, an exit, a clear, a shared device's date,
#: a country's capacity, another buyer's sale read from a record — which comes and goes by itself
#: and is the number's turn to skip, never the whole run's to refuse.
STABLE_KINDS = frozenset({"unknown_phone", "not_sellable", "already_sold", "already_offered"})


def stop_for(
    account: Account,
    buyer: Buyer,
    known: Known,
    *,
    dry_run: bool,
    retry_tried: bool,
    stable_only: bool = False,
) -> Stop | None:
    """Everything that can be checked without spending a message (**B14**) — one check, asked by
    the Sell preview of the whole selection and by the run's pre-flight of each number as it
    comes up (**D143**). ``None``: this number goes.

    The preview used to ask a few of these and the pre-flight all of them, so the dialog's
    count, its *Worth* and the confirmation the operator gave covered numbers the run then
    stopped for free — never verified, verified too long ago, no exit, an exit that never
    reached Telegram, the buyer's prefix rule, a clear still owed — each one an aborted offer
    on the console. In the pre-flight's order, which is the order worth fixing them in.

    **Two tiers** (the merge review, 2026-11-18, finding 1). ``stable_only`` asks the stable
    tier alone (:data:`STABLE_KINDS`) — what a queued run's confirmed numbers are held against
    when it starts. Asked of every question, a queued run was refused whole for a verification
    that went stale or a wait that ran out while it waited for a free account, with the
    confirmation spent at the click; those are each number's turn to skip.
    """
    skip = Verdict.SKIPPED_ALREADY_TRIED
    phone = account.phone
    if account.availability is Availability.SOLD:
        return Stop("not_sellable", "already sold", skip)
    if account.availability not in (Availability.SELLABLE, Availability.UNVERIFIED):
        return Stop("not_sellable", f"is {account.availability.value}", skip)

    # A cloud password nobody here holds is a stop for *every* buyer, not only one flagged
    # `requires_2fa_password`. That flag was never seeded — **0** for all four buyers on the
    # operator's laptop — so this check had never fired once, and five offers were spent
    # learning from TG GET what the row already said. Every buyer on record has asked for
    # the password (TG GET refused for two-step 14 times, TG-Lion asked 4), and a pre-flight
    # stop costs nothing where a refusal costs the offer (**B14**). Since **D84** such a row
    # is `locked_2fa` and never reaches this line; this is the belt to that brace.
    if account.cloud_password_gap and not stable_only:
        return Stop(
            "twofa_gap",
            "a cloud password nobody here holds — it goes to 2FA Waiting on its own",
            Verdict.NEEDS_2FA,
        )
    if (
        account.twofa_present
        and account.twofa_password_enc is not None
        and not account.twofa_wall
        and not stable_only
    ):
        return Stop(
            "twofa_held",
            "a cloud password is still set (held here) — wait for it to be removed before offering",
            Verdict.NEEDS_2FA,
        )

    # A buyer with no script cannot be sold to by a run, and saying so here is the difference
    # between a free refusal and a burnt account.
    #
    # `run()` walks `buyer.dialogue or []`, so an empty script is not an error anywhere: the
    # interpreter iterates zero steps, returns "", and the classifier is handed nothing to
    # classify. What the offer row records is a real attempt — and **B6** blocks a second offer
    # of the same number to the same buyer for ever after, so each account would spend its one
    # chance at this buyer on a conversation that never happened.
    #
    # A **mini-app** buyer is exempt: it has no chat script by design, and its sell flow is
    # driven over its own HTTP backend (`miniapp_selling.run_exchange`). Requiring a dialogue
    # here is how NewOne Receiver — `live_runs_enabled`, transport `mini_app`, dialogue null —
    # could never even rehearse. Its real gates are `live_runs_enabled` and
    # `supports_automated_settlement`, the same two every buyer answers to (**D53**).
    if not (buyer.dialogue or []) and buyer.transport is not Transport.MINI_APP and not stable_only:
        return Stop(
            "no_script",
            f"{buyer.display_name} has no selling script, so a run has nothing to send. "
            "Sell to this buyer by hand from Inventory.",
            Verdict.FAILED,
        )

    # One number, one sale, per buyer. A credit is the end of a pair's story: the buyer has the
    # number and has paid for it, so nothing about it goes to that buyer again — not even on the
    # deliberate re-offer, which skips **B6**'s offer check below on purpose and so has to be
    # asked this in its own right. Otherwise the number goes over, the buyer acknowledges it, and
    # the door holds a second sale for one pair that it can neither write nor sign out on
    # (`ledger`). Every other buyer may still have it.
    if (paid := known.paid.get(phone)) is not None:
        return Stop(
            "already_sold",
            f"already sold to {buyer.display_name} and paid for "
            f"({paid.verified_at:%d %b %Y}) — one number, one sale, per buyer",
            skip,
        )
    # **D140** — and not to anybody else while another buyer has it: a sale that buyer has not
    # refused. The question above was only ever asked of *this* buyer, so a number buyer A had
    # paid for went to buyer B as fresh stock. The pre-flight asks it again at the number's
    # turn, because a sale can be booked in between (the record pass, every five minutes) — and
    # so it is the pre-flight tier: a sale read from another buyer's chat while a run waits in
    # the queue is that number's to skip, not the run's to be refused for.
    if (held := known.elsewhere.get(phone)) is not None and not stable_only:
        return Stop("sold_before", f"{held.words} — {HELD_BACK}", skip)
    # Todo §29: another team computer already sold this number to another buyer.
    if (sold_other := known.sold_elsewhere.get(phone)) is not None and not stable_only:
        return Stop(
            "sold_elsewhere",
            f"already sold to {sold_other.buyer_name} from another computer "
            f"({sold_other.at:%d %b}) — {HELD_BACK}",
            skip,
        )

    # **B6** — one number, one offer. But a *dry run* is not an offer: nothing was sent that
    # the buyer will remember, nothing was spent, and no account changed hands. Counting one
    # made the ritual every document prescribes impossible — dry-run three accounts, read the
    # transcripts, then run those same three live and every one comes back
    # `skipped_already_tried`. Only a real offer blocks (`spent_on_the_buyer`: not a pre-flight
    # stop, which sends nothing), and `retry_tried` is the deliberate re-offer B6 has always
    # reserved to the operator.
    if phone in known.offered:
        return Stop("already_offered", f"already offered to {buyer.display_name}", skip)
    # Todo §29: another team computer already offered this number to this buyer (or heard
    # *Number already exists*). Pre-flight tier so a queued run skips the number free rather
    # than failing whole. A confirmed duplicate/sold is never overridden; a bare offer may be
    # retried with `retry_tried`.
    if (
        (other := known.offered_elsewhere.get(phone)) is not None
        and not stable_only
        and not (retry_tried and other.outcome == "offered")
    ):
        verb = "sold to" if other.outcome == "sold" else "sent to"
        return Stop(
            "offered_elsewhere",
            f"already {verb} {buyer.display_name} from another computer ({other.at:%d %b})",
            skip,
        )
    if stable_only:
        return None
    # A dry run still refuses to repeat *itself* while one is in flight, so a double-click
    # cannot start two conversations about one account.
    if phone in known.rehearsing:
        return Stop("rehearsing", "a dry run for this account is still open", skip)

    iso = account.country_iso
    if iso and (row := known.shut.get(iso)) is not None:
        # The same verdict either way — `country_full` is not "spent" (**B6**) — and the
        # operator's own close says so in the operator's own words (§242).
        if row.operator_closed:
            return Stop(
                "country_closed",
                f"you closed {iso.upper()} for {buyer.display_name}",
                Verdict.COUNTRY_FULL,
            )
        return Stop(
            "country_full", f"{buyer.display_name} is full for {iso.upper()}", Verdict.COUNTRY_FULL
        )

    # The buyer's own dialling rule for the country, when it publishes one. It is **not
    # always the dial code** — NewOne lists Kazakhstan under `+7` and accepts only `+77`,
    # and four countries differ (BM, DO, KZ, VG) — so a number matched to a price on the
    # country alone can be one this buyer refuses. For a mini-app buyer that refusal is
    # not a free *no*: their own sell screen says rejected accounts are deleted right
    # away. Checking here costs a query and can only refuse what the buyer would refuse.
    #
    # Both sides are put in E.164 before they are compared. Every rule read so far
    # arrives with its ``+`` (``+93``, ``+77``), but a buyer that sends bare digits would
    # otherwise match nothing and refuse the whole country — a false stop is a country
    # that quietly stops selling, which is worse than the fault this guards against.
    if iso and (price := known.prices.get(iso)) is not None:
        raw_prefix = (price.required_prefix or "").strip()
        prefix = _e164(raw_prefix) if raw_prefix else ""
        if prefix and not _e164(phone).startswith(prefix):
            return Stop(
                "prefix",
                f"{buyer.display_name} takes only {prefix} numbers for {iso.upper()}, and this "
                "one is not one",
                Verdict.FAILED,
            )

    if account.last_verified_at is None:
        return Stop("never_verified", "never verified — prove it signs in first", Verdict.FAILED)
    if account.last_verified_at < known.now - timedelta(days=known.stale_days):
        return Stop("stale", f"last verified over {known.stale_days} days ago", Verdict.FAILED)

    # §261 — with *Clear an account as it joins Active Stock* on, nothing goes to a buyer before
    # its clear has run. A stop here is free (an aborted row, which **B6** does not count), and
    # the words are the ones the *Ready* column shows. Rehearsals too: a dry run that sends a
    # number the live run would hold back rehearses a different run.
    if known.clearing:
        from . import scrubbing

        if (waiting := scrubbing.clear_blocker(account, known.clears.get(phone))) is not None:
            return Stop("awaiting_clear", waiting, Verdict.FAILED)

    # D57 — a buyer that requires sole possession will not pay for an account another device
    # is signed in to. With the policy on, the run signs those devices out right before the
    # hand-over (`_offer_one`); this is only a stop when that cannot happen. A rehearsal hands
    # nothing over, so it is not stopped for it.
    if not dry_run and buyer.requires_sign_out and (account.other_sessions or 0) > 0:
        from . import possession

        if not possession.policy_on() and not possession.shared_allowed():
            return Stop(
                "shared",
                f"{account.other_sessions} other device(s) signed in — this buyer refuses a "
                "shared account; sign them out first",
                Verdict.FAILED,
            )
        until = possession.shared_until(account, buyer, now=known.now)
        if until is not None:
            return Stop(
                "shared",
                "another device is signed in and this session can only sign it out from "
                f"{until:%d %b %H:%M} UTC — parked as Waiting until then",
                Verdict.FAILED,
                park_until=until,
            )

    # Telegram's own wait on this number (review T3), asked before the exit because it is
    # what the exit would otherwise be blamed for: a verify that met the wait leaves
    # `verify_result` at *unreachable*, and the last line of this function would say *fix the
    # exit first* about an exit that had just carried Telegram's answer. A stop here is free.
    if account.flood_wait_left(known.now) > 0:
        return Stop("flood_wait", verification.flood_wait_sentence(account), Verdict.FAILED)

    # The exit, before a single byte. A live offer opens the account's own connection through
    # its exit to read the login code, and an exit the last probe found dead — or a dial that
    # never reached Telegram — used to be discovered *there*, as an exception that took the
    # whole run down with it. Inventory already names this blocker ("exit not working"); the
    # run now says the same thing about the same account and moves on to the next one.
    if account.proxy_id is None:
        return Stop(
            "no_exit", "no exit configured — it would dial from your own IP", Verdict.FAILED
        )
    if account.proxy_id in known.dead_exits:
        return Stop(
            "dead_exit", "exit not working — give it a fresh exit, then re-verify", Verdict.FAILED
        )
    if (account.verify_result or "") == "unreachable":
        if account.flood_until is not None:
            # The wait has run out and nothing has asked Telegram since. Not the exit's.
            return Stop(
                "unreachable",
                "the last dial met a wait Telegram asked for, which is over now — it is "
                "verified again on its own within the hour",
                Verdict.FAILED,
            )
        return Stop(
            "unreachable",
            "the last dial never reached Telegram — fix the exit first",
            Verdict.FAILED,
        )
    return None


def preflight(
    session: Session,
    account: Account,
    buyer: Buyer,
    *,
    dry_run: bool = True,
    retry_tried: bool = False,
) -> PreflightResult:
    """The run's last free look at one number as its turn comes (**B14**): :func:`stop_for`,
    the preview's own check, asked again of this one account now (**D143**)."""
    known = known_for(session, buyer, [account], dry_run=dry_run, retry_tried=retry_tried)
    stop = stop_for(account, buyer, known, dry_run=dry_run, retry_tried=retry_tried)
    if stop is None:
        return PreflightResult(True)
    return PreflightResult(False, stop.verdict, stop.text, park_until=stop.park_until)


def hold_for_the_offer(session: Session, account: Account, owner: str) -> PreflightResult:
    """Take this account's lease for the length of its turn, or name who already has it.

    Pre-flight's last question, and the only one that *writes* — everything above only reads.

    A live offer opens the account's **own** Telethon client to read the login code, and one
    ``.session`` file will not carry two clients: SQLite answers the second one *"database is
    locked"*, and the same race can leave the file corrupt, which loses the account outright
    (**B23**, **I6** — `verification.verify_lease_seconds` was written around this very rule).
    Every other dialler in the app takes this lease before it connects. A run never did.

    Nothing else was covering it either. The worker's guard (`worker.claim_one`) skips a task
    whose account is leased, but it can only see tasks that *name* an account — and a
    ``sell_run`` names none, because a run is a batch. So on 2026-09-10 a run picked up a
    number the operator had just released from a hand sale while that sale's
    ``read_login_code`` was still listening on it, and the offer died before its first
    message with *"could not connect through its exit"* — blaming the exit for a lock it had
    nothing to do with.

    A stop here is an aborted row like any other pre-flight stop: nothing was sent, **B6**
    does not count it, and the number is sellable again the moment the other job lets go.
    """
    from . import safety
    from .verification import _acquire_lease

    # The same span the safety door opens for one account's turn, plus the sign-out it
    # renews for — an offer and the settlement that follows it are one hold, not two. Expiry
    # is only the backstop for a process that dies mid-offer.
    seconds = int(safety.RUN_ACCOUNT_SECONDS + safety.OPERATION_SECONDS)
    if _acquire_lease(session, account, owner, seconds=seconds):
        return PreflightResult(True)
    return PreflightResult(
        False,
        Verdict.SKIPPED_ALREADY_TRIED,
        f"in use by {account.lease_owner} right now — nothing was sent, and the number is "
        "still sellable; offer it again once that has finished",
    )


@dataclass(frozen=True, slots=True)
class SkipReason:
    """Why an account the operator ticked will not be offered.

    Two halves, because two readers need different things. ``text`` is the sentence the
    preview shows, which names the buyer and the country and is therefore no good to a
    machine; ``kind`` is the stable word a screen can *branch* on. The re-offer control is
    what made the second half necessary: the modal has always listed the numbers it would
    skip, and could not tell which of them a `retry_tried` would recover, because the only
    thing it knew about each was a sentence with the buyer's display name inside it.
    """

    kind: str
    """``unknown_phone`` · ``not_sellable`` · ``twofa_gap`` · ``no_script`` · ``already_sold`` ·
    ``sold_before`` · ``already_offered`` · ``rehearsing`` · ``country_full`` ·
    ``country_closed`` · ``prefix`` · ``never_verified`` · ``stale`` · ``awaiting_clear`` ·
    ``shared`` · ``flood_wait`` · ``no_exit`` · ``dead_exit`` · ``unreachable`` — the kinds of
    :func:`stop_for`, the one check (**D143**), and ``unknown_phone``; and, on a queued run's
    console only, ``not_confirmed`` (:data:`NOT_CONFIRMED`). **B6**'s
    deliberate re-offer covers exactly ``already_offered`` — never ``already_sold``, a number the
    buyer has paid for, nor ``sold_before``, a number another buyer has (**D140**); ``shared`` is
    a date, and the account goes on its own
    once it comes; ``twofa_gap`` is the hourly sweep's to move (**D84**); ``country_closed``
    is the operator's own hand and only the operator lifts it (§242)."""
    text: str

    def __str__(self) -> str:  # so an f-string or a log line still reads as before
        return self.text


#: Why a queued run did not offer a number the operator ticked that could be offered by the time
#: the run started: the preview had left it out, so the person never said yes to it (the merge
#: review of 2026-11-18, finding 1). Telegram's wait on it ran out in the queue, say.
NOT_CONFIRMED = SkipReason(
    "not_confirmed",
    "not among the numbers you confirmed — it could not be offered when you did; preview the "
    "run again to include it",
)


def eligible(
    session: Session,
    buyer: Buyer,
    phones: list[str],
    *,
    retry_tried: bool = False,
    dry_run: bool = False,
    stable_only: bool = False,
) -> tuple[list[Account], list[tuple[str, SkipReason]]]:
    """The accounts a run would actually take from a ticked set, and why the rest will not go.

    One function, used by the preview *and* by the run, because the confirm token binds the
    run to exactly this set (**B15**). The preview used to filter and the run did not: the token
    was issued over the sellable subset while the run verified it against every phone ticked —
    so a selection containing one held, sold or already-offered account could never start live
    ("the accounts changed since you confirmed"), and the modal's own line *"N of the M you
    ticked will be skipped"* described the very case that broke it.

    **And one check** (**D143**, the owner, 2026-11-18): each number is asked :func:`stop_for`,
    the pre-flight's own question, so the preview takes exactly the numbers the run will offer
    and names every other one with the reason the pre-flight would have stopped it with. It
    asked only some of them, and the dialog's count, its *Worth* and the confirmation covered
    numbers the run then stopped for free, one aborted offer each. ``dry_run`` is the run's:
    a rehearsal is not stopped for a shared account, and is for a rehearsal still open.

    ``stable_only`` asks the stable tier alone (:data:`STABLE_KINDS`): what a queued run's
    confirmed numbers, and a person's yes to a program's ask, are held against
    (:func:`held_to_what_was_confirmed`, `approvals.approve`).
    """
    accounts = {
        a.phone: a
        for a in session.scalars(
            select(Account).where(Account.phone.in_(phones), Account.deleted_at.is_(None))
        )
    }
    known = known_for(
        session, buyer, list(accounts.values()), dry_run=dry_run, retry_tried=retry_tried
    )
    taken: list[Account] = []
    skipped: list[tuple[str, SkipReason]] = []
    for phone in dict.fromkeys(phones):  # the operator's order, once each
        account = accounts.get(phone)
        if account is None:
            skipped.append((phone, SkipReason("unknown_phone", "not in inventory")))
        elif (
            stop := stop_for(
                account,
                buyer,
                known,
                dry_run=dry_run,
                retry_tried=retry_tried,
                stable_only=stable_only,
            )
        ) is not None:
            skipped.append((phone, SkipReason(stop.kind, stop.text)))
        else:
            taken.append(account)
    return taken, skipped


def held_to_what_was_confirmed(
    session: Session,
    buyer: Buyer,
    selected: list[str],
    confirmed: list[str],
    *,
    retry_tried: bool,
) -> tuple[list[Account], list[tuple[str, SkipReason]]]:
    """What a queued live run takes: the numbers a person confirmed, held to the stable tier.

    The review of the merge of the sell-workflow fixes (2026-11-18, finding 1). The fingerprint
    the click hands a run used to be checked against :func:`eligible` asked afresh — every
    question of the pre-flight since **D143** — so a run that waited in the queue for a free
    connected account, or ninety seconds behind a price pass, was refused whole when one of its
    numbers went stale, met Telegram's wait or had a wait run out, and nothing was offered with
    the confirmation already spent at the click.

    * **The confirmed numbers are carried on the task**, so the run offers those and only
      those: a number the preview left out is never offered, whatever has changed about it
      since (:data:`NOT_CONFIRMED` on the console).
    * **Held to the stable tier** (:data:`STABLE_KINDS`): one that is out of inventory, sold,
      held, set aside, in another sale, paid for by this buyer or already offered to it is the
      stock changed under the person's yes, and the run is refused as **B15** has always
      refused it — *preview the run again*.
    * **The pre-flight tier is each number's turn**: a confirmed number that went stale or
      met a wait is skipped then, with its reason, as the pre-flight always skipped one.

    Returns the confirmed accounts in the operator's order, and why every other ticked number
    is not in the run — the console's list.
    """
    from .settlement import SettlementRefused

    confirmed = list(dict.fromkeys(confirmed))
    taken, changed = eligible(session, buyer, confirmed, retry_tried=retry_tried, stable_only=True)
    if changed:
        phone, reason = changed[0]
        more = f", and {len(changed) - 1} more" if len(changed) > 1 else ""
        raise SettlementRefused(
            f"The accounts changed since you confirmed: {mask(phone)} {reason.text}{more}. "
            "Preview the run again.",
            code="run.confirm_token_invalid",
        )
    yes = set(confirmed)
    rest = [phone for phone in dict.fromkeys(selected) if phone not in yes]
    _could_go_now, why = eligible(session, buyer, rest, retry_tried=retry_tried)
    reasons = dict(why)
    return taken, [(phone, reasons.get(phone, NOT_CONFIRMED)) for phone in rest]


# ------------------------------------------------------------ the dialogue run


#: Which live stage each `await` step is waiting *in*. The step's own ``kind`` is the buyer's
#: sequence — the dialogue already names it, so nothing here is invented for the display.
#: The shortest a login code is ever held before it goes to the buyer.
#:
#: Two reasons, and the second is the operator's. A code that has not been submitted is an
#: account that has not been handed over, so the hold is the last moment at which stopping is
#: still free (**D44**) — and a zero-second hold is no moment at all. And a bot that is sent a
#: six-digit code in the same instant it asked for one is not behaving like the person these
#: buyers believe they are dealing with; half a second of thinking costs nothing and reads as
#: a human typing.
#:
#: A floor, not a value: `otp_submit_delay_seconds` is the operator's setting and defaults to
#: a full second. This only stops it being set low enough to matter.
MIN_OTP_HOLD_SECONDS = 0.5

#: How far a Telegram message date may sit ahead of our own clock and still count as "since
#: the buyer asked". Message dates are the server's clock, the listen is timed on ours, and a
#: few seconds either way must never read as *nothing arrived* (§241).
SERVICE_CHAT_CLOCK_SLACK_S = 15

#: How long one slice of a patient `await` waits before looking again.
#:
#: An edit fires no `NewMessage`, so when the live listener hears nothing the wait falls back
#: to re-reading history — and that only happens when a slice ends. Short enough to catch the
#: edit within a second or two of it landing, long enough not to poll in a tight circle.
_EDIT_POLL_SECONDS = 5

#: How long the final wait after a receipt listens for the buyer's refusal before the door
#: (the owner's rule, 2026-11-18: an account the buyer refuses is never signed out). TG GET's
#: refusals in the run that found this came 2.7 to 4.2 seconds after its receipt.
_REFUSAL_WATCH_SECONDS = 15

_AWAIT_STAGE: dict[str, OfferStage] = {
    "prompt": OfferStage.AWAITING_PROMPT,
    "code_requested": OfferStage.AWAITING_OTP_REQUEST,
    "received": OfferStage.AWAITING_RECEIPT,
}

#: Buyer events that answer the number and end the exchange with the account still ours.
#:
#: Each one is a reply to the number just sent that says the buyer will never ask for a login
#: code: it has the number already, it has stopped taking the country, it wants a cloud
#: password we do not improvise (**R2**), or it froze the account. Nothing was handed over in
#: any of them.
#:
#: The verdicts were always read correctly — but only by `classify`, at the *end* of the
#: script, and the script does not end until its waits run out. So a number TG-Lion answered
#: with "👎 Number already exists" sat in `await code_requested` for the full 90 seconds
#: waiting to be asked for a code the bot had just declined to ask for, and every number
#: behind it waited with it. Read as events they end the offer where the buyer ended it, and
#: the run moves to the next number.
#:
#: Only kinds that arrive *before* a hand-over belong here. A refusal that lands after one
#: (`REJECTED`) is settlement's and reconciliation's business, not a reason to stop reading.
NO_CODE_IS_COMING = frozenset(
    {
        EventKind.DUPLICATE,
        EventKind.FULL,
        EventKind.FROZEN,
        EventKind.SECRET_REQUIRED,
        # The bot is down. It ends this exchange like the four above — and unlike them it also
        # ends the *run*, because it is not about this account (**D70**).
        EventKind.UNAVAILABLE,
    }
)

#: The buyer's own *no* to a number, before or after the hand-over: what ends a patient wait
#: as surely as the answer it was waiting for. Wider than `NO_CODE_IS_COMING` on purpose —
#: a refusal after the code went (`REJECTED`, `DELETED`) does not end the *exchange*, which
#: still reads on to `classify`, but nothing the wait is listening for can follow it.
_A_REFUSAL = NO_CODE_IS_COMING | {
    EventKind.REJECTED,
    EventKind.DELETED,
    EventKind.TWO_STEP_REFUSED,
}


class DialogueInterpreter:
    """Executes a buyer's declarative script.

    It can send, wait, read a login code and hand over a stored secret. **It has no verb
    that signs an account out** (**B25**): a malicious or mistaken dialogue cannot destroy
    anything, because settlement is not reachable from here.

    It also *publishes where it is* as it goes (``on_stage``), because the sequence the buyer
    imposes is the thing an operator needs to watch: the number goes over, **then the buyer
    asks for the code**, then the code is sent, and only then does "Account received" arrive.
    Without that, a run is a spinner and a five-minute wait for a receipt is indistinguishable
    from a hang.
    """

    VERBS = {
        "press",
        "send",
        "submit_account",
        "await",
        "await_final",
        "capture",
        "read_otp",
        "send_secret",
        "sign_out_required",
        "classify",
    }

    def __init__(
        self,
        seller,
        account_client,
        peer: PinnedPeer,
        buyer: Buyer,
        *,
        dry_run: bool = True,
        on_stage=None,
        should_cancel=None,
        chat_already_open: bool = False,
        markers: list[Marker] | None = None,
    ) -> None:
        self.seller = seller
        self.account_client = account_client
        self.peer = peer
        self.buyer = buyer
        self.dry_run = dry_run
        self.on_stage = on_stage
        self.should_cancel = should_cancel
        #: The buyer's own markers, the authority on what its words mean (**D17**). A patient
        #: wait reads each new line with them, because the commonest refusal TG GET sends —
        #: *Error, the entered code is incorrect* — names no number and no parser reads it as
        #: an event: only its marker does, and a wait that cannot see it listens on past it.
        self.markers = list(markers or [])
        #: Every line already read off the buyer, by id **and** words, for the whole offer.
        #:
        #: It was kept per wait. A listen that hears nothing new hands back the chat as it
        #: stands, and the chat still holds the code request — so the wait for the receipt read
        #: that bubble a second time, wrote it on the transcript again and moved the live stage
        #: back from *code sent* to *the buyer asked for the code*. One id can carry two texts
        #: (an edit), which is why the words are part of the key.
        self._heard: set[tuple[int, str]] = set()
        #: The script reached its login-code step for real: the buyer had acknowledged the
        #: number and this is not a rehearsal. With `otp_submitted` it says whether a code that
        #: was due actually went — and a receipt cannot answer a code that never went (§241).
        self.code_was_due = False
        #: The monotonic moment this number first went to the buyer. This sale's login code is
        #: caused by the buyer's sign-in, which follows the number — so a code in the chat that
        #: is older than this is an earlier sign-in's, and is never this sale's (2026-11-18).
        self.number_sent_at: float | None = None
        #: Has this run already opened the conversation with this buyer?
        #:
        #: A step marked ``once_per_run`` is skipped when it has. TG GET's dialogue opens with
        #: ``/start`` — a *reset*, so the number cannot land in whatever flow the bot was left
        #: in — and then waits for its menu. That is worth doing once. Doing it before every
        #: account spent a round trip each time (2 s at best, 11 s on one of the operator's own
        #: offers) re-reading a menu the run had already read.
        #:
        #: Skipping it is safe, and safe in a specific way rather than a hopeful one: if the
        #: bot has drifted into another flow the number is answered with something the markers
        #: do not know, `buyer_acknowledged` stays false, and **no login code is sent** — so the
        #: account is not handed over. That is the same guard that held on 2026-09-01 when TG
        #: GET was sitting in its withdraw flow and called a phone number an invalid USDT
        #: address.
        #:
        #: TG-Lion's opener is ``/sell``, which is not a reset but the command that starts one
        #: sale. It carries no flag and runs every time, which is why this is dialogue data
        #: (**D17**) and not a rule in here.
        self.chat_already_open = chat_already_open
        self.stage: OfferStage | None = None
        self.transcript: list[dict] = []
        #: A login code is submitted **once**. The flag is per interpreter, and an interpreter
        #: is per offer, so a code read for one account can never be sent for another — and a
        #: retried step cannot send the same one twice.
        self.otp_submitted = False
        #: The buyer asked for **this** number's login code (its own words, read by
        #: `_note_event`). With `otp_submitted` and the receipt it says whether the bot is left
        #: holding a code prompt nobody answered — see `close_open_code_prompt`.
        self.code_asked = False
        #: The buyer's receipt for this number was heard after its code went: the prompt it
        #: asked was answered, and closing it would only cost a message.
        self.receipt_heard = False
        self.sign_out_required = False
        self.last_message_id = 0
        # Counted so `reporting.otp_success` has something to report. Both columns have
        # existed since P1 and nothing ever wrote them, so the per-country OTP success
        # rate — OPERATIONS §7's "act below 70%" threshold, and the headline mitigation
        # for **R3** — was permanently empty.
        self.otp_attempts = 0
        self.otp_received = False
        #: The buyer asked for the login code and, in the time we listened, Telegram put
        #: nothing at all in this account's own service chat — no code, no other message.
        #: Waiting longer was measured on 2026-09-15 (run 29): three listens, a chat read after
        #: each, three nags from the bot, 2½ minutes per number, four numbers, and the newest
        #: message in every chat was hours old throughout. Set here so the script skips the
        #: waits that follow and the row can say why (§241).
        self.code_never_came = False
        #: The monotonic moment the buyer acknowledged the number — which is the moment a
        #: login code could first have been sent.
        #:
        #: `code_never_came` asks *has Telegram written anything since the buyer asked*, and
        #: the answer was measured as `attempt × wait`: only the time spent inside
        #: `wait_for_login_code`. Everything between the buyer's acknowledgement and the first
        #: listen is outside that — the buyer's own reply latency, the `await kind=code_requested`
        #: step, the pre-loop `recent_login_code`, and a round trip per miss — 10 to 30 seconds
        #: the window did not account for, while `SERVICE_CHAT_CLOCK_SLACK_S` is documented as
        #: slack for *clock skew* and is not a budget for it. This is the honest mark.
        self.acknowledged_at: float | None = None
        #: Did the buyer, in its own words, say it has the number?
        #:
        #: Set only by `_note_event`, so it is the buyer's **own markers** that answer —
        #: never a shared phrase. Each bot has its own workflow, wording and menu, and
        #: TG GET never asks for a code at all: it replies *"- Account received … Price
        #: ( 0.50 )"* and expects the code next, while TG-Lion asks outright. Both set
        #: this; a bot that says something new sets it as soon as its marker is recorded.
        self.buyer_acknowledged = False
        #: Did the buyer, in its own words, close the exchange without taking the number?
        #:
        #: The mirror of `buyer_acknowledged` and set the same way — by the buyer's own event,
        #: never by a timeout or a guess. See `NO_CODE_IS_COMING` for what sets it and why the
        #: run stops reading the moment it does.
        self.no_code_is_coming = False
        #: Did the buyer say **it** is not taking anything — as opposed to *not this account*?
        #:
        #: TG GET answers `/start` with *"-The bot is under maintenance, please be patient.."*
        #: and then answers a number with nothing at all. That is not this account's problem and
        #: not the next account's either, so the run stops rather than walking the whole
        #: selection into the same silence (**D70**).
        self.buyer_unavailable = False
        #: The run was stopped while this number was being prepared, and the stop was seen
        #: just before the number would have gone out (review **S4**). Nothing was sent.
        self.stopped_before_submit = False

    def _log(self, direction: str, text: str, buttons: Sequence[str] = ()) -> None:
        entry: dict = {"direction": direction, "text": text, "at": utcnow().isoformat()}
        # A line's inline buttons are part of what the buyer said. BOT - STAR states its price
        # on one and nowhere else (`You will get 0.32$`), and a transcript that kept only the
        # words read that receipt back without a price — so the sign-out it owes was skipped
        # as *payment amount is missing* (2026-11-18). Kept only where there are any.
        if buttons:
            entry["buttons"] = [str(label) for label in buttons]
        self.transcript.append(entry)
        # Every line reaches the row as it is written, not only at the next stage change
        # (2026-11-09): a buyer's *please wait* used to sit in memory until the dialogue
        # moved on, and the console read *Nothing said yet* over a conversation in progress.
        if self.on_stage is not None and self.stage is not None:
            try:
                self.on_stage(self.stage, list(self.transcript))
            except Exception as exc:  # pragma: no cover - watching must never break a sale
                log.warning("offer.line_not_published", error=str(exc)[:120])

    def _acknowledge(self) -> None:
        """The buyer has the number. Note when, once — the first word is the one that counts.

        From here a login code can be on its way, so this is where the *has Telegram written
        since the buyer asked* clock starts. Later acknowledgements (TG GET says *Account
        received* after its own ``Send Code``) must not push the mark forward, or the window
        shrinks back to the thing it was widened to stop being.
        """
        self.buyer_acknowledged = True
        if self.acknowledged_at is None:
            self.acknowledged_at = asyncio.get_running_loop().time()

    def _fresh_code_window(self) -> int:
        """How old a login code in the account's chat may be and still be this sale's.

        The seconds since this number went to the buyer, and a clock's slack: nothing older
        can have been caused by this buyer's sign-in. Never longer than the setting the
        hand-sale uses, and that setting alone when no number has been seen to go out.
        """
        ceiling = int(get_settings().login_code_recent_seconds)
        if self.number_sent_at is None:
            return ceiling
        since = asyncio.get_running_loop().time() - self.number_sent_at
        return min(ceiling, int(since) + SERVICE_CHAT_CLOCK_SLACK_S)

    async def _telegram_wrote_since(self, seconds: int) -> bool:
        """Has Telegram written *anything* to this account's service chat in ``seconds``?

        The cheaper question behind §241's early stop. A login code delivered to the app is a
        message in that chat within moments of the buyer's request; when the chat's newest
        message predates the request, the code went somewhere else — SMS to the rented
        number is what it looks like from here — and two more listens change nothing.
        A message that is *not* a code says the channel is open, and earns the other attempts.

        **A read that fails answers *yes*, and it took a state to make that true.** This
        promised the same thing with ``except Exception: return True`` and nothing ever
        reached it: the gateway swallowed everything ``get_messages`` throws, logged
        `telegram.service_chat_unreadable` and returned an empty list, so a failed read
        arrived here as ``newest_age_s is None`` — as *silence* — and returned ``False``. One
        residential SOCKS5 exit resetting the DC mid-read (the 2026-09-02 condition the
        comment at the call site cites) was enough to skip the other two attempts, break the
        script, and write *the login code never reached this account's Telegram* on the row:
        a claim about Telegram made from a failed read of our own socket. ``unreadable`` is
        its own state now, and only *empty* means silence.
        """
        try:
            state = await self.account_client.service_chat_state()
        except Exception:  # pragma: no cover - a gateway that raises rather than reports
            return True
        if state.unreadable:
            self._log(
                "system",
                "the account's own Telegram could not be read"
                + (f" ({state.error})" if state.error else "")
                + " — not deciding anything from that",
            )
            return True
        if state.code_age_s is not None:
            # A login code is sitting in the chat. Whatever the arithmetic says about the
            # window, Telegram did write here, and *the code never came* is not a sentence
            # this run may put on the row while the code is on screen.
            return True
        if state.newest_age_s is None:
            return False
        return state.newest_age_s <= seconds + SERVICE_CHAT_CLOCK_SLACK_S

    async def _why_no_code(self) -> str:
        """What the account's own Telegram actually holds, when no code could be read.

        *"No login code arrived"* was the whole of what a run said, and it is not an answer to
        "why?". The operator cannot tell *Telegram never sent one* from *it is sitting right
        there and we called it stale* from *the connection was down the whole time* — and those
        need opposite responses. `verification._explain_missing_code` was written for exactly
        this question (§90) and reached only the hand-sale.

        Total: a run must not fail because the explanation failed.
        """
        try:
            return verification._explain_missing_code(
                await self.account_client.service_chat_state()
            )
        except Exception as exc:  # pragma: no cover - the fallback is the old sentence
            return f"no login code arrived ({exc.__class__.__name__} reading the service chat)"

    def _stage(self, stage: OfferStage) -> None:
        """Publish the live position, with the transcript so far as its timeline.

        A watcher must never be able to break a run: if publishing fails the dialogue carries
        on, because the sale matters and the console does not.
        """
        self.stage = stage
        if self.on_stage is None:
            return
        try:
            self.on_stage(stage, list(self.transcript))
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("offer.stage_not_published", stage=str(stage), error=str(exc)[:120])

    def _note_event(self, text: str, expect_phone: str = "") -> None:
        """Let the buyer's own message move the stage on.

        The wait and the answer are different positions: *waiting to be asked for the code* is
        not *the buyer asked*. `parse_event` is the same reader the classifier and reconciliation
        use, so the console cannot drift from what the run actually understood.

        ``expect_phone`` is the number this offer is about, and the rule is the one `classify`
        and `_handover_acknowledged` already apply: **a message that names a different account
        tells us nothing about this one**. These bots post per-account lines into the same chat
        unprompted and out of order — a refusal for the number before this one routinely lands
        inside this one's wait — and every kind read here except the phone-less refusals names
        an account. Read without the guard, someone else's ``Send Code +…`` acknowledges *this*
        number and its login code goes over (**B7/B8**), and someone else's ``is frozen by the
        company`` ends this number's exchange before the buyer has answered it at all.

        A message that names nobody is still judged on its words: TG-Lion's *"This country is
        full"*, its ``👎 Number already exists`` and its two-step prompt carry no number, and
        each is about the offer in hand.
        """
        event = parse_event(text)
        if event is None:
            return
        if expect_phone and event.phone and event.phone != expect_phone:
            return
        if event.kind is EventKind.CODE_REQUESTED:
            self._acknowledge()
            self.code_asked = True
            # Once the code has gone, *the buyer asked for the code* is behind the offer, not
            # ahead of it. A buyer that asks again (a code it could not use) is on the
            # transcript in its own words; the live position does not walk backwards for it.
            if not self.otp_submitted:
                self._stage(OfferStage.OTP_REQUESTED)
        elif event.kind is EventKind.RECEIVED:
            self._acknowledge()
            self.receipt_heard = True
            self._stage(OfferStage.ACCOUNT_RECEIVED)
        elif event.kind in NO_CODE_IS_COMING and not self.no_code_is_coming:
            # Said once, in the transcript, so the operator reading the timeline afterwards
            # sees why it is three lines long instead of ten.
            self.no_code_is_coming = True
            if event.kind is EventKind.UNAVAILABLE:
                self.buyer_unavailable = True
                if expect_phone and _was_submitted(self.transcript, expect_phone):
                    # After the number — and maybe after the code. The run still stops (the
                    # next number would be answered the same way), but this one was shown to
                    # the buyer, and the row must not say otherwise (2026-11-18).
                    self._log(
                        "system",
                        f"{event.detail}, after the number went over — this one is filed as "
                        "the buyer answered it, and the run stops",
                    )
                else:
                    # Before `submit_account`, which is the whole value of reading it: the
                    # number never leaves, so nothing is spent and B6's one-offer-per-buyer
                    # is untouched.
                    self._log(
                        "system", f"{event.detail} — the number was not sent, and the run stops"
                    )
            else:
                self._log("system", f"{event.detail}; nothing was handed over — moving on")

    def _answers(self, kind: str, text: str, phone: str) -> bool:
        """Is this line what a patient wait of ``kind`` was waiting for?

        Each wait has its own answer, and the two used to share one flag. The code request
        sets `buyer_acknowledged` — it has to, the code is read on its strength — so the wait
        for the receipt, which comes after it, found its own exit already true and ended after
        its first five-second slice, receipt or not (`bugs.md`, 2026-11-18). The receipt then
        had only `await_final`, which ends on the first message of any kind.

        * ``code_requested`` — the buyer acknowledged the number: it asked for the code, or
          (TG GET's older shape) sent its receipt and expects the code next. The same
          acknowledgement `read_otp` is gated on.
        * ``received`` — a receipt naming **this** number, the fact `_handover_acknowledged`
          reads and the sign-out is owed on (**D29**). And, while no code has gone, a code
          request: BOT - STAR sometimes asks for a code its script never sends, and no receipt
          follows a code that is not coming.
        * either — the buyer's own *no* about this number: a refusal the parser reads, or any
          verdict its markers read. A line about another number is neither (**D31**).
        """
        event = parse_event(text)
        if event is not None and phone and event.phone and event.phone != phone:
            return False
        if event is not None:
            if kind == "code_requested" and event.kind in (
                EventKind.CODE_REQUESTED,
                EventKind.RECEIVED,
            ):
                return True
            if kind == "received" and event.kind is EventKind.RECEIVED and event.phone == phone:
                return True
            if (
                kind == "received"
                and event.kind is EventKind.CODE_REQUESTED
                and not self.otp_submitted
            ):
                return True
            if event.kind in _A_REFUSAL:
                return True
        return classify(text, self.markers, expect_phone=phone).verdict is not Verdict.UNKNOWN

    async def close_open_code_prompt(self) -> None:
        """Close a code prompt this offer leaves open in the buyer's chat (2026-12-09).

        BOT - STAR answers a number with *"Enter the code sent to the number +… . /cancel"* and
        then waits for the code, through ``/start`` and through the next number: on the
        operator's own chat a number sent after an unanswered prompt came back *"Error, the
        sent code is incorrect"* — the next account read as a wrong code, and spent. The
        operator always closed an unanswered prompt with ``/cancel`` (45 times, each answered
        *"The process has been canceled!"*).

        So when the buyer asked for this number's code and no receipt for it followed — the
        code never came, a stop kept it back, or the code was refused — the buyer's own
        ``commands.close_code_prompt`` is sent. Buyer data (**D17**): a buyer without it is
        untouched. Never in a rehearsal, and best-effort: the offer's outcome is already
        decided, and a failure here is a line on the transcript, not a failed offer.
        """
        command = str((self.buyer.commands or {}).get("close_code_prompt") or "")
        if not command or self.dry_run or not self.code_asked or self.receipt_heard:
            return
        try:
            sent = await self.seller.send(self.peer, command)
            self._log("out", command)
            for reply in await self.seller.await_reply(self.peer, sent.id, 10):
                if (reply.id, reply.text) in self._heard:
                    continue
                self._heard.add((reply.id, reply.text))
                self._log("in", reply.text, buttons=reply.buttons)
        except Exception as exc:
            self._log("system", f"could not close the buyer's code prompt: {str(exc)[:160]}")

    async def run(self, script: list[dict], phone: str) -> str:
        """Returns the final reply text, or '' when nothing came back."""
        final = ""
        for step in script or []:
            verb = str(step.get("step", ""))
            if verb not in self.VERBS:
                self._log("system", f"unknown dialogue step {verb!r}; stopping")
                break

            # An opener the run has already performed. Skipped silently: saying "skipped
            # /start" once per account would be the same noise in a different column.
            if step.get("once_per_run") and self.chat_already_open:
                continue

            # The buyer has already answered in a way that ends the exchange. Everything left
            # in the script waits on a code request that is not coming, and waits at full
            # length — `read_otp` was refusing these one at a time ("the buyer has not said it
            # has the number"), but only *after* the 90-second wait in front of it had been
            # spent. This is the same refusal, taken at the top.
            #
            # No stage is published with it. `classifying` is what the *script* reaches
            # after the number has been over and answered, and the console reads it — with
            # `code_sent`, `account_received` and the rest — as **"Held by buyer"**. Nothing
            # was handed over here, so the offer stays on the wait it was standing in until
            # `_offer_one` writes `done` a moment later, and a crash in between leaves a row
            # that says it was waiting rather than one that claims a hand-over.
            #
            # **`code_never_came` is deliberately not here, and was.** This break justifies
            # itself with *"nothing was handed over here"*, which is true of
            # `no_code_is_coming` — the buyer's words, said *before* `submit_account` — and
            # false of `code_never_came`, which is decided after the number is already in the
            # buyer's hands. Taking it there skipped `await kind=received`, `sign_out_required`,
            # `await_final` and `classify`, so the buyer's own verdict sixty seconds later
            # ("already exists", "frozen", "deleted") was never read: §239's duplicate filing
            # could not fire, `result.verdict` stayed UNKNOWN, and the reply landed instead
            # inside the **next** account's await window, where `_note_event` judges a
            # phone-less message as being about the offer in hand. A's verdict, filed
            # against B.
            #
            # §241's saving is kept where it was measured. The wait for the receipt takes one
            # look when the code it would answer never went (`one_look`, below), instead of
            # sitting out 120–180 seconds; what is spent is `await_final`'s 45–60, and that one
            # is the point — it is the window the buyer's verdict arrives in, and draining it
            # here is what keeps the verdict on the account it is about.
            if self.no_code_is_coming:
                break

            if verb in ("send", "submit_account"):
                # A number is handed over the way a person hands it over: **E.164, with the
                # plus**. `accounts.phone` stores digits only — that is the identity (**B1**)
                # and it is deliberate — but it is not the wire format, and sending the
                # identity is what TG GET refused on 2026-09-01: *"The number you sent is not
                # a phone number, you must use a valid phone number. Number : 5592981390291"*.
                #
                # The evidence was always there. **Q6**'s own capture (§24) shows the operator
                # typing `+18733740378` into TG-Lion, and the hand-sale drawer — the path every
                # completed sale in this system has taken — copies `+{phone}`. The note under
                # that capture said "the bare number as plain text", meaning *text rather than
                # a button*; the code read "bare" as "without the plus".
                #
                # `{phone}` still interpolates the digits, so a buyer that genuinely wants them
                # bare is one `{"text": "{phone}"}` away — data, not a branch (**D17**).
                text = str(step.get("text") or step.get("button") or _e164(phone)).replace(
                    "{phone}", phone
                )
                self._stage(
                    OfferStage.SUBMITTING_NUMBER if verb == "submit_account" else OfferStage.OPENING
                )
                # A dry run does not hand the account over.
                #
                # It used to. The interpreter had no idea a run was dry — only settlement
                # did — so `dry_run=True` sent the number and then the login code, and the
                # buyer could sign in and keep the account. Every document calls a dry run
                # the mandatory rehearsal before a live run ("read every transcript first"),
                # so following the instructions was itself the way to lose stock.
                #
                # A command like `/sell` still goes out: opening the conversation is the
                # thing being rehearsed, and it costs nothing. The number does not.
                if self.dry_run and verb == "submit_account":
                    self._log("system", f"dry run — would submit {text}, and did not")
                    # Everything after this waits on an answer to a number nobody sent.
                    #
                    # The rehearsal is finished the moment the buyer answers `/sell`: that
                    # proves the seller account reaches the bot, that the peer is the right
                    # one, and what the prompt says. What follows — `await received`,
                    # `capture`, `await_final` — can only ever time out, and it does so at
                    # full length. Measured on 2026-08-31: the useful part took **0.3
                    # seconds** and the offer then sat for **3m45s** waiting for a reply
                    # that could not exist. Ten accounts is forty minutes of that.
                    self._log("system", "dry run — stopping here; the rest awaits a reply to it")
                    break
                # The last moment at which stopping is free, and it was not asked (review
                # **S4**). A stop is read between accounts and while a login code is held;
                # this number's own connection takes seconds to open and its other devices
                # more to sign out, and a stop — an emergency stop above all — pressed in
                # that time was not seen until the number had been put in front of the buyer.
                # The code was then held back, so nothing was handed over, but a buyer that
                # has been shown a number can answer *already exists* when it is offered
                # for real.
                if (
                    verb == "submit_account"
                    and self.should_cancel is not None
                    and self.should_cancel()
                ):
                    self.stopped_before_submit = True
                    self._log("system", "the run was stopped before this number was sent; not sent")
                    break
                message = await self.seller.send(self.peer, text)
                self.last_message_id = message.id
                self._log("out", text)
                if self.number_sent_at is None and _was_submitted(self.transcript, phone):
                    self.number_sent_at = asyncio.get_running_loop().time()

            elif verb == "press":
                # A real inline button is *pressed*, not typed: sending the label as
                # text does not fire the callback (the gap ROADMAP §"first live test",
                # item 2). Find the bot's message carrying a button with this label —
                # TG-Lion keeps a persistent *Sell Account* keyboard/menu — and click
                # it. The click returns the bot's next reply.
                label = str(step.get("button") or step.get("text") or "").replace("{phone}", phone)

                # A button whose label is not knowable in advance.
                #
                # BOT - STAR puts the offer *in* the button: the receipt for one account
                # carries `You will get 0.32$` and for the next `You will get 1.50$`. An
                # exact label can never match that, and hardcoding a price would be worse
                # than not matching. `{"match": "prefix"}` says the script knows the stable
                # half of the label and nothing more; the click still uses the button's own
                # full text, so what is pressed is whatever the buyer actually offered.
                #
                # Default stays exact, so every existing dialogue behaves as it always did.
                prefix = str(step.get("match", "exact")).lower() == "prefix"

                found: str | None = None
                target = None
                for m in await self.seller.history(self.peer, limit=20):
                    if m.outgoing:
                        continue
                    hit = (
                        next((b for b in m.buttons if b.startswith(label)), None)
                        if prefix
                        else (label if label in m.buttons else None)
                    )
                    if hit is not None:
                        target, found = m, hit
                        break

                if target is not None and found is not None:
                    pressed = await self.seller.click(self.peer, target.id, found)
                    self.last_message_id = target.id
                    # The full label is logged, not the pattern: for this buyer the label is
                    # the price, and the transcript is where the quote is read back from.
                    self._log("system", f"pressed {found!r}")
                    if pressed is not None and (pressed.text or "").strip():
                        self._log("in", pressed.text, buttons=pressed.buttons)
                else:
                    # No inline button in recent history — either it is a reply
                    # keyboard, which is triggered by its label *as text*, or the
                    # menu never appeared. Fall back to the old behaviour.
                    sent = await self.seller.send(self.peer, label)
                    self.last_message_id = sent.id
                    self._log("out", label)

            elif verb in ("await", "await_final"):
                timeout = int(step.get("timeout_s", 60))
                kind = str(step.get("kind") or "")
                self._stage(
                    _AWAIT_STAGE.get(kind, OfferStage.BUYER_PROCESSING)
                    if verb == "await"
                    else OfferStage.BUYER_PROCESSING
                )
                # A wait that gates the hand-over listens past the bot's small talk.
                #
                # `await_reply` returns on the **first** message, and a bot's first message
                # is often not its answer: TG GET replies "🔄 Processing, please wait..."
                # and only then "- Account received … Price ( 0.65 )". Returning on the
                # first one meant the acknowledgement was never seen, so a good sale
                # stopped at the door — 2026-09-01, +351964263327.
                #
                # Only the two waits that stand before the code do this, and only until
                # their own timeout. `prompt` — "did the bot answer at all" — is satisfied
                # by any reply, as it always was, so `/start` costs no extra second.
                patient = verb == "await" and kind in ("code_requested", "received")
                # **After the receipt, the final wait is where a refusal is heard** (2026-11-18).
                # It is the window the buyer's verdict comes in, and it ended on the first thing
                # the transport handed back: a repeat with nothing new, about 4.5 seconds after
                # the receipt on the operator's PC, charged as the whole sixty seconds. A refusal
                # later than that was not heard before the door, and the account was signed out
                # on it. Now it listens in slices, past repeats, until the buyer's word on this
                # number, for at most `_REFUSAL_WATCH_SECONDS`.
                refusal_watch = (
                    verb == "await_final"
                    and _handover_acknowledged(self.transcript, phone) is not None
                )
                patient = patient or refusal_watch
                # What this wait is for may already be in hand — a script that waits twice,
                # TG GET's receipt heard before the code went — and a receipt cannot answer a
                # code that was due and never went (§241). Either way one slice is listened,
                # for whatever is still on its way, and no more.
                one_look = (kind == "code_requested" and self.buyer_acknowledged) or (
                    kind == "received"
                    and (
                        (self.code_was_due and not self.otp_submitted)
                        or _handover_acknowledged(self.transcript, phone) is not None
                    )
                )
                deadline = asyncio.get_running_loop().time() + timeout
                # The transport's own word on how long it waited, kept beside the clock's.
                #
                # `await_reply` comes back with nothing new only when its whole wait ran out:
                # empty, or — its history fallback — the chat as it already stood. So an
                # answer with nothing new in it *is* a slice spent, and it is charged here
                # without consulting the clock. A transport with no clock and nothing left to
                # say — the in-memory Telegram the suite runs against, once its script is read
                # — then costs nothing. Before this it cost everything: each patient wait in
                # such a test spun in a tight loop for its full 60–180 s of real time, and the
                # suite went from six minutes to twenty-three (CI, 2026-09-01). The clock stays
                # the outer bound, so a live wait is never longer than its timeout, and a reply
                # that arrives early is still charged only the time it took.
                #
                # *Nothing new*, not *nothing*: it was charged only for an empty answer, and
                # the history fallback is never empty once the buyer has said anything after
                # the number — so the slices of a wait that heard old lines back were free,
                # and only the clock ended it.
                unspent = float(timeout)
                if refusal_watch:
                    deadline = min(
                        deadline, asyncio.get_running_loop().time() + _REFUSAL_WATCH_SECONDS
                    )
                    unspent = min(unspent, float(_REFUSAL_WATCH_SECONDS))
                # What the transcript says was listened to: the wait's own length, not its
                # script's when it was shorter (it read "no reply within 60s" after 4.5 s).
                window = unspent
                # Fixed, never advanced. The answer may arrive as an *edit* of a message we
                # have already read, which keeps its original id — walking `after_id` past
                # it would put the answer permanently out of reach of the history fallback.
                after_id = self.last_message_id
                heard = False
                answered = False
                while True:
                    remaining = min(deadline - asyncio.get_running_loop().time(), unspent)
                    if remaining <= 0:
                        break
                    slice_s = min(remaining, _EDIT_POLL_SECONDS) if patient else remaining
                    asked_s = max(1, round(slice_s))
                    replies = await self.seller.await_reply(self.peer, after_id, asked_s)
                    # Read words, not message ids: one id, two texts. And read across the
                    # whole offer, not this wait alone (`_heard`).
                    fresh = [r for r in replies if (r.id, r.text) not in self._heard]
                    if not fresh:
                        unspent -= asked_s
                    for reply in fresh:
                        self._heard.add((reply.id, reply.text))
                        heard = True
                        self._log("in", reply.text, buttons=reply.buttons)
                        final = reply.text
                        self._note_event(reply.text, phone)
                        if patient and self._answers(kind, reply.text, phone):
                            answered = True
                    if not patient:
                        break
                    # What the wait was actually for: the buyer's own words, either way — the
                    # answer its kind names, or *it will not take this one*, which answers the
                    # same question. Anything else was chatter — or a placeholder about to be
                    # edited into the answer — so keep listening, to the wait's own timeout.
                    if answered or self.no_code_is_coming or one_look:
                        break
                if not heard:
                    self._log("system", f"no reply within {round(window)}s")

            elif verb == "read_otp":
                self._stage(OfferStage.READING_CODE)
                if self.dry_run:
                    # Reading the code is harmless; *sending* it is the hand-over. Neither
                    # happens in a dry run — asking Telegram for a login code on an account
                    # nobody is signing into spends a rate-limited action for nothing.
                    self._log("system", "dry run — would read and send the login code")
                    continue

                # A login code is only read for a buyer that said it has the number.
                #
                # `await` is satisfied by *any* reply, not by the `kind` it names — and it
                # cannot be made strict, because the kinds in the scripts are not the words
                # the bots use: TG GET's script waits for `code_requested` and TG GET never
                # requests a code, it says *"- Account received"*. So the script alone
                # cannot tell an acceptance from a refusal, and on 2026-09-01 it did not:
                # TG GET was left in its withdraw flow, answered the number with *"Sorry,
                # this is not a valid address USDT"*, and the run walked straight on to
                # here. Only Telegram declining to produce a code for a login nobody
                # attempted kept the account.
                #
                # The buyer's own markers are the authority (**D17**) — each bot has its own
                # wording, and `_note_event` reads each with its own. No acknowledgement, no
                # code: reading one spends a rate-limited action on a login that will never
                # come, and sending one is the hand-over itself (**B7/B8**).
                if not self.buyer_acknowledged:
                    self._log(
                        "system",
                        "the buyer has not said it has the number; "
                        "not reading or sending a login code",
                    )
                    break
                self.code_was_due = True
                attempts = int(step.get("attempts", self.buyer.code_attempts))
                wait = int(step.get("wait_s", self.buyer.code_wait_seconds))

                # Look in the chat before listening for what might come — and again after
                # every miss.
                #
                # `wait_for_login_code` is an update handler: it fires when Telegram *pushes*
                # a new message. That is the right primitive and it is not sufficient on its
                # own, because a push that lands while the socket is down is never delivered.
                # These accounts dial through a residential SOCKS5 exit, and on 2026-09-02 the
                # run's connection to the account's DC was being reset every few seconds
                # ("0 bytes read on a total of 8 expected bytes"). TG GET said *"The code sent
                # to number +963986686412"*, Telegram sent it, and three 40-second waits heard
                # nothing at all — while the code sat in the account's own service chat the
                # whole time. Selling the same stock by hand found its code in five seconds,
                # because `verification.read_login_code` has always read the chat first.
                #
                # So the run now does what the hand-sale does. Same two calls, same order, and
                # `recent_login_code` bounded by a freshness window.
                #
                # **The window starts at the number, not five minutes back** (2026-11-18). It
                # was the hand-sale's `login_code_recent_seconds`, 300 s — and a number given
                # back after an earlier sign-in (a previous buyer, a sale by hand, Account Lab)
                # and offered again inside those five minutes found that earlier code the
                # moment this buyer acknowledged it, and sent it. The one-code rule below then
                # kept this sale's real code back: a dead code to the buyer, the offer spent
                # (**B6**), the number held as unconfirmed. This sale's code is caused by the
                # buyer's sign-in, which follows the number, so nothing older than the number
                # is it; `SERVICE_CHAT_CLOCK_SLACK_S` covers the two clocks.
                code = await self.account_client.recent_login_code(self._fresh_code_window())
                if code:
                    self._log("system", "the login code was already in the account's chat")
                else:
                    for attempt in range(1, max(1, attempts) + 1):
                        self.otp_attempts += 1
                        code = await self.account_client.wait_for_login_code(wait)
                        if code:
                            break
                        # A miss here means "no update arrived", which is not the same as "no
                        # code exists". Ask the chat itself before spending another attempt.
                        code = await self.account_client.recent_login_code(
                            self._fresh_code_window()
                        )
                        if code:
                            self._log(
                                "system",
                                "no update arrived, but the code was in the account's chat",
                            )
                            break
                        # Nothing by push and nothing in the chat. Before spending another
                        # attempt, ask whether Telegram has written *anything* here since the
                        # buyer asked. When nothing has, the code is not coming this way, and
                        # the other attempts would only buy the bot two more nags (§241).
                        #
                        # **The longer of the two readings.** `attempt × wait` is the buyer's
                        # own configured listen and is the floor, so a fake that answers at
                        # once still reads as a real forty seconds and the suite stays fast.
                        # The monotonic mark is the truth when real time has run longer —
                        # everything between the acknowledgement and here is outside the
                        # arithmetic, and on a live run that is 10–30 seconds. Counting it out
                        # is how a *new login* notice written 70 seconds ago read as silence,
                        # and how a code delivered just outside `login_code_recent_seconds`
                        # ended the run with the code sitting in the chat — the very
                        # regression the *same two calls, same order* fix above was written
                        # to prevent.
                        listened = attempt * wait
                        if self.acknowledged_at is not None:
                            since = asyncio.get_running_loop().time() - self.acknowledged_at
                            listened = max(listened, int(since))
                        if not await self._telegram_wrote_since(listened):
                            self.code_never_came = True
                            self._log(
                                "system",
                                f"nothing reached this account's Telegram in the {listened}s "
                                "listened — not waiting for the other attempts",
                            )
                            break
                self.otp_received = bool(code)
                if code:
                    # Captured, not yet sent. The code is held for a beat before it goes over,
                    # and that pause is the last moment at which being wrong is still free: a
                    # code that has not been submitted is an account that has not been handed
                    # over. A stop landing inside the window therefore actually stops it.
                    # A dialogue that names its own hold is taken at its word — that is buyer
                    # data (**D17**), and the tests use it to run fast. Everything else is the
                    # operator's setting, floored: see MIN_OTP_HOLD_SECONDS.
                    if "delay_s" in step:
                        delay = float(step["delay_s"])
                    else:
                        delay = max(
                            float(app_settings.value("otp_submit_delay_seconds")),
                            MIN_OTP_HOLD_SECONDS,
                        )
                    if delay > 0:
                        self._log("system", f"login code received; holding it {delay:g}s")
                        await asyncio.sleep(delay)
                    else:
                        self._log("system", "login code received")

                    if self.otp_submitted:
                        # Belt and braces: one code, one submission, whatever the script says.
                        self._log("system", "a login code was already submitted; not sending again")
                    elif self.should_cancel is not None and _reaches_inside_an_offer(
                        self.should_cancel()
                    ):
                        # Cancelled while we held it. The buyer never sees it, so the account
                        # was never handed over — the whole point of holding it. Only the
                        # emergency stop reaches in here (**D130**): the number has gone, and an
                        # ordinary stop lets the account it was shown finish.
                        self._log("system", "cancelled while holding the login code; not sent")
                        return final
                    else:
                        await self.seller.send(self.peer, code)
                        self.otp_submitted = True
                        # The placeholder, never the digits: the transcript is evidence an
                        # operator and a reviewer both read, and the code is the one thing in
                        # this exchange that must not survive it.
                        self._log("out", "«login code»")
                        self._stage(OfferStage.CODE_SENT)
                else:
                    # "No code arrived" is not an answer to "why?", and the automated run is
                    # where the operator can see least. `_explain_missing_code` reads what the
                    # account's own service chat actually holds — nothing at all, a code too
                    # old to use, or messages that are not codes — and those need opposite
                    # responses. It was written in §90 and wired only into the hand-sale.
                    self._log("system", await self._why_no_code())

            elif verb == "send_secret":
                # Never improvises: no stored password means the offer stops here (R2).
                self._log("system", "buyer asked for a stored secret; none is configured")
                return final

            elif verb == "sign_out_required":
                self.sign_out_required = True
                self._log("system", "this buyer will not credit until the account is signed out")

            elif verb == "capture":
                continue  # facts are read from the transcript by the classifier

            elif verb == "classify":
                self._stage(OfferStage.CLASSIFYING)
                break
        return final


# ------------------------------------------------------------------- the run


def sellers_running(session: Session) -> dict[int, int]:
    """Which connected accounts are mid-run, and which run holds each.

    The one thing that makes concurrent selling safe. Two runs sharing a connected account
    would interleave in the **same buyer chat** — `/sell`, a number, a code, all of it — and a
    buyer's dialogue is a sequence, not a set. Different accounts hold different chats with
    the same bot and cannot collide; the same account twice is the only shape that can, and it
    is the one refused.

    Returns ``{seller_account_id: run_id}``, so a caller can name the run rather than saying
    "busy".
    """
    # Not ``state == RUNNING``: a run asked to stop keeps its seller client open through the
    # rest of the account in the door, its settlement and — with *sign out at the end* — every
    # sign-out of the batch, and an emergency stop marks the row ``stopped`` while the thread
    # does the same. ``ended_at`` is written by the closing block, after the client is closed,
    # so a run with none is one still holding its account. Before this, the preview named a
    # stopping run's account as free, the balancer admitted the new run, and it failed thirty
    # seconds later on the seller lock with its confirmation already spent.
    rows = session.execute(
        select(SellRun.seller_account_id, SellRun.id)
        .where(
            SellRun.ended_at.is_(None),
            SellRun.state.in_([RunState.RUNNING, RunState.STOPPING, RunState.STOPPED]),
            SellRun.seller_account_id.is_not(None),
        )
        .order_by(SellRun.id)
    ).all()
    held: dict[int, int] = {}
    for seller_id, run_id in rows:
        held.setdefault(int(seller_id), int(run_id))
    return held


def confirmed_set_hash(
    session: Session,
    buyer_key: str,
    eligible_phones: list[str],
    *,
    confirm_token: str | None,
    confirm_set_hash: str | None,
) -> str:
    """The fingerprint of the set the operator confirmed, held against what this run will touch.

    Two ways in. `POST /sell/runs` verifies and *spends* the token at the click — its
    five-minute life is measured from the preview, not from however long the run then waits
    in the queue — and hands the run the set's hash. A caller that still presents the raw
    token (the CLI, older tests) is verified here as before. Either way the set the run is
    about to touch must be the set that was confirmed: an account sold meanwhile changes the
    fingerprint and the run is refused rather than run against the wrong stock (**B15**).

    For a queued run the set is the confirmed numbers its task carries, after the stable tier
    (:func:`held_to_what_was_confirmed`): the fingerprint covers what a sale, a hold or an offer
    changes, and what comes and goes by itself is each number's turn (finding 1 of the merge
    review, 2026-11-18).
    """
    from .settlement import SettlementRefused, account_set_hash, verify_confirm_token

    if confirm_set_hash:
        if confirm_set_hash != account_set_hash(eligible_phones):
            raise SettlementRefused(
                "The accounts changed since you confirmed. Preview the run again.",
                code="run.confirm_token_invalid",
            )
        return confirm_set_hash
    if not confirm_token:
        raise ConflictError(
            "A live run needs a confirmation token naming the exact accounts.",
            code="run.confirm_token_invalid",
        )
    verify_confirm_token(session, confirm_token, buyer_key=buyer_key, phones=eligible_phones)
    return account_set_hash(eligible_phones)


def _name_the_run_on_its_task(session: Session, run_id: int) -> None:
    """Write ``{"run_id": …}`` onto the ``sell_run`` task this run is running under.

    In the transaction that makes the run row, so ``GET /tasks/{id}`` names the run from the
    moment the run exists — while it is still talking to the buyer, not only when the worker
    writes its answer at the end. The Sell dialog follows its task by this alone (the audit's
    F7, 2026-11-18); it used to find "its" run by comparing the browser's clock with the run's
    ``started_at``, which on a hosted copy is two machines' clocks, and which a hand sale to the
    same buyer in the same minute also matched.

    Nothing to do outside the worker — a test, or the CLI, calls ``run_offers`` with no task.
    """
    from ..infra.models import Task
    from ..worker import current_task_id

    task_id = current_task_id()
    if task_id is None:
        return
    task = session.get(Task, task_id)
    if task is None or task.kind != "sell_run":
        return
    task.result = {**(task.result or {}), "run_id": run_id}


async def _open_the_selling_account(seller_phone: str):
    """Open the connected account a run will speak through — before the run row exists.

    The session lives under ``vault/sellers/<phone>.session``, the path ``sellers.py`` writes on
    connect; opening anything else connects as nobody.

    Three answers, because the failures need two different ones:

    * ``(client, None)`` — open, and this run's alone until it closes it.
    * :class:`~.sellers.SellerBusyError` **raised** — something else holds the account right now
      (a price pass, the books, a chat rescan). Nothing is written and nothing has been sent, so
      it goes to the worker, which gives the attempt back and queues the task again
      (``worker._execute``); the confirmation's fingerprint is on the task, so it survives the
      wait (the audit's K, 2026-11-18).
    * ``(None, exc)`` — any other reason it would not open: signed out elsewhere, Telegram asked
      for a wait, the exit is down. A wait in the queue would not change it, so the run writes
      its row and fails on it with the reason, as it always has.
    """
    from .sellers import SellerBusyError, open_seller

    try:
        return await open_seller(seller_phone), None
    except SellerBusyError:
        raise
    except Exception as exc:
        return None, exc


async def run_offers(
    *,
    buyer_key: str,
    phones: list[str],
    dry_run: bool = True,
    seller_phone: str | None = None,
    actor: str = "operator",
    limit: int | None = None,
    confirm_token: str | None = None,
    confirm_set_hash: str | None = None,
    confirmed_phones: list[str] | None = None,
    retry_tried: bool = False,
    sign_out_at_end: bool = False,
) -> RunOutcome:
    """Offer a batch, one account at a time (**D15**).

    ``confirmed_phones`` is what a queued live run carries beside its fingerprint: the numbers a
    person said yes to. With it the run offers those and only those, held to the stable tier at
    its start, and leaves the rest of the pre-flight to each number's turn
    (:func:`held_to_what_was_confirmed`). A run queued before it was carried is checked as it
    always was, against :func:`eligible` asked afresh.

    ``sign_out_at_end`` — the operator's choice in the selling modal — holds every sign-out
    until the last account has been offered, then signs out the accounts the buyer received
    and only those (:func:`_sign_out_the_batch`). Off, each account goes through the door on
    its own receipt, as it always has.

    A run is a ledger event before it is a Telegram event. The row exists before the first
    message and is *finished* — completed, stopped by the operator, or failed — whatever
    happens in between: nothing raised inside one account escapes the loop (`_offer_one`
    records it), and nothing raised around the loop leaves a ``running`` row behind, because
    the worker's retry of a failed task would start a second run over the same numbers, and a
    second run is a re-offer nobody asked for. The one Telegram act before the row is opening
    the connected account the run speaks through, which messages nobody; when something else
    is holding that account, no row is written and the task goes back to the queue
    (:func:`_open_the_selling_account`) — a wait, not a retry of a run.

    A live run opens the one-way door for **exactly the accounts it was confirmed for**, one
    at a time, for as long as each is being sold, and shuts it again after each — the same
    account-scoped window a hand-sale uses (`safety.defuse` / `safety.relock`). Safe mode
    therefore stays on; what stands between a reviewed dry run and a sale is the buyer's
    live-runs switch, the confirm token over this exact set, and the buyer's name typed into
    the modal — three deliberate acts, all in the app (**D48**).

    A country the buyer reports full is recorded and *skipped*, not fatal: the capacity row
    stops that country's remaining accounts at pre-flight and every other country goes on.
    """
    from . import safety

    # A rehearsal signs nothing out, at the end or otherwise.
    sign_out_at_end = sign_out_at_end and not dry_run

    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == buyer_key))
        if buyer is None:
            raise ConflictError(f"No buyer with the key {buyer_key!r}.")
        if not buyer.active:
            raise ConflictError(f"{buyer.display_name} is not active.")
        if buyer.peer_id is None:
            raise ConflictError(f"{buyer.display_name} has no pinned peer id (B13).")
        if not dry_run and not buyer.live_runs_enabled:
            raise ConflictError(
                f"Live runs are off for {buyer.display_name}. Turn them on from the Buyers page."
            )
        if not dry_run and not buyer.supports_automated_settlement:
            # Name the switch and where it lives, for the same reason the live-runs refusal
            # does. This used to read "is a mini-app buyer: settlement is manual in v1
            # (D20)", which stated a property of the buyer and a release — neither of them
            # something an operator can act on, and both of them wrong once the flag became
            # theirs to set. It is a switch, it is on the Buyers page, and it is per buyer.
            raise ConflictError(
                f"{buyer.display_name} is set to settle by hand. Let runs settle it from the "
                "Buyers page, or sell to it from Inventory."
            )

        # R5: refuse rather than convert stock into `unknown` during an outage.
        from .proxies import breaker_open

        tripped, why = breaker_open(session)
        if tripped:
            raise ConflictError(
                f"Proxy health check failed: {why}. Fix the exits before selling.",
                code="proxy.breaker_open",
            )
        # Not a refusal, and not nothing either: no exit proven, or none checked in a day. The
        # preview showed it; the run keeps it on its record, so a run that goes badly can be
        # read against what was known when it started (`docs/TODO.md`, finding 4).
        proxy_warning = why or None
        if proxy_warning:
            log.warning("run.proxy_warning", buyer=buyer_key, warning=proxy_warning)

        # What the run will actually touch, and why the rest of the ticked set will not go —
        # the same filter the preview showed, so the confirm token describes this set (B15).
        selected = phones[:limit] if limit else phones
        if not dry_run and confirm_set_hash and confirmed_phones is not None:
            # A queued run: the numbers a person confirmed, carried on its task. Asked afresh,
            # a verification gone stale or a wait run out while it queued refused the whole
            # run (the merge review, 2026-11-18, finding 1); held to the stable tier, those
            # are each number's turn to skip, and nothing outside the yes is ever offered.
            taken, skipped = held_to_what_was_confirmed(
                session, buyer, selected, confirmed_phones, retry_tried=retry_tried
            )
        else:
            taken, skipped = eligible(
                session, buyer, selected, retry_tried=retry_tried, dry_run=dry_run
            )
        eligible_phones = [account.phone for account in taken]

        token_hash = None
        if not dry_run:
            token_hash = confirmed_set_hash(
                session,
                buyer_key,
                eligible_phones,
                confirm_token=confirm_token,
                confirm_set_hash=confirm_set_hash,
            )

        # The run talks to the buyer *through the operator's own connected account*. Pick
        # the one named, or the first offers-capable one, and refuse cleanly if there is none
        # — otherwise the run connects as an unauthorised client and dies on the first
        # Telegram call with a cryptic "key is not registered". `sellers_for` is role- and
        # cooldown-aware, so a second connected account is real failover here, not decoration.
        from ..domain.states import SellerRole
        from .price_sync import sellers_for

        candidates = sellers_for(session, SellerRole.OFFERS)
        busy = sellers_running(session)
        if seller_phone:
            seller = next((s for s in candidates if s.phone == seller_phone), None)
        else:
            # *Whichever is free* — which the modal has always called this option, and which
            # only became true when runs could overlap. `sellers_for` knows about roles,
            # cooldowns and lost authorisations; it does not know who is mid-run. Without this,
            # starting a second run without naming an account would pick the default, find it
            # busy, and refuse — the one path an operator takes when they do not care which
            # account is used.
            seller = next((s for s in candidates if s.id not in busy), None)
        if seller is None:
            raise ConflictError(
                (
                    "No connected Telegram account to sell through. Connect one on Connects → "
                    "Telegram Accounts first."
                )
                if not seller_phone
                else f"{seller_phone} is not a connected, active account able to sell.",
                code="run.no_seller",
            )
        seller_phone = seller.phone

        # One live run per connected account (see `sellers_running`). Concurrency across
        # *different* accounts is the point — twenty German numbers through one and thirty
        # Venezuelan through another is two conversations in two chats — but the same account
        # twice is one chat with two scripts talking over each other.
        if seller.id in busy:
            raise ConflictError(
                f"{seller.label or seller.phone} is already selling — run #{busy[seller.id]} is "
                "still going. Pick another connected account, or wait for it to finish.",
                code="run.seller_busy",
            )

        markers = live_markers(session, buyer)
        version = rules_version(markers, buyer.dialogue)
        # Read while the session is open: `buyer` and `seller` are detached below, and every
        # offer this run writes has to carry the same attribution the run row does.
        buyer_id, peer_id, handle = buyer.id, buyer.peer_id, buyer.bot_handle
        seller_account_id = seller.id
        # The stable half of an inline button's label, for a buyer that only pays once it
        # has been told to look after the sign-out. Empty for everyone else, and an empty
        # label presses nothing.
        confirm_button = str((buyer.commands or {}).get("confirm_button") or "")
        transport = buyer.transport

    # Todo §29: refresh cross-computer offer marks from the hub before the first offer goes out
    # so any number another computer offered or sold since the preview is stopped free at
    # pre-flight. Offline-safe and bounded to 5s; never blocks a run when the hub is down.
    if not dry_run and eligible_phones:
        from . import hub_offers

        await asyncio.to_thread(
            hub_offers.refresh_for_phones_standalone, eligible_phones, timeout=5.0
        )

    # The connected account is opened **before** the run row exists (2026-11-18, the third read
    # of the audit's lines, its K). Opened after the row, inside the `try` below, an account
    # another task was holding — the hourly price pass, the books, a chat rescan, each up to
    # forty-five seconds a reply, none of which the balancer can see — failed the run after
    # thirty seconds with *"… It will be tried again."*, and nothing tried it again: the run
    # ended `failed`, the task `done`, the confirmation spent on a run that offered nothing.
    seller_client, opening_failed = await _open_the_selling_account(seller_phone)
    try:
        with session_scope() as session:
            run = SellRun(
                buyer_id=buyer_id,
                seller_account_id=seller_account_id,
                state=RunState.RUNNING,
                dry_run=dry_run,
                confirm_token_hash=token_hash,
                params={
                    "phones": eligible_phones,
                    "skipped": [
                        {"phone": phone, "reason": reason.text, "kind": reason.kind}
                        for phone, reason in skipped
                    ],
                    "limit": limit,
                    "retry_tried": retry_tried,
                    "sign_out_at_end": sign_out_at_end,
                    **({"proxy_warning": proxy_warning} if proxy_warning else {}),
                },
                candidate_count=len(eligible_phones),
                rules_version=version,
            )
            session.add(run)
            session.flush()
            run_id = run.id
            _name_the_run_on_its_task(session, run_id)
            audit.record(
                session,
                action="run.started",
                actor=actor,
                entity_type="run",
                entity_id=run_id,
                after={
                    "buyer": buyer_key,
                    "dry_run": dry_run,
                    "candidates": len(eligible_phones),
                    "skipped": len(skipped),
                    **({"proxy_warning": proxy_warning} if proxy_warning else {}),
                },
            )
    except BaseException:
        # The account's lock is process-wide: left held, every later opener of this account
        # would wait thirty seconds and fail, in places that have nothing to do with this one.
        if seller_client is not None:
            with contextlib.suppress(Exception):
                await seller_client.close()
        raise

    outcome = RunOutcome(run_id=run_id, buyer_key=buyer_key, dry_run=dry_run)
    #: One sign-in to a mini-app buyer's app for the whole run, opened on the first account
    #: and kept until the token is about to expire (2026-11-09). Each account used to mint a
    #: blob through Telegram, authenticate and re-read the membership and the permissions —
    #: four round trips before the number went over, all answering the same thing.
    miniapp_cache = None
    if transport is Transport.MINI_APP:
        from .miniapp_selling import MiniAppSessionCache

        miniapp_cache = MiniAppSessionCache()
    #: Who holds an account while this run is dialling it. Named after the run so that the
    #: stop it causes elsewhere reads *"in use by run 24"* instead of a bare "already
    #: leased" — the operator standing over a login-code read is told which job to wait for.
    #: Taken per account in `hold_for_the_offer`, given back below. Live runs only.
    lease_owner = f"run {run_id}"
    run_started = utcnow()
    peer = PinnedPeer(peer_id=peer_id, handle=handle)
    gateway = get_gateway()
    failure: str | None = None
    errors_in_a_row = 0
    account_faults_in_a_row = 0
    refusals_in_a_row: tuple[str, int] = ("", 0)
    blocked_in_a_row = 0
    unconfirmed_in_a_row = 0
    #: Set the moment the first account has been through, so the buyer's opening step — a
    #: reset the run has already performed — is not repeated for the rest.
    chat_opened = False
    #: With ``sign_out_at_end``: every account the buyer received, in the order it was handed
    #: over, waiting for the batch's sign-out — and which of them that sign-out has reached.
    held_for_the_end: list[OfferOutcome] = []
    reached_by_the_end: set[int] = set()
    try:
        if opening_failed is not None:
            # The account would not open for a reason a wait does not change. The run row
            # records it, as it always has (`except` below).
            raise opening_failed
        for phone in eligible_phones:
            if not dry_run:
                # The door opens for this account, now, for as long as selling it takes —
                # the run's own window, which only the run shuts (H, 2026-11-18).
                safety.defuse(phone, seconds=safety.RUN_ACCOUNT_SECONDS, owner=f"run:{run_id}")
            result = None
            try:
                result = await _offer_one(
                    gateway,
                    seller_client,
                    peer,
                    buyer_id,
                    run_id,
                    phone,
                    dry_run,
                    markers,
                    version,
                    actor,
                    seller_account_id=seller_account_id,
                    retry_tried=retry_tried,
                    chat_already_open=chat_opened,
                    lease_owner=None if dry_run else lease_owner,
                    miniapp_cache=miniapp_cache,
                )
                # One conversation, several accounts. Only what the buyer's own dialogue
                # marks `once_per_run` is skipped from here on; everything else still runs
                # for every number.
                chat_opened = True
                # One account through the door before the next one is offered. A batch that
                # handed over five numbers and then signed out five times would leave every
                # one of them live during the others' dialogues, which is the exact state
                # both buyers refuse to pay under. That is still the default; a run started
                # with `sign_out_at_end` is the operator choosing the other trade, knowingly
                # (`_sign_out_the_batch`).
                has_sale_reqs = (result.price_cents is not None and result.price_cents > 0) and (
                    (result.verification_seconds is not None and result.verification_seconds > 0)
                    or (buyer.verification_seconds is not None and buyer.verification_seconds > 0)
                )
                goes_through_the_door = (
                    not dry_run
                    and result.offer_id is not None
                    and result.verdict is not Verdict.DUPLICATE
                    and (
                        (result.verdict in DESTRUCTIVE_VERDICTS and has_sale_reqs)
                        or result.handover_ack
                    )
                    and not result.spent_with_this_buyer
                )
                if goes_through_the_door and sign_out_at_end:
                    # The operator chose one sign-out for the whole batch: this account stays
                    # with us, held out of every other run, until the last one has been offered.
                    held_for_the_end.append(result)
                    _hold_for_the_batch_sign_out(result.offer_id, run_id)
                    result.detail = "received — signed out when the batch ends"
                elif goes_through_the_door:
                    from .settlement import SettlementRefused, settle

                    try:
                        # Under this run's own hold on the account, not a second one: the
                        # sign-out dials the same session file the offer just used, and
                        # `settle` would otherwise be refused by the lease its own caller
                        # is holding.
                        settled = await settle(
                            result.offer_id, actor=actor, lease_owner=lease_owner
                        )
                        result.detail = f"settled: sale #{settled.sale_id}"
                        # Some buyers only look once they are told to. BOT - STAR holds the
                        # number, says "log out then use the button below", and pays
                        # nothing until both have happened — so the press belongs *here*,
                        # after the door closed, and not in the dialogue that ran before it.
                        await _confirm_after_sign_out(
                            seller_client, peer, confirm_button, result, run_id
                        )
                    except SettlementRefused as exc:
                        # The door refused. The verdict stands and the account is untouched —
                        # but if the buyer has acknowledged it, it is *held*, not sellable,
                        # and `_offer_one` has already said so. The offer waits for a human,
                        # and the row says why, so the console can too.
                        result.detail = f"settlement refused: {exc.message}"
                        result.settlement_refused = exc.code
                        _note_refusal(result.offer_id, exc.code, result.detail)
                        log.error("run.settlement_refused", phone=result.phone, error=exc.code)
            except Exception as exc:
                if result is not None:
                    # Past the offer, the failure is the door's, and the door's own rule
                    # stands: a sale that cannot be written stops the run rather than carrying
                    # on blind (`test_a_write_that_fails_never_falls_through_to_a_sign_out`).
                    raise
                # **One account's failure, not the run's** (WORKFLOWS §4.3, 2026-11-18). The
                # dialogue's own exceptions were always filed on the offer; the offer's
                # *database* steps — the pre-flight and the row, the filing of the verdict —
                # were not, and one error there left this loop, failed the run, left every
                # later number unoffered and, with the sign-out at the end of the batch, every
                # account already received held and signed in. Filed the way a dialogue that
                # threw is filed — held if the number had gone over — and the run goes on; two
                # in a row still stop it, below.
                result = _offer_raised(
                    run_id,
                    phone,
                    exc,
                    buyer_display=buyer.display_name,
                    dry_run=dry_run,
                    actor=actor,
                )
            finally:
                if not dry_run:
                    # The run's window, not a person's: a number sold by hand meanwhile keeps
                    # the window its queued sign-out is waiting on (H).
                    safety.relock(phone, owner=f"run:{run_id}")
                    # The account's turn is over — offer and settlement both. Anything else
                    # that wants to dial it (a login-code read, a verify, a scan) may.
                    verification.release_lease_held_by(phone, lease_owner)

            outcome.offers.append(result)
            # After the door, ask the buyer's chat whether it has handed anything back. TG
            # GET's spam refusal arrives as an *edit* of its receipt, seconds to a minute
            # after the sign-out — when the run used to be looking at the next number, and
            # nothing was listening (**D62**).
            if not dry_run:
                await _read_back(
                    seller_client,
                    peer,
                    buyer_id=buyer_id,
                    seller_account_id=seller_account_id,
                    run_id=run_id,
                    since=run_started,
                    outcome=outcome,
                    actor=actor,
                )
            # Publish the tally now, not at the end.
            #
            # Every counter on the run row — `offered`, `sold`, `duplicate`, `failed`,
            # `unknown`, `earned_cents` — used to be written once, after the loop. So while a
            # run was actually happening they all read **zero**, and the console's own header
            # said "0 of 3 offered · 1 sold · $0.90 pending": a sale it had already booked,
            # over a count that had not moved. Both numbers came from the same run row and
            # one of them was simply not being kept.
            #
            # It costs one short write per account, on a loop whose other steps are a
            # conversation with a bot.
            _publish_progress(run_id, outcome)
            # The buyer, not the account. One is enough: a bot under maintenance answers every
            # number the same way, and the two-in-a-row rules below would spend a second number
            # to learn what the first one already said (**D70**). A mini-app buyer says it of
            # the seller instead — not a member of its channel, throttled — and that is the
            # same stop, so the sentence names neither cause: `result.detail` does.
            if result.buyer_unavailable:
                outcome.stop_reason = "buyer_unavailable"
                failure = f"{buyer_key} is not taking numbers: {result.detail}"[:300]
                log.warning("run.stopped_buyer_unavailable", run_id=run_id, buyer=buyer_key)
                break

            # **A bad number is not a bad machine** (**D82**).
            #
            # This counted *every* error, on the reasoning that "one account's exit can be
            # down; two in a row is the seller's connection or the buyer". That is right about
            # the machine and wrong about the stock: everything that fails before the first
            # message is about the number itself — a session Telegram no longer registers, an
            # exit that will not carry a sign-in, other devices that would not go — and this
            # installation holds **1,064 dead accounts**. Two of them next to each other in a
            # batch is the ordinary case, not a signal. A run over 500 numbers stopped on the
            # first such pair with 498 left unoffered, which is the fault the operator reported
            # as *"when get 2 failed the selling automatically stop … I need don't be stop"*.
            #
            # So the two-in-a-row rule now counts only errors that are **not** the number's,
            # and the stock gets its own, far longer, rope below.
            errors_in_a_row = (
                errors_in_a_row + 1 if result.error and not result.account_fault else 0
            )
            if errors_in_a_row >= 2:
                outcome.stop_reason = "error"
                failure = f"stopped after two consecutive errors: {result.detail}"[:300]
                log.error("run.stopped_on_errors", run_id=run_id, error=failure)
                break

            # The rope, and why there is one at all.
            #
            # An account fault is skipped, not fatal — but *every* number failing to dial is
            # how a dead proxy pool, a pulled network cable or a locked vault looks from in
            # here, and walking 500 numbers into that produces 500 aborted offers and 500 log
            # lines instead of one stop. The threshold is deliberately far above what bad stock
            # produces: the worst real batch on this machine ran 8 dead numbers in a row.
            account_faults_in_a_row = (
                account_faults_in_a_row + 1 if result.error and result.account_fault else 0
            )
            if account_faults_in_a_row >= CONSECUTIVE_ACCOUNT_FAULTS:
                outcome.stop_reason = "stock"
                failure = (
                    f"stopped after {CONSECUTIVE_ACCOUNT_FAULTS} numbers in a row could not "
                    f"be dialled — check the exits and the vault: {result.detail}"
                )[:300]
                log.error("run.stopped_on_stock", run_id=run_id, error=failure)
                break

            # The door refusing the same way twice running is not two numbers' bad luck. A
            # vault directory gone read-only or a sign-out exit that died refuses every
            # account the same way, *after* each has been handed over — so without this the
            # run walked the whole batch into the buyer's hands, every account still live and
            # none of them paid.
            if result.settlement_refused:
                code, count = refusals_in_a_row
                refusals_in_a_row = (
                    (result.settlement_refused, count + 1)
                    if code == result.settlement_refused
                    else (result.settlement_refused, 1)
                )
            else:
                refusals_in_a_row = ("", 0)
            if refusals_in_a_row[1] >= 2:
                outcome.stop_reason = "settlement"
                failure = (
                    f"stopped after two sign-outs in a row were refused the same way "
                    f"({refusals_in_a_row[0]}): {result.detail}"
                )[:300]
                log.error("run.stopped_on_settlement", run_id=run_id, error=failure)
                break

            # Two hand-overs in a row the buyer did not confirm (**D135**, the owner's decision
            # of 2026-11-18). Each is held for a person and nothing is lost yet (**D98**) — but
            # the buyer may be signed in to both, and a buyer that has stopped answering the
            # way its markers read (a reworded receipt, a bot gone quiet after the code) will
            # answer the next number the same way. Counted over hand-overs only: a number
            # whose code never went says nothing about whether the buyer answers them, so it
            # neither counts nor starts the count again; one the buyer did answer — a receipt,
            # a sale, its own refusal — starts it again.
            if result.code_sent:
                unconfirmed_in_a_row = unconfirmed_in_a_row + 1 if result.unconfirmed else 0
            if unconfirmed_in_a_row >= 2:
                outcome.stop_reason = HANDOVERS_UNCONFIRMED
                failure = STOPPED_ON_UNCONFIRMED_HANDOVERS
                log.error("run.stopped_on_unconfirmed_handovers", run_id=run_id, error=failure)
                break

            # The same argument, for a refusal that is about the *seller* rather than the
            # account. TG GET answers every number with "📵 You are banned due to too many
            # incorrect code requests" once it has shut us out, and on 2026-08-25 four more
            # numbers went over after the first notice — each one spending that account's
            # single offer to this buyer (**B6**) for a reply that could not be anything
            # else. `blocked` never destroys anything, so nothing was lost but the offers;
            # this is what stops them being lost.
            blocked_in_a_row = blocked_in_a_row + 1 if result.verdict is Verdict.BLOCKED else 0
            if blocked_in_a_row >= 2:
                outcome.stop_reason = "blocked"
                failure = f"stopped after two blocked in a row: {result.detail}"[:300]
                log.error("run.stopped_on_blocked", run_id=run_id, error=failure)
                break
            # The operator asked it to stop. Checked *between* accounts, never inside one:
            # OPERATIONS §3 promises a run "finishes the current offer and halts, never
            # mid-settlement", and stopping halfway through the door is the one thing worse
            # than not stopping at all.
            stop_reason = _stop_requested(run_id)
            if stop_reason:
                outcome.stop_reason = stop_reason
                log.info("run.stopped", run_id=run_id, done=len(outcome.offers), reason=stop_reason)
                break
        # The batch's sign-out, before the listening below: what a buyer says about a
        # number it can now take over is what that listening is for.
        if held_for_the_end:
            await _sign_out_the_batch(
                held_for_the_end,
                reached_by_the_end,
                seller_client=seller_client,
                peer=peer,
                confirm_button=confirm_button,
                run_id=run_id,
                actor=actor,
                outcome=outcome,
            )
        # The last account has nobody after it whose turn would read its refusal back, so
        # the run stays on the chat a little longer before it ends (**D62**).
        if not dry_run and seller_client is not None and _awaiting_the_buyers_word(outcome):
            await _listen_after_the_last(
                seller_client,
                peer,
                buyer_id=buyer_id,
                seller_account_id=seller_account_id,
                run_id=run_id,
                since=run_started,
                outcome=outcome,
                actor=actor,
            )
    except Exception as exc:
        outcome.stop_reason = "error"
        failure = str(exc)[:300] or exc.__class__.__name__
        log.error("run.failed", run_id=run_id, buyer=buyer_key, error=failure)
    finally:
        if seller_client is not None:
            with contextlib.suppress(Exception):
                await seller_client.close()
        if miniapp_cache is not None:
            with contextlib.suppress(Exception):
                await miniapp_cache.close()
        if not dry_run:
            # Belt and braces: every window this run opened is shut, and every account it
            # held is given back, crash or no crash. Both are owner-checked no-ops for the
            # accounts whose turn ended cleanly above.
            for phone in eligible_phones:
                safety.relock(phone, owner=f"run:{run_id}")
                verification.release_lease_held_by(phone, lease_owner)
            # Whatever the end-of-batch sign-out did not reach — an emergency stop, a crash —
            # says so on its row, so the operator signs it out by hand rather than finding an
            # account the buyer has, still live with us, and no word of why.
            for result in held_for_the_end:
                if result.offer_id not in reached_by_the_end:
                    _batch_sign_out_missed(result.offer_id, run_id)

    with session_scope() as session:
        run = session.get(SellRun, run_id)
        assert run is not None
        if run.state is RunState.STOPPED and run.stop_reason == "emergency_stopped":
            # `request_stop(emergency=True)` wrote the ending already; the loop only reads
            # the flag between accounts, so a stop that landed during the end-of-batch
            # sign-out or the listen never reached `outcome` and was finalised here as
            # *completed* — "Ran to the end of the list" over nine accounts the sign-out
            # never reached. What the operator did stands.
            pass
        elif outcome.stop_reason == "completed":
            run.state = RunState.COMPLETED
            run.stop_reason = outcome.stop_reason
        elif outcome.stop_reason == "error":
            run.state = RunState.FAILED
            run.params = {**(run.params or {}), "error": failure}
            run.stop_reason = outcome.stop_reason
        else:
            run.state = RunState.STOPPED
            run.stop_reason = outcome.stop_reason
        # From the offers, not from what this loop held in memory (§257). The two agree about
        # everything the run itself decided — every offer it makes is a row — and the offers
        # also carry what a buyer said *during* the run about a number the run had already
        # passed: a credit read by the five-minute sync, a refusal read back. The tally in
        # memory would write over that; the rows cannot.
        counts = recount(session, run)
        run.ended_at = utcnow()
        audit.record(
            session,
            action="run.finished" if run.state is not RunState.FAILED else "run.failed",
            actor=actor,
            entity_type="run",
            entity_id=run_id,
            after={
                "counts": counts,
                "earned_cents": run.earned_cents,
                "stop": outcome.stop_reason,
                "error": failure,
            },
        )
        earned_cents = run.earned_cents

    log.info(
        "run.finished",
        run_id=run_id,
        buyer=buyer_key,
        dry_run=dry_run,
        state=str(run.state),
        counts=str(counts),
        earned_cents=earned_cents,
    )
    return outcome


def _hold_for_the_batch_sign_out(offer_id: int, run_id: int) -> None:
    """Keep an account the buyer has received out of every other run until this one's
    end-of-batch sign-out reaches it.

    A receipt already parks the account as *held* (``awaiting sign-out``); a buyer that answers
    with a sale outright leaves it ``sellable`` until the door, which is a moment here and the
    rest of the batch with ``sign_out_at_end`` — long enough for another run to pick it up.
    """
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        if offer is None:
            return
        account = session.scalar(select(Account).where(Account.phone == offer.account_phone))
        if account is None or account.availability in (
            Availability.SOLD,
            Availability.QUARANTINED,
        ):
            return
        account.availability = Availability.HELD
        account.held_reason = f"handed over in run #{run_id}; signed out when the batch ends"
        account.updated_at = utcnow()
    _append_transcript_note(offer_id, "received — held for the sign-out at the end of this batch")


def _still_owed_a_sign_out(offer_id: int) -> bool:
    """Is this offer still one the door may take, now that the batch is over?

    Asked again rather than remembered: the buyer may have answered since the receipt — a
    refusal read back mid-batch, a duplicate — and the door's own rule
    (``check_sign_out_eligibility``) is the one that decides, here as everywhere.
    """
    from .settlement import check_sign_out_eligibility

    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        if offer is None or offer.signed_out or offer.state is not OfferState.NEEDS_ATTENTION:
            return False
        return check_sign_out_eligibility(session, offer).eligible


async def _sign_out_the_batch(
    held: list[OfferOutcome],
    reached: set[int],
    *,
    seller_client,
    peer: PinnedPeer,
    confirm_button: str,
    run_id: int,
    actor: str,
    outcome: RunOutcome,
) -> None:
    """The end-of-batch sign-out: every account the buyer received in this run, one after
    another, once the last account has been offered.

    The operator's choice, per run, in the selling modal. The default is still one account
    through the door on its own receipt, and **D29** is why: TG-LioN, TG GET and BOT - STAR
    verify and pay only once our session is gone, so an account that waits here waits for its
    money too, and a buyer that checks quickly may refuse it as not logged out.

    **Only what the buyer received.** A refusal, a duplicate, a failure or anything the buyer
    took back mid-batch is asked again (:func:`_still_owed_a_sign_out`) and left signed in.
    Each sign-out is the same ``settle`` the inline path calls — the sale written, the archive
    verified, the session file kept — with the account's own safety window opened around it,
    and the buyer's confirm button pressed after it, exactly as on a receipt.

    An emergency stop halts it between accounts like the loop: what it did not reach is left
    *held* and says so (``_batch_sign_out_missed``), for a sign-out by hand. An ordinary stop
    does not — the accounts are already the buyer's, and the sign-out is what pays for them.
    """
    from . import safety
    from .settlement import SettlementRefused, settle

    for result in held:
        if _stop_requested(run_id) == "emergency_stopped":
            log.warning("run.batch_sign_out_halted", run_id=run_id)
            return
        offer_id = result.offer_id
        assert offer_id is not None
        reached.add(offer_id)
        if not _still_owed_a_sign_out(offer_id):
            result.detail = "left signed in — the buyer did not keep it"
            _append_transcript_note(
                offer_id, "left signed in at the end of the batch — the buyer did not keep it"
            )
            continue
        safety.defuse(result.phone, seconds=safety.OPERATION_SECONDS, owner=f"run:{run_id}")
        try:
            settled = await settle(offer_id, actor=actor)
            result.detail = f"settled: sale #{settled.sale_id}"
            await _confirm_after_sign_out(seller_client, peer, confirm_button, result, run_id)
        except SettlementRefused as exc:
            result.detail = f"settlement refused: {exc.message}"
            _note_refusal(offer_id, exc.code, result.detail)
            log.error("run.settlement_refused", phone=result.phone, error=exc.code)
        except Exception as exc:
            # One account's failure must not leave the rest of the batch live with us.
            result.detail = f"sign-out failed: {str(exc)[:200] or exc.__class__.__name__}"
            _note_refusal(offer_id, "settlement.failed", result.detail)
            log.error("run.batch_sign_out_failed", phone=result.phone, error=result.detail)
        finally:
            safety.relock(result.phone, owner=f"run:{run_id}")
        _publish_progress(run_id, outcome)


def _batch_sign_out_missed(offer_id: int | None, run_id: int) -> None:
    """The run ended before its end-of-batch sign-out reached this account."""
    if offer_id is None:
        return
    detail = (
        f"run #{run_id} ended before its end-of-batch sign-out reached this account — "
        "the buyer has it and it is still signed in; sign it out by hand"
    )
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        if offer is None or offer.signed_out:
            return
        offer.error_code = "settlement.batch_sign_out_missed"
        offer.error_detail = detail[:500]
        account = session.scalar(select(Account).where(Account.phone == offer.account_phone))
        if account is not None and account.availability is Availability.HELD:
            account.held_reason = detail[:200]
    _append_transcript_note(offer_id, detail)


def _note_refusal(offer_id: int, code: str, detail: str) -> None:
    """Write the door's refusal onto the offer, so the console and the review queue can
    show *why* an acknowledged hand-over is still waiting on a person."""
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        if offer is None:
            return
        offer.error_code = code
        offer.error_detail = detail[:500]


def request_stop(
    session: Session, run_id: int, *, actor: str = "operator", emergency: bool = False
) -> SellRun:
    """Ask a run to stop after the account it is on, or immediately halt on emergency.

    OPERATIONS §3's incident playbook opens with *"A live run is behaving strangely. Stop
    it."* — and there was nothing to stop it with: no endpoint, no flag, and `run_state`
    carrying `stopping`/`stopped` values that nothing ever set. The run reads this between
    accounts, so the current one finishes its settlement rather than being abandoned
    half-way through the door. Emergency stop marks the run stopped at once and cancels the
    offers that have not yet reached the buyer.

    **An emergency stop still never lands mid-settlement.** The loop reads the flag between
    accounts, so the number currently in the door finishes going through it; abandoning an
    account half-way is the one outcome worse than selling one more (OPERATIONS §3). What
    emergency adds over an ordinary stop is that the run is marked stopped immediately — so
    a run whose process has already died does not sit in ``stopping`` for ever — and that
    every offer still waiting its turn is aborted and its account handed back to stock.
    """
    run = session.get(SellRun, run_id)
    if run is None:
        raise ConflictError(f"No run {run_id}.")
    if run.state in (RunState.COMPLETED, RunState.STOPPED, RunState.FAILED):
        return run
    if emergency:
        run.state = RunState.STOPPED
        run.stop_reason = "emergency_stopped"
        # From a query, not from ``run.offers``: there is no such relationship on SellRun, and
        # reaching for one raised `AttributeError` before anything was stopped at all — the
        # endpoint answered 500 and the run carried on selling.
        released: list[str] = []
        for offer in session.scalars(select(Offer).where(Offer.run_id == run_id)):
            if offer.state in TERMINAL_OFFER_STATES:
                continue
            # Only what has not yet been put in front of the buyer. An offer past pre-flight
            # may already have handed the number over, and aborting its row would lose the
            # one record that says so.
            if offer.stage not in (OfferStage.QUEUED, OfferStage.PREFLIGHT, None):
                continue
            offer.state = OfferState.ABORTED
            offer.stage = OfferStage.DONE
            offer.stage_at = utcnow()
            offer.settled_at = utcnow()
            # `Verdict` has no ``aborted`` member and the column validates its strings, so the
            # old value raised `LookupError` on flush. ``stopped`` is the verdict that means
            # exactly this, and it is not destructive.
            offer.verdict = Verdict.STOPPED
            # `Offer` has no ``stop_reason`` column; assigning one wrote a transient attribute
            # that never reached the database. These two are what the console already reads.
            offer.error_code = "run.emergency_stopped"
            offer.error_detail = "the operator stopped this run with the emergency stop"
            account = session.scalar(select(Account).where(Account.phone == offer.account_phone))
            if account is not None and account.availability is Availability.OFFERED:
                account.availability = Availability.SELLABLE
                account.updated_at = utcnow()
                released.append(offer.account_phone)
        audit.record(
            session,
            action="run.emergency_stopped",
            actor=actor,
            entity_type="run",
            entity_id=run_id,
            after={"state": RunState.STOPPED.value, "released": released},
        )
    else:
        run.state = RunState.STOPPING
        run.stop_reason = "stop_requested"
        audit.record(
            session,
            action="run.stop_requested",
            actor=actor,
            entity_type="run",
            entity_id=run_id,
            after={"state": RunState.STOPPING.value},
        )
    return run


#: Run states where work is still believed to be happening. The same set the board, the
#: console, Inventory's *Live runs* badge and ``sellers.delete`` read — named once here so
#: startup recovery below cannot drift from the thing it is recovering.
#:
#: ``stopped`` is not in it, and a ``stopped`` row with no ``ended_at`` — an emergency stop
#: whose thread is finishing the number in the door — still holds its account
#: (`sellers_running`). Startup recovery closes that one too (2026-11-18).
LIVE_RUN_STATES = (RunState.QUEUED, RunState.RUNNING, RunState.PAUSED, RunState.STOPPING)


def recount(session: Session, run: SellRun) -> dict[str, int]:
    """Write the run's counters from its offers as they stand now. Returns the verdict tally.

    **One arithmetic, three writers** (§257): the run's own closing block, the startup recovery
    of a run whose process died, and a buyer's *later* word landing on a run that has already
    ended. The third is why this exists. A buyer does not answer on the run's clock — TG-LioN
    credits eighteen hours after its receipt, TG GET can edit a receipt into a spam refusal a
    minute after the run has moved on — and reconciliation writes that answer onto the offer.
    Nothing carried it to the run, so a run's ``sold`` said what the buyer had said *by the time
    the run finished*: for TG-LioN, nothing, for ever. On this machine, 2026-09-18: 30 runs, a
    stored ``sold`` totalling 3, and 31 of their offers since credited.

    Every offer a run makes is a row — a pre-flight stop writes an ``aborted`` one — so the
    count of rows is what ``len(outcome.offers)`` always said, and the verdicts are the ones the
    run wrote plus whatever the buyer said since.

    ``earned_cents`` is read from the **sale** where one stands. A credit that matches the
    booked price leaves ``offer.price_cents`` as the run left it — NULL on a TG-LioN hand-over,
    whose receipt the run classifies as *unknown* — so the offer alone would count the sale and
    none of its money. A refused sale earned nothing, whatever its offer says; an offer the run
    classified as sold and that never reached the door has only its own price to go on.
    """
    offers = session.scalars(select(Offer).where(Offer.run_id == run.id)).all()
    counts: dict[str, int] = {}
    for offer in offers:
        if offer.verdict is not None:
            counts[offer.verdict.value] = counts.get(offer.verdict.value, 0) + 1
    sold = [offer for offer in offers if offer.verdict is Verdict.SOLD]
    # The newest sale per offer, which is also what the migration's SQL takes (`max(id)`).
    sales = (
        {
            sale.offer_id: sale
            for sale in session.scalars(
                select(Sale).where(Sale.offer_id.in_([o.id for o in sold])).order_by(Sale.id)
            )
        }
        if sold
        else {}
    )

    # The sale's *net* — its booked figure plus every correction (**B19**), the arithmetic the
    # Sales page has always shown. A credit that differs from its receipt is one of those
    # corrections, and so is the operator's own; neither is ever written into `price_cents`.
    adjusted: dict[int, int] = (
        dict(
            session.execute(
                select(SaleAdjustment.sale_id, func.sum(SaleAdjustment.delta_cents))
                .where(SaleAdjustment.sale_id.in_([sale.id for sale in sales.values()]))
                .group_by(SaleAdjustment.sale_id)
            ).all()  # type: ignore[arg-type]
        )
        if sales
        else {}
    )

    def money(offer: Offer) -> int:
        sale = sales.get(offer.id)
        if sale is None:
            return offer.price_cents or 0
        if sale.rejected_at is not None:
            return 0
        return (sale.price_cents or 0) + int(adjusted.get(sale.id, 0))

    run.offered = len(offers)
    run.sold = len(sold)
    run.duplicate = counts.get("duplicate", 0)
    run.failed = counts.get("failed", 0) + counts.get("rejected", 0)
    run.unknown = counts.get("unknown", 0)
    run.earned_cents = sum(money(offer) for offer in sold)
    return counts


def booked_by_run(session: Session, run_ids: list[int]) -> dict[int, tuple[int, int]]:
    """``{run_id: (sales, cents)}`` — what each run actually handed over and booked.

    One aggregate for the whole list rather than a query per row, and **one definition** of
    the figure — the board, the console, the Dashboard's last run and the bell all read this.
    The console used to compute it in the browser, from the offers it happened to be holding,
    with a comment explaining why it could not use ``run.sold``; the Dashboard never got the
    same treatment and printed ``0/1 sold`` over a sale. Two screens answering one question
    have to answer it the same way, so the answer is computed here. (The bell kept a copy of
    this query of its own until §271.)

    **A refused sale is not booked** (**D62**, §271). The buyer's word outranks our sign-out:
    an account the buyer handed back keeps its sale row, stamped ``rejected_at``, and earns
    nothing — which is what :func:`recount` has said since §257. Counted here, the console read
    *1 sold · $1.20 pending* over one $0.60 sale, and the bell said *1 booked · 1 failed* about
    one account.
    """
    if not run_ids:
        return {}
    rows = session.execute(
        select(
            Offer.run_id,
            func.count(Sale.id),
            # Net of corrections (**B19**) — see `ledger.net_sql`.
            func.coalesce(func.sum(ledger.net_sql()), 0),
        )
        .join(Sale, Sale.offer_id == Offer.id)
        .where(Offer.run_id.in_(run_ids), Sale.rejected_at.is_(None))
        .group_by(Offer.run_id)
    ).all()
    return {int(run_id): (int(count), int(cents)) for run_id, count, cents in rows}


def follow_late_verdicts(session: Session, offer_ids) -> list[int]:
    """Recount every *finished* run one of these offers belongs to. Returns the runs that moved.

    A run still going is left to its own task, which writes its counters after every account;
    its closing block recounts from the offers, so a word that lands mid-run is in the final
    tally all the same. Offers with no run — a sale rebuilt from a buyer's chat — are nobody's.
    """
    ids = [offer_id for offer_id in offer_ids if offer_id is not None]
    if not ids:
        return []
    run_ids = set(
        session.scalars(
            select(Offer.run_id).where(Offer.id.in_(ids), Offer.run_id.is_not(None))
        ).all()
    )
    if not run_ids:
        return []
    moved: list[int] = []
    for run in session.scalars(
        select(SellRun).where(SellRun.id.in_(run_ids), SellRun.state.notin_(LIVE_RUN_STATES))
    ):
        before = (run.offered, run.sold, run.duplicate, run.failed, run.unknown, run.earned_cents)
        recount(session, run)
        after = (run.offered, run.sold, run.duplicate, run.failed, run.unknown, run.earned_cents)
        if after != before:
            moved.append(run.id)
            log.info(
                "run.recounted",
                run_id=run.id,
                sold=run.sold,
                failed=run.failed,
                unknown=run.unknown,
                earned_cents=run.earned_cents,
            )
    return moved


def recover_abandoned_runs() -> list[int]:
    """Startup recovery: close the runs a dead process left standing.

    A run's ending is written by the run's **own task**, in the block after its loop. A process
    that dies mid-run never reaches it — a power cut here (the reason `todo.md` keeps a live checkpoint), or
    the window closed — so the row keeps whatever live state it held and nothing ever looks at
    it again. §211 gave back the leases such a death leaves behind and §212 the half-finished
    settlements; the run row itself was the one thing with no owner.

    **It is not cosmetic.** A live run state is read in four places, and every one of them goes
    on believing it: the board and the console poll it every 1.5s for ever, Inventory badges a
    pulsing *Live runs · 1* that never goes out, and ``sellers.delete`` refuses to remove the
    connected Telegram account while one stands — *"A sale (run 25) is still using …. Let it
    finish, or stop it, then delete the account."* Neither is possible. *Stop* asks a process
    that is gone, and ``request_stop`` on a run already `stopping` sets it to `stopping` again.
    On this installation run 25 stood for **nineteen hours** after its last offer settled, with
    all four of its accounts long since resolved.

    Safe to do at startup for exactly the reason account leases are (**worker.recover_stale_leases**):
    one app, one data directory, one port — a run in flight when *this* process starts belonged
    to a process that no longer exists.

    **And an emergency stop that never wrote its ending** (2026-11-18). The stop marks the row
    ``stopped`` at once and leaves ``ended_at`` to the run's own closing block, so that the
    account stays held while the thread finishes the number in the door (`sellers_running`).
    A process that died in that window left the row ``stopped`` with no ending, and this pass
    selected only :data:`LIVE_RUN_STATES` — so the connected account read *already selling —
    run #N* for good, every run through it was refused (``run.seller_busy``), and so was a
    recovery pass (``POST /sell/recovery``). Such a row is closed here as well, and keeps the
    reason the operator gave it.

    Two details, both of which are the difference between closing the row and closing it
    honestly:

    * **The counters are recomputed from the offers.** ``_publish_progress`` writes them after
      each account and the closing block writes the final tally, so an abandoned run
      under-reports itself: run 25's row read `0 sold · 4 unknown` over three settled sales.
      The offers carry the verdicts, so the same arithmetic the closing block does is done here.
    * **``ended_at`` is the last thing the run actually did**, not now. Stamping ``utcnow()``
      would draw a nineteen-hour run on the board. Its newest offer is the last moment the run
      is known to have been alive; a run that died before making one falls back to its start.

    Returns the ids closed, for the startup line.
    """
    from sqlalchemy import and_, or_

    with session_scope() as session:
        runs = session.scalars(
            select(SellRun).where(
                or_(
                    SellRun.state.in_(LIVE_RUN_STATES),
                    # Not one of the live states, and still holding its account: the same
                    # test `sellers_running` and `runs_in_flight` make, read where it is
                    # known that no process is left to write the ending.
                    and_(SellRun.state == RunState.STOPPED, SellRun.ended_at.is_(None)),
                )
            )
        ).all()
        closed: list[int] = []
        for run in runs:
            offers = session.scalars(select(Offer).where(Offer.run_id == run.id)).all()
            last = [
                stamp
                for offer in offers
                for stamp in (offer.settled_at, offer.stage_at, offer.replied_at, offer.queued_at)
                if stamp is not None
            ]
            was = str(run.state)
            halted = run.state is RunState.STOPPED
            run.state = RunState.STOPPED
            # Not `stop_requested`, even where that is what the row already said: a run the
            # operator asked to stop is one that finishes the account it is on and then ends
            # itself, and this one did neither. The audit keeps `run.stop_requested` where it
            # happened, so nothing about what was asked is lost by saying what occurred.
            #
            # An emergency stop is different: it *is* what occurred — the row was stopped by
            # the operator before the process went — and its reason is what the console and
            # the board name the ending by (`_stop_requested`). Only its date was missing.
            if not halted or not run.stop_reason:
                run.stop_reason = "interrupted"
            # The counters from the offers — `recount`, the same arithmetic the closing block
            # and a buyer's later word use. It used to be written out here a second time,
            # "only because the outcome object this would have read is gone with the process",
            # and the copy counted money off the offer, where a matched credit never writes it.
            counts = recount(session, run)
            run.ended_at = max(last) if last else run.started_at
            audit.record(
                session,
                action="run.interrupted",
                actor="system",
                entity_type="run",
                entity_id=run.id,
                after={
                    "was": was,
                    "counts": counts,
                    "ended_at": run.ended_at.isoformat() if run.ended_at else None,
                },
            )
            closed.append(run.id)
        if closed:
            log.warning("startup.runs_interrupted", ids=",".join(str(i) for i in closed))
        return closed


def _publish_progress(run_id: int, outcome) -> None:
    """Write what the run has done **so far** onto its own row.

    Called after every account, so a screen watching a live run sees it move. Deliberately
    only the counters: `state`, `stop_reason` and `ended_at` are the ending's business and
    writing them here would make a run that is still going look finished.

    Best-effort. A run must never fail because a progress write did — the accounts are the
    work, this is the commentary — so a failure is logged and the loop carries on.
    """
    try:
        counts = outcome.counts()
        with session_scope() as session:
            run = session.get(SellRun, run_id)
            if run is None:  # pragma: no cover - defensive
                return
            run.offered = len(outcome.offers)
            run.sold = counts.get("sold", 0)
            run.duplicate = counts.get("duplicate", 0)
            run.failed = counts.get("failed", 0) + counts.get("rejected", 0)
            run.unknown = counts.get("unknown", 0)
            run.earned_cents = outcome.earned_cents
    except Exception as exc:  # pragma: no cover - commentary must not stop the work
        log.info("run.progress_write_failed", run_id=run_id, error=str(exc))


#: Seconds between read-backs while a run listens after its last account (**D62**). One
#: history read of one bot chat each; the window itself is `run_listen_seconds`.
LATE_VERDICT_POLL_SECONDS = 10


async def _read_back(
    seller_client,
    peer: PinnedPeer,
    *,
    buyer_id: int,
    seller_account_id: int | None,
    run_id: int,
    since,
    outcome: RunOutcome,
    actor: str,
) -> bool:
    """Read the buyer's chat back and carry any refusal into the run's own tally (**D62**).

    The offer rows are changed by `refusals.apply`, on the record; what is done here is the
    run's in-memory outcome, which is what the counters are published from and what the
    ending writes. Returns whether anything changed.
    """
    from . import refusals

    refused = set(
        await refusals.read_back(
            seller_client,
            peer,
            buyer_id=buyer_id,
            seller_account_id=seller_account_id,
            run_id=run_id,
            since=since,
            actor=actor,
        )
    )
    changed = False
    for offer in outcome.offers:
        if offer.phone in refused and offer.verdict is not Verdict.REJECTED:
            offer.verdict = Verdict.REJECTED
            offer.price_cents = 0
            offer.detail = "refused by the buyer after the hand-over"
            changed = True
    if changed:
        _publish_progress(run_id, outcome)
    return changed


def _awaiting_the_buyers_word(outcome: RunOutcome) -> bool:
    """Any account handed over whose verdict is still the buyer's to give."""
    return any(o.handover_ack and o.verdict is Verdict.UNKNOWN for o in outcome.offers)


async def _listen_after_the_last(
    seller_client,
    peer: PinnedPeer,
    *,
    buyer_id: int,
    seller_account_id: int | None,
    run_id: int,
    since,
    outcome: RunOutcome,
    actor: str,
) -> None:
    """Stay on the chat after the last account: read back now, then every few seconds until
    the listening window closes, the operator asks for a stop, or nothing is left to hear."""
    listen_for = max(0, int(get_settings().run_listen_seconds))
    loop = asyncio.get_running_loop()
    deadline = loop.time() + listen_for
    kwargs = {
        "buyer_id": buyer_id,
        "seller_account_id": seller_account_id,
        "run_id": run_id,
        "since": since,
        "outcome": outcome,
        "actor": actor,
    }
    await _read_back(seller_client, peer, **kwargs)
    while (
        loop.time() < deadline
        and _awaiting_the_buyers_word(outcome)
        and not _stop_requested(run_id)
    ):
        await asyncio.sleep(min(LATE_VERDICT_POLL_SECONDS, max(0.0, deadline - loop.time())))
        await _read_back(seller_client, peer, **kwargs)


def _stop_requested(run_id: int) -> str | None:
    """The reason this run has been asked to stop, or ``None`` to carry on.

    Read in its own transaction — the run's own session is long gone.

    **`stopped` counts as well as `stopping`.** An emergency stop marks the run stopped at
    once, and this only recognised `stopping`: the operator pressed the button, the row said
    *stopped*, and the loop went on handing over every remaining account because the one
    state that meant "halt now" was the one state it did not look for.

    Returning the reason rather than a bare flag is what lets the run close under the reason
    it was actually stopped for; the closing block overwrote `emergency_stopped` with
    `stopped_by_operator` and the record of an emergency was lost.
    """
    with session_scope() as session:
        run = session.get(SellRun, run_id)
        if run is None or run.state not in (RunState.STOPPING, RunState.STOPPED):
            return None
        return run.stop_reason or "stopped_by_operator"


def _reaches_inside_an_offer(reason: str | None) -> bool:
    """Whether a stop cancels inside an offer whose number has already gone (**D130**).

    The owner's decision of 2026-11-18. Before the number goes out, either stop keeps it back
    (review S4). After, an ordinary stop — *Stop after this account* — lets the account finish
    as a run nobody stopped would: the code, the receipt, the sign-out; the run stops before
    the next number. It used to hold the code back too, so the buyer had been shown a number it
    would answer *already exists* to next time (B6) and nobody sold it. Only the emergency stop
    still reaches in: a code it finds held is kept back.
    """
    return reason == "emergency_stopped"


async def _confirm_after_sign_out(
    seller_client, peer: PinnedPeer, button: str, result: OfferOutcome, run_id: int
) -> None:
    """Tell a buyer to look, now that our session is gone.

    BOT - STAR acknowledges a number and then waits: *"To confirm the account, please log out
    then return to the bot and use the button below"*. The button is the whole hand-over's
    last step, and it cannot happen inside the dialogue, because the dialogue runs before
    settlement and settlement is what signs the account out.

    Deliberately best-effort. By the time this runs the sale is written, the archive is
    verified and the credential is already destroyed — so a press that fails costs a delay,
    not an account, and raising here would turn a completed sale into a failed one. The
    operator can press it by hand, and the buyer confirms on its own schedule anyway. What
    matters is that the transcript says which happened.

    The label is matched by **prefix**: this buyer writes the price into the button
    (`You will get 0.32$`), so the exact text is not knowable until the receipt arrives.

    **The newest message that names this number** (2026-11-18). History comes oldest first,
    and the first *You will get* button in it was pressed — another number's whenever an
    older receipt was still in the last twenty messages, and this number's own earlier
    receipt when it had been offered before. So the press reads newest first and takes only a
    bubble whose words name this number; with none, nothing is pressed and the row says so.
    """
    # The offer id is only needed to write the note; it must never gate the press itself.
    if not button or seller_client is None:
        return
    names_this_number = re.compile(rf"(?<!\d){re.escape(result.phone.lstrip('+'))}(?!\d)")
    pressed: str | None = None
    try:
        for message in reversed(await seller_client.history(peer, limit=20)):
            if message.outgoing or not names_this_number.search(message.text or ""):
                continue
            hit = next((b for b in message.buttons if b.startswith(button)), None)
            if hit is None:
                continue
            await seller_client.click(peer, message.id, hit)
            pressed = hit
            break
    except Exception as exc:
        # Never fail a settled sale over a button: the credential is already gone.
        log.error(
            "run.confirm_press_failed", phone=result.phone, run_id=run_id, error=str(exc)[:200]
        )
        _append_transcript_note(result.offer_id, f"confirm button not pressed: {str(exc)[:160]}")
        return

    if pressed is None:
        log.warning("run.confirm_button_missing", phone=result.phone, run_id=run_id, want=button)
        _append_transcript_note(
            result.offer_id,
            f"no {button!r} button found after signing out; press it by hand to confirm",
        )
        return

    # The label is the quote, so it is worth keeping verbatim.
    log.info("run.confirm_pressed", phone=result.phone, run_id=run_id, button=pressed)
    _append_transcript_note(result.offer_id, f"pressed {pressed!r} after signing out")
    result.detail = f"{result.detail}; confirmed with {pressed!r}"


def _append_transcript_note(offer_id: int | None, text: str) -> None:
    """One more line on an offer's transcript, after the dialogue has finished with it."""
    if offer_id is None:
        return
    with session_scope() as session:
        row = session.scalar(select(Transcript).where(Transcript.offer_id == offer_id))
        if row is None:
            return
        messages = list(row.messages or [])
        messages.append({"direction": "system", "text": text, "at": utcnow().isoformat()})
        row.messages = messages


def _handover_acknowledged(transcript: list[dict], phone: str) -> BuyerEvent | None:
    """The buyer's own acknowledgement that it is holding **this** number.

    Searched across the whole exchange rather than the final line: TG GET acknowledges
    mid-script and whatever `await_final` picks up afterwards would otherwise hide it.

    The phone must match. An unprompted `Congrats` about a different account can land in the
    same window — both bots confirm without being asked — and reading that as a receipt for
    the account in hand would sign out the wrong credential.

    Read with the line's buttons, where the transcript kept them: BOT - STAR's receipt carries
    its price on one (`You will get 0.32$`) and nowhere in its words.
    """
    for entry in transcript or []:
        if entry.get("direction") != "in":
            continue
        event = parse_event(entry.get("text") or "", entry.get("buttons") or ())
        if event is not None and event.kind is EventKind.RECEIVED and event.phone == phone:
            return event
    return None


def _upsert_transcript(
    session: Session, offer_id: int, messages: list[dict], raw_reply: str | None = None
) -> None:
    """One transcript per offer, written as it grows rather than only at the end.

    It used to be inserted once, after the dialogue finished — so while a run was actually
    talking to a buyer there was nothing to read, and a five-minute wait for a receipt looked
    exactly like a hang. The rows are a handful of short messages, so rewriting the JSON on each
    stage costs nothing and makes the timeline live.
    """
    row = session.scalar(select(Transcript).where(Transcript.offer_id == offer_id))
    if row is None:
        session.add(
            Transcript(offer_id=offer_id, messages=list(messages), raw_reply=raw_reply or "")
        )
        return
    row.messages = list(messages)
    if raw_reply is not None:
        row.raw_reply = raw_reply


def _file_dial_refusal(phone: str, exc: BaseException, *, actor: str) -> bool:
    """File what Telegram said about the account when the run's dial was refused — at once,
    so the number is in its tab (Dead, Banned, Frozen) rather than back in Sellable until the
    hourly verification gets to it. Returns whether it filed anything.

    **Typed evidence only.** The answer is Telegram's own: a 401 (``possession.session_revoked``)
    or the freeze sentence (``account_frozen``). The first version of this matched ``"ban"``
    and ``"frozen"`` anywhere in the exception's text, which also reads *"You're banned from
    sending messages in supergroups/channels"* — a spam limit on a live account — as a ban,
    and filed it dead for good.

    Called after ``_offer_failed_before_contact`` has closed the offer: a refusal never moves
    an account with an offer in flight (``inventory.NEVER_REJECT``). The verification is still
    queued: it is what confirms the verdict, and what lifts it if the number signs in again
    (``inventory.SESSION_FATES``).
    """
    from ..domain.states import QuarantineReason
    from . import inventory, possession
    from . import outcomes as outcomes_service

    if possession.session_revoked(exc):
        banned = exc.__class__.__name__ == "UserDeactivatedBanError"
        with session_scope() as session:
            account = get_account(session, phone)
            if account.availability not in inventory.NEVER_REJECT:
                inventory.refuse_account(
                    session,
                    account,
                    reason=(
                        QuarantineReason.BANNED_ACCOUNT if banned else QuarantineReason.DEAD_SESSION
                    ),
                    result="banned" if banned else "dead",
                    detail=str(exc)[:160] or exc.__class__.__name__,
                    actor=actor,
                )
        _verify_after_revoked(phone)
        return True
    if account_frozen(exc):
        with session_scope() as session:
            outcomes_service.file_telegram_freeze(
                session, get_account(session, phone), str(exc), actor=actor
            )
        return True
    return False


def _verify_after_revoked(phone: str) -> None:
    """Queue the verification that turns a revoked session into a fact (D41), once an hour."""
    from ..worker import enqueue

    with session_scope() as session:
        account = get_account(session, phone)
        enqueue(
            session,
            "verify_account",
            {"phone": phone},
            idempotency_key=f"verify:{phone}:{utcnow():%Y%m%d%H}",
            account_id=account.id,
        )
    log.warning("offer.session_revoked", phone=phone)


def _offer_failed_before_contact(
    offer_id: int,
    phone: str,
    detail: str,
    *,
    actor: str,
    run_id: int,
    account_fault: bool = False,
) -> OfferOutcome:
    """Record an offer that failed before a single message reached the buyer.

    Nothing was handed over, so the account goes straight back to ``sellable`` and the offer
    is ``aborted`` with the reason — which keeps it out of **B6**'s "already offered" count.

    ``account_fault`` says whose failure it was. Everything that happens before the first
    message is about **this number** — its exit, its session, its other devices — and the run
    walks past it to the next one. The default is ``False`` because the one caller that is not
    about the number is the buyer's maintenance line, which is exactly the case that must
    still stop the run (**D70**, **D82**).
    """
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        account = get_account(session, phone)
        assert offer is not None
        offer.verdict = Verdict.FAILED
        offer.state = OfferState.ABORTED
        offer.stage = OfferStage.DONE
        offer.stage_at = utcnow()
        offer.error_code = "run.offer_error"
        offer.error_detail = detail[:500]
        offer.settled_at = utcnow()
        _upsert_transcript(
            session,
            offer_id,
            [{"direction": "system", "text": detail[:500], "at": utcnow().isoformat()}],
        )
        if account.availability is Availability.OFFERED:
            if account.disposition in (
                AccountDisposition.BANNED,
                AccountDisposition.FROZEN,
                AccountDisposition.DEAD,
                AccountDisposition.DUPLICATE,
            ):
                account.availability = Availability.QUARANTINED
            else:
                account.availability = Availability.SELLABLE
        audit.record(
            session,
            action="offer.failed",
            actor=actor,
            entity_type="offer",
            entity_id=offer_id,
            run_id=run_id,
            after={"phone": phone, "error": detail[:200], "handed_over": False},
        )
    log.error("offer.failed", phone=phone, error=detail[:200], handed_over=False)
    return OfferOutcome(
        phone=phone,
        verdict=Verdict.FAILED,
        detail=detail,
        offer_id=offer_id,
        error=True,
        account_fault=account_fault,
    )


#: What a stopped offer says for itself, when the number never went to the buyer.
STOPPED_BEFORE_THE_NUMBER = (
    "the run was stopped before this number went to the buyer — nothing was sent, and the "
    "number is still in stock"
)


def _offer_stopped_before_contact(
    offer_id: int, phone: str, *, actor: str, run_id: int, transcript: list[dict] | None = None
) -> OfferOutcome:
    """End an offer the run was stopped in front of (review **S4**).

    The buyer was sent nothing, so this is a pre-flight stop in everything but its timing:
    aborted, verdict ``stopped`` — which **B6** does not count, so the number can still be
    offered to this buyer — and the account back in stock.

    An emergency stop has usually closed the row already, in its own words, and released the
    account; those words stay. What this adds for that case is that the run no longer files
    its own ending over them: *"no marker matched"*, on an offer the operator had stopped,
    with the number counted as offered.
    """
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        account = get_account(session, phone)
        assert offer is not None
        if offer.error_code != "run.emergency_stopped":
            offer.error_code = "run.stopped"
            offer.error_detail = STOPPED_BEFORE_THE_NUMBER
        offer.verdict = Verdict.STOPPED
        offer.state = OfferState.ABORTED
        offer.stage = OfferStage.DONE
        offer.stage_at = utcnow()
        offer.settled_at = offer.settled_at or utcnow()
        _upsert_transcript(
            session, offer_id, [*(transcript or []), _system_line(STOPPED_BEFORE_THE_NUMBER)]
        )
        if account.availability is Availability.OFFERED:
            account.availability = Availability.SELLABLE
        audit.record(
            session,
            action="offer.stopped",
            actor=actor,
            entity_type="offer",
            entity_id=offer_id,
            run_id=run_id,
            after={"phone": phone, "handed_over": False, "sent": False},
        )
    log.info("offer.stopped_before_contact", phone=phone)
    return OfferOutcome(
        phone=phone, verdict=Verdict.STOPPED, detail=STOPPED_BEFORE_THE_NUMBER, offer_id=offer_id
    )


def _system_line(text: str) -> dict:
    return {"direction": "system", "text": text, "at": utcnow().isoformat()}


def _offer_parked_not_alone(
    offer_id: int, phone: str, until: datetime | None, *, actor: str, run_id: int
) -> OfferOutcome:
    """Another device is signed in and Telegram will not let this session sign it out yet.

    Nothing was sent. The offer is aborted like any other pre-contact stop, and the account
    is parked as *Waiting* until the day is up — the hourly sweep releases it and queues the
    reset, so it comes back on its own (**D57**).
    """
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        account = get_account(session, phone)
        assert offer is not None
        from . import possession

        if account.availability is Availability.OFFERED:
            account.availability = Availability.SELLABLE
        when = possession.park_until_alone(session, account, until, actor=actor, offer_id=offer_id)
        detail = (
            "another device is signed in and this session can only sign it out from "
            f"{when:%d %b %H:%M} UTC — parked as Waiting until then"
        )
        offer.verdict = Verdict.FAILED
        offer.state = OfferState.ABORTED
        offer.stage = OfferStage.DONE
        offer.stage_at = utcnow()
        offer.error_code = "run.not_alone"
        offer.error_detail = detail
        offer.settled_at = utcnow()
        _upsert_transcript(
            session,
            offer_id,
            [{"direction": "system", "text": detail, "at": utcnow().isoformat()}],
        )
        audit.record(
            session,
            action="offer.parked",
            actor=actor,
            entity_type="offer",
            entity_id=offer_id,
            run_id=run_id,
            after={"phone": phone, "until": when.isoformat(), "handed_over": False},
        )
    log.info("offer.parked_not_alone", phone=phone, until=until)
    return OfferOutcome(phone=phone, verdict=Verdict.FAILED, detail=detail, offer_id=offer_id)


def _offer_failed_mid_dialogue(
    offer_id: int,
    phone: str,
    interpreter: DialogueInterpreter,
    detail: str,
    *,
    buyer_display: str,
    dry_run: bool,
    actor: str,
    run_id: int,
) -> OfferOutcome:
    """Record an offer whose dialogue threw part-way.

    The one question that matters is whether the number had already gone over. If it had, the
    buyer may be holding the account: the offer waits for a person (``needs_attention``) and
    the account is parked ``held`` with the reason, exactly as an acknowledged hand-over is —
    never quietly back to ``sellable`` where the next run would offer it again. If it had not,
    nothing was spent and the account goes back to where it was.
    """
    submitted = not dry_run and _was_submitted(interpreter.transcript, phone)
    transcript = [
        *interpreter.transcript,
        {"direction": "system", "text": f"run failed: {detail}"[:500], "at": utcnow().isoformat()},
    ]
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        account = get_account(session, phone)
        assert offer is not None
        offer.verdict = Verdict.FAILED
        offer.stage = OfferStage.DONE
        offer.stage_at = utcnow()
        offer.error_code = "run.offer_error"
        offer.error_detail = detail[:500]
        offer.otp_attempts = interpreter.otp_attempts
        offer.otp_received = interpreter.otp_received
        offer.sent_at = utcnow()
        _upsert_transcript(session, offer_id, transcript)
        if submitted:
            offer.state = OfferState.NEEDS_ATTENTION
            account.availability = Availability.HELD
            account.held_reason = (
                f"the run failed after the number was sent to {buyer_display}; check the "
                "buyer's chat before offering it again"
            )
        else:
            offer.state = OfferState.ABORTED
            offer.settled_at = utcnow()
            if account.availability is Availability.OFFERED:
                account.availability = Availability.SELLABLE
        audit.record(
            session,
            action="offer.failed",
            actor=actor,
            entity_type="offer",
            entity_id=offer_id,
            run_id=run_id,
            after={"phone": phone, "error": detail[:200], "handed_over": submitted},
        )
    log.error("offer.failed", phone=phone, error=detail[:200], handed_over=submitted)
    return OfferOutcome(
        phone=phone,
        verdict=Verdict.FAILED,
        detail=detail,
        offer_id=offer_id,
        transcript=transcript,
        error=True,
    )


#: A run's offer before its ending is written: ``precheck`` from its row to its filing, and the
#: older states a recovery pass still reads as unfinished (`settlement.recover`).
_NOT_YET_FILED = (
    OfferState.PRECHECK,
    OfferState.DIALING,
    OfferState.OFFERED,
    OfferState.AWAITING_REPLY,
)


def _offer_raised(
    run_id: int,
    phone: str,
    exc: Exception,
    *,
    buyer_display: str,
    dry_run: bool,
    actor: str,
) -> OfferOutcome:
    """`_offer_one` raised: this account's failure, on its own row, and never the run's.

    The dialogue's own exceptions are filed inside the offer, by `_offer_failed_mid_dialogue`.
    What reaches here is the rest — a database step of the offer: the pre-flight and the row,
    the filing of the verdict, or a filing helper's own write — and it is filed the same way,
    from what the run wrote as it went, which is all that is left of the conversation:

    * **no row** — the failure was in the transaction that makes it, which took the row and
      the account's change with it. Nothing was sent; nothing to file.
    * **a row not yet filed** — through `_offer_failed_mid_dialogue`, on the stored
      conversation: held for a person if the number is in what we sent, aborted and back to
      stock if it is not.
    * **a row already filed** — it says what happened, and it is left as it is.

    A database that is still failing fails this as well; that is logged, and the run is told
    the account failed all the same. Never raises.
    """
    from types import SimpleNamespace

    detail = f"{exc.__class__.__name__}: {str(exc)[:300]}"
    log.error("run.offer_raised", run_id=run_id, phone=phone, error=detail[:200])
    offer_id: int | None = None
    verdict: Verdict | None = None
    said = None
    try:
        with session_scope() as session:
            offer = session.scalar(
                select(Offer)
                .where(Offer.run_id == run_id, Offer.account_phone == phone)
                .order_by(Offer.id.desc())
                .limit(1)
            )
            if offer is not None:
                offer_id = offer.id
                if offer.state in _NOT_YET_FILED:
                    row = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
                    # What `_offer_failed_mid_dialogue` reads off an interpreter, off the row.
                    said = SimpleNamespace(
                        transcript=list(row.messages or []) if row is not None else [],
                        otp_attempts=offer.otp_attempts or 0,
                        otp_received=bool(offer.otp_received),
                    )
                else:
                    verdict = offer.verdict
        if said is None:
            return OfferOutcome(
                phone=phone,
                verdict=verdict or Verdict.FAILED,
                detail=detail,
                offer_id=offer_id,
                error=True,
            )
        return _offer_failed_mid_dialogue(
            offer_id,
            phone,
            said,
            detail,
            buyer_display=buyer_display,
            dry_run=dry_run,
            actor=actor,
            run_id=run_id,
        )
    except Exception as again:
        log.error("run.offer_not_filed", run_id=run_id, phone=phone, error=str(again)[:200])
        return OfferOutcome(
            phone=phone, verdict=Verdict.FAILED, detail=detail, offer_id=offer_id, error=True
        )


def _hold_an_unconfirmed_handover(
    offer: Offer,
    account: Account,
    *,
    code_sent: bool,
    owed_sign_out: bool,
    verdict: Verdict,
    buyer_display: str,
    where: str = "chat",
    receipt_then_a_line_about_nobody: bool = False,
) -> str | None:
    """Hold a number whose login code went to the buyer when the offer settled nothing.

    The question `_offer_failed_mid_dialogue` asks of a conversation that threw, asked of one
    that ended properly: *can the buyer be holding this account?* With the login code sent it
    can be signed in, and three endings used to send the number straight back to `sellable`
    all the same — a reply no marker reads, a receipt missing its price or its window, and a
    *sold* with no price. The next run reads who else is signed in and hands the number over
    as it is (**D83**), so a second buyer could be given an account the first was signed in to
    (review **S1**, 2026-11-11).

    Nothing is signed out here: that door still needs a receipt, a price and a window. The
    number only stops being offered. It leaves `held` by the buyer's later credit
    (reconciliation marks it sold whatever its availability), by *Sell by hand*, or by a
    person releasing it.

    Left as filed when the code never went (the buyer cannot be signed in), when a sign-out
    is owed (already held), when the buyer said it is not taking the number
    (`BUYER_DID_NOT_TAKE_IT`), and when the offer is on its way to settlement.

    **Unless the receipt says it did** (``receipt_then_a_line_about_nobody``, 2026-11-18). A
    verdict in `BUYER_DID_NOT_TAKE_IT` read off a line that names no number, after a receipt
    that names this one, is not the buyer's word about this number: the receipt is. The
    number is held like any other unconfirmed hand-over, and the sentence says why.

    Returns the sentence written on the offer and the account, or ``None``.
    """
    if not code_sent or owed_sign_out:
        return None
    if verdict in BUYER_DID_NOT_TAKE_IT and not receipt_then_a_line_about_nobody:
        return None
    if offer.state is not OfferState.SETTLED:
        return None
    if verdict in BUYER_DID_NOT_TAKE_IT:
        sentence = (
            f"the login code went to {buyer_display}, which sent its receipt for this number "
            f"and then a line that names no number ({verdict.value}); check the buyer's "
            f"{where} before offering it again"
        )
    else:
        sentence = (
            f"the login code went to {buyer_display} and its answer did not settle the sale; "
            f"check the buyer's {where} before offering it again"
        )
    offer.state = OfferState.NEEDS_ATTENTION
    offer.settled_at = None
    offer.error_code = HANDOVER_UNCONFIRMED
    offer.error_detail = sentence
    account.availability = Availability.HELD
    account.held_reason = sentence
    return sentence


def _stage_writer(offer_id: int):
    """A publisher the interpreter calls as it moves through the buyer's sequence.

    Each write is its own short transaction: the run's own session is long gone by the time the
    dialogue is talking, and an operator watching the console has to see the stage move while
    the offer is still open.
    """

    def write(stage: OfferStage, transcript: list[dict]) -> None:
        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            if offer is None:
                return
            offer.stage = stage
            offer.stage_at = utcnow()
            _upsert_transcript(session, offer_id, transcript)

    return write


def _why_the_dial_failed(exc: Exception) -> str:
    """What to write on the offer when opening the account's own client did not work.

    Distinguishes account session revocation / Telegram bans from proxy exit failures,
    so the operator is never misled into diagnosing healthy proxies for dead stock.
    """
    from ..infra.telegram.gateway import FloodWait
    from . import possession

    text = str(exc)[:300] or exc.__class__.__name__
    if isinstance(exc, FloodWait):
        # Telegram's own wait, and the opposite of an exit that did not connect: the exit
        # carried the answer. The offer used to read *"could not connect through its exit"*
        # and send the operator to a proxy that was working (review T3). The date is on the
        # account by now (`verification.open_account`), and the pre-flight reads it.
        return (
            f"Telegram asked this number to wait {exc.retry_after_s}s before it is used again "
            "— nothing was sent, and nothing is wrong with the number; it is offered again "
            "once the wait is over"
        )
    if "database is locked" in text.lower():
        return (
            "something else was signed in as this account at that moment, so its session "
            "file was locked — nothing was sent, and the number is untouched; offer it again"
        )
    if possession.session_revoked(exc):
        return f"Telegram rejected this account session (unregistered key, session revoked, or banned): {text}"
    return f"could not connect through its exit: {text}"


@dataclass
class _AccountPrep:
    """The account's own connection, open and alone, ready for the hand-over."""

    client: object | None
    sessions_ended: int | None
    notes: list[dict]
    stop: OfferOutcome | None
    """Set when the offer must end here — another device that will not go, a revoked
    session, a frozen account. The caller returns it unchanged."""


async def _prepare_account_for_handover(
    gateway,
    credential,
    offer_id: int,
    phone: str,
    buyer_display: str,
    requires_sign_out: bool,
    *,
    dry_run: bool,
    run_id: int,
    actor: str,
) -> _AccountPrep:
    """Open the account's own connection and make it ours alone (**D57**).

    Shared by the chat and mini-app offer paths: the code is read on this client whichever
    transport hands it over, and the other devices are dealt with before either buyer is
    spoken to.
    """
    account_client = None
    if not dry_run:
        try:
            account_client = await verification.open_account(credential, actor=actor)
        except Exception as exc:
            failed = _offer_failed_before_contact(
                offer_id,
                phone,
                _why_the_dial_failed(exc),
                actor=actor,
                run_id=run_id,
                account_fault=True,
            )
            _file_dial_refusal(phone, exc, actor=actor)
            return _AccountPrep(None, None, [], failed)

    sessions_ended: int | None = None
    possession_notes: list[dict] = []
    if account_client is not None:
        from . import possession

        # **A run does not sign other people's devices out** unless it is told to (§227).
        #
        # `policy_on()` still governs the hand-sale drawer and the hourly sweep, where a person
        # is watching one number. Here it is unattended, in a loop, over as many as 500 — and
        # what it avoids (a buyer refusing a shared number) costs nothing but the offer, while
        # what it does cannot be undone.
        if possession.policy_on() and possession.clear_others_during_runs():
            with session_scope() as session:
                row = session.get(Offer, offer_id)
                if row is not None:
                    row.stage = OfferStage.TAKING_POSSESSION
                    row.stage_at = utcnow()
            try:
                taken = await possession.take_sole_possession(
                    account_client,
                    phone,
                    actor=actor,
                    reason=f"hand-over to {buyer_display}",
                    run_id=run_id,
                    offer_id=offer_id,
                )
            except SessionTooYoung as exc:
                if requires_sign_out and not possession.shared_allowed():
                    with contextlib.suppress(Exception):
                        await account_client.close()
                    return _AccountPrep(
                        None,
                        None,
                        [],
                        _offer_parked_not_alone(
                            offer_id, phone, exc.until, actor=actor, run_id=run_id
                        ),
                    )
                possession_notes.append(
                    _system_line(
                        "another device is still signed in — Telegram will not let this "
                        "session sign it out yet; handed over shared (setting)"
                    )
                )
            except Exception as exc:
                with contextlib.suppress(Exception):
                    await account_client.close()
                if possession.session_revoked(exc):
                    # The very first thing the run asked the account was refused: its key is
                    # no longer registered at Telegram, which is what a session terminated
                    # from another device answers on its next connection. Not ours to sell,
                    # and not a row to leave in *Sellable* for the next run to trip over.
                    failed = _offer_failed_before_contact(
                        offer_id,
                        phone,
                        "the account's session is no longer registered at Telegram — another "
                        "device that holds this number terminated ours "
                        f"({str(exc)[:160] or exc.__class__.__name__}). Filed as dead; "
                        "verification is queued and lifts that if the number signs in again",
                        actor=actor,
                        run_id=run_id,
                        account_fault=True,
                    )
                    _file_dial_refusal(phone, exc, actor=actor)
                    return _AccountPrep(None, None, [], failed)
                if account_frozen(exc):
                    failed = _offer_failed_before_contact(
                        offer_id,
                        phone,
                        f"Telegram says the account is frozen ({str(exc)[:160]}); filed",
                        actor=actor,
                        run_id=run_id,
                        account_fault=True,
                    )
                    _file_dial_refusal(phone, exc, actor=actor)
                    return _AccountPrep(None, None, [], failed)
                return _AccountPrep(
                    None,
                    None,
                    [],
                    _offer_failed_before_contact(
                        offer_id,
                        phone,
                        "could not sign the other devices out: "
                        f"{str(exc)[:300] or exc.__class__.__name__}",
                        actor=actor,
                        run_id=run_id,
                        account_fault=True,
                    ),
                )
            else:
                sessions_ended = taken.ended
                if not taken.alone and requires_sign_out and not possession.shared_allowed():
                    with contextlib.suppress(Exception):
                        await account_client.close()
                    return _AccountPrep(
                        None,
                        None,
                        [],
                        _offer_failed_before_contact(
                            offer_id,
                            phone,
                            f"{taken.others_after} other device(s) still signed in after the "
                            "reset — not handed over",
                            actor=actor,
                            run_id=run_id,
                            account_fault=True,
                        ),
                    )
                if taken.ended:
                    possession_notes.append(
                        _system_line(
                            f"signed {taken.ended} other device(s) out before the hand-over"
                        )
                    )
        elif account_client is not None:
            # **Read, end nothing** (§227). The run no longer signs other devices out, but it
            # still has to ask who is on the account — and asking is what catches a session
            # Telegram no longer registers, which is the number being gone (**D41**).
            try:
                others = await possession.observe(account_client, phone, actor=actor)
            except Exception as exc:
                with contextlib.suppress(Exception):
                    await account_client.close()
                if possession.session_revoked(exc):
                    # The very first thing the run asked the account was refused: its key is
                    # no longer registered at Telegram, which is what a session terminated
                    # from another device answers on its next connection. Not ours to sell,
                    # and not a row to leave in *Sellable* for the next run to trip over.
                    failed = _offer_failed_before_contact(
                        offer_id,
                        phone,
                        "the account's session is no longer registered at Telegram — another "
                        "device that holds this number terminated ours "
                        f"({str(exc)[:160] or exc.__class__.__name__}). Filed as dead; "
                        "verification is queued and lifts that if the number signs in again",
                        actor=actor,
                        run_id=run_id,
                        account_fault=True,
                    )
                    _file_dial_refusal(phone, exc, actor=actor)
                    return _AccountPrep(None, None, [], failed)
                if account_frozen(exc):
                    from . import outcomes as outcomes_service

                    with session_scope() as session:
                        outcomes_service.file_telegram_freeze(
                            session, get_account(session, phone), str(exc), actor=actor
                        )
                    return _AccountPrep(
                        None,
                        None,
                        [],
                        _offer_failed_before_contact(
                            offer_id,
                            phone,
                            f"Telegram says the account is frozen ({str(exc)[:160]}); filed",
                            actor=actor,
                            run_id=run_id,
                            account_fault=True,
                        ),
                    )
                # A device list that could not be read is **not** a verdict — the module's own
                # first rule — so the hand-over goes on with the fact unrefreshed.
                log.warning("run.sessions_unreadable", phone=phone, error=str(exc)[:160])
            else:
                if others:
                    possession_notes.append(
                        _system_line(
                            f"{others} other device(s) signed in — left alone, and the number "
                            "handed over as it is (D83)"
                        )
                    )

    return _AccountPrep(account_client, sessions_ended, possession_notes, None)


async def _offer_one(
    gateway,
    seller_client,
    peer: PinnedPeer,
    buyer_id: int,
    run_id: int,
    phone: str,
    dry_run: bool,
    markers: list[Marker],
    version: str,
    actor: str,
    seller_account_id: int | None = None,
    retry_tried: bool = False,
    chat_already_open: bool = False,
    lease_owner: str | None = None,
    miniapp_cache=None,
) -> OfferOutcome:
    with session_scope() as session:
        buyer = session.get(Buyer, buyer_id)
        assert buyer is not None
        # A mini-app buyer has its own sell flow over HTTP, not a chat script. The offer
        # machinery — pre-flight, the row, possession, settlement — is the same; only the
        # exchange differs, so it lives beside this function rather than as a branch inside
        # the dialogue interpreter.
        if buyer.transport is Transport.MINI_APP:
            return await _offer_one_miniapp(
                gateway,
                seller_client,
                peer,
                buyer_id,
                run_id,
                phone,
                dry_run,
                version,
                actor,
                seller_account_id=seller_account_id,
                retry_tried=retry_tried,
                lease_owner=lease_owner,
                miniapp_cache=miniapp_cache,
            )
        # Read off the row while the session is open: `buyer` is detached below, and the
        # sign-out decision must not depend on a lazy load that may or may not still work.
        buyer_key = buyer.key
        buyer_display = buyer.display_name
        requires_sign_out = bool(buyer.requires_sign_out)
        account = get_account(session, phone)
        check = preflight(session, account, buyer, dry_run=dry_run, retry_tried=retry_tried)
        if check.ok and lease_owner is not None:
            # Live offers only. A rehearsal opens no client (below), so it has nothing to
            # protect — and holding the account through one would block the login-code read
            # the operator may be standing over, for a conversation that never happens.
            check = hold_for_the_offer(session, account, lease_owner)

        # Which attempt this is. Declared in P1 and never incremented, so a deliberate
        # re-offer (**B6**, now reachable through `retry_tried`) looked exactly like a first
        # one — and "how many times have we shown this number to this buyer" was a question
        # the offer row could not answer.
        prior = (
            session.scalar(
                select(func.count(Offer.id)).where(
                    Offer.account_phone == account.phone,
                    Offer.buyer_id == buyer_id,
                )
            )
            or 0
        )

        offer = Offer(
            run_id=run_id,
            account_id=account.id,
            account_phone=account.phone,
            buyer_id=buyer_id,
            attempt_no=prior + 1,
            state=OfferState.PRECHECK,
            stage=OfferStage.PREFLIGHT,
            stage_at=utcnow(),
            dry_run=dry_run,
            rules_version=version,
            # Whose connected account this offer was sent through.
            #
            # The run has always known — `SellRun.seller_account_id` is set from the resolved
            # seller — and the offer simply never copied it, so all 856 offers on the operator's
            # machine were NULL and two features that read it were dead:
            # `reconciliation.earned_here()` (the Sales page's "This account", which therefore
            # showed 0 of 659 sales and $0.00) and the Buyers page's `sales_count_here` /
            # `revenue_cents_here` / `offers_count_here`. A column nothing writes is not a
            # column, it is a silent zero on two screens.
            seller_account_id=seller_account_id,
            # The price the operator was shown for this number, kept for its receipt to be
            # read against (**D141**). Written before the pre-flight's answer is acted on, so
            # a stop records what was listed too.
            listed_price_cents=listed_price(session, buyer_id, account.country_iso),
        )
        session.add(offer)
        session.flush()
        offer_id = offer.id

        if not check.ok:
            offer.verdict = check.verdict
            offer.state = OfferState.ABORTED
            offer.stage = OfferStage.DONE
            offer.stage_at = utcnow()
            offer.error_detail = check.detail
            offer.settled_at = utcnow()
            log.info("offer.preflight_stop", phone=phone, verdict=str(check.verdict))
            if check.park_until is not None:
                from . import possession

                possession.park_until_alone(
                    session, account, check.park_until, actor=actor, offer_id=offer_id
                )
            return OfferOutcome(
                phone=phone,
                verdict=check.verdict or Verdict.FAILED,
                detail=check.detail,
                offer_id=offer_id,
            )

        credential = verification.build_credential(session, account)
        dialogue = list(buyer.dialogue or [])
        account.availability = Availability.OFFERED

    prep = await _prepare_account_for_handover(
        gateway,
        credential,
        offer_id,
        phone,
        buyer_display,
        requires_sign_out,
        dry_run=dry_run,
        run_id=run_id,
        actor=actor,
    )
    if prep.stop is not None:
        return prep.stop
    account_client = prep.client
    sessions_ended = prep.sessions_ended
    possession_notes = prep.notes

    interpreter = DialogueInterpreter(
        seller_client,
        account_client,
        peer,
        buyer,
        dry_run=dry_run,
        on_stage=_stage_writer(offer_id),
        chat_already_open=chat_already_open,
        # Asked just before the number goes out, where either stop keeps it back (review S4),
        # and while a login code is held, where only the emergency stop does: once the number
        # has gone an ordinary stop lets the account finish (**D130**). Otherwise a stop is
        # honoured *between* accounts — never mid-settlement (OPERATIONS §3).
        should_cancel=lambda: _stop_requested(run_id),
        markers=markers,
    )
    # What the possession step did belongs at the top of the transcript, before the first
    # message — the interpreter writes the whole list as it goes, so a note appended to the
    # row now would be overwritten by the dialogue a moment later.
    interpreter.transcript.extend(possession_notes)
    try:
        reply = await interpreter.run(dialogue, phone)
        # After the script, whatever it ended on: a code prompt left open would read the next
        # number as a wrong code. Before the classification, which reads `reply` alone.
        await interpreter.close_open_code_prompt()
    except Exception as exc:
        from .possession import session_revoked

        if session_revoked(exc):
            # The same fact, met while reading the login code: the account is gone from us.
            _verify_after_revoked(phone)
        return _offer_failed_mid_dialogue(
            offer_id,
            phone,
            interpreter,
            f"{exc.__class__.__name__}: {str(exc)[:300]}",
            buyer_display=buyer_display,
            dry_run=dry_run,
            actor=actor,
            run_id=run_id,
        )
    finally:
        if account_client is not None:
            with contextlib.suppress(Exception):
                await account_client.close()

    if interpreter.stopped_before_submit:
        # The run was stopped and the number never went out (review S4). Not classified:
        # there is no reply to a number nobody sent.
        return _offer_stopped_before_contact(
            offer_id, phone, actor=actor, run_id=run_id, transcript=interpreter.transcript
        )

    # The reply is judged *against this account's number*. Both bots confirm other accounts
    # unprompted, so a `Congrats +<someone else> Add 1$` can land in our await window; read
    # as ours it would sign out the wrong credential (the guard `_handover_acknowledged`
    # already applies to receipts, applied here to markers as well).
    # The bot is down, and it said so before the number went out (**D70**). Nothing to classify:
    # the offer is aborted the way a failed pre-flight is, which keeps it out of **B6**'s
    # "already offered" count, and the flag tells the run to stop.
    #
    # **Only before the number.** The same sentence after the number — or after the login code
    # — was filed here too, as *nothing was sent*: aborted, out of B6's count, and the account
    # straight back to `sellable` with the buyer holding its number and perhaps its code
    # (2026-11-18). After the number the offer is filed the ordinary way below, as the buyer
    # answered it, so **D98**'s hold applies when the code went; the run still stops on it.
    handed_over = interpreter.otp_submitted or (
        not dry_run and _was_submitted(interpreter.transcript, phone)
    )
    if interpreter.buyer_unavailable and not handed_over:
        detail = (
            f"{buyer_display} is under maintenance and is not taking numbers — "
            "nothing was sent, and the run stopped here"
        )
        outcome = _offer_failed_before_contact(offer_id, phone, detail, actor=actor, run_id=run_id)
        # `_offer_failed_before_contact` writes the reason alone, which is right for a pre-flight
        # that never spoke to anybody. Here the buyer *did* speak — `/start` went out and the
        # maintenance line came back — and those two lines are the evidence, so the transcript is
        # the exchange with the reason after it.
        with session_scope() as session:
            _upsert_transcript(
                session,
                offer_id,
                [*interpreter.transcript, _system_line(detail)],
                raw_reply=reply or "",
            )
        return replace(outcome, error=False, buyer_unavailable=True)

    result: Classification = classify(reply, markers, expect_phone=phone)
    if dry_run and result.verdict is Verdict.UNKNOWN:
        # A rehearsal that ran to the end of a rehearsal. See Verdict.REHEARSED.
        result = replace(
            result,
            verdict=Verdict.REHEARSED,
            reason="dry run — the number was never sent, so no receipt could come",
        )

    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        assert offer is not None
        account = get_account(session, phone)

        # The buyer's own receipt, found anywhere in the exchange rather than only in the
        # last line — TG GET's arrives mid-script and `await_final` may well overwrite it.
        handover = _handover_acknowledged(interpreter.transcript, phone)

        # What the row says went wrong. `classify` is honest that the buyer said nothing about
        # the number — *no marker matched* — but the operator reads the row for *why*, and for
        # a number whose code never came the answer is known (§241).
        code_never_came = interpreter.code_never_came and result.verdict is Verdict.UNKNOWN
        reason = (
            "the login code never reached this account's Telegram"
            if code_never_came
            else result.reason
        )

        offer.state = OfferState.CLASSIFIED
        offer.verdict = result.verdict
        offer.matched_marker_id = result.matched_marker_id
        offer.price_cents = result.price_cents
        offer.quoted_price_cents = result.quoted_price_cents or (
            handover.price_cents if handover else None
        )
        offer.sign_out_required = interpreter.sign_out_required or requires_sign_out
        offer.sessions_ended = sessions_ended
        offer.otp_attempts = interpreter.otp_attempts
        offer.otp_received = interpreter.otp_received
        offer.sent_at = utcnow()
        offer.replied_at = utcnow() if reply else None
        offer.error_detail = reason
        price_cents = result.price_cents or (handover.price_cents if handover else None)
        window = (
            result.verification_seconds
            or (handover.verification_seconds if handover else None)
            or (buyer.verification_seconds if buyer else None)
        )
        if window:
            offer.verification_deadline_at = utcnow() + timedelta(seconds=window)

        is_accepted = (
            handover is not None and handover.kind is EventKind.RECEIVED and handover.phone == phone
        ) or result.verdict is Verdict.SOLD
        has_price = price_cents is not None and price_cents > 0
        has_timeframe = window is not None and window > 0

        # The live writer has been keeping this row current; finish it with the reply the
        # verdict was read from rather than inserting a second one.
        _upsert_transcript(session, offer.id, interpreter.transcript, reply[:4000])
        offer.stage = OfferStage.DONE
        offer.stage_at = utcnow()

        refused_after_ack = handover is not None and result.verdict in (
            Verdict.REJECTED,
            Verdict.DUPLICATE,
        )
        # The code went, the buyer's receipt names this number, and the line the verdict was
        # read from names no number at all — a late *Number already exists*, *This country is
        # full*, a password prompt, a marker's *failed*. Which number it is about the line does
        # not say, and these bots post per-number lines out of order; the receipt does say: the
        # buyer has this one. Such a line is not the buyer's own refusal of *this* number, so it
        # neither releases the number nor files it — it is held for a person (**D98**, amended
        # 2026-11-18). It opens no door either: `owed_sign_out` still refuses on the verdict.
        said_last = parse_event(reply)
        receipt_then_a_line_about_nobody = (
            interpreter.otp_submitted
            and handover is not None
            and result.verdict in BUYER_DID_NOT_TAKE_IT
            and not (said_last is not None and said_last.phone)
        )
        # Owed sign-out ONLY after verifying all required conditions:
        # 1. Explicit buyer acceptance
        # 2. Standing sign-out requirement
        # 3. No conflicting refusal or duplicate
        # 4. Valid expected payment amount
        # 5. Valid payment or verification timeframe
        owed_sign_out = (
            is_accepted
            and requires_sign_out
            and not refused_after_ack
            # **`UNKNOWN` does not belong in this list, and listing it broke every sale.**
            #
            # A receipt is *always* `unknown`. The markers that read `sold` match the buyer's
            # later credit — TG GET's "has been verified and … has been added", TG-LioN's
            # "Congrats … Add" — and never the acknowledgement that arrives hours earlier:
            #
            #     - Account received
            #     - Number • +5354852174 [ 🇨🇺 ]
            #     - Price ( 0.40 )
            #     ! Account will be automatically verified after 7200 seconds •
            #
            # `classify` reads that as *no marker matched*, which is correct and is the whole
            # reason `handover_ack_at` exists as a **fact rather than a verdict** — see its own
            # docstring on `Offer`: "no marker sets it, and no classification can". Excluding
            # `unknown` therefore made `owed_sign_out` false for every receipt there is, so
            # `settle()` was never called, the account was never signed out, and TG GET — which
            # will not credit while our session is live (**B7b**, **N16**) — never paid.
            # `check_sign_out_eligibility` was written for the opposite rule and admits exactly
            # this case; the two halves disagreed and this is the half that was wrong.
            #
            # What actually holds the door is the four conditions around it: an explicit
            # receipt naming *this* number, a standing sign-out requirement, no refusal after
            # the acknowledgement, and a positive price with a real timeframe.
            and result.verdict
            not in (
                Verdict.REJECTED,
                Verdict.DUPLICATE,
                Verdict.COUNTRY_FULL,
                Verdict.NEEDS_2FA,
                Verdict.FAILED,
            )
            and has_price
            and has_timeframe
        )
        if owed_sign_out:
            offer.handover_ack_at = utcnow()
        else:
            offer.handover_ack_at = None

        spent_with_this_buyer = result.verdict is Verdict.DUPLICATE

        if is_accepted and not has_price:
            reason = f"Buyer accepted but payment amount is missing; sign-out skipped for {phone}"
            offer.error_detail = reason
            log.warning("offer.signout_skipped_missing_price", phone=phone, buyer=buyer_key)
        elif is_accepted and not has_timeframe:
            reason = f"Buyer accepted but verification timeframe is missing; sign-out skipped for {phone}"
            offer.error_detail = reason
            log.warning("offer.signout_skipped_missing_timeframe", phone=phone, buyer=buyer_key)

        if (result.verdict in DESTRUCTIVE_VERDICTS or owed_sign_out) and not spent_with_this_buyer:
            if owed_sign_out and not dry_run:
                offer.state = OfferState.NEEDS_ATTENTION
                offer.error_code = "settlement.pending"
                account.availability = Availability.HELD
                account.held_reason = (
                    f"{buyer_display} acknowledged this number and is holding it; awaiting sign-out"
                )
            elif (
                result.verdict in DESTRUCTIVE_VERDICTS
                and has_price
                and has_timeframe
                and not dry_run
            ):
                offer.state = OfferState.NEEDS_ATTENTION
                offer.error_code = "settlement.pending"
                account.availability = Availability.SELLABLE
            else:
                offer.state = OfferState.SETTLED
                offer.settled_at = utcnow()
                account.availability = Availability.SELLABLE
        else:
            offer.state = OfferState.SETTLED
            offer.settled_at = utcnow()
            if result.verdict is Verdict.DUPLICATE:
                offer.error_detail = reason or "Buyer reported this number as already submitted"
            # Back to the pool by default, and `outcomes` below moves it from here if the
            # buyer's reply says it belongs somewhere else. The `needs_2fa` case used to be
            # spelled out here and is now one row of that table — a marker naming the verdict
            # and the buyer's own two-step sentence land in the same bucket, which they did
            # not when only the verdict was read.
            account.availability = (
                Availability.LOCKED_2FA
                if result.verdict is Verdict.NEEDS_2FA
                else Availability.SELLABLE
            )

        # The code went over and nothing above settled it: the number waits for a person
        # instead of going back to stock, where the next run would hand it to someone else.
        held_unconfirmed = _hold_an_unconfirmed_handover(
            offer,
            account,
            code_sent=interpreter.otp_submitted,
            owed_sign_out=owed_sign_out,
            verdict=result.verdict,
            buyer_display=buyer_display,
            receipt_then_a_line_about_nobody=receipt_then_a_line_about_nobody,
        )
        # Held on the receipt over a line that names nobody: nothing below files the number
        # on that line — not as a refusal, not to the Duplicate tab, not to the 2FA bucket.
        held_over_a_late_line = bool(held_unconfirmed) and receipt_then_a_line_about_nobody
        if held_unconfirmed:
            reason = held_unconfirmed
            log.warning(
                "offer.handover_unconfirmed",
                phone=phone,
                buyer=buyer_key,
                verdict=result.verdict.value,
            )
        elif interpreter.buyer_unavailable and result.verdict is Verdict.UNKNOWN:
            # The number went over, the code did not, and the buyer then said it is down. It
            # holds nothing it can sign in with, so the number stays for sale (**D98**); the
            # row says why this offer ended where it did, and that the run stopped on it.
            reason = (
                f"{buyer_display} said it is under maintenance after the number went over — "
                "no login code was sent, and the run stopped here"
            )
            offer.error_detail = reason

        set_aside_by_refusal = False
        if refused_after_ack and not dry_run and not held_over_a_late_line:
            from . import refusals

            refusal = parse_event(reply)
            if refusal is not None and refusal.kind is EventKind.REJECTED:
                outcome_of_refusal = refusals.apply(
                    session,
                    buyer_name=buyer_display,
                    offer=offer,
                    event=refusal,
                    sale=None,
                    actor=actor,
                    when=utcnow(),
                    handed_over=True,
                )
                set_aside_by_refusal = outcome_of_refusal.account_set_aside

        # Where the number goes now, and what its row says about it.
        #
        # This is the branch a number reaches when it did **not** sell and is not on its way
        # to settlement, and until now almost everything in it ended the same way: back to
        # `sellable`, with nothing on the account to say a buyer had just refused it. The next
        # run then offered a deleted number to the next buyer, and the only record of *"❄️ -
        # The account is frozen by the company"* was a transcript behind an offer id.
        #
        # `outcomes` is the one table that says where each reply belongs, and it is keyed on
        # the buyer's own **event** rather than on the verdict — a freeze, a deletion and a
        # spam limit are all `rejected`, and they are three different buckets. Only the faults
        # that belong to the *number* take it out of the pool; a full country, our own live
        # session and a bot under maintenance leave it sellable with a note, because none of
        # them will still be true tomorrow.
        #
        # Skipped when the refusal above already set the account aside — that path writes its
        # own note, and one refusal should leave one line rather than two. And skipped for a
        # number held on its receipt over a line that names nobody: the line is not about it.
        if not dry_run and not set_aside_by_refusal and not held_over_a_late_line:
            from . import outcomes

            said = parse_event(reply)
            if result.verdict is Verdict.DUPLICATE or (
                said is not None and said.kind is EventKind.DUPLICATE
            ):
                # *Number already exists* files the number as Duplicate at once (§239); the
                # words name which buyers have not seen it, so a release is an informed click.
                landing = outcomes.duplicate_outcome(session, account, buyer_id=buyer_id)
                if said is None:
                    said = BuyerEvent(
                        EventKind.DUPLICATE,
                        phone=account.phone,
                        detail=reason,
                        raw=reply[:200],
                    )
            else:
                landing = outcomes.outcome_for(said)
            if landing is None and code_never_came:
                # Not the number's fault as far as this app can prove — Telegram chose where
                # to send the code — so it keeps its place, and the row says what happened
                # instead of leaving it in a transcript behind an offer id (§241).
                landing = outcomes.Outcome(reason)
            if landing is not None:
                outcomes.file_outcome(
                    session,
                    account,
                    buyer_name=buyer_display,
                    outcome=landing,
                    event=said,
                    actor=actor,
                    offer_id=offer_id,
                )

        # Not from a rehearsal (2026-11-18). A dry run files nothing — no outcome, no refusal
        # (WORKFLOWS §5b) — and this row is a filing too: it shuts the country for this buyer
        # for a day, and every live run's pre-flight obeys it. A *This country is full* heard
        # in answer to a rehearsal's opener wrote it all the same.
        if result.verdict is Verdict.COUNTRY_FULL and account.country_iso and not dry_run:
            existing = session.get(CountryCapacity, (buyer_id, account.country_iso))
            if existing is None:
                session.add(
                    CountryCapacity(
                        buyer_id=buyer_id,
                        country_iso=account.country_iso,
                        last_full_at=utcnow(),
                        reopen_after_at=utcnow() + timedelta(hours=24),
                        note="buyer reported the country full during a run",
                    )
                )
            else:
                # The buyer's half of an existing row, refreshed. It used to be left alone —
                # so a country the operator had closed never recorded the buyer's own *full*
                # at all, and lifting the close reopened a country the buyer had just refused.
                existing.last_full_at = utcnow()
                existing.reopen_after_at = utcnow() + timedelta(hours=24)
                existing.note = "buyer reported the country full during a run"

        audit.record(
            session,
            action=f"offer.{result.verdict.value}",
            actor=actor,
            entity_type="offer",
            entity_id=offer_id,
            run_id=run_id,
            after={
                "phone": phone,
                "verdict": result.verdict.value,
                "marker": result.matched_marker_id,
                "rules_version": version,
                "price_cents": result.price_cents,
                "handover_ack": owed_sign_out,
                "held_unconfirmed": bool(held_unconfirmed),
                "dry_run": dry_run,
            },
        )

    if owed_sign_out:
        log.info(
            "offer.handover_acknowledged",
            phone=phone,
            buyer=buyer_key,
            quoted_price_cents=handover.price_cents if handover else None,
            verdict=result.verdict.value,
        )

    return OfferOutcome(
        phone=phone,
        verdict=result.verdict,
        price_cents=result.price_cents,
        quoted_price_cents=result.quoted_price_cents
        or (handover.price_cents if handover else None),
        # The window this offer was actually judged on — the same one that set
        # `offer.verification_deadline_at` a few lines above.
        verification_seconds=window,
        # The same sentence the row and `offer.error_detail` carry. It was `result.reason`
        # here and `reason` there, so a run whose number never got its code reported
        # *no marker matched* as its `stop_reason` while the row beside it said why (§241).
        detail=reason,
        offer_id=offer_id,
        transcript=interpreter.transcript,
        sign_out_required=interpreter.sign_out_required or bool(requires_sign_out),
        handover_ack=owed_sign_out and not dry_run,
        spent_with_this_buyer=spent_with_this_buyer,
        # Said after the number went over: this offer is filed as answered, and the run
        # still stops on it, as **D70** stops it before the number.
        buyer_unavailable=interpreter.buyer_unavailable,
        code_sent=interpreter.otp_submitted and not dry_run,
        # *No receipt*, not merely *held*: a hold over a receipt that came without its price,
        # or over a late line naming nobody, is a buyer that did answer (**D135**).
        unconfirmed=bool(held_unconfirmed) and handover is None,
    )


async def _offer_one_miniapp(
    gateway,
    seller_client,
    peer: PinnedPeer,
    buyer_id: int,
    run_id: int,
    phone: str,
    dry_run: bool,
    version: str,
    actor: str,
    seller_account_id: int | None = None,
    retry_tried: bool = False,
    lease_owner: str | None = None,
    miniapp_cache=None,
) -> OfferOutcome:
    """One offer to a mini-app buyer — the same machinery as `_offer_one`, HTTP exchange.

    The pre-flight, the offer row, the account's own connection, possession and settlement
    are identical to the chat path; what differs is only the middle — `run_exchange` drives
    the buyer's own HTTP backend instead of a chat dialogue. The verdict comes from the
    buyer's `error_code` rather than a marker, and the outcome is filed from the same fact.

    ``miniapp_cache`` is the run's one sign-in to the buyer's app (`MiniAppSessionCache`),
    shared across its accounts; ``None`` opens and closes a session for this offer alone.
    """
    from .miniapp_selling import MiniAppExchange, run_exchange

    with session_scope() as session:
        buyer = session.get(Buyer, buyer_id)
        assert buyer is not None
        buyer_key = buyer.key
        buyer_display = buyer.display_name
        requires_sign_out = bool(buyer.requires_sign_out)
        account = get_account(session, phone)
        check = preflight(session, account, buyer, dry_run=dry_run, retry_tried=retry_tried)
        if check.ok and lease_owner is not None:
            check = hold_for_the_offer(session, account, lease_owner)

        prior = (
            session.scalar(
                select(func.count(Offer.id)).where(
                    Offer.account_phone == account.phone,
                    Offer.buyer_id == buyer_id,
                )
            )
            or 0
        )
        offer = Offer(
            run_id=run_id,
            account_id=account.id,
            account_phone=account.phone,
            buyer_id=buyer_id,
            attempt_no=prior + 1,
            state=OfferState.PRECHECK,
            stage=OfferStage.PREFLIGHT,
            stage_at=utcnow(),
            dry_run=dry_run,
            rules_version=version,
            seller_account_id=seller_account_id,
            # The price the operator was shown for this number, kept for its receipt to be
            # read against (**D141**). Written before the pre-flight's answer is acted on, so
            # a stop records what was listed too.
            listed_price_cents=listed_price(session, buyer_id, account.country_iso),
        )
        session.add(offer)
        session.flush()
        offer_id = offer.id

        if not check.ok:
            offer.verdict = check.verdict
            offer.state = OfferState.ABORTED
            offer.stage = OfferStage.DONE
            offer.stage_at = utcnow()
            offer.error_detail = check.detail
            offer.settled_at = utcnow()
            log.info("offer.preflight_stop", phone=phone, verdict=str(check.verdict))
            if check.park_until is not None:
                from . import possession

                possession.park_until_alone(
                    session, account, check.park_until, actor=actor, offer_id=offer_id
                )
            return OfferOutcome(
                phone=phone,
                verdict=check.verdict or Verdict.FAILED,
                detail=check.detail,
                offer_id=offer_id,
            )

        credential = verification.build_credential(session, account)
        account.availability = Availability.OFFERED

    prep = await _prepare_account_for_handover(
        gateway,
        credential,
        offer_id,
        phone,
        buyer_display,
        requires_sign_out,
        dry_run=dry_run,
        run_id=run_id,
        actor=actor,
    )
    if prep.stop is not None:
        return prep.stop
    account_client = prep.client
    sessions_ended = prep.sessions_ended

    # Made here and handed in, so that what the exchange had already done — the number
    # submitted, the login code sent, every line it wrote — is still in hand when a call dies
    # under it. Until 2026-11-11 the `except` below built a *fresh* exchange to file: one that
    # had submitted nothing, so the hold further down could not fire, the number went back to
    # stock with the buyer possibly signed in, and the conversation was wiped from the row
    # (review **S1**, the last path).
    exchange = MiniAppExchange()
    try:
        await run_exchange(
            seller_client=seller_client,
            account_client=account_client,
            peer=peer,
            buyer=buyer,
            phone=phone,
            dry_run=dry_run,
            on_stage=_stage_writer(offer_id),
            should_cancel=lambda: _stop_requested(run_id),
            # Once the number is with the buyer's app, only the emergency stop cancels (D130).
            cancels_inside=lambda: _reaches_inside_an_offer(_stop_requested(run_id)),
            notes=prep.notes,
            cache=miniapp_cache,
            exchange=exchange,
        )
    except Exception as exc:
        from .possession import session_revoked

        if session_revoked(exc):
            _verify_after_revoked(phone)
        exchange.error = f"{exc.__class__.__name__}: {str(exc)[:300]}"
    finally:
        if account_client is not None:
            with contextlib.suppress(Exception):
                await account_client.close()

    # The exchange opened its transcript with the preparation's own notes, so every line it
    # published carried them; what it holds now is the whole record.
    transcript = list(exchange.transcript)

    if exchange.stopped_before_submit:
        # As on the chat path (review S4): stopped, and the number never reached the app.
        return _offer_stopped_before_contact(
            offer_id, phone, actor=actor, run_id=run_id, transcript=transcript
        )

    if exchange.error:
        # The exchange broke before a verdict: infrastructure, not the buyer's answer.
        # The one question is whether the number had reached the buyer — submitted means
        # it may be holding the account, and the offer waits for a person rather than
        # quietly returning to the pool.
        detail = exchange.error
        if exchange.buyer_unavailable:
            # The buyer's app refused the seller before any number went: a sign-in blob it
            # would not take, a channel not joined, no permission to add accounts. Aborted,
            # the way a chat buyer under maintenance is (**D70**), and the flag stops the run.
            outcome = _offer_failed_before_contact(
                offer_id, phone, detail, actor=actor, run_id=run_id
            )
            with session_scope() as session:
                _upsert_transcript(
                    session,
                    offer_id,
                    [*transcript, _system_line(detail)],
                    raw_reply=exchange.raw_reply or "",
                )
            return replace(outcome, error=False, buyer_unavailable=True)
        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            account = get_account(session, phone)
            assert offer is not None
            offer.verdict = Verdict.FAILED
            offer.stage = OfferStage.DONE
            offer.stage_at = utcnow()
            offer.error_code = "run.offer_error"
            offer.error_detail = detail[:500]
            offer.sent_at = utcnow()
            _upsert_transcript(
                session, offer_id, [*transcript, _system_line(f"run failed: {detail}")]
            )
            if exchange.submitted:
                offer.state = OfferState.NEEDS_ATTENTION
                account.availability = Availability.HELD
                account.held_reason = (
                    f"the run failed after the number was sent to {buyer_display}; check the "
                    "buyer's app before offering it again"
                )
            else:
                offer.state = OfferState.ABORTED
                offer.settled_at = utcnow()
                if account.availability is Availability.OFFERED:
                    account.availability = Availability.SELLABLE
            audit.record(
                session,
                action="offer.failed",
                actor=actor,
                entity_type="offer",
                entity_id=offer_id,
                run_id=run_id,
                after={"phone": phone, "error": detail[:200], "handed_over": exchange.submitted},
            )
        log.error("offer.failed", phone=phone, error=detail[:200], handed_over=exchange.submitted)
        return OfferOutcome(
            phone=phone,
            verdict=Verdict.FAILED,
            detail=detail,
            offer_id=offer_id,
            transcript=transcript,
            error=True,
        )

    result = exchange.result
    handover = exchange.handover_event
    code_never_came = exchange.code_never_came and result.verdict is Verdict.UNKNOWN
    reason = (
        "the login code never reached this account's Telegram" if code_never_came else result.reason
    )
    reply = exchange.raw_reply

    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        account = get_account(session, phone)
        assert offer is not None

        offer.state = OfferState.CLASSIFIED
        offer.verdict = result.verdict
        offer.price_cents = result.price_cents
        offer.quoted_price_cents = result.quoted_price_cents or (
            handover.price_cents if handover else None
        )
        offer.sign_out_required = exchange.sign_out_required or requires_sign_out
        offer.sessions_ended = sessions_ended
        offer.otp_attempts = exchange.otp_attempts
        offer.otp_received = exchange.otp_received
        offer.sent_at = utcnow()
        offer.replied_at = utcnow() if reply else None
        offer.error_detail = reason
        price_cents = result.price_cents or (handover.price_cents if handover else None)
        window = (
            result.verification_seconds
            or (handover.verification_seconds if handover else None)
            or (buyer.verification_seconds if buyer else None)
        )
        if window:
            offer.verification_deadline_at = utcnow() + timedelta(seconds=window)

        is_accepted = (
            handover is not None and handover.kind in (EventKind.RECEIVED, EventKind.SOLD)
        ) or result.verdict is Verdict.SOLD
        has_price = price_cents is not None and price_cents > 0
        has_timeframe = window is not None and window > 0

        _upsert_transcript(session, offer.id, transcript, reply[:4000])
        offer.stage = OfferStage.DONE
        offer.stage_at = utcnow()

        refused_after_ack = handover is not None and (
            handover.kind in (EventKind.REJECTED, EventKind.DUPLICATE)
            or result.verdict in (Verdict.REJECTED, Verdict.DUPLICATE)
        )
        owed_sign_out = (
            is_accepted
            and (requires_sign_out or exchange.sign_out_required)
            and not refused_after_ack
            # **`UNKNOWN` does not belong in this list, and listing it broke every sale.**
            #
            # A receipt is *always* `unknown`. The markers that read `sold` match the buyer's
            # later credit — TG GET's "has been verified and … has been added", TG-LioN's
            # "Congrats … Add" — and never the acknowledgement that arrives hours earlier:
            #
            #     - Account received
            #     - Number • +5354852174 [ 🇨🇺 ]
            #     - Price ( 0.40 )
            #     ! Account will be automatically verified after 7200 seconds •
            #
            # `classify` reads that as *no marker matched*, which is correct and is the whole
            # reason `handover_ack_at` exists as a **fact rather than a verdict** — see its own
            # docstring on `Offer`: "no marker sets it, and no classification can". Excluding
            # `unknown` therefore made `owed_sign_out` false for every receipt there is, so
            # `settle()` was never called, the account was never signed out, and TG GET — which
            # will not credit while our session is live (**B7b**, **N16**) — never paid.
            # `check_sign_out_eligibility` was written for the opposite rule and admits exactly
            # this case; the two halves disagreed and this is the half that was wrong.
            #
            # What actually holds the door is the four conditions around it: an explicit
            # receipt naming *this* number, a standing sign-out requirement, no refusal after
            # the acknowledgement, and a positive price with a real timeframe.
            and result.verdict
            not in (
                Verdict.REJECTED,
                Verdict.DUPLICATE,
                Verdict.COUNTRY_FULL,
                Verdict.NEEDS_2FA,
                Verdict.FAILED,
            )
            and has_price
            and has_timeframe
        )
        if owed_sign_out:
            offer.handover_ack_at = utcnow()
        else:
            offer.handover_ack_at = None

        spent_with_this_buyer = result.verdict is Verdict.DUPLICATE

        if is_accepted and not has_price:
            reason = f"Buyer accepted but payment amount is missing; sign-out skipped for {phone}"
            offer.error_detail = reason
            log.warning("offer.signout_skipped_missing_price", phone=phone, buyer=buyer_key)
        elif is_accepted and not has_timeframe:
            reason = f"Buyer accepted but verification timeframe is missing; sign-out skipped for {phone}"
            offer.error_detail = reason
            log.warning("offer.signout_skipped_missing_timeframe", phone=phone, buyer=buyer_key)

        if (result.verdict in DESTRUCTIVE_VERDICTS or owed_sign_out) and not spent_with_this_buyer:
            if owed_sign_out and not dry_run:
                offer.state = OfferState.NEEDS_ATTENTION
                offer.error_code = "settlement.pending"
                account.availability = Availability.HELD
                account.held_reason = (
                    f"{buyer_display} acknowledged this number and is holding it; awaiting sign-out"
                )
            elif (
                result.verdict in DESTRUCTIVE_VERDICTS
                and has_price
                and has_timeframe
                and not dry_run
            ):
                offer.state = OfferState.NEEDS_ATTENTION
                offer.error_code = "settlement.pending"
                account.availability = Availability.SELLABLE
            else:
                offer.state = OfferState.SETTLED
                offer.settled_at = utcnow()
                account.availability = Availability.SELLABLE
        else:
            offer.state = OfferState.SETTLED
            offer.settled_at = utcnow()
            if result.verdict is Verdict.DUPLICATE:
                offer.error_detail = (
                    exchange.result.reason or "Buyer reported this number as already submitted"
                )
            account.availability = (
                Availability.LOCKED_2FA
                if result.verdict is Verdict.NEEDS_2FA
                else Availability.SELLABLE
            )

        # The same hold the chat path keeps: the code went to the buyer's app and its answer
        # settled nothing, so the number waits for a person rather than going back to stock.
        held_unconfirmed = _hold_an_unconfirmed_handover(
            offer,
            account,
            code_sent=exchange.code_sent,
            owed_sign_out=owed_sign_out,
            verdict=result.verdict,
            buyer_display=buyer_display,
            where="app",
        )
        if held_unconfirmed:
            reason = held_unconfirmed
            log.warning(
                "offer.handover_unconfirmed",
                phone=phone,
                buyer=buyer_key,
                verdict=result.verdict.value,
            )

        # Where the number goes, from the buyer's own error code rather than from parsed
        # chat text. Only the number's own faults leave the pool; everything else stays
        # sellable with a dated note, the same rule the chat path keeps (**D73**).
        if not dry_run:
            _file_miniapp_outcome(
                session,
                account,
                buyer_name=buyer_display,
                exchange=exchange,
                buyer_id=buyer_id,
                offer_id=offer_id,
                actor=actor,
            )

        audit.record(
            session,
            action=f"offer.{result.verdict.value}",
            actor=actor,
            entity_type="offer",
            entity_id=offer_id,
            run_id=run_id,
            after={
                "phone": phone,
                "verdict": result.verdict.value,
                "rules_version": version,
                "price_cents": result.price_cents,
                "handover_ack": owed_sign_out,
                "held_unconfirmed": bool(held_unconfirmed),
                "dry_run": dry_run,
                "transport": "mini_app",
            },
        )

    if owed_sign_out:
        log.info(
            "offer.handover_acknowledged",
            phone=phone,
            buyer=buyer_key,
            quoted_price_cents=handover.price_cents if handover else None,
            verdict=result.verdict.value,
        )

    return OfferOutcome(
        phone=phone,
        verdict=result.verdict,
        price_cents=result.price_cents,
        quoted_price_cents=result.quoted_price_cents
        or (handover.price_cents if handover else None),
        verification_seconds=window,
        detail=reason,
        offer_id=offer_id,
        transcript=transcript,
        sign_out_required=exchange.sign_out_required or bool(requires_sign_out),
        handover_ack=owed_sign_out and not dry_run,
        spent_with_this_buyer=spent_with_this_buyer,
        # `submit_throttled`, `account_action_not_allowed`: the app's answer to the seller,
        # given for a number that did go over. The offer stands as the buyer answered it, and
        # the run stops here rather than submitting the next number into the same answer.
        buyer_unavailable=exchange.buyer_unavailable,
        # The same count the chat path keeps (**D135**): the code went into the buyer's app
        # and its answer settled nothing.
        code_sent=bool(exchange.code_sent) and not dry_run,
        unconfirmed=bool(held_unconfirmed) and handover is None,
    )


def _file_miniapp_outcome(
    session: Session,
    account: Account,
    *,
    buyer_name: str,
    exchange,
    buyer_id: int,
    offer_id: int,
    actor: str,
) -> None:
    """File a mini-app buyer's answer on the account, from its `error_code`.

    The chat path reads the buyer's sentence with `parse_event`; a mini-app buyer has no
    sentence, only a stable `error_code`. The buckets are the same ones, reached directly.
    """
    from ..domain.states import AccountDisposition
    from . import outcomes

    verdict = exchange.result.verdict
    raw = " ".join((exchange.raw_reply or "").split())
    event = BuyerEvent(
        kind=(
            exchange.handover_event.kind
            if exchange.handover_event is not None
            else EventKind.REJECTED
        ),
        phone=account.phone,
        detail=exchange.result.reason,
        raw=raw[:200],
    )

    if verdict is Verdict.DUPLICATE:
        outcome = outcomes.duplicate_outcome(session, account, buyer_id=buyer_id)
        outcomes.file_outcome(
            session,
            account,
            buyer_name=buyer_name,
            outcome=outcome,
            event=event,
            actor=actor,
            offer_id=offer_id,
        )
        return
    if verdict is Verdict.NEEDS_2FA:
        outcome = outcomes.Outcome("a cloud password is in the way", Availability.LOCKED_2FA)
        outcomes.file_outcome(
            session,
            account,
            buyer_name=buyer_name,
            outcome=outcome,
            event=event,
            actor=actor,
            offer_id=offer_id,
        )
        return
    if verdict is Verdict.REJECTED:
        code = str(getattr(exchange, "error_code", "") or "")
        if code == "phone_number_banned":
            # Telegram's own word, relayed by the buyer's sign-in attempt: the number is
            # banned, whoever asks. Filed as the dial would file it.
            outcome = outcomes.Outcome(
                "banned at Telegram", Availability.QUARANTINED, AccountDisposition.BANNED
            )
        elif getattr(exchange, "code_sent", False):
            # The buyer's sell screen says it plainly: rejected accounts are deleted right
            # away and can't be returned. True of an account it *holds* — the login code went
            # over — and filed as deleted, with the buyer's words on the row.
            outcome = outcomes.Outcome(
                "rejected and deleted by the buyer",
                Availability.QUARANTINED,
                AccountDisposition.DELETED,
            )
        else:
            # Refused at `send-code`, before any code: the buyer never signed in as the
            # account and holds nothing. Until 2026-11-09 this was filed *deleted* all the
            # same — 17 of 18 numbers in one run, every one of them still ours and sellable
            # elsewhere. The number stays where it is; the note says what the buyer said.
            outcome = outcomes.Outcome("refused the number before any code — it stays ours")
        outcomes.file_outcome(
            session,
            account,
            buyer_name=buyer_name,
            outcome=outcome,
            event=event,
            actor=actor,
            offer_id=offer_id,
        )
        return
    # FAILED / UNKNOWN: the number stays where it was, with a dated note saying what the
    # buyer answered. The same rule as the chat path — only the number's own faults leave.
    if raw:
        line = f"{utcnow():%Y-%m-%d %H:%M}Z — {buyer_name}: {raw}"
        account.notes = f"{account.notes.rstrip()}\n{line}" if account.notes else line
