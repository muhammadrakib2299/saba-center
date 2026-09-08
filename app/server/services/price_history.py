"""What a country has been worth, over time — read out of a table nothing had ever read.

``buyer_price_history`` has taken a row on **every** observation since June: the hourly bot
answer, the per-minute channel pass, every paste. Sixteen thousand rows on the operator's
machine, and not one screen drew a line through them, so a buyer quietly cutting a country from
1.00 to 0.70 was invisible until the totals looked wrong (**M13**). Three readings of the same
table, each shaped for the place that shows it:

* :func:`series` — one country, every buyer: the price as a **step** through time. A price
  holds until the buyer moves it, so consecutive equal observations collapse into one point
  and the line is drawn flat between moves. Beside it, the sales actually made in that country
  — what we were *paid*, dotted on the same axis as what was *advertised*.
* :func:`changes` — the last move per buyer × country inside a window: from, to, when. The
  matrix's ▲ / ▼ mark, and the dashboard's "what moved today".
* :func:`moves` — **every** move inside a window, newest first, whichever country: the pulse
  strip on the Prices page, where each buyer's lane beats once per move (§169).
* :func:`sparklines` — thirty daily closes per buyer × country, for a 40-pixel line in a cell.

Nothing here writes. Every figure is integer cents, the way the ledger keeps them (**B12**).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..infra.db import utcnow
from ..infra.models import Buyer, BuyerCountryPrice, BuyerPriceHistory, Sale
from . import reconciliation

UNSTATED = "unstated"

#: The longest window a chart may ask for. The table is append-only and the channel pass runs
#: every minute; a year of it is a walk, not a query.
MAX_DAYS = 365


@dataclass(frozen=True, slots=True)
class PricePoint:
    at: datetime
    price_cents: int
    source: str


@dataclass
class Series:
    buyer: str
    display_name: str
    points: list[PricePoint] = field(default_factory=list)
    current_cents: int | None = None
    first_cents: int | None = None
    changed_at: datetime | None = None

    @property
    def change_cents(self) -> int | None:
        if self.current_cents is None or self.first_cents is None:
            return None
        return self.current_cents - self.first_cents


@dataclass(frozen=True, slots=True)
class SalePoint:
    at: datetime
    buyer: str
    price_cents: int
    quoted_price_cents: int | None
    verified: bool


@dataclass(frozen=True, slots=True)
class Change:
    buyer: str
    country_iso: str
    from_cents: int
    to_cents: int
    at: datetime

    @property
    def direction(self) -> str:
        return "up" if self.to_cents > self.from_cents else "down"


def _buyers(session: Session) -> dict[int, Buyer]:
    return {row.id: row for row in session.scalars(select(Buyer))}


def _window(days: int) -> tuple[datetime, int]:
    days = max(1, min(int(days), MAX_DAYS))
    return utcnow() - timedelta(days=days), days


# ------------------------------------------------------------------ one country


def series(
    session: Session,
    *,
    country_iso: str,
    days: int = 30,
    buyer_keys: list[str] | None = None,
) -> dict:
    """Every buyer's price for one country as change points, plus the sales made there."""
    since, days = _window(days)
    iso = country_iso.lower()
    buyers = _buyers(session)
    wanted = {key.lower() for key in buyer_keys or []}

    rows = session.scalars(
        select(BuyerPriceHistory)
        .where(BuyerPriceHistory.country_iso == iso, BuyerPriceHistory.seen_at >= since)
        .order_by(BuyerPriceHistory.buyer_id, BuyerPriceHistory.seen_at, BuyerPriceHistory.id)
    ).all()

    by_buyer: dict[int, Series] = {}
    last_price: dict[int, int] = {}
    last_row: dict[int, BuyerPriceHistory] = {}
    for row in rows:
        buyer = buyers.get(row.buyer_id)
        if buyer is None or (wanted and buyer.key.lower() not in wanted):
            continue
        entry = by_buyer.setdefault(row.buyer_id, Series(buyer.key, buyer.display_name))
        if entry.first_cents is None:
            entry.first_cents = row.price_cents
        # A point is a *move*: the first observation, and every one whose price differs from
        # the one before it. Sixty identical channel reads an hour are one flat segment.
        if row.buyer_id not in last_price or last_price[row.buyer_id] != row.price_cents:
            entry.points.append(PricePoint(row.seen_at, row.price_cents, row.source))
            if row.buyer_id in last_price:
                entry.changed_at = row.seen_at
        last_price[row.buyer_id] = row.price_cents
        last_row[row.buyer_id] = row

    # The line reaches the present: the current table row is the last word, and a series
    # that stops at its last move would read as though the price stopped existing.
    now = utcnow()
    for buyer_id, entry in by_buyer.items():
        current = session.get(BuyerCountryPrice, (buyer_id, iso))
        entry.current_cents = current.price_cents if current is not None else last_price[buyer_id]
        tail = entry.points[-1] if entry.points else None
        if tail is None or tail.price_cents != entry.current_cents or tail.at < now:
            entry.points.append(PricePoint(now, entry.current_cents, "current"))

    ordered = sorted(by_buyer.values(), key=lambda s: s.buyer)
    return {
        "country_iso": iso,
        "days": days,
        "since": since,
        "series": [
            {
                "buyer": s.buyer,
                "display_name": s.display_name,
                "current_cents": s.current_cents,
                "first_cents": s.first_cents,
                "change_cents": s.change_cents,
                "changed_at": s.changed_at,
                "points": [
                    {"at": p.at, "price_cents": p.price_cents, "source": p.source} for p in s.points
                ],
            }
            for s in ordered
        ],
    }


