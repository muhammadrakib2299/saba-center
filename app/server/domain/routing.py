"""Choosing where an account should go.

Pure. No I/O.

This is the module that pays for itself. On the operator's own 31 accounts, routing each
country to its best-paying buyer is worth **$20.85 against $18.55** for the better single
buyer — and the per-country spreads reach 175% (Syria $0.20 vs $0.55) and 167% (Ukraine
$0.60 vs $1.60). The cost of getting it wrong is not slowness; it is selling Syrian
accounts for a third of what someone else pays.

It **recommends**. The operator decides, and the confirmation token records what they
decided (**B30**).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .states import Capacity


@dataclass(frozen=True, slots=True)
class BuyerQuote:
    buyer_key: str
    price_cents: int | None
    capacity: Capacity = Capacity.UNKNOWN
    price_age_seconds: int | None = None
    active: bool = True
    # No `live_runs_enabled`: routing answers who pays most, and that still matters for a buyer
    # whose live runs are off — a hand sale is a sale. The switch is enforced where a run is
    # armed (`run_offers`, the Sell dialog's live blockers), not by dropping the buyer here.
    sold_rate: float | None = None
    already_offered: bool = False
    policy_blocked: str = ""
    """Non-empty when this buyer will not take this account: needs 2FA, needs sign-out…"""
    closed_by: str | None = None
    """Who shut this country for this buyer, when :attr:`capacity` is ``FULL``.

    ``"operator"`` is the operator's own close on the Prices page (§242) — a different fact
    from the buyer publishing *Full*, and it wants different words: nothing but the operator
    reopens it, so *refresh the prices* is not the answer. ``None`` is the buyer's own."""
    qty_wanted: int | None = None
    """How many of this country the buyer still wants, when it publishes that. ``None`` is *not
    said* — a different fact from zero, and never read as "none wanted"."""


@dataclass(frozen=True, slots=True)
class Recommendation:
    country_iso: str
    buyer_key: str | None
    price_cents: int | None
    reason: str
    alternatives: list[dict] = field(default_factory=list)

    @property
    def routable(self) -> bool:
        return self.buyer_key is not None


def _blocked_reason(quote: BuyerQuote, max_age_seconds: int | None) -> str:
    if not quote.active:
        return "buyer inactive"
    if quote.already_offered:
        return "already offered"
    if quote.policy_blocked:
        return quote.policy_blocked
    if quote.capacity is Capacity.FULL:
        # The operator's own close reads as theirs. A caller told *country full* refreshes the
        # price list, which is precisely what cannot lift this one (§242).
        return "closed by you" if quote.closed_by == "operator" else "country full"
    if quote.price_cents is None:
        return "no price"
    if (
        max_age_seconds is not None
        and quote.price_age_seconds is not None
        and quote.price_age_seconds > max_age_seconds
    ):
        return f"price {quote.price_age_seconds // 60} min old"
    return ""


def best_buyer(
    country_iso: str,
    quotes: list[BuyerQuote],
    *,
    max_price_age_seconds: int | None = 6 * 3600,
) -> Recommendation:
    """Highest payout among buyers that can actually take it.

    Ties break toward the better historical sold-rate: the highest advertised price is
    worthless if that buyer refuses half of what it is sent.
    """
    eligible: list[BuyerQuote] = []
    alternatives: list[dict] = []

    for quote in quotes:
        reason = _blocked_reason(quote, max_price_age_seconds)
        alternatives.append(
            {
                "buyer": quote.buyer_key,
                "price_cents": quote.price_cents,
                "blocked_reason": reason or None,
                "capacity": quote.capacity.value,
                "price_age_seconds": quote.price_age_seconds,
            }
        )
        if not reason:
            eligible.append(quote)

    alternatives.sort(key=lambda a: (a["blocked_reason"] is not None, -(a["price_cents"] or 0)))

    if not eligible:
        return Recommendation(
            country_iso,
            None,
            None,
            reason="no buyer can take this country right now",
            alternatives=alternatives,
        )

    winner = max(eligible, key=_rank)
    runners = [q for q in eligible if q.buyer_key != winner.buyer_key]
    if runners:
        second = max(runners, key=_rank)
        margin = (winner.price_cents or 0) - (second.price_cents or 0)
        reason = (
            f"pays {margin / 100:.2f} more than {second.buyer_key}"
            if margin
            else f"tied with {second.buyer_key}; better sold-rate"
        )
    else:
        reason = "the only buyer that can take it"

    return Recommendation(country_iso, winner.buyer_key, winner.price_cents, reason, alternatives)


