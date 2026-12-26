"""Is this account actually ready to sell?

Seven things have to be true at once, and until now they lived in seven different places: the
verify result, the sidecar's API credentials, the exit's health, the R2 2FA gap, the country
resolution, and whether any buyer is currently paying for that country. An operator asking
"can I sell this?" had to check all six by eye, and the honest answer to "why not?" was
usually somewhere they had not looked.

Nothing here talks to Telegram or the network. Every check reads a fact that some earlier
step already recorded, which is what makes it cheap enough to compute for a whole inventory
and safe enough to run inside an HTTP request.

The checks are ordered by dependency, so the **first** failure is the one worth acting on: an
account with no API credentials has an exit problem too, but fixing the exit will not help
it — and liveness sits *below* the exit, because signing in is how you find out. A wait
Telegram has asked of the number sits between the two, and only while it is running.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import Select, and_, case, exists, false, func, or_, select
from sqlalchemy.orm import Session

from ..domain.states import AccountDisposition, Availability, Capacity, Liveness, TaskState
from ..infra.db import in_parts
from ..infra.models import Account, Buyer, BuyerCountryPrice, CountryCapacity, Proxy, Task
from ..infra.telegram import VerifyOutcome

#: The same window `domain.routing` refuses a price beyond. The two used to disagree, so a
#: drawer could say "ready — TG-Lion pays 100c" about a price a run would then reject as
#: too old, and the operator got two answers to one question.
from .pricing import DEFAULT_MAX_AGE
from .proxies import NOT_CONNECTED

#: An availability that is not `sellable` but is not a *fault* either — the account is
#: mid-flight or deliberately held, and saying "not ready" about it would be noise.
#:
#: ``HELD`` is here because a buyer that acknowledged the number is holding it while the
#: sign-out is owed: that is an offer in flight by any reading, and running it through the
#: seven checks reported it as a *blocker* on the panel that is telling the operator to wait.
IN_FLIGHT = {Availability.OFFERED, Availability.SOLD, Availability.HELD}

#: Availabilities that are **parked**: out of the pool, and with work already under way or a
#: fate recorded. Not ready, and not a work item either — which is the whole distinction §243
#: drew for `quarantined` and then drew for that bucket alone.
#:
#: ``LOCKED_2FA`` is the one that was missed, on the same panel and one bucket over: the Health
#: scan's own callout says *"25 carry a cloud password nobody here holds — in 2FA Waiting, with
#: the reset queued"*, whose point is that **nothing needs clicking**, and three lines below it
#: the blocker list said *25 · cloud password we do not hold — fix this first* about the very
#: same rows. That is §243's complaint restated about work **D84** says is already running.
PARKED = {Availability.QUARANTINED, Availability.LOCKED_2FA}


@dataclass(frozen=True, slots=True)
class Check:
    key: str
    label: str
    ok: bool
    detail: str
    """Why it failed, or what it confirmed. Never a secret — I7."""


@dataclass
class Readiness:
    phone: str
    checks: list[Check] = field(default_factory=list)
    best_buyer: str | None = None
    best_price_cents: int | None = None

    @property
    def ready(self) -> bool:
        return all(c.ok for c in self.checks)

    @property
    def blocker(self) -> Check | None:
        """The first thing to fix. Later failures are often consequences of this one."""
        return next((c for c in self.checks if not c.ok), None)


def _price_index(session: Session) -> dict[str, list[tuple[Buyer, BuyerCountryPrice]]]:
    """Every active buyer's live prices, by country. Built once per sweep, not per account."""
    buyers = {b.id: b for b in session.scalars(select(Buyer).where(Buyer.active.is_(True)))}
    index: dict[str, list[tuple[Buyer, BuyerCountryPrice]]] = {}
    for row in session.scalars(select(BuyerCountryPrice)):
        buyer = buyers.get(row.buyer_id)
        # A delisted country is not on offer at any price (SESSION.md §24-25).
        if buyer is None or row.delisted_at is not None:
            continue
        index.setdefault(row.country_iso, []).append((buyer, row))
    return index


def _full_pairs(session: Session, now) -> dict[tuple[int, str], str | None]:
    """Buyer × country pairs not offerable right now, and who shut each: ``None`` for the
    price sync's own *Full*, :attr:`CountryCapacity.OPERATOR` for the operator's hand (§242)."""
    return {
        (row.buyer_id, row.country_iso): row.closed_by
        for row in session.scalars(select(CountryCapacity))
        if row.shut(now)
    }