def sales_points(
    session: Session,
    *,
    country_iso: str,
    days: int = 30,
    seller: str | None = None,
) -> list[dict]:
    """What we were actually paid in that country, one dot per priced sale."""
    since, _ = _window(days)
    iso = country_iso.lower()
    buyers = _buyers(session)
    stmt = (
        select(Sale)
        .where(
            Sale.account_country_iso == iso,
            Sale.sold_at >= since,
            Sale.price_source != UNSTATED,
            Sale.rejected_at.is_(None),
        )
        .order_by(Sale.sold_at)
    )
    if seller == "here":
        stmt = stmt.where(reconciliation.earned_here())
    elif seller == "none":
        stmt = stmt.where(reconciliation.earned_by_nobody())
    elif seller:
        stmt = stmt.where(reconciliation.earned_by(seller))
    out = []
    for sale in session.scalars(stmt):
        buyer = buyers.get(sale.buyer_id)
        out.append(
            {
                "at": sale.sold_at,
                "buyer": buyer.key if buyer else "?",
                "price_cents": sale.price_cents,
                "quoted_price_cents": sale.quoted_price_cents,
                "verified": sale.verified_at is not None,
            }
        )
    return out


# ------------------------------------------------------------------ every country


def changes(session: Session, *, hours: int = 24) -> list[dict]:
    """The last move per buyer × country inside the window — from, to, when, which way.

    Walks the window's rows once. A key whose every row carries the same price has not
    moved, however many rows it has; a key that moved twice reports the later move.
    """
    hours = max(1, min(int(hours), 24 * 30))
    since = utcnow() - timedelta(hours=hours)
    buyers = _buyers(session)
    rows = session.scalars(
        select(BuyerPriceHistory)
        .where(BuyerPriceHistory.seen_at >= since)
        .order_by(
            BuyerPriceHistory.buyer_id,
            BuyerPriceHistory.country_iso,
            BuyerPriceHistory.seen_at,
            BuyerPriceHistory.id,
        )
    ).all()
    last: dict[tuple[int, str], int] = {}
    moved: dict[tuple[int, str], Change] = {}
    for row in rows:
        key = (row.buyer_id, row.country_iso)
        before = last.get(key)
        if before is not None and before != row.price_cents:
            buyer = buyers.get(row.buyer_id)
            if buyer is not None:
                moved[key] = Change(
                    buyer.key, row.country_iso, before, row.price_cents, row.seen_at
                )
        last[key] = row.price_cents
    return [
        {
            "buyer": c.buyer,
            "country_iso": c.country_iso,
            "from_cents": c.from_cents,
            "to_cents": c.to_cents,
            "at": c.at,
            "direction": c.direction,
        }
        for c in sorted(moved.values(), key=lambda c: c.at, reverse=True)
    ]


#: The most moves one answer carries. Two hundred and twenty in a week on the operator's
#: machine; a strip that draws two thousand is a smear, not a reading.
MAX_MOVES = 2000


