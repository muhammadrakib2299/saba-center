"""The price engine.

Prices rank buyers; they never set a recorded sale price (**B26**, **D18**). That single
constraint is what makes a stale or mis-parsed list harmless: the worst it can do is
mis-rank a matrix, visibly, and the books stay correct because they take the credited
figure from the buyer's own confirmation.

**B29 lives here:** a line that fails to parse never overwrites a good price. The old value
stays, flagged stale, and the raw text goes to review.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..domain.price_parsers import (
    PriceQuote,
    countries_named,
    looks_like_price,
    parse_line,
    parse_price_list,
)
from ..domain.routing import BuyerQuote
from ..domain.states import Capacity, OfferState, Verdict
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    Buyer,
    BuyerCountryPrice,
    BuyerPriceHistory,
    CountryCapacity,
    Offer,
    PriceAlert,
    PriceFeedHealth,
)
from . import audit

log = get_logger("pricing")

#: A payout moving more than this in one update is worth a human glance before a run. The
#: The default; the running value is Site Settings' ``price_drop_alert_percent`` (D61).
DROP_ALERT_PERCENT = 30

#: How old a price may be before the matrix shows it in amber and routing refuses it.
DEFAULT_MAX_AGE = timedelta(hours=6)


@dataclass
class PriceSyncReport:
    buyer_key: str
    parsed: int = 0
    updated: int = 0
    unchanged: int = 0
    unparsed: list[str] = field(default_factory=list)
    alerts: list[dict] = field(default_factory=list)
    full_countries: list[str] = field(default_factory=list)
    delisted: list[str] = field(default_factory=list)
    """Countries this buyer used to list and no longer does. Only ever set from a *complete*
    list, never from a paste that might be a fragment."""
    relisted: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        tail = f" · {len(self.delisted)} delisted" if self.delisted else ""
        return (
            f"{self.parsed} prices · {self.updated} changed · "
            f"{len(self.full_countries)} full · {len(self.unparsed)} unreadable" + tail
        )


def record_feed_health(
    session: Session, buyer: Buyer, source: str, parsed: int, *, now: datetime | None = None
) -> PriceFeedHealth:
    """Record what an *asked* feed (a bot ``/cap`` or ``/list``) returned on this pass (**P2**).

    Idempotent per (buyer, source): the row is the latest pass. ``last_parsed`` is this pass,
    ``last_ok_at`` moves only when something was read, and ``best_count`` only ever climbs — so
    a feed that read 212 yesterday and 0 today reads *0 of 212*, which is the alarm the bell
    needs and the newest-price-of-any-source notice cannot see.
    """
    now = now or utcnow()
    row = session.get(PriceFeedHealth, {"buyer_id": buyer.id, "source": source})
    if row is None:
        row = PriceFeedHealth(buyer_id=buyer.id, source=source, best_count=0)
        session.add(row)
    row.last_checked_at = now
    row.last_parsed = parsed
    row.best_count = max(row.best_count or 0, parsed)
    if parsed > 0:
        row.last_ok_at = now
    return row


def ingest_price_list(
    session: Session,
    buyer: Buyer,
    text: str,
    *,
    source: str = "command",
    actor: str = "operator",
    full_list: bool = False,
    observed_at: datetime | None = None,
    said_at: dict[str, datetime] | None = None,
) -> PriceSyncReport:
    """Read a published price list into ``BuyerCountryPrice``.

    ``full_list`` says the text is the buyer's *whole* answer — what ``/cap`` or ``/start``
    returns — in which case a country's absence is meaningful and it is marked delisted. It
    defaults to False because a pasted fragment or a channel post is not evidence that
    everything missing has been dropped.

    ``observed_at`` is when the *observation* was made, which is not always now: a channel
    window is months of posts read in one pass, and replaying it as if it had all just arrived
    is how a country walks backwards to a price the buyer changed weeks ago. Defaults to now,
    which is right for a bot answering a question this second.

    ``said_at`` is, per country, when the buyer *said* the price that is in ``text`` — the
    date of the channel post it was read from (review **P3**). It is not ``observed_at`` and
    must not become it: a price is stamped with when it was last *seen*, which is what routing
    measures freshness by, and a channel-only country is seen every pass. This is used for
    one decision only — a headline does not replace a direct answer it is older than
    (`_supersedes`).
    """
    result = parse_price_list(text)
    report = PriceSyncReport(
        buyer_key=buyer.key, parsed=len(result.quotes), unparsed=result.unparsed
    )

    _write_quotes(
        session,
        buyer,
        result.quotes,
        source,
        report,
        observed_at=observed_at,
        full_list=full_list,
        said_at=said_at,
        unread=_countries_in_unread_lines(result.unparsed) if full_list else frozenset(),
    )

    # An unreadable line the parser has since learned is no longer a fact about the feed.
    # The channel pass re-reads the same posts every minute, so the line that raised the
    # alert comes through again; when it does and is no longer reported unreadable, the
    # alert retires itself (§172) — the operator used to have to press *Seen* on each one.
    if result.quotes:
        _retire_learned(session, buyer, text, result.unparsed)

    # One row per *distinct* line the parser could not read, not one per line per pass.
    #
    # This used to insert unconditionally, and the channel poll runs every sixty seconds: on
    # 2026-09-03 BOT - STAR's thirty-five unreadable lines had produced **972 rows in
    # thirty-four minutes**, on their way to about 41,000 a day, and the operator's only way to
    # clear one was an ack endpoint that takes a single id. An unreadable line is a standing
    # fact about the feed — "this shape is not understood" — and a fact does not become truer
    # by being written down a thousand times. The same line coming back on the next pass is
    # the same alert, so an open one is left alone and only a *new* shape is recorded.
    new_shapes = 0
    if result.unparsed:
        # One query for the whole pass, not one per line: a feed with thirty-five unreadable
        # lines would otherwise ask thirty-five times a minute for ever.
        open_shapes = set(
            session.scalars(
                select(PriceAlert.detail).where(
                    PriceAlert.buyer_id == buyer.id,
                    PriceAlert.code == "parse_failed",
                    PriceAlert.acknowledged_at.is_(None),
                    PriceAlert.detail.in_(result.unparsed),
                )
            )
        )
        for line in result.unparsed:
            if line not in open_shapes:
                session.add(PriceAlert(buyer_id=buyer.id, code="parse_failed", detail=line))
                # Guard the pass itself as well: the same line can appear twice in one list.
                open_shapes.add(line)
                new_shapes += 1
            report.alerts.append({"code": "parse_failed", "detail": line})

    # The audit trail records what *changed*. A poll that read the same list it read a minute
    # ago changed nothing, and writing a row for it is how the Activity log came to be sixteen
    # consecutive copies of `parsed: 0 · updated: 0` covering the sign-outs underneath. The
    # log line below still fires every pass, so the run log keeps the full cadence.
    changed = bool(report.updated or report.delisted or report.relisted or new_shapes)
    if changed:
        audit.record(
            session,
            action="prices.ingested",
            actor=actor,
            entity_type="buyer",
            entity_id=buyer.key,
            after={
                "parsed": report.parsed,
                "updated": report.updated,
                "unparsed": len(report.unparsed),
                "delisted": report.delisted,
                "relisted": report.relisted,
            },
        )
    log.info("prices.ingested", buyer=buyer.key, summary=report.summary)
    return report


def ingest_quotes(
    session: Session,
    buyer: Buyer,
    quotes: list[PriceQuote],
    *,
    source: str = "orders",
    actor: str = "scheduler",
    full_list: bool = True,
    observed_at: datetime | None = None,
) -> PriceSyncReport:
    """Read prices a buyer published as *data* rather than as prose.

    A mini-app buyer answers with an order book — country, price, capacity and its own rules
    in one JSON row (**[Q13]**, `docs/capture/newone-miniapp.md`). There is nothing to parse,
    so there is nothing to report unreadable and no alert to retire: everything downstream of
    the parser is shared with `ingest_price_list`, and only the parser is skipped.

    ``full_list`` defaults to **True** here, the opposite of the text path, because this
    *is* the buyer's whole book — a country's absence from it is a fact, not a fragment.
    """
    report = PriceSyncReport(buyer_key=buyer.key, parsed=len(quotes))
    _write_quotes(
        session, buyer, quotes, source, report, observed_at=observed_at, full_list=full_list
    )
    if report.updated or report.delisted or report.relisted:
        audit.record(
            session,
            action="prices.ingested",
            actor=actor,
            entity_type="buyer",
            entity_id=buyer.key,
            after={
                "parsed": report.parsed,
                "updated": report.updated,
                "unparsed": 0,
                "delisted": report.delisted,
                "relisted": report.relisted,
                "source": source,
            },
        )
    log.info("prices.ingested", buyer=buyer.key, source=source, summary=report.summary)
    return report


def _write_quotes(
    session: Session,
    buyer: Buyer,
    quotes: list[PriceQuote],
    source: str,
    report: PriceSyncReport,
    *,
    observed_at: datetime | None,
    full_list: bool,
    said_at: dict[str, datetime] | None = None,
    unread: frozenset[str] = frozenset(),
) -> None:
    """Put a set of quotes on record — the half of an ingest that does not care where they
    came from.

    Shared so that a price read off a chat message and a price read out of an order book are
    written by the same code: the supersede rule, the capacity bookkeeping, the history row
    and the delisting sweep are all properties of *a price*, not of the wire it arrived on.
    """
    # One query for the whole pass: when each of these countries was last written down. A
    # per-country lookup would be two hundred round trips a minute on the channel cadence.
    seen_before: dict[str, datetime] = {}
    if quotes:
        seen_before = dict(
            session.execute(
                select(BuyerPriceHistory.country_iso, func.max(BuyerPriceHistory.seen_at))
                .where(
                    BuyerPriceHistory.buyer_id == buyer.id,
                    BuyerPriceHistory.country_iso.in_([q.country_iso for q in quotes]),
                )
                .group_by(BuyerPriceHistory.country_iso)
            ).all()
        )

    for quote in quotes:
        _upsert(
            session,
            buyer,
            quote,
            source,
            report,
            observed_at=observed_at,
            last_written=seen_before.get(quote.country_iso),
            said_at=(said_at or {}).get(quote.country_iso),
        )

    if full_list and quotes:
        _sweep_delisted(session, buyer, {q.country_iso for q in quotes}, report, unread=unread)


def _retire_learned(session: Session, buyer: Buyer, text: str, unparsed: list[str]) -> int:
    """Acknowledge the open *unreadable* alerts whose line the parser reads now.

    Three ways to know: the line came back in this pass and was not reported unreadable (§172),
    the parser reads the line on its own, or the line no longer looks like a price at all. The
    second is for a line whose price has changed since it was reported — it never comes back
    verbatim, so the first rule alone left its alert open for ever: 33 of BOT - STAR's 245 when
    its arrow ``/cap`` was learned (2026-11-09). The third is the same for prose the old rule
    took for a price: a channel post about a contest scrolls out of the window a pass reads and
    never parses, so neither of the others would ever answer it (TG-LioN's three, 2026-11-29).
    A line still unreadable keeps its alert whichever way.
    """
    now = utcnow()
    retired = 0
    unreadable = set(unparsed)
    for alert in session.scalars(
        select(PriceAlert).where(
            PriceAlert.buyer_id == buyer.id,
            PriceAlert.code == "parse_failed",
            PriceAlert.acknowledged_at.is_(None),
        )
    ):
        line = (alert.detail or "").strip()
        if not line or line in unreadable:
            continue
        if line in text or parse_line(line) is not None or not looks_like_price(line):
            alert.acknowledged_at = now
            retired += 1
    if retired:
        log.info("prices.alerts_retired", buyer=buyer.key, retired=retired)
    return retired


#: How much of the list a reply must carry before its omissions are believed. Telegram caps a
#: single message at 4,096 UTF-16 units and TG-Lion's list already measures 3,843 — about
#: thirteen more countries and it splits, at which point half the buyer's countries would be
#: delisted every hour and relisted the next. A fraction, not a byte count: the app cannot tell
#: a truncated list from a genuine withdrawal by reading it, but it can tell that a buyer who
#: published sixty countries an hour ago and three now deserves a person before the board is
#: cleared.
_SHORT_LIST_RATIO = 0.6

#: How often an unmoved price is written down anyway, so a flat line has points on it and the
#: chart can tell *unchanged* from *unobserved*.
_HISTORY_HEARTBEAT = timedelta(days=1)

#: ...and only for a list long enough to have been split in the first place. A buyer
#: publishing two countries and dropping one is ordinary trading, not a delivery fault, and
#: guarding it would hide the very withdrawal the sweep exists to notice. The asymmetry is
#: worth naming: delisting wrongly is recovered on the next whole answer, while *failing* to
#: delist keeps the app offering stock a buyer has stopped taking, which costs a run.
_MIN_LIST_FOR_TRUNCATION = 10


def _too_short_to_sweep(
    session: Session, buyer: Buyer, listed: set[str], report: PriceSyncReport
) -> bool:
    """Whether this answer carries too little of the buyer's list to be believed as complete."""
    on_record = (
        session.scalar(
            select(func.count(BuyerCountryPrice.country_iso)).where(
                BuyerCountryPrice.buyer_id == buyer.id,
                BuyerCountryPrice.delisted_at.is_(None),
            )
        )
        or 0
    )
    if on_record < _MIN_LIST_FOR_TRUNCATION or len(listed) >= on_record * _SHORT_LIST_RATIO:
        # A whole answer is the proof the short one was a delivery fault, so the alert it
        # raised is answered — it used to stand for good beside a board that had long since
        # been read in full again (§259).
        for alert in session.scalars(
            select(PriceAlert).where(
                PriceAlert.buyer_id == buyer.id,
                PriceAlert.code == "short_list",
                PriceAlert.acknowledged_at.is_(None),
            )
        ):
            alert.acknowledged_at = utcnow()
        return False

    detail = (
        f"{buyer.display_name} answered with {len(listed)} countries where it was "
        f"publishing {on_record}; not treating the difference as a withdrawal"
    )
    already = session.scalar(
        select(PriceAlert.id).where(
            PriceAlert.buyer_id == buyer.id,
            PriceAlert.code == "short_list",
            PriceAlert.acknowledged_at.is_(None),
        )
    )
    if already is None:
        session.add(PriceAlert(buyer_id=buyer.id, code="short_list", detail=detail))
    report.alerts.append({"code": "short_list", "detail": detail})
    log.warning("prices.short_list", buyer=buyer.key, listed=len(listed), on_record=on_record)
    return True


def _countries_in_unread_lines(lines: list[str]) -> frozenset[str]:
    """The countries the lines nobody could read are about (review **P4**)."""
    named: set[str] = set()
    for line in lines:
        named |= countries_named(line)
    return frozenset(named)


def _sweep_delisted(
    session: Session,
    buyer: Buyer,
    listed: set[str],
    report: PriceSyncReport,
    *,
    unread: frozenset[str] = frozenset(),
) -> None:
    """Mark what this buyer has stopped listing, and un-mark what has come back.

    A buyer that no longer publishes a country is not buying it — a different fact from
    paying less, and from a price simply being old. The row is kept, never deleted, so the
    history stays truthful (**B19**) and the Prices screen can still say what they used to
    pay.

    Refused outright when the answer is a fraction of what the buyer was publishing: an
    absence is only evidence when the list it is absent from is whole.

    **And a country named by a line that was not read is not absent** (``unread``, review
    P4). *Absent* used to be decided from the lines that parsed, so a line with a new word
    after its price delisted a country the buyer was still publishing — while the same pass
    raised *cannot read this line* about it. Such a country is left exactly as it is: not
    delisted, and not relisted either, since there is no price to relist it at. Its old
    price goes stale on its own, and the unread line's notice is what a person acts on.
    It does not count towards "is this answer whole": that is still what was *read*.
    """
    if _too_short_to_sweep(session, buyer, listed, report):
        return
    now = utcnow()
    kept: list[str] = []
    for row in session.scalars(
        select(BuyerCountryPrice).where(BuyerCountryPrice.buyer_id == buyer.id)
    ):
        if row.country_iso not in listed and row.country_iso in unread:
            if row.delisted_at is None:
                kept.append(row.country_iso)
            continue
        if row.country_iso in listed:
            if row.delisted_at is not None:
                row.delisted_at = None
                report.relisted.append(row.country_iso)
                # The country is back; the alert that said it had gone is answered (§172).
                for alert in session.scalars(
                    select(PriceAlert).where(
                        PriceAlert.buyer_id == buyer.id,
                        PriceAlert.code == "delisted",
                        PriceAlert.acknowledged_at.is_(None),
                        PriceAlert.detail.like(f"{row.country_iso.upper()} is no longer%"),
                    )
                ):
                    alert.acknowledged_at = now
        elif row.delisted_at is None:
            row.delisted_at = now
            report.delisted.append(row.country_iso)
            session.add(
                PriceAlert(
                    buyer_id=buyer.id,
                    code="delisted",
                    detail=(
                        f"{row.country_iso.upper()} is no longer in {buyer.display_name}'s "
                        f"list; it last paid {row.price_cents}c"
                    ),
                )
            )
    if kept:
        log.info("prices.unread_not_delisted", buyer=buyer.key, countries=sorted(kept))


#: How far a buyer's own answer outranks a channel headline. Inside this window a price the
#: bot stated directly is not overwritten by a post; outside it, the post is the better fact --
#: which is precisely BOT - STAR, whose bot has said nothing since 10 August while its channel
#: keeps 59 countries current.
_BOT_AUTHORITY = timedelta(hours=1)

#: A direct answer. Anything else is a headline or a paste.
#:
#: ``orders`` is a mini-app buyer's own order book, which is as direct as an answer gets —
#: the same list their app draws, with the capacity beside the price. Leaving it out would
#: have let a two-day-old channel post overwrite a book read seconds earlier, which is the
#: exact failure this rule exists to prevent, only backwards.
_DIRECT_SOURCES = frozenset({"command", "orders"})


def _supersedes(
    existing: BuyerCountryPrice,
    source: str,
    moment: datetime,
    said_at: datetime | None = None,
) -> bool:
    """Whether an observation is allowed to replace the one on record.

    Three rules, and the order matters. An observation older than what is stored never wins --
    a seven-day channel window replayed hourly used to walk every disputed country backwards
    and forwards twice an hour, writing two history rows a hour that looked like real moves.
    And inside its window the bot's own list outranks a channel, because a direct answer
    outranks a headline; once that list is stale, the channel is the better fact.

    **Unless the headline is older than the answer** (review P3). The first rule compares
    *observations*, and a channel post read this hour is an observation made this hour
    whatever its own date — which is right for freshness and wrong here. The hourly pass
    replays seven days of posts and then asks the bot, an hour after it last asked: the
    window above had just closed, so a post from five days ago replaced an answer from an
    hour ago, and the bot's reply put it back seconds later (or did not, when the bot was
    silent that pass). ``said_at`` is the post's own date. A direct answer stored at
    ``observed_at`` was *said* then, so the two are compared as what they are: when the buyer
    said each. A post with no date is left to the rules above.
    """
    stored = existing.observed_at
    if stored is not None and moment < stored:
        return False
    if (
        said_at is not None
        and stored is not None
        and source not in _DIRECT_SOURCES
        and existing.source in _DIRECT_SOURCES
        and said_at <= stored
    ):
        return False
    inside_the_bots_window = (
        source not in _DIRECT_SOURCES
        and existing.source in _DIRECT_SOURCES
        and stored is not None
        and utcnow() - stored < _BOT_AUTHORITY
    )
    return not inside_the_bots_window


def _upsert(
    session: Session,
    buyer: Buyer,
    quote: PriceQuote,
    source: str,
    report: PriceSyncReport,
    *,
    observed_at: datetime | None = None,
    last_written: datetime | None = None,
    said_at: datetime | None = None,
) -> None:
    existing = session.get(BuyerCountryPrice, (buyer.id, quote.country_iso))
    now = utcnow()
    moment = observed_at or now

    # Did anything actually change? Captured before the row below is mutated.
    moved = existing is None or (
        existing.price_cents != quote.price_cents
        or existing.capacity != quote.capacity.value
        or existing.qty_wanted != quote.qty_wanted
    )

    if existing is not None and not _supersedes(existing, source, moment, said_at):
        report.unchanged += 1
        return

    # The buyer's own three columns, written here and nowhere else. The operator's close
    # shares the row and keeps its own (§242, corrected): neither side can overwrite the
    # other, so a Full published over a closed country is recorded truthfully and reappears
    # the moment the close is lifted.
    if quote.capacity is Capacity.FULL:
        report.full_countries.append(quote.country_iso)
        capacity_row = session.get(CountryCapacity, (buyer.id, quote.country_iso))
        if capacity_row is None:
            session.add(
                CountryCapacity(
                    buyer_id=buyer.id,
                    country_iso=quote.country_iso,
                    last_full_at=now,
                    reopen_after_at=now + timedelta(hours=24),
                    note="published as Full in the price list",
                )
            )
        else:
            capacity_row.last_full_at = now
            capacity_row.reopen_after_at = now + timedelta(hours=24)
            capacity_row.note = "published as Full in the price list"
    elif quote.capacity is Capacity.OPEN:
        # The list says it is open again; let the matrix offer it — unless the operator shut
        # it, which the buyer's list has no say over (§242). The buyer's half of the row is
        # cleared either way, so lifting the close later does not resurrect a stale Full.
        capacity_row = session.get(CountryCapacity, (buyer.id, quote.country_iso))
        if capacity_row is not None:
            capacity_row.last_full_at = None
            capacity_row.reopen_after_at = None
            capacity_row.note = None
            if not capacity_row.operator_closed:
                session.delete(capacity_row)

    if existing is None:
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id,
                country_iso=quote.country_iso,
                price_cents=quote.price_cents,
                dial_code=quote.dial_code,
                required_prefix=quote.required_prefix or None,
                capacity=quote.capacity.value,
                qty_wanted=quote.qty_wanted,
                source=source,
                raw_line=quote.raw[:300],
                observed_at=moment,
            )
        )
        report.updated += 1
    else:
        # Before the drop check, so a fall straight after a recovery is a new alert rather than
        # the old one kept open (§259).
        _close_recovered(session, buyer, quote)
        if existing.price_cents != quote.price_cents:
            _maybe_alert(session, buyer, quote, existing.price_cents, report)
            report.updated += 1
        else:
            report.unchanged += 1
        existing.price_cents = quote.price_cents
        existing.dial_code = quote.dial_code
        # A price read off prose carries no rule, and a blank must not erase one the order
        # book published — the two sources write the same row and only one of them knows.
        if quote.required_prefix:
            existing.required_prefix = quote.required_prefix
        existing.capacity = quote.capacity.value
        existing.qty_wanted = quote.qty_wanted
        existing.source = source
        existing.raw_line = quote.raw[:300]
        existing.observed_at = moment

    # A row per country per pass is the fastest-growing table in this database, and almost
    # every row of it says *the price is what it was a minute ago*. But "only on a change" on
    # its own would leave the Prices chart unable to tell **unchanged** from **unobserved**,
    # which is the whole reason the per-pass row existed and what B19 asks the history to keep
    # truthful. So: a row when something moved, and otherwise a daily heartbeat.
    stale = last_written is None or (moment - last_written) >= _HISTORY_HEARTBEAT
    if moved or stale:
        session.add(
            BuyerPriceHistory(
                buyer_id=buyer.id,
                country_iso=quote.country_iso,
                price_cents=quote.price_cents,
                capacity=quote.capacity.value,
                qty_wanted=quote.qty_wanted,
                source=source,
                seen_at=moment,
            )
        )