def _spent_index(session: Session, accounts: list[Account]) -> dict[int, set[int]]:
    """Which buyers have already been offered each of these numbers (**B6**), by account id.

    One query for the page, in the shape of `_price_index` and `_full_pairs` beside it: the
    whole point of those is that a readiness pass over fifty rows is a handful of queries, not
    fifty times a handful.

    **The run's own rule** (`selling.buyers_that_saw`; the money audit, 2026-11-18): by the
    number, and not counting an offer stopped before contact. This asked by ``account_id`` and
    counted every row, so a number stopped once at pre-flight dropped out of *Ready* for that
    buyer for good while the run would still offer it, and a sale rebuilt from a buyer's chat —
    which names the number and no account row — was missed.
    """
    from . import hub_offers
    from .selling import buyers_that_saw

    phones = [account.phone for account in accounts]
    seen = buyers_that_saw(session, phones)
    elsewhere = hub_offers.other_computer_buyers(session, phones)
    out: dict[int, set[int]] = {}
    for account in accounts:
        combined = set(seen.get(account.phone, ())) | set(elsewhere.get(account.phone, ()))
        if combined:
            out[account.id] = combined
    return out


def _clears(session: Session, accounts: list[Account]) -> dict[str, str]:
    """Which of these have a clear queued or running — one query for the page, and none at all
    while new stock is not cleared automatically, because nothing reads it then (§261)."""
    from . import scrubbing

    return scrubbing.open_clears_for(session, accounts) if scrubbing.automatic() else {}


def _proxies_of(session: Session, accounts: Iterable[Account]) -> dict[int, Proxy]:
    """The exits of these accounts, by id — one question for the page, like the three above."""
    wanted = sorted({account.proxy_id for account in accounts if account.proxy_id})
    return {
        proxy.id: proxy
        for part in in_parts(wanted)
        for proxy in session.scalars(select(Proxy).where(Proxy.id.in_(part)))
    }


def checked_since(now: datetime) -> datetime:
    """Before this moment a last check is too old to sell on — the run's own rule
    (``selling.stop_for``), and the same setting."""
    from . import app_settings

    return now - timedelta(days=int(app_settings.value("verification_stale_days")))


