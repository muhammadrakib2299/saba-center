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

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.states import Availability, Capacity, Liveness
from ..infra.models import Account, Buyer, BuyerCountryPrice, CountryCapacity, Proxy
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


def for_account(
    session: Session,
    account: Account,
    *,
    prices: dict[str, list[tuple[Buyer, BuyerCountryPrice]]] | None = None,
    full: dict[tuple[int, str], str | None] | None = None,
    spent: dict[int, set[int]] | None = None,
    clears: dict[str, str] | None = None,
    now=None,
) -> Readiness:
    """The seven checks for one account, in the order worth fixing them — eight while new
    stock is cleared automatically (§261).

    ``clears`` is :func:`scrubbing.open_clears_for` over the page, taken once by the batch
    callers; a single call asks for its one account.
    """
    from ..infra.db import utcnow

    now = now or utcnow()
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
    proxy = session.get(Proxy, account.proxy_id) if account.proxy_id else None
    if proxy is None:
        exit_ok, exit_detail = False, "no exit configured — it would dial from your own IP"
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
        # D57: with the policy on, the other devices are signed out right before the
        # hand-over, so a shared account is only *not ready* while Telegram would refuse
        # that — the day after our session was created has not come yet.
        from . import possession

        endable = possession.endable_at(account, now=now)
        # "1 other session(s)" is a plural nobody writes by hand. One device or several is a
        # difference the reader can see, and the parenthesis makes them do the work instead.
        device = "device" if others == 1 else "devices"
        it = "it" if others == 1 else "them"
        if possession.policy_on() and endable is None:
            sessions_ok = True
            sessions_detail = (
                f"{others} other {device} signed in — signed out right before the number "
                "is handed over"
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

    # 4b. Cleared — only while *Clear an account as it joins Active Stock* is on (§261). The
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
    prices = _price_index(session)
    full = _full_pairs(session, now)
    spent = _spent_index(session, accounts)
    clears = _clears(session, accounts)
    out: dict[int, tuple[bool, str | None]] = {}
    for account in accounts:
        if account.availability is not Availability.SELLABLE:
            out[account.id] = (False, None)
            continue
        report = for_account(
            session, account, prices=prices, full=full, spent=spent, clears=clears, now=now
        )
        out[account.id] = (report.ready, report.blocker.key if report.blocker else None)
    return out


def summarise(session: Session, accounts: list[Account] | None = None) -> ReadinessSummary:
    """The same seven checks across a set of accounts, counting only the first failure.

    Counting every failure would say "28 need verifying, 28 need an exit" about the same 28
    accounts and hide the fact that one fix clears both.
    """
    from ..infra.db import utcnow

    now = utcnow()
    if accounts is None:
        accounts = list(session.scalars(select(Account).where(Account.deleted_at.is_(None))))
    prices = _price_index(session)
    full = _full_pairs(session, now)
    spent = _spent_index(session, accounts)
    clears = _clears(session, accounts)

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
            session, account, prices=prices, full=full, spent=spent, clears=clears, now=now
        )
        if report.ready:
            out.ready += 1
            out.revenue_cents += report.best_price_cents or 0
        else:
            blocker = report.blocker
            assert blocker is not None
            out.blockers[blocker.key] = out.blockers.get(blocker.key, 0) + 1
    return out