def _close_recovered(session: Session, buyer: Buyer, quote: PriceQuote) -> int:
    """A cut the price has come back from is no longer a cut. Returns how many it closed (§259).

    ``delisted``, ``no_reply`` and ``parse_failed`` have closed themselves since §172; a
    ``price_drop`` never did, and nothing on any screen could close one by hand — so the bell's
    *A buyer cut its price* stood for good, whether or not the price came back. (8 open on the
    operator's laptop on 2026-09-18, every one still below where it fell from: real cuts, which
    reading the notice now closes.) An alert says *fell from X*: it is answered when the price
    is back at X or above. Half-way back is still a cut and stays open.

    Asked on **every** observation that stands, not only on a change: a price that came back
    before this existed is observed unchanged from then on, and would otherwise never answer.
    """
    closed = 0
    now = utcnow()
    for alert in session.scalars(
        select(PriceAlert).where(
            PriceAlert.buyer_id == buyer.id,
            PriceAlert.country_iso == quote.country_iso,
            PriceAlert.code == "price_drop",
            PriceAlert.acknowledged_at.is_(None),
            PriceAlert.from_cents.is_not(None),
            PriceAlert.from_cents <= quote.price_cents,
        )
    ):
        alert.acknowledged_at = now
        closed += 1
    if closed:
        log.info(
            "prices.drop_recovered",
            buyer=buyer.key,
            country=quote.country_iso,
            price_cents=quote.price_cents,
        )
    return closed