def for_account(
    session: Session,
    account: Account,
    *,
    prices: dict[str, list[tuple[Buyer, BuyerCountryPrice]]] | None = None,
    full: dict[tuple[int, str], str | None] | None = None,
    spent: dict[int, set[int]] | None = None,
    clears: dict[str, str] | None = None,
    proxies: dict[int, Proxy] | None = None,
    since: datetime | None = None,
    now=None,
) -> Readiness:
    """The checks for one account, in the order worth fixing them — one more while new
    stock is cleared automatically (§261).

    ``clears`` is :func:`scrubbing.open_clears_for` over the page, taken once by the batch
    callers; a single call asks for its one account. ``proxies`` is the same for the exits
    (:func:`_proxies_of`): without it every account of a page asked for its own, which was one
    question per account — 2,000 of them for the Inventory's header at 2,000 accounts (D264).

    **A check that reads something new about the account must be named in
    :func:`_signature`** — the counts over a whole inventory judge one account of each kind,
    and a kind is defined by what the checks read
    (``tests/test_the_readiness_groups_know_what_the_checks_read.py`` fails otherwise).
    """
    from ..infra.db import utcnow

    now = now or utcnow()
    since = since or checked_since(now)
    prices = _price_index(session) if prices is None else prices
    full = _full_pairs(session, now) if full is None else full
    spent = _spent_index(session, [account]) if spent is None else spent

    report = Readiness(phone=account.phone)

    # 1. Can a Telegram client be built for it at all?
    has_creds = account.dialable
    report.checks.append(
        Check(
            "credentials",
            "API credentials",
            has_creds,
            "present" if has_creds else "the sidecar carried no api_id/api_hash",
        )
    )

    # 2. Is there a working way out? Liveness is *learned through* the exit, so a dead exit
    #    must rank above it — otherwise 31 accounts report "needs verifying" when the fix is
    #    one subscription.
    if not account.proxy_id:
        proxy = None
    elif proxies is not None:
        proxy = proxies.get(account.proxy_id)
    else:
        proxy = session.get(Proxy, account.proxy_id)
    if proxy is None:
        exit_ok, exit_detail = False, "no exit — nothing dials it until it has one"
    elif proxy.health == "ok":
        exit_ok, exit_detail = True, f"{proxy.host}:{proxy.port} reachable"
    elif proxy.last_code == NOT_CONNECTED:
        # Not dialled: its password is a provider's placeholder and the proxy account that fills
        # it in is not connected here (bugs.md, 2026-11-18). *Unlock the app* is not the fix;
        # the check's own words name the one that is.
        exit_ok = False
        exit_detail = f"{proxy.host}:{proxy.port} — {proxy.last_detail or 'not dialled'}"
    elif proxy.health == "unknown":
        # Never tested with its credentials — the check ran against a locked vault. Saying
        # "reachable" here is what let a total outage read as a green dashboard.
        exit_ok = False
        exit_detail = (
            f"{proxy.host}:{proxy.port} — not tested with its credentials; "
            "unlock the app and check the exits"
        )
    else:
        exit_ok = False
        exit_detail = f"{proxy.host}:{proxy.port} — {proxy.last_detail or proxy.health}"
    report.checks.append(Check("exit", "Exit", exit_ok, exit_detail))

    # 2b. Has Telegram asked this number to wait? Only while a wait is running (review T3).
    #
    # Above *Signs in*, because that is the check it used to be mistaken for: a verify that
    # meets the wait files *unreachable*, and the row then said *fix the exit, then re-verify*
    # about an exit that had just carried Telegram's answer. And a check of its own, because a
    # wait met by a **run** leaves `verify_result` at *alive* — every other check passes, and
    # nothing said why the number was not going out. There is nothing to click; the sentence
    # carries the time.
    if account.flood_wait_left(now) > 0:
        from .verification import flood_wait_sentence

        report.checks.append(Check("flood", "Telegram's wait", False, flood_wait_sentence(account)))

    # 3. Does it still sign in?
    #
    # `liveness` is deliberately *not* demoted by an unreachable verify — a proxy outage must
    # not turn the whole stock dead in one sweep (R5). But that leaves `alive` standing on a
    # dial that never arrived, and this check used to read only `liveness`: five accounts
    # reported "Signs in: verified" while every dial was failing. The verdict is kept; the
    # staleness is now shown.
    unreachable = (account.verify_result or "") == VerifyOutcome.UNREACHABLE.value
    alive = account.liveness is Liveness.ALIVE and not unreachable
    if account.liveness is Liveness.ALIVE and unreachable and account.flood_until is not None:
        # Not the exit's, during the wait or after it. While it runs the line above is the
        # blocker and this one only has to not contradict it; once it has run out and
        # nothing has asked Telegram since, this is the first failure and says what happens.
        alive_detail = (
            "not asked again while Telegram's wait is running"
            if account.flood_wait_left(now) > 0
            else "the last dial met a wait Telegram asked for, which is over now — it is "
            "verified again on its own within the hour"
        )
    elif account.liveness is Liveness.ALIVE and unreachable:
        alive_detail = "the last dial never reached Telegram — fix the exit, then re-verify"
    else:
        alive_detail = {
            Liveness.ALIVE: "verified",
            Liveness.DEAD: "Telegram holds no authorisation",
            Liveness.BANNED: "banned by Telegram",
            Liveness.UNKNOWN: "never verified — run a check",
        }[account.liveness]
    report.checks.append(Check("alive", "Signs in", alive, alive_detail))

    # 3a. And was that lately enough? A run passes over a number whose last check is older than
    #     the setting (`selling.stop_for`), and nothing checks one by itself (**D175**): it was
    #     green here, and in no run, until somebody guessed (todo.md §53, 3). Only when it is the
    #     answer: a number that does not sign in is told that, and not how long ago it was asked.
    if alive and (account.last_verified_at is None or account.last_verified_at < since):
        days = (now - since).days
        report.checks.append(
            Check(
                "stale",
                "Last check",
                False,
                f"last verified over {days} days ago — verify it again"
                if account.last_verified_at is not None
                else "no check is on record — verify it",
            )
        )

    # 3b. Is anyone else signed in? This is what a refused sale actually looks like.
    #
    # A buyer will not credit an account it cannot take sole possession of, and says so in
    # those words: *"you have an active session you haven't logged out from. Please wait 24
    # hours to verify the number"* (**B7b**). It is not our session — settlement revokes that
    # seconds after the sale, provably — it is the registrator's login, or an earlier buyer's
    # attempt, still authorized on the number.
    #
    # It sits directly below `alive` because it is learned on the same dial and means nothing
    # without one. It is deliberately **not** a hard blocker in the drawer: the sale is still
    # worth recording if it happens, some buyers do not check, and only the operator can weigh
    # that. What it must not do is stay invisible until the buyer refuses an hour later.
    others = account.other_sessions
    if others is None:
        # Never looked ≠ none, and drawing them the same way is how a number nobody has
        # checked reads as clean. Not a failure either — it is an absence of evidence, and
        # every account verified before this existed has one.
        sessions_ok, sessions_detail = True, "not checked — verify the account to find out"
    elif others == 0:
        sessions_ok = True
        sessions_detail = "no other sessions at the last check"
    else:
        # D57: with the policy on, the other devices are signed out by the hourly pass, or
        # right before the hand-over if that comes first. So a shared account is only *not
        # ready* while Telegram would refuse that — the day after our session was created has
        # not come yet.
        from . import possession

        endable = possession.endable_at(account, now=now)
        # "1 other session(s)" is a plural nobody writes by hand. One device or several is a
        # difference the reader can see, and the parenthesis makes them do the work instead.
        device = "device" if others == 1 else "devices"
        it = "it" if others == 1 else "them"
        if possession.policy_on() and endable is None:
            sessions_ok = True
            sessions_detail = (
                f"{others} other {device} signed in — signed out within the hour, or right "
                "before the number is handed over"
            )
        elif possession.policy_on():
            sessions_ok = possession.shared_allowed()
            sessions_detail = (
                f"{others} other {device} signed in — this session can sign {it} out from "
                f"{endable:%d %b %H:%M} UTC"
                + ("; handed over shared until then (setting)" if sessions_ok else "")
            )
        else:
            sessions_ok = possession.shared_allowed()
            sessions_detail = (
                f"{others} other {device} signed in at the last check — a buyer that "
                "requires sole possession will refuse to verify this number"
            )
    report.checks.append(Check("other_sessions", "Other sessions", sessions_ok, sessions_detail))

    # 4. R2 & todo §29: a standing cloud password means buyers ask for it or refuse the number
    #    outright — even when we hold it.
    #
    # Four answers:
    # - unheld gap: seven-day reset path;
    # - wall session: never signed in, cannot reset;
    # - held password still standing: NOT ready until removed with the held password (automatic
    #   under `clear_cloud_passwords_automatically`, or one click from the drawer);
    # - none set: ready.
    gap = account.cloud_password_gap
    walled = account.cloud_password_unreachable
    held_standing = (
        bool(account.twofa_present) and account.twofa_password_enc is not None and not walled
    )
    if gap:
        twofa_detail = (
            "a cloud password is set and we do not hold it — reset it from the drawer; "
            "Telegram removes it after seven days"
        )
        report.checks.append(Check("twofa", "2FA", False, twofa_detail))
    elif walled:
        # The next action, stated: a wall account can only be unstuck by signing it in fresh —
        # which needs a new login code sent to the number — and this app has no way to receive
        # that code for a number it is not already signed into (every OTP path reads the
        # account's own Telegram service chat, which needs an authorised session). So there is
        # nothing to click; it sells only if you can sign it in out of band (2026-10-08 audit).
        twofa_detail = (
            "saved at the cloud-password wall — a password stands and this session was never "
            "signed in, so there is no session to reset with. Unstucking it needs a fresh login "
            "code to the number, which the app cannot receive; set it aside unless you can sign "
            "it in yourself"
        )
        report.checks.append(Check("twofa", "2FA", False, twofa_detail))
    elif held_standing:
        from . import cloud_password as cloud_password_service

        if cloud_password_service.automatic():
            twofa_detail = (
                "a cloud password is held here — removing it automatically before sale; "
                "not ready until it is gone"
            )
        else:
            twofa_detail = (
                "a cloud password is held here — buyers ask for it or refuse the number; "
                "remove it from the drawer before offering"
            )
        report.checks.append(Check("twofa_held", "2FA", False, twofa_detail))
    else:
        report.checks.append(Check("twofa", "2FA", True, "none set"))

    # 4b. Cleared — only while *Clear an account as it joins Active* is on (§261). The
    #     switch is a promise about what a buyer receives, so a number still waiting for its
    #     clear is not ready, and the words are the ones the run's pre-flight stops with.
    from . import scrubbing

    if scrubbing.automatic():
        state = (
            clears if clears is not None else scrubbing.open_clears_for(session, [account])
        ).get(account.phone)
        waiting = scrubbing.clear_blocker(account, state)
        cleared_detail = waiting or (
            f"cleared {account.scrubbed_at:%Y-%m-%d %H:%M}Z" if account.scrubbed_at else "cleared"
        )
        report.checks.append(Check("cleared", "Cleared", waiting is None, cleared_detail))

    # 5. Country — routing is per country, so an unresolved one can never be priced.
    iso = (account.country_iso or "").lower()
    report.checks.append(
        Check(
            "country",
            "Country",
            bool(iso),
            iso.upper() if iso else "could not be resolved from the number",
        )
    )

    # 6. Is anyone actually buying it today?
    fresh_since = now - DEFAULT_MAX_AGE
    listed = prices.get(iso, [])
    # **A buyer that already has this number cannot buy it again** (**B6**).
    #
    # Until §223 this check ignored that, so a number TG-Lion had already answered *"number
    # already exists"* to still read **Worth: TG-Lion 90c** on its row and still counted as
    # *ready*. The money was not there — the best buyer who could actually take it was the
    # second-best price, or nobody — and a run would spend the offer to be told so again.
    #
    # It is also what keeps the row honest about a number one buyer has already seen: the best
    # buyer named here is the best one that can still take it, and what they pay — not the one
    # that already has it. Since §239 a duplicate leaves the pool the moment it is said, so this
    # mostly describes a number the operator has *released* to try the next buyer.
    seen_by = spent.get(account.id, set())
    live = [
        (buyer, row)
        for buyer, row in listed
        if (buyer.id, iso) not in full
        and row.capacity != Capacity.FULL
        and row.observed_at >= fresh_since
    ]
    offers = [(buyer, row) for buyer, row in live if buyer.id not in seen_by]
    if offers:
        buyer, row = max(offers, key=lambda pair: pair[1].price_cents)
        report.best_buyer = buyer.key
        report.best_price_cents = row.price_cents
        detail = f"{buyer.display_name} pays {row.price_cents}c"
        if len(offers) < len(live):
            already = len(live) - len(offers)
            detail += f" · {already} buyer{'s' if already > 1 else ''} already has it"
    elif not iso:
        detail = "no country, so no price"
    elif live:
        # Every buyer pricing the country has been offered this number already — the same
        # fact `outcomes.duplicate_outcome` writes on the note when the last of them says so.
        detail = "every buyer that pays for this country has already been offered it"
    elif any(row.observed_at < fresh_since for _buyer, row in listed):
        detail = "every price for this country is too old to route on — refresh them"
    elif listed:
        # The operator's own hand, named as such (§242): a country shut on the Prices page
        # reads *closed by you*, not *full*, because nothing but the operator reopens it.
        #
        # **Whenever any of them is theirs, not only when all of them are.** This branch is
        # reached whenever no buyer is *live* for the country, which a published `Full` or a
        # sync row reaches as easily as a close — so with two buyers pricing DE, one shut by
        # the operator and one publishing Full, `len(shut) == len(listed)` failed and the
        # drawer said *every buyer listing it is full*: false about both, and it hid the one
        # of the two the operator can actually act on. `preflight` and `eligible` name their
        # hand correctly for the same pair; this is the third reader saying the same thing.
        shut = [
            buyer.display_name
            for buyer, _row in listed
            if full.get((buyer.id, iso)) == CountryCapacity.OPERATOR
        ]
        if shut and len(shut) == len(listed):
            detail = "closed by you for " + ", ".join(shut)
        elif shut:
            detail = (
                "closed by you for "
                + ", ".join(shut)
                + f"; the other {len(listed) - len(shut)} listing it "
                + ("is" if len(listed) - len(shut) == 1 else "are")
                + " full"
            )
        else:
            detail = "every buyer listing it is full"
    else:
        detail = "no active buyer is listing this country"
    report.checks.append(Check("buyer", "A buyer wants it", bool(offers), detail))

    return report


