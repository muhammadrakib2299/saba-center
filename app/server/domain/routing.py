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

    winner = max(eligible, key=lambda q: (q.price_cents or 0, q.sold_rate or 0.0))
    runners = [q for q in eligible if q.buyer_key != winner.buyer_key]
    if runners:
        second = max(runners, key=lambda q: (q.price_cents or 0, q.sold_rate or 0.0))
        margin = (winner.price_cents or 0) - (second.price_cents or 0)
        reason = (
            f"pays {margin / 100:.2f} more than {second.buyer_key}"
            if margin
            else f"tied with {second.buyer_key}; better sold-rate"
        )
    else:
        reason = "the only buyer that can take it"

    return Recommendation(country_iso, winner.buyer_key, winner.price_cents, reason, alternatives)


@dataclass(frozen=True, slots=True)
class PlanRow:
    country_iso: str
    count: int
    buyer_key: str | None
    price_cents: int | None
    expected_cents: int
    reason: str


def plan(
    stock: dict[str, int],
    quotes_by_country: dict[str, list[BuyerQuote]],
    *,
    max_price_age_seconds: int | None = 6 * 3600,
) -> tuple[list[PlanRow], int]:
    """Route a whole selection. Returns the rows and the expected total in cents."""
    rows: list[PlanRow] = []
    total = 0
    for iso, count in sorted(stock.items(), key=lambda kv: -kv[1]):
        recommendation = best_buyer(
            iso, quotes_by_country.get(iso, []), max_price_age_seconds=max_price_age_seconds
        )
        expected = (recommendation.price_cents or 0) * count
        total += expected
        rows.append(
            PlanRow(
                country_iso=iso,
                count=count,
                buyer_key=recommendation.buyer_key,
                price_cents=recommendation.price_cents,
                expected_cents=expected,
                reason=recommendation.reason,
            )
        )
    return rows, total