#: A price alert's code for a receipt that named less than the buyer listed when the number
#: went (**D141**). Twenty-four characters is the column; this is eighteen.
RECEIPT_BELOW_LIST = "receipt_below_list"


def receipt_below_list(
    session: Session, offer: Offer, receipt_cents: int | None, *, country_iso: str | None
) -> PriceAlert | None:
    """Write a price alert when a receipt is under the price listed at pre-flight (**D141**).

    TG GET and TG-LioN ask for the login code before they quote, and any positive receipt is
    accepted — the account is signed out on it (**D29**) — so a buyer that listed $0.80 and
    receipted $0.40 was a sale like any other. Measured against ``offer.listed_price_cents``
    with the threshold a price cut is measured by (``price_drop_alert_percent``), read the same
    way: a fall of at least that much. An alert only — the sale is the receipt's, and nothing
    ranks, prices or signs out differently for it.
    """
    listed = offer.listed_price_cents
    if not listed or listed <= 0 or receipt_cents is None or receipt_cents <= 0:
        return None
    change = (receipt_cents - listed) / listed * 100
    from . import app_settings

    if change > -float(app_settings.value("price_drop_alert_percent")):
        return None
    from ..domain.money import format_cents
    from ..domain.phones import mask

    iso = (country_iso or "").upper() or "??"
    alert = PriceAlert(
        buyer_id=offer.buyer_id,
        country_iso=country_iso,
        code=RECEIPT_BELOW_LIST,
        detail=(
            f"{iso}: the receipt for {mask(offer.account_phone)} named "
            f"{format_cents(receipt_cents)} against {format_cents(listed)} listed when it went "
            f"({abs(change):.0f}% under), offer #{offer.id}"
        ),
        from_cents=listed,
        to_cents=receipt_cents,
    )
    session.add(alert)
    log.warning(
        "prices.receipt_below_list",
        offer_id=offer.id,
        country=iso,
        listed_cents=listed,
        receipt_cents=receipt_cents,
    )
    return alert


