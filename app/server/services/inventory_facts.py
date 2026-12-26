"""What a row of Inventory is worth and what its newest sale says, as the database can be asked it.

The browser knew both, for the fifty rows it held: *Worth* and four of the Sold columns were
filtered, sorted and added up over one page of a list the server cuts into pages (``todo.md``
§53, 9). Here they are said once, for the filter, the order, the counts beside the filters and
the totals under the table, so none of them can part from the others.

The rules are the ones the page draws a row by: ``worth.ts`` for the worth, ``components/sale.tsx``
for the words of a sale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import and_, case, exists, func, literal, or_, select
from sqlalchemy.orm import Session, aliased

from ..domain.states import Capacity
from ..infra.db import UtcDateTime, utcnow
from ..infra.models import Account, Buyer, Offer, Sale, SellerAccount

#: The price tiers of the *Worth*, *Quoted* and *Paid* menus, in cents.
HIGH, MID = 150, 80

TIER_LABEL = {
    "tier_high": "High value ($1.50+)",
    "tier_mid": "Standard ($0.80 – $1.49)",
    "tier_low": "Budget (< $0.80)",
    "tier_unpriced": "No live quote",
    "tier_stale": "Stale price (> 6h)",
}


@dataclass
class Worth:
    """What each country is worth now, and to whom."""

    cents: dict[str, int] = field(default_factory=dict)
    """Country → the best price a run would route on. A country that is missing is worth nothing."""
    buyers: dict[str, frozenset[str]] = field(default_factory=dict)
    """Country → the keys of the buyers that pay that price: more than one when they tie."""
    stale: frozenset[str] = frozenset()
    """The countries that have a price, and none young enough to route on."""
    names: dict[str, str] = field(default_factory=dict)
    """Buyer key → what the column calls it."""

    def tags(self, iso: str | None) -> set[str]:
        """What the *Worth* menu files a country under."""
        iso = (iso or "").lower()
        if iso not in self.cents:
            return {"tier_stale" if iso in self.stale else "tier_unpriced"}
        cents = self.cents[iso]
        tier = "tier_high" if cents >= HIGH else "tier_mid" if cents >= MID else "tier_low"
        return {tier, *self.buyers[iso]}

    def is_one_of(self, wanted: tuple[str, ...]):
        """The clause for *worth is one of these*: a tier, or a buyer by its key or its name."""
        named = {name.lower(): key for key, name in self.names.items()}
        asked = {named.get(value.lower(), value.lower()) for value in wanted}
        known = {*self.cents, *self.stale}
        isos = [iso for iso in known if self.tags(iso) & asked]
        kept = Account.country_iso.in_(_either_case(isos))
        if "tier_unpriced" not in asked:
            return kept
        return or_(
            kept, Account.country_iso.is_(None), Account.country_iso.not_in(_either_case(known))
        )

    def order(self):
        """The worth as a number to sort by; nothing at all sorts as zero."""
        if not self.cents:
            return literal(0)
        return case(self.cents, value=func.lower(Account.country_iso), else_=0)


def _either_case(isos) -> list[str]:
    """An old row may spell its country in capitals, and the index is on the column as it is."""
    return sorted({*isos, *(iso.upper() for iso in isos)})


def worth(session: Session, now: datetime | None = None) -> Worth:
    """The best live price for each country, by the run's own rule for a price it can use."""
    from .pricing import DEFAULT_MAX_AGE
    from .readiness import _full_pairs, _price_index

    now = now or utcnow()
    fresh_since = now - DEFAULT_MAX_AGE
    full = _full_pairs(session, now)
    out = Worth()
    stale: set[str] = set()
    for iso, listed in _price_index(session).items():
        open_ = [
            (buyer, row)
            for buyer, row in listed
            if (buyer.id, iso) not in full and row.capacity != Capacity.FULL
        ]
        live = [(buyer, row) for buyer, row in open_ if row.observed_at >= fresh_since]
        key = iso.lower()
        if live:
            best = max(row.price_cents for _buyer, row in live)
            paying = [buyer for buyer, row in live if row.price_cents == best]
            out.cents[key] = best
            out.buyers[key] = frozenset(buyer.key for buyer in paying)
            out.names.update(
                {b.key: (b.short_name or "").strip() or b.display_name for b in paying}
            )
        elif open_:
            stale.add(key)
    out.stale = frozenset(stale - set(out.cents))
    return out


# ------------------------------------------------------------------------------------- the sale