#: How far back of a key's own history is read to establish what it stood at when the window
#: opened. Generous against the daily heartbeat, and finite, which the old query was not.
_PRE_WINDOW_LOOKBACK = timedelta(days=30)


def moves(session: Session, *, hours: int = 24 * 7, limit: int = 400) -> list[dict]:
    """Every move inside the window, newest first — the beats of the pulse strip.

    :func:`changes` keeps one move per key, which is what a ▲ beside a cell wants. A strip that
    shows a buyer's week wants all of them: a key that moved four times is four beats. Same
    walk, nothing dropped, and the first observation of a key inside the window is still not a
    move — there is nothing to compare it with — unless the key has a row before the window,
    in which case that row is the price it moved *from*.
    """
    hours = max(1, min(int(hours), 24 * MAX_DAYS))
    limit = max(1, min(int(limit), MAX_MOVES))
    since = utcnow() - timedelta(hours=hours)
    buyers = _buyers(session)

    # The price each key stood at when the window opened, so a move in its first hour is
    # read against what came before it rather than swallowed.
    last: dict[tuple[int, str], int] = {}
    # Bounded, and indexed. This used to read *every* row before the window and keep the last
    # per key -- on the table that grows fastest in the database, once per request. A lookback
    # is enough because the pass writes a daily heartbeat for every country it sees (6.1), so
    # any key still being observed has a row well inside it; one that does not is not a key
    # whose "price before the window" means anything.
    floor = since - _PRE_WINDOW_LOOKBACK
    before_window = session.execute(
        select(
            BuyerPriceHistory.buyer_id,
            BuyerPriceHistory.country_iso,
            BuyerPriceHistory.price_cents,
        )
        .where(BuyerPriceHistory.seen_at < since, BuyerPriceHistory.seen_at >= floor)
        .order_by(BuyerPriceHistory.seen_at, BuyerPriceHistory.id)
    ).all()
    for buyer_id, iso, cents in before_window:
        last[(buyer_id, iso)] = cents

    rows = session.scalars(
        select(BuyerPriceHistory)
        .where(BuyerPriceHistory.seen_at >= since)
        .order_by(BuyerPriceHistory.seen_at, BuyerPriceHistory.id)
    ).all()
    out: list[dict] = []
    for row in rows:
        key = (row.buyer_id, row.country_iso)
        before = last.get(key)
        last[key] = row.price_cents
        if before is None or before == row.price_cents:
            continue
        buyer = buyers.get(row.buyer_id)
        if buyer is None:
            continue
        out.append(
            {
                "buyer": buyer.key,
                "display_name": buyer.display_name,
                "country_iso": row.country_iso,
                "from_cents": before,
                "to_cents": row.price_cents,
                "at": row.seen_at,
                "direction": "up" if row.price_cents > before else "down",
                "source": row.source,
            }
        )
    out.reverse()
    return out[:limit]


def sparklines(session: Session, *, days: int = 30) -> dict[str, list[int]]:
    """Daily closes per ``buyer:country``, oldest first — a line for a table cell.

    A day with no observation carries the previous day's close forward, so a flat month reads
    flat rather than as a single dot; a key first seen mid-window starts where it starts.
    """
    since, days = _window(days)
    buyers = _buyers(session)
    rows = session.execute(
        select(
            BuyerPriceHistory.buyer_id,
            BuyerPriceHistory.country_iso,
            BuyerPriceHistory.seen_at,
            BuyerPriceHistory.price_cents,
        )
        .where(BuyerPriceHistory.seen_at >= since)
        .order_by(BuyerPriceHistory.seen_at, BuyerPriceHistory.id)
    ).all()
    closes: dict[tuple[int, str], dict[str, int]] = defaultdict(dict)
    for buyer_id, iso, seen_at, cents in rows:
        closes[(buyer_id, iso)][seen_at.date().isoformat()] = cents

    today = utcnow().date()
    calendar = [(today - timedelta(days=offset)).isoformat() for offset in range(days - 1, -1, -1)]
    out: dict[str, list[int]] = {}
    for (buyer_id, iso), by_day in closes.items():
        buyer = buyers.get(buyer_id)
        if buyer is None:
            continue
        line: list[int] = []
        carried: int | None = None
        for day in calendar:
            if day in by_day:
                carried = by_day[day]
            if carried is not None:
                line.append(carried)
        if len(line) > 1:
            out[f"{buyer.key}:{iso}"] = line
    return out