def _maybe_alert(
    session: Session, buyer: Buyer, quote: PriceQuote, before: int, report: PriceSyncReport
) -> None:
    if before <= 0:
        return
    change = (quote.price_cents - before) / before * 100
    from . import app_settings

    if change > -float(app_settings.value("price_drop_alert_percent")):
        return
    # One open alert per buyer and country. The same fall re-observed is the same fall, and
    # writing it down again every pass is how 972 rows appeared in thirty-four minutes (§131)
    # on their way to 41,000 a day -- which made the Activity log unreadable and taught the
    # operator to ignore the strip the real alerts live on.
    already = session.scalar(
        select(PriceAlert.id).where(
            PriceAlert.buyer_id == buyer.id,
            PriceAlert.country_iso == quote.country_iso,
            PriceAlert.code == "price_drop",
            PriceAlert.acknowledged_at.is_(None),
        )
    )
    if already is not None:
        return
    session.add(
        PriceAlert(
            buyer_id=buyer.id,
            country_iso=quote.country_iso,
            code="price_drop",
            detail=f"{quote.country_iso.upper()} fell {abs(change):.0f}%",
            from_cents=before,
            to_cents=quote.price_cents,
        )
    )
    report.alerts.append(
        {
            "code": "price_drop",
            "country": quote.country_iso,
            "from_cents": before,
            "to_cents": quote.price_cents,
        }
    )