def for_sale(account: Account) -> str | None:
    """Why a number is not for sale at all, or nothing when it is.

    The checks above ask whether a number *could* be sold. For one account's own panel that is not
    enough: a number that is held passed them all, and the panel said *ready*, with a best price.
    Selling by hand asks the checks alone, because a held number can be sold by hand.
    """
    match account.availability:
        case Availability.HELD:
            return "held back — a person has to say what became of it"
        case Availability.OFFERED:
            return "a run or a sale by hand has it now"
        case Availability.SOLD:
            return "sold"
        case Availability.LOCKED_2FA:
            return "waiting for its cloud password to be removed"
        case Availability.QUARANTINED if account.disposition is AccountDisposition.WAITING:
            return "waiting, until its date"
        case Availability.QUARANTINED if account.disposition is not None:
            return f"filed as {account.disposition.value}"
        case Availability.QUARANTINED:
            return "set aside"
    return None


@dataclass
class ReadinessSummary:
    total: int = 0
    ready: int = 0
    in_flight: int = 0
    """Offered or sold — not ready, and not a problem either."""
    set_aside: int = 0
    """Quarantined under a fate — dead, banned, frozen, deleted, duplicate, waiting. Not ready,
    and not a check to fix either: Telegram refused it, or the operator parked it (§243)."""
    blockers: dict[str, int] = field(default_factory=dict)
    """How many accounts each check is the *first* failure for. This is the work list."""
    revenue_cents: int = 0
    """What the ready ones would fetch at today's best price."""