def _rank(quote: BuyerQuote) -> tuple[int, float]:
    """Best first: the price, and the sold-rate breaking a tie — one ordering for the
    recommendation and for the fill, so the buyer recommended is the buyer filled first."""
    return (quote.price_cents or 0, quote.sold_rate or 0.0)


@dataclass(frozen=True, slots=True)
class Share:
    """One buyer's part of a country: how many it would take, at what price."""

    buyer_key: str
    count: int
    price_cents: int


@dataclass(frozen=True, slots=True)
class PlanRow:
    country_iso: str
    count: int
    buyer_key: str | None
    price_cents: int | None
    expected_cents: int
    reason: str
    allocation: tuple[Share, ...] = ()
    """Who would take how many, best first: each buyer up to what it says it wants, the rest to
    the next. Empty when no buyer can take the country."""
    unplaced: int = 0
    """How many of the country no buyer wants right now — every eligible buyer's stated
    ``qty_wanted`` filled. They earn nothing in the estimate."""


def _fill(count: int, eligible: list[BuyerQuote]) -> tuple[tuple[Share, ...], int]:
    """The best buyer up to what it wants, then the next — a quantity not published is no limit."""
    shares: list[Share] = []
    left = count
    for quote in sorted(eligible, key=_rank, reverse=True):  # stable: ties keep list order
        if left <= 0:
            break
        take = left if quote.qty_wanted is None else min(left, max(0, quote.qty_wanted))
        if take:
            shares.append(Share(quote.buyer_key, take, quote.price_cents or 0))
            left -= take
    return tuple(shares), left


def _capacity_note(
    count: int, shares: tuple[Share, ...], unplaced: int, top: BuyerQuote | None
) -> str:
    """What the fill changed, in words — nothing when the best buyer takes the whole country."""
    if top is None or top.qty_wanted is None or top.qty_wanted >= count:
        return ""
    parts = [f"wants {top.qty_wanted} of {count}"]
    parts += [
        f"{share.count} to {share.buyer_key} at {share.price_cents / 100:.2f}"
        for share in shares[1:]
    ]
    if unplaced:
        parts.append(f"{unplaced} wanted by nobody now")
    return " — " + "; ".join(parts)


def plan(
    stock: dict[str, int],
    quotes_by_country: dict[str, list[BuyerQuote]],
    *,
    max_price_age_seconds: int | None = 6 * 3600,
) -> tuple[list[PlanRow], int]:
    """Route a whole selection. Returns the rows and the expected total in cents.

    The expected money is what the buyers say they will take (`docs/TODO.md`, the
    whole-project read, finding 3, and F5's fill): each buyer up to its published
    ``qty_wanted``, the rest to the next best. This was *best price × every account held*, which
    over-stated the Dashboard's worth, the Prices overview and the Sell estimate whenever a buyer
    wanted fewer — and sent a whole country to one buyer when the runner-up could take the rest.
    The recommendation (``buyer_key``) is still the best buyer; the fill is the estimate.
    """
    rows: list[PlanRow] = []
    total = 0
    for iso, count in sorted(stock.items(), key=lambda kv: -kv[1]):
        quotes = quotes_by_country.get(iso, [])
        recommendation = best_buyer(iso, quotes, max_price_age_seconds=max_price_age_seconds)
        eligible = [q for q in quotes if not _blocked_reason(q, max_price_age_seconds)]
        shares, unplaced = _fill(count, eligible)
        expected = sum(share.count * share.price_cents for share in shares)
        total += expected
        top = next((q for q in eligible if q.buyer_key == recommendation.buyer_key), None)
        rows.append(
            PlanRow(
                country_iso=iso,
                count=count,
                buyer_key=recommendation.buyer_key,
                price_cents=recommendation.price_cents,
                expected_cents=expected,
                reason=recommendation.reason + _capacity_note(count, shares, unplaced, top),
                allocation=shares,
                unplaced=unplaced,
            )
        )
    return rows, total