#: How much a buyer's own offers must add up to before they outweigh everybody's: a buyer seen
#: ten times sits halfway between its own rate and the pooled one. The whole-project read
#: proposed exactly this shrinkage (`docs/TODO.md`, F4) so that six lucky offers cannot outrank
#: five hundred and fifty.
SOLD_RATE_PRIOR_WEIGHT = 10

#: The buyer's own word about a number it was sent: kept it, refused it, or already had it. A dial
#: that failed is ours, silence is nobody's, a full country is capacity — none of them is the
#: buyer's decision, so none of them counts for or against it.
_DECIDED = (Verdict.SOLD, Verdict.REJECTED, Verdict.DUPLICATE)


def refresh_sold_rates(session: Session) -> dict[str, float | None]:
    """Write each buyer's historical sold-rate: the routing tie-break, computed at last.

    ``routing.best_buyer`` ranks on ``(price, sold_rate)`` — *"the highest advertised price is
    worthless if that buyer refuses half of what it is sent"* — and three documents say the same.
    Nothing ever wrote the column, so every buyer's rate was ``NULL``, read as ``0.0``, and a tie
    went to whichever buyer the list named first (`docs/TODO.md`, the whole-project read,
    finding 2).

    A buyer's rate is kept ÷ decided over its live, non-aborted offers (a superseded attempt is
    aborted, and counting it would count one number's sale twice), shrunk toward the pooled
    rate by :data:`SOLD_RATE_PRIOR_WEIGHT`. A buyer never sent anything gets the pooled rate;
    with no decided offer anywhere, nothing is invented and every rate is ``None``. Returns the
    rates by buyer key, as written.
    """
    rows = session.execute(
        select(
            Offer.buyer_id,
            func.count(Offer.id),
            func.sum(case((Offer.verdict == Verdict.SOLD, 1), else_=0)),
        )
        .where(
            Offer.dry_run.is_(False),
            Offer.state != OfferState.ABORTED,
            Offer.verdict.in_(_DECIDED),
        )
        .group_by(Offer.buyer_id)
    ).all()
    decided = {buyer_id: (int(count), int(kept or 0)) for buyer_id, count, kept in rows}
    total = sum(count for count, _ in decided.values())
    pooled = sum(kept for _, kept in decided.values()) / total if total else None

    rates: dict[str, float | None] = {}
    for buyer in session.scalars(select(Buyer).order_by(Buyer.id)):
        count, kept = decided.get(buyer.id, (0, 0))
        rate = (
            None
            if pooled is None
            else round(
                (kept + SOLD_RATE_PRIOR_WEIGHT * pooled) / (count + SOLD_RATE_PRIOR_WEIGHT), 4
            )
        )
        buyer.sold_rate = rate
        rates[buyer.key] = rate
    log.info("pricing.sold_rates", **{key: str(rate) for key, rate in rates.items()})
    return rates