def evaluate(session: Session, accounts: list[Account]) -> dict[int, tuple[bool, str | None]]:
    """Per-account ``(ready, first_blocker_key)`` for one page of inventory.

    One price index and one capacity pass for the whole batch — never one per row. Only
    ``sellable`` accounts can be ready; every other availability reports ``(False, None)``
    so the UI can render "not applicable" instead of a misleading blocked reason.
    """
    from ..infra.db import utcnow

    now = utcnow()
    judged = [a for a in accounts if a.availability is Availability.SELLABLE]
    prices = _price_index(session)
    full = _full_pairs(session, now)
    spent = _spent_index(session, judged)
    clears = _clears(session, judged)
    proxies = _proxies_of(session, judged)
    since = checked_since(now)
    out: dict[int, tuple[bool, str | None]] = {}
    for account in accounts:
        if account.availability is not Availability.SELLABLE:
            out[account.id] = (False, None)
            continue
        report = for_account(
            session,
            account,
            prices=prices,
            full=full,
            spent=spent,
            clears=clears,
            proxies=proxies,
            since=since,
            now=now,
        )
        out[account.id] = (report.ready, report.blocker.key if report.blocker else None)
    return out


#: Which accounts a count or a list is about: the caller's own ``WHERE``, put on whatever
#: statement it is handed. A set too large to build is named this way and never listed.
Scope = Callable[[Select], Select]