def is_newest(sale):
    """No sale of the same number after this one.

    Said as *none later*, never as "ORDER BY … LIMIT 1": given an order to produce, the database
    walks whichever index is already in that order — every sale, for every account (lessons §58).
    Two sales of one number at the same instant are told apart by which was written last.
    """
    later = aliased(Sale)
    return ~exists(
        select(later.id).where(
            later.account_phone == sale.account_phone,
            or_(
                later.sold_at > sale.sold_at,
                and_(later.sold_at == sale.sold_at, later.id > sale.id),
            ),
        )
    )


def status_of(sale):
    """The word of the *Verified* column (``sale.tsx``, ``verifiedWord``), in its order.

    **Verified first.** A sale the buyer put off and then paid, or that a person marked paid,
    carries both dates. The row said *verified* and the filter had it under *Blocked*.
    """
    return case(
        (sale.verified_at.is_not(None), "verified"),
        (sale.rejected_at.is_not(None), "refused"),
        (sale.blocked_at.is_not(None), "blocked"),
        else_="waiting",
    )


def window_of(sale, now: datetime):
    """How the buyer's own clock stands: answered, running, run out, or never named."""
    return case(
        (
            or_(
                sale.verified_at.is_not(None),
                sale.rejected_at.is_not(None),
                sale.blocked_at.is_not(None),
            ),
            "closed",
        ),
        (sale.verification_deadline_at.is_(None), "nowindow"),
        (sale.verification_deadline_at > now, "open"),
        else_="overdue",
    )


def _tier(cents):
    return case((cents >= HIGH, "high"), (cents >= MID, "mid"), else_="low")


def quoted_tier(sale):
    return case(
        (sale.quoted_price_cents.is_(None), "unquoted"), else_=_tier(sale.quoted_price_cents)
    )


def unstated(sale):
    """The buyer confirmed and named no amount: the price is not zero, it is not known."""
    return sale.price_source == "unstated"


def paid_tier(sale):
    from . import ledger

    return case((unstated(sale), "unpriced"), else_=_tier(ledger.net_sql(sale)))


def under_quote(sale):
    from . import ledger

    return and_(
        ~unstated(sale),
        sale.quoted_price_cents.is_not(None),
        sale.quoted_price_cents > 0,
        ledger.net_sql(sale) < sale.quoted_price_cents,
    )


def _of_the_newest(what, *, through_the_offer: bool = False, through_the_buyer: bool = False):
    """One fact of an account's newest sale, as something the list can be ordered by."""
    sale = aliased(Sale)
    stmt = select(what(sale)).select_from(sale)
    if through_the_buyer:
        stmt = stmt.join(Buyer, Buyer.id == sale.buyer_id)
    if through_the_offer:
        stmt = stmt.join(Offer, Offer.id == sale.offer_id).join(
            SellerAccount, SellerAccount.id == Offer.seller_account_id
        )
    return (
        stmt.where(sale.account_phone == Account.phone, is_newest(sale))
        .correlate(Account)
        .scalar_subquery()
    )


def _paid(sale):
    from . import ledger

    return ledger.net_sql(sale)


def _waits_until(sale):
    """A paid sale, and one with no window, have nothing to wait for: they come last."""
    never = literal(datetime(9999, 1, 1, tzinfo=UTC), UtcDateTime)
    return case(
        (or_(sale.verified_at.is_not(None), sale.verification_deadline_at.is_(None)), never),
        else_=sale.verification_deadline_at,
    )


def _named(*columns):
    return func.lower(func.coalesce(*(func.nullif(func.trim(column), "") for column in columns)))


#: The orders of the Sold tab, each a function: an expression built once for the whole program
#: would share its aliases between two questions.
SALE_ORDERS = {
    "sold_at": lambda: _of_the_newest(lambda sale: sale.sold_at),
    "sold_price": lambda: _of_the_newest(_paid),
    "sold_quoted": lambda: _of_the_newest(lambda sale: sale.quoted_price_cents),
    "sold_paid": lambda: _of_the_newest(status_of),
    "sold_window": lambda: _of_the_newest(_waits_until),
    "sold_to": lambda: _of_the_newest(
        lambda _sale: _named(Buyer.short_name, Buyer.display_name), through_the_buyer=True
    ),
    "sold_by": lambda: _of_the_newest(
        lambda _sale: _named(SellerAccount.label, SellerAccount.username, SellerAccount.phone),
        through_the_offer=True,
    ),
}