def quotes_for(
    session: Session,
    countries: list[str],
    *,
    offered_pairs: set[tuple[str, str]] | None = None,
    now=None,
) -> dict[str, list[BuyerQuote]]:
    """Assemble what each active buyer would pay for each country, with the reasons a
    buyer is not eligible attached rather than silently dropped."""
    now = now or utcnow()
    offered_pairs = offered_pairs or set()
    buyers = list(session.scalars(select(Buyer).order_by(Buyer.key)))

    prices = {
        (row.buyer_id, row.country_iso): row
        for row in session.scalars(
            select(BuyerCountryPrice).where(BuyerCountryPrice.country_iso.in_(countries))
        )
    }
    # Buyer × country → who shut it: ``CountryCapacity.OPERATOR`` for the operator's hand,
    # ``None`` for the buyer's own *Full*. **The fourth reader of `closed_by`**, and the one
    # §242's own migration named and did not teach: it returned a bare set, so the price row
    # said *not offered / closed by you* and the Sell overview said **Full** about the same
    # buyer × country in the same second — and the operator, reading Full, refreshes prices
    # to clear a Full the sync is now specifically forbidden from clearing.
    shut: dict[tuple[int, str], str | None] = {}
    for row in session.scalars(select(CountryCapacity)):
        if row.shut(now):
            shut[(row.buyer_id, row.country_iso)] = row.closed_by

    out: dict[str, list[BuyerQuote]] = {}
    for iso in countries:
        row_quotes: list[BuyerQuote] = []
        for buyer in buyers:
            price = prices.get((buyer.id, iso))
            # A delisted country is not on offer at any price: the buyer stopped publishing
            # it. Keeping the stale number would route stock to a buyer that has said no.
            if price is not None and price.delisted_at is not None:
                price = None
            pair = (buyer.id, iso)
            capacity = Capacity.FULL if pair in shut else Capacity.OPEN
            age = int((now - price.observed_at).total_seconds()) if price else None
            row_quotes.append(
                BuyerQuote(
                    buyer_key=buyer.key,
                    price_cents=price.price_cents if price else None,
                    capacity=capacity,
                    closed_by=shut.get(pair),
                    price_age_seconds=age,
                    active=buyer.active,
                    sold_rate=buyer.sold_rate,
                    already_offered=(buyer.key, iso) in offered_pairs,
                    # What the buyer says it still wants of the country, so the plan fills it
                    # rather than pricing every account at the best rate (finding 3).
                    qty_wanted=price.qty_wanted if price else None,
                )
            )
        out[iso] = row_quotes
    return out