def _everything(stmt: Select) -> Select:
    return stmt.where(Account.deleted_at.is_(None))


@dataclass(frozen=True, slots=True)
class Verdict:
    """What the checks say about one account, or about every account alike it."""

    ready: bool
    blocker: str | None
    """The key of the first failing check — ``None`` when ready."""
    price_cents: int = 0
    """Today's best price when ready, and nothing when not: a number that cannot go out is
    worth nothing today, whoever lists its country."""


#: The availabilities :func:`summarise` puts through the checks — everything that is neither
#: mid-flight nor parked.
_COUNTED = frozenset(set(Availability) - IN_FLIGHT - PARKED)

#: Where each part of :func:`_signature` sits in a row, by name.
_SIGNATURE = (
    "availability",
    "dialable",
    "exit_ok",
    "waiting",
    "liveness",
    "unreachable",
    "too_old",
    "others",
    "password",
    "password_held",
    "wall",
    "uncleared",
    "clearing",
    "country",
    "seen",
)
_AVAILABILITY = _SIGNATURE.index("availability")
_CLEARING = _SIGNATURE.index("clearing")
_SEEN = _SIGNATURE.index("seen")


def _signature(now: datetime, *, clearing: bool) -> tuple:
    """Everything a check reads about an account, as SQL — one value for each name above.

    **Two accounts equal in all of it get the same verdict**, which is what lets a whole
    inventory be counted by its groups (:func:`tally`): the database groups, and one account
    of each group is put through :func:`for_account`. So this must name every fact
    :func:`for_account` reads, and no fewer; each line says which check reads it. What a check
    only *words* differently (which exit, how many devices) is left out on purpose — the
    verdict is whether the check passes, and the count has no use for the sentence.

    ``seen`` is the one part that is not a kind: *which* buyers have had a number is the
    number's own fact, so those accounts are judged one by one (:func:`tally`).
    """
    from ..infra.telegram import VerifyOutcome
    from .hub_offers import offered_on_another_computer
    from .possession import RESET_ALLOWED_AFTER
    from .selling import seen_by_a_buyer

    held_until = now - RESET_ALLOWED_AFTER
    since = checked_since(now)
    open_clear = exists().where(
        Task.kind == "scrub_account",
        Task.account_id == Account.id,
        Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
    )
    return (
        # Which bucket of the count it falls in, and whether it is judged at all.
        Account.availability,
        # 1. credentials — `Account.dialable`.
        and_(Account.api_id.is_not(None), Account.api_id != 0, Account.api_hash_enc.is_not(None)),
        # 2. exit — there is one, and it works.
        func.coalesce(
            select(Proxy.health == "ok").where(Proxy.id == Account.proxy_id).scalar_subquery(),
            False,
        ),
        # 2b. flood — a wait Telegram asked for is still running (`Account.flood_wait_left`).
        and_(Account.flood_until.is_not(None), Account.flood_until > now),
        # 3. alive — the verdict, and whether the last dial reached Telegram.
        Account.liveness,
        func.coalesce(Account.verify_result, "") == VerifyOutcome.UNREACHABLE.value,
        # 3a. stale — the last check is older than a run accepts (`checked_since`).
        or_(Account.last_verified_at.is_(None), Account.last_verified_at < since),
        # 3b. other sessions — none known, some that can be signed out now, or some that
        #     Telegram will not let this session end yet (`possession.endable_at`).
        case(
            (or_(Account.other_sessions.is_(None), Account.other_sessions == 0), 0),
            (
                and_(
                    Account.session_created_at.is_not(None),
                    Account.session_created_at > held_until,
                ),
                2,
            ),
            else_=1,
        ),
        # 4. 2FA — `cloud_password_gap`, `cloud_password_unreachable`, and a held one standing.
        func.coalesce(Account.twofa_present, False),
        Account.twofa_password_enc.is_not(None),
        func.coalesce(Account.twofa_wall, False),
        # 4b. cleared — only while new stock is cleared automatically (`scrubbing.clear_blocker`).
        Account.scrubbed_at.is_(None) if clearing else false(),
        open_clear if clearing else false(),
        # 5 and 6. country, and through it the price.
        Account.country_iso,
        # 6. buyer — a number some buyer has already had (**B6**).
        or_(seen_by_a_buyer(Account.phone), offered_on_another_computer(Account.phone)),
    )


