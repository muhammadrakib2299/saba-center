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
it — and liveness sits *below* the exit, because signing in is how you find out.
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

#: An availability that is not `sellable` but is not a *fault* either — the account is
#: mid-flight or deliberately held, and saying "not ready" about it would be noise.
IN_FLIGHT = {Availability.OFFERED, Availability.SOLD}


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


def _full_pairs(session: Session, now) -> set[tuple[int, str]]:
    return {
        (row.buyer_id, row.country_iso)
        for row in session.scalars(select(CountryCapacity))
        if row.reopen_after_at is None or row.reopen_after_at > now
    }


def for_account(
    session: Session,
    account: Account,
    *,
    prices: dict[str, list[tuple[Buyer, BuyerCountryPrice]]] | None = None,
    full: set[tuple[int, str]] | None = None,
    now=None,
) -> Readiness:
    """The seven checks for one account, in the order worth fixing them."""
    from ..infra.db import utcnow

    now = now or utcnow()
    prices = _price_index(session) if prices is None else prices
    full = _full_pairs(session, now) if full is None else full

    report = Readiness(phone=account.phone)

    # 1. Can a Telegram client be built for it at all?
    has_creds = bool(account.api_id) and account.api_hash_enc is not None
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

    # 3. Does it still sign in?
    #
    # `liveness` is deliberately *not* demoted by an unreachable verify — a proxy outage must
    # not turn the whole stock dead in one sweep (R5). But that leaves `alive` standing on a
    # dial that never arrived, and this check used to read only `liveness`: five accounts
    # reported "Signs in: verified" while every dial was failing. The verdict is kept; the
    # staleness is now shown.
    unreachable = (account.verify_result or "") == VerifyOutcome.UNREACHABLE.value
    alive = account.liveness is Liveness.ALIVE and not unreachable
    if account.liveness is Liveness.ALIVE and unreachable:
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

    # 4. R2: a cloud password we do not hold means the buyer cannot finish the sale.
    gap = bool(account.twofa_present) and account.twofa_password_enc is None
    report.checks.append(
        Check(
            "twofa",
            "2FA",
            not gap,
            "a cloud password is set and we do not hold it — reset it from the drawer; "
            "Telegram removes it after seven days"
            if gap
            else ("password stored" if account.twofa_present else "none set"),
        )
    )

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
    offers = [
        (buyer, row)
        for buyer, row in listed
        if (buyer.id, iso) not in full
        and row.capacity != Capacity.FULL
        and row.observed_at >= fresh_since
    ]
    if offers:
        buyer, row = max(offers, key=lambda pair: pair[1].price_cents)
        report.best_buyer = buyer.key
        report.best_price_cents = row.price_cents
        detail = f"{buyer.display_name} pays {row.price_cents}c"
    elif not iso:
        detail = "no country, so no price"
    elif any(row.observed_at < fresh_since for _buyer, row in listed):
        detail = "every price for this country is too old to route on — refresh them"
    elif listed:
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
    out: dict[int, tuple[bool, str | None]] = {}
    for account in accounts:
        if account.availability is not Availability.SELLABLE:
            out[account.id] = (False, None)
            continue
        report = for_account(session, account, prices=prices, full=full, now=now)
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

    out = ReadinessSummary(total=len(accounts))
    for account in accounts:
        if account.availability in IN_FLIGHT:
            out.in_flight += 1
            continue
        report = for_account(session, account, prices=prices, full=full, now=now)
        if report.ready:
            out.ready += 1
            out.revenue_cents += report.best_price_cents or 0
        else:
            blocker = report.blocker
            assert blocker is not None
            out.blockers[blocker.key] = out.blockers.get(blocker.key, 0) + 1
    return out