def matrix(session: Session, stock: dict[str, int]) -> dict:
    """The buyer × country grid: count, price, expected revenue, and why a cell is closed."""
    from ..domain.routing import plan

    quotes = quotes_for(session, list(stock))
    rows, total = plan(stock, quotes)
    staleness = [
        q.price_age_seconds for qs in quotes.values() for q in qs if q.price_age_seconds is not None
    ]
    return {
        "countries": [
            {
                "country": row.country_iso,
                "count": row.count,
                "best_buyer": row.buyer_key,
                "price_cents": row.price_cents,
                "expected_cents": row.expected_cents,
                "reason": row.reason,
                # Who would take how many — each buyer up to what it wants, best first — and
                # what nobody wants right now (finding 3). The estimate is the sum of these.
                "allocation": [
                    {
                        "buyer": share.buyer_key,
                        "count": share.count,
                        "price_cents": share.price_cents,
                    }
                    for share in row.allocation
                ],
                "unplaced": row.unplaced,
                "per_buyer": [
                    {
                        "buyer": q.buyer_key,
                        "price_cents": q.price_cents,
                        "capacity": q.capacity.value,
                        # So the overview can say *closed by you* where the Prices page does,
                        # rather than printing the buyer's word over the operator's (§242).
                        "closed_by": q.closed_by,
                        "price_age_seconds": q.price_age_seconds,
                        "active": q.active,
                        "qty_wanted": q.qty_wanted,
                    }
                    for q in quotes[row.country_iso]
                ],
            }
            for row in rows
        ],
        "expected_total_cents": total,
        "price_age_seconds": min(staleness) if staleness else None,
        "unpriced_countries": [r.country_iso for r in rows if r.price_cents is None],
    }