class _Judge:
    """The real checks, with what they share fetched once."""

    def __init__(self, session: Session, now: datetime) -> None:
        self.session = session
        self.now = now
        self.prices = _price_index(session)
        self.full = _full_pairs(session, now)
        self.since = checked_since(now)

    def of(
        self,
        account: Account,
        *,
        proxies: dict[int, Proxy],
        spent: dict[int, set[int]],
        clears: dict[str, str],
    ) -> Verdict:
        report = for_account(
            self.session,
            account,
            prices=self.prices,
            full=self.full,
            spent=spent,
            clears=clears,
            proxies=proxies,
            since=self.since,
            now=self.now,
        )
        if report.ready:
            return Verdict(True, None, report.best_price_cents or 0)
        blocker = report.blocker
        assert blocker is not None
        return Verdict(False, blocker.key)

    def kinds(self, wanted: dict[tuple, int]) -> dict[tuple, Verdict]:
        """A verdict for each kind of account, from the one account named for it."""
        by_id = {
            account.id: account
            for part in in_parts(sorted(set(wanted.values())))
            for account in self.session.scalars(select(Account).where(Account.id.in_(part)))
        }
        proxies = _proxies_of(self.session, by_id.values())
        out: dict[tuple, Verdict] = {}
        for key, account_id in wanted.items():
            account = by_id.get(account_id)
            if account is None:  # removed between the two questions: nothing left to count
                continue
            # Judged as one of its kind: no buyer has had it (the kind says so), and a clear
            # is open or it is not.
            clears = {account.phone: "queued"} if key[_CLEARING] else {}
            out[key] = self.of(account, proxies=proxies, spent={}, clears=clears)
        return out

    def each(self, accounts: list[Account]) -> dict[int, Verdict]:
        """A verdict for each of these, one by one — for the numbers a buyer has had."""
        spent = _spent_index(self.session, accounts)
        clears = _clears(self.session, accounts)
        proxies = _proxies_of(self.session, accounts)
        return {
            account.id: self.of(account, proxies=proxies, spent=spent, clears=clears)
            for account in accounts
        }


def _now() -> datetime:
    """This moment, to the millisecond the database keeps — so *is the wait still running*
    is the same answer in the grouped statement and in the check that follows it."""
    from ..infra.db import utcnow

    now = utcnow()
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def _numbered(parts: tuple) -> list:
    return [part.label(f"s{index}") for index, part in enumerate(parts)]


def tally(
    session: Session,
    scope: Scope = _everything,
    *,
    judged: Iterable[Availability] = (Availability.SELLABLE,),
) -> Iterator[tuple[Availability, int, Verdict | None]]:
    """Every account in ``scope`` as ``(availability, how many, verdict)``, by groups.

    **The count over a set too large to walk** (D264). One grouped statement says how many
    accounts there are of each kind (:func:`_signature`); one account of each kind is put
    through the real checks; the numbers a buyer has already had are judged one by one,
    because which buyers is each number's own fact. So a count costs what its *kinds* cost —
    a few dozen in a real inventory — and not what its accounts cost: the Inventory's header
    took 6.5 seconds at 2,000 accounts and did not answer at 40,000.

    The verdict is ``None`` for an availability outside ``judged`` — those are counted and
    not checked, as :func:`evaluate` and :func:`summarise` each leave some alone.
    """
    from . import scrubbing

    judged = frozenset(judged)
    now = _now()
    judge = _Judge(session, now)
    parts = _numbered(_signature(now, clearing=scrubbing.automatic()))
    inner = scope(select(Account.id.label("id"), *parts)).subquery()
    keys = [inner.c[f"s{index}"] for index in range(len(parts))]
    groups = session.execute(
        select(*keys, func.count(), func.min(inner.c.id)).group_by(*keys)
    ).all()

    wanted: dict[tuple, int] = {}
    one_by_one = False
    for *key, _count, first in groups:
        if key[_AVAILABILITY] not in judged:
            continue
        if key[_SEEN]:
            one_by_one = True
        else:
            wanted[tuple(key)] = first
    verdicts = judge.kinds(wanted)

    for *key, count, _first in groups:
        availability = key[_AVAILABILITY]
        if availability not in judged:
            yield availability, count, None
        elif not key[_SEEN] and tuple(key) in verdicts:
            yield availability, count, verdicts[tuple(key)]

    if one_by_one:
        seen = _signature(now, clearing=False)[_SEEN]
        accounts = list(
            session.scalars(
                scope(select(Account)).where(Account.availability.in_(list(judged)), seen)
            )
        )
        alone = judge.each(accounts)
        for account in accounts:
            yield account.availability, 1, alone[account.id]