def _cents_to_usd(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    abs_cents = abs(int(cents))
    return f"{sign}{abs_cents // 100}.{abs_cents % 100:02d}"


def realtime_prices(
    session: Session,
    *,
    countries: list[str] | None = None,
    buyers: list[str] | None = None,
    only_open: bool = False,
    max_age_hours: int = 6,
    include_delisted: bool = False,
    now: datetime | None = None,
) -> dict:
    """Read-only real-time snapshot of live buyer prices and feed freshness (**D205**).

    Strictly read-only and market-scoped: touches only ``Buyer``, ``BuyerCountryPrice``, and
    ``CountryCapacity``. It never queries ``Account``, ``Sale``, ``Offer``, ``SellerAccount``,
    or the vault, so it is safe to answer to a remote API key holding ``prices.read``.
    """
    from ..domain.phones import country_name, dial_code_for
    from ..domain.routing import best_buyer

    now = now or utcnow()
    max_age_hours = max(1, min(int(max_age_hours), 168))
    max_age_seconds = max_age_hours * 3600

    all_buyers = list(session.scalars(select(Buyer).order_by(Buyer.key)))
    if buyers:
        wanted_buyers = {b.strip().lower() for b in buyers if b.strip()}
        selected_buyers = [b for b in all_buyers if b.key.lower() in wanted_buyers]
    else:
        selected_buyers = all_buyers
    buyers_by_id = {b.id: b for b in selected_buyers}

    stmt = select(BuyerCountryPrice)
    if selected_buyers:
        stmt = stmt.where(BuyerCountryPrice.buyer_id.in_(list(buyers_by_id)))
    else:
        stmt = stmt.where(BuyerCountryPrice.buyer_id == -1)
    if not include_delisted:
        stmt = stmt.where(BuyerCountryPrice.delisted_at.is_(None))
    if countries:
        stmt = stmt.where(BuyerCountryPrice.country_iso.in_(countries))

    rows = list(session.scalars(stmt.order_by(BuyerCountryPrice.country_iso)))
    shut: dict[tuple[int, str], str | None] = {}
    for cap_row in session.scalars(select(CountryCapacity)):
        if cap_row.shut(now):
            shut[(cap_row.buyer_id, cap_row.country_iso)] = cap_row.closed_by

    by_country: dict[str, list[BuyerCountryPrice]] = {}
    by_buyer_rows: dict[int, list[BuyerCountryPrice]] = {b.id: [] for b in selected_buyers}
    for row in rows:
        if not row.country_iso:
            continue
        by_country.setdefault(row.country_iso, []).append(row)
        if row.buyer_id in by_buyer_rows and row.delisted_at is None:
            by_buyer_rows[row.buyer_id].append(row)

    isos = sorted(countries) if countries is not None else sorted(by_country)
    routing_quotes = quotes_for(session, isos, now=now) if isos else {}
    allowed_buyer_keys = {b.key for b in selected_buyers}

    countries_out: list[dict] = []
    all_ages: list[int] = []
    quote_count = 0

    for iso in isos:
        country_rows = by_country.get(iso, [])
        quotes_out: list[dict] = []
        open_buyers = 0
        for row in country_rows:
            buyer_obj = buyers_by_id.get(row.buyer_id)
            if buyer_obj is None:
                continue
            pair = (row.buyer_id, iso)
            is_shut = pair in shut or row.capacity == Capacity.FULL.value
            closed_by = shut.get(pair)
            capacity = Capacity.FULL.value if is_shut else Capacity.OPEN.value
            age = max(0, int((now - row.observed_at).total_seconds())) if row.observed_at else 0
            stale = age > max_age_seconds
            available = (
                bool(buyer_obj.active)
                and not is_shut
                and row.delisted_at is None
                and not stale
                and row.price_cents > 0
                and (row.qty_wanted is None or row.qty_wanted > 0)
            )
            if available:
                open_buyers += 1
            if row.delisted_at is None:
                all_ages.append(age)
            quotes_out.append(
                {
                    "buyer": buyer_obj.key,
                    "buyer_name": buyer_obj.display_name,
                    "price_cents": row.price_cents,
                    "price_usd": _cents_to_usd(row.price_cents),
                    "capacity": capacity,
                    "available": available,
                    "closed_by": closed_by,
                    "qty_wanted": row.qty_wanted,
                    "source": row.source,
                    "observed_at": row.observed_at,
                    "age_seconds": age,
                    "stale": stale,
                    "delisted_at": row.delisted_at,
                }
            )
        quotes_out.sort(
            key=lambda q: (
                not q["available"],
                -int(q["price_cents"]),
                str(q["buyer"]),
            )
        )
        if only_open and open_buyers == 0:
            continue

        quote_count += len(quotes_out)
        unavailable_buyers = {
            str(q["buyer"]) for q in quotes_out if q["capacity"] == Capacity.FULL.value
        }
        candidate_quotes = [
            BuyerQuote(
                buyer_key=q.buyer_key,
                price_cents=q.price_cents,
                capacity=Capacity.FULL if q.buyer_key in unavailable_buyers else q.capacity,
                closed_by=q.closed_by,
                price_age_seconds=q.price_age_seconds,
                active=q.active,
                sold_rate=q.sold_rate,
                already_offered=q.already_offered,
                qty_wanted=q.qty_wanted,
            )
            for q in routing_quotes.get(iso, [])
            if q.buyer_key in allowed_buyer_keys
        ]
        pick = best_buyer(iso, candidate_quotes, max_price_age_seconds=max_age_seconds)
        best_q = next((q for q in candidate_quotes if q.buyer_key == pick.buyer_key), None)
        countries_out.append(
            {
                "country_iso": iso,
                "country_name": country_name(iso),
                "dial_code": dial_code_for(iso),
                "best_buyer": pick.buyer_key,
                "best_price_cents": pick.price_cents,
                "best_price_usd": (
                    _cents_to_usd(pick.price_cents) if pick.price_cents is not None else None
                ),
                "best_age_seconds": best_q.price_age_seconds if best_q else None,
                "reason": pick.reason,
                "open_buyers": open_buyers,
                "quotes": quotes_out,
            }
        )

    countries_out.sort(key=lambda c: (-(c["best_price_cents"] or 0), c["country_iso"]))

    buyers_out: list[dict] = []
    for buyer_obj in selected_buyers:
        b_rows = by_buyer_rows.get(buyer_obj.id, [])
        newest = max((r.observed_at for r in b_rows if r.observed_at), default=None)
        b_age = max(0, int((now - newest).total_seconds())) if newest else None
        buyers_out.append(
            {
                "key": buyer_obj.key,
                "name": buyer_obj.display_name,
                "active": bool(buyer_obj.active),
                "listed_countries": len(b_rows),
                "last_observed_at": newest,
                "age_seconds": b_age,
                "stale": b_age is None or b_age > max_age_seconds,
            }
        )

    return {
        "checked_at": now,
        "max_age_hours": max_age_hours,
        "country_count": len(countries_out),
        "quote_count": quote_count,
        "freshest_age_seconds": min(all_ages) if all_ages else None,
        "buyers": buyers_out,
        "countries": countries_out,
    }