def verdicts_of(
    session: Session, scope: Scope, *, order_by: tuple = ()
) -> list[tuple[int, bool, str | None]]:
    """:func:`evaluate` for a set too large to build: ``(id, ready, first blocker)`` in order.

    For the Inventory's *Ready* tab and its blocker filter, which have to know the verdict of
    every account that matches before they can show one page of them (D264). The rows read
    are the kind of each account and nothing else; one account of each kind is judged, as in
    :func:`tally`. Only ``sellable`` accounts can be ready — every other availability is
    ``(False, None)``, as :func:`evaluate` answers.
    """
    from . import scrubbing

    now = _now()
    judge = _Judge(session, now)
    parts = _numbered(_signature(now, clearing=scrubbing.automatic()))
    rows = session.execute(scope(select(Account.id, *parts)).order_by(*order_by)).all()

    wanted: dict[tuple, int] = {}
    one_by_one: list[int] = []
    for account_id, *key in rows:
        if key[_AVAILABILITY] is not Availability.SELLABLE:
            continue
        if key[_SEEN]:
            one_by_one.append(account_id)
        else:
            wanted.setdefault(tuple(key), account_id)
    kinds = judge.kinds(wanted)
    alone: dict[int, Verdict] = {}
    for part in in_parts(one_by_one):
        accounts = list(session.scalars(select(Account).where(Account.id.in_(part))))
        alone.update(judge.each(accounts))

    out: list[tuple[int, bool, str | None]] = []
    for account_id, *key in rows:
        verdict = alone.get(account_id) if key[_SEEN] else kinds.get(tuple(key))
        if key[_AVAILABILITY] is not Availability.SELLABLE or verdict is None:
            out.append((account_id, False, None))
        else:
            out.append((account_id, verdict.ready, verdict.blocker))
    return out


def summarise(
    session: Session, accounts: list[Account] | None = None, *, scope: Scope | None = None
) -> ReadinessSummary:
    """The same checks across a set of accounts, counting only the first failure.

    Counting every failure would say "28 need verifying, 28 need an exit" about the same 28
    accounts and hide the fact that one fix clears both.

    With a list of ``accounts`` in hand, each is put through the checks. With none, the whole
    inventory is counted — or the part of it ``scope`` names, such as one import's accounts —
    **by groups** (:func:`tally`), which costs the same at 400 accounts and at 40,000.
    """
    if accounts is None:
        out = ReadinessSummary()
        for availability, count, verdict in tally(session, scope or _everything, judged=_COUNTED):
            out.total += count
            if availability in IN_FLIGHT:
                out.in_flight += count
            elif availability in PARKED:
                # Set aside is not on the work list (§243): see the note in the loop below.
                out.set_aside += count
            elif verdict is not None and verdict.ready:
                out.ready += count
                out.revenue_cents += count * verdict.price_cents
            elif verdict is not None and verdict.blocker:
                out.blockers[verdict.blocker] = out.blockers.get(verdict.blocker, 0) + count
        return out

    from ..infra.db import utcnow

    now = utcnow()
    judged = [a for a in accounts if a.availability not in IN_FLIGHT | PARKED]
    prices = _price_index(session)
    full = _full_pairs(session, now)
    spent = _spent_index(session, judged)
    clears = _clears(session, judged)
    proxies = _proxies_of(session, judged)
    since = checked_since(now)

    out = ReadinessSummary(total=len(accounts))
    for account in accounts:
        if account.availability in IN_FLIGHT:
            out.in_flight += 1
            continue
        if account.availability in PARKED:
            # Set aside is not on the work list. Import #13's panel read *35 not verified yet —
            # fix this first* about thirty-five numbers Telegram had just verified and refused:
            # the `alive` check fails for a dead account, and the panel's word for that key is
            # *not verified yet*. Counted on its own so the total still adds up and the panel
            # can say what it is (§243) — and `PARKED`, not `QUARANTINED` alone, so the 2FA
            # Waiting rows the callout above it calls *already under way* stop appearing in
            # the list underneath as something to fix first.
            out.set_aside += 1
            continue
        report = for_account(
            session,
            account,
            prices=prices,
            full=full,
            spent=spent,
            clears=clears,
            proxies=proxies,
            since=since,
            now=now,
        )
        if report.ready:
            out.ready += 1
            out.revenue_cents += report.best_price_cents or 0
        else:
            blocker = report.blocker
            assert blocker is not None
            out.blockers[blocker.key] = out.blockers.get(blocker.key, 0) + 1
    return out
