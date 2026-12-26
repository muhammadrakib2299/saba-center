"""Reading and moving inventory state.

The database is the state authority; the filesystem holds the files (B20). Every state
change goes through here, so there is exactly one place that knows how an account moves.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, exists, func, not_, or_, select, true
from sqlalchemy.orm import Session, aliased, object_session

from ..config import MAX_PAGE_SIZE
from ..domain.batches import batch_id
from ..domain.buyer_messages import BuyerEvent
from ..domain.errors import AppError, BuyersNumberError, ConflictError, NoExitError, NotFoundError
from ..domain.phones import country_name
from ..domain.states import (
    AccountDisposition,
    AccountEventKind,
    Availability,
    CountrySource,
    Liveness,
    QuarantineReason,
)
from ..infra.db import utcnow
from ..infra.models import Account, Buyer, ImportRun, Offer, Proxy, Sale, SellerAccount
from . import app_settings, audit, inventory_facts

#: How long a *Waiting* fate lasts when whoever applied it named no date.
#:
#: The fate grid's *Waiting* button is one click and sends nothing else — its own blurb reads
#: "A 2FA timer or SMS recovery that has not finished", and both of those are Telegram
#: seven-day procedures, so seven days is what the unqualified word already meant.
#:
#: It exists because a dateless *Waiting* was not a softer fate, it was a permanent one:
#: :func:`possession.sweep` — the only thing that releases a Waiting account — selects on
#: ``waiting_until IS NOT NULL``, so a row with no date was invisible to it for ever. The two
#: services that park an account here pass Telegram's own date (``cloud_password.DEFAULT_WAIT``
#: is seven days, ``possession.DEFAULT_WAIT`` a day) and never reach this.
HAND_WAIT = timedelta(days=7)

SORTABLE = {
    "phone": Account.phone,
    "imported_at": Account.imported_at,
    #: *Registered* is its own column since §213, and a column the server pages cannot be
    #: ordered in the browser — sorting fifty rows the server already chose is the wrong
    #: fifty. NULL sorts smallest in SQLite, so ``-register_time`` puts the 2,054 accounts
    #: that arrived without a registration date last rather than first, which is where an
    #: absent fact belongs.
    "register_time": Account.register_time,
    "last_verified_at": Account.last_verified_at,
    "country_iso": Account.country_iso,
    "availability": Account.availability,
    "liveness": Account.liveness,
}


def _order_by(session: Session, key: str):
    """What the list is ordered by. A column of the account; what its country pays now; or a fact
    of its newest sale — the sale the screen draws, so a number sold twice sorts by what its cells
    say and not by an older sale behind them.

    The sale and the prices live on other tables and are read *after* the accounts are chosen and
    paged, so the order has to be decided inside the accounts query or not at all: a browser sort
    only reorders the fifty rows the server already picked, which is the wrong fifty.

    An account that never sold has no date. NULL sorts smallest in SQLite, so ``-sold_at`` puts
    the unsold last rather than first — which matters on the tabs that are not Sold, where this
    key is reachable by hand through ``?sort=``.
    """
    if key == "worth":
        return inventory_facts.worth(session).order()
    if key in inventory_facts.SALE_ORDERS:
        return inventory_facts.SALE_ORDERS[key]()
    return SORTABLE.get(key, Account.imported_at)


@dataclass(frozen=True, slots=True)
class AccountFilter:
    availability: Sequence[str] = ()
    liveness: Sequence[str] = ()
    disposition: Sequence[str] = ()
    """The fate an account was set aside with — ``frozen`` · ``banned`` · ``dead`` ·
    ``deleted`` (:class:`AccountDisposition`). A value here implies ``quarantined``, so the
    fate tabs need no availability filter beside it."""
    undispositioned: bool | None = None
    """``True`` narrows to accounts with **no** disposition — the generic *Set aside* bucket,
    kept distinct from the fated ones that also read ``quarantined``."""
    twofa_waiting: bool | None = None
    """``True`` gathers the cloud-password problem and its waiting room into one set."""
    country: Sequence[str] = ()
    q: str | None = None
    stale: bool | None = None
    has_2fa: bool | None = None
    twofa: Sequence[str] = ()
    """Multi-select 2FA state: ``none`` · ``stored`` · ``gap`` · ``wall``."""
    twofa_wall: bool | None = None
    """``True`` narrows to the **cloud-password-wall** sessions — the registrator saved them at
    the wall and never signed in (§240)."""
    import_id: int | None = None
    import_ids: Sequence[int] = ()
    """Multi-select delivery batches."""
    country_ambiguous: bool | None = None
    proxy_health: Sequence[str] = ()
    """Multi-select exit proxy health: ``ok`` · ``degraded`` · ``dead`` · ``unknown`` · ``none``."""
    proxy_provider: Sequence[str] = ()
    """Multi-select exit proxy provider: ``nodemaven`` · ``kookeey`` · ``other`` · ``none``."""
    reg_outcome: Sequence[str] = ()
    """Multi-select registration outcome: ``registered`` · ``adopted`` · ``2fa`` · ``unknown``."""
    has_notes: bool | None = None
    """``True`` = non-empty note; ``False`` = no note."""
    blocker: Sequence[str] = ()
    """Multi-select readiness status/blockers (``ready`` or any readiness check key)."""
    sold_to: Sequence[str] = ()
    """Multi-select buyer keys (matches an account's sale)."""
    sold_by: Sequence[str] = ()
    """Multi-select connected seller labels/phones (matches an account's sale)."""
    sale_status: Sequence[str] = ()
    """Multi-select sale verification status: ``verified`` · ``waiting`` · ``refused`` · ``blocked``."""
    sold_quoted: Sequence[str] = ()
    """What the buyer advertised: ``high`` · ``mid`` · ``low`` · ``unquoted``."""
    sold_price: Sequence[str] = ()
    """What it paid: ``high`` · ``mid`` · ``low`` · ``unpriced``, and ``underquote``."""
    sold_window: Sequence[str] = ()
    """The buyer's own clock: ``open`` · ``overdue`` · ``closed`` · ``nowindow``."""
    worth: Sequence[str] = ()
    """What the country pays now: a price tier (``tier_high`` …), or the buyer that pays it."""
    imported_from: datetime | None = None
    imported_to: datetime | None = None
    registered_from: datetime | None = None
    registered_to: datetime | None = None
    sold_from: datetime | None = None
    sold_to_date: datetime | None = None
    ready: bool | None = None
    """Can it be sold *right now* — not merely `sellable`."""
    worth_is: Any = None
    """``worth``, looked up: the prices are read once for a whole panel (:func:`_looked_up`)."""
    only: str | None = None
    """``ready`` and ``blocker``, looked up: the ids that pass the checks, as a JSON list. One
    value for the database however many there are, where a list of names stops at 32,766."""


def _passes_the_checks(session: Session, flt: AccountFilter, scope, *, order_by=()) -> list[int]:
    """The accounts in ``scope`` that ``ready`` and ``blocker`` ask for, by id and in order.

    *Ready* is not a column: it is what the checks say, so it cannot be asked of the database.
    The verdicts are read by kind (`readiness.verdicts_of`), never by building the accounts
    (D264).
    """
    from . import readiness as readiness_service

    wanted = {b.lower() for b in flt.blocker}
    # Only a sellable account is ready or has a blocker; the rest answer *not sellable*, so they
    # are left in the database unless the filter asks for them.
    sellable_only = flt.ready is True or (bool(wanted) and "not_sellable" not in wanted)

    def matching(stmt):
        stmt = scope(stmt)
        return stmt.where(Account.availability == Availability.SELLABLE) if sellable_only else stmt

    kept: list[int] = []
    for account_id, is_ready, blocker in readiness_service.verdicts_of(
        session, matching, order_by=order_by
    ):
        if flt.ready is not None and is_ready is not flt.ready:
            continue
        if wanted and ("ready" if is_ready else (blocker or "not_sellable")) not in wanted:
            continue
        kept.append(account_id)
    return kept


def _looked_up(session: Session, flt: AccountFilter) -> AccountFilter:
    """The filter with what no column holds looked up once, for a panel that asks many times."""
    if flt.worth:
        flt = replace(flt, worth_is=inventory_facts.worth(session).is_one_of(tuple(flt.worth)))
    if flt.ready is not None or flt.blocker:
        ids = _passes_the_checks(
            session, flt, lambda stmt: stmt.where(Account.deleted_at.is_(None))
        )
        flt = replace(flt, only=json.dumps(ids))
    return flt


def _stale_before():
    return utcnow() - timedelta(days=int(app_settings.value("verification_stale_days")))


#: Whose an exit is when its host is one the app does not know by name.
_OTHER = "other"


def _whose_hosts(session: Session) -> dict[str, str]:
    """Every exit host there is, and whose it is: one question, and each host named once.

    One delivery of forty thousand numbers leaves forty thousand exits on a handful of
    gateways. Naming the provider of each exit by itself was forty thousand look-ups for the
    filter panel on every visit, and it gave the filter a list of forty thousand exit ids to
    name in one question, which SQLite refuses past 32,766 (D264). The rule itself stays
    where it is, in ``proxies.provider_of``.
    """
    from . import proxies as proxy_service

    return {
        host: (proxy_service.provider_of(host) or _OTHER).lower()
        for host in session.scalars(select(Proxy.host).distinct())
    }


def _on_a_provider(session: Session, providers: Sequence[str]) -> list:
    """The clauses of a provider filter: any one of them keeps an account."""
    wanted = {p.lower() for p in providers}
    inside: list[str] = []
    outside: list[str] = []
    for host, provider in _whose_hosts(session).items():
        kept = provider in wanted or (_OTHER in wanted and provider not in ("nodemaven", "kookeey"))
        (inside if kept else outside).append(host)

    clauses: list = []
    if "none" in wanted:
        clauses.append(Account.proxy_id.is_(None))
    if inside:
        # Said by the shorter list. Hosts a provider is known by are a handful; exits that
        # are an address each are all "other", so one side is always short.
        if not outside:
            on_host = true()
        elif len(inside) <= len(outside):
            on_host = Proxy.host.in_(inside)
        else:
            on_host = Proxy.host.not_in(outside)
        clauses.append(exists(select(Proxy.id).where(Proxy.id == Account.proxy_id, on_host)))
    return clauses


#: What a person writes a phone number with. Anything else in the text and it is not one.
_NUMBER_MARKS = frozenset("0123456789 +-().")


def _says(typed: str):
    """The clause of the search box: a number, a name or a word of the note, as it was written.

    ``%`` and ``_`` are what the database takes for *anything*, so they are written off
    (``autoescape``): *50%* listed every account with a 50 in it.
    """
    text = " ".join(typed.split())

    def has(column, words: str):
        return column.icontains(words, autoescape=True)

    first, last = func.trim(Account.first_name), func.trim(Account.last_name)
    found = [
        has(Account.username, text.removeprefix("@") or text),
        has(first + " " + last, text),
        has(last + " " + first, text),
        has(Account.notes, typed.strip()),
        has(Account.country_iso, text),
    ]
    # Only a text that *is* a number is looked for among the numbers. The digits were taken out
    # of any text, and *anna22* listed every number with 22 in it.
    digits = "".join(ch for ch in text if ch.isdigit())
    if digits and _NUMBER_MARKS.issuperset(text):
        found.append(Account.phone.contains(digits))
        # As it is dialled: 00 before the country from abroad, one 0 before the number at home.
        # Neither is part of what is stored.
        dialled = digits[2:] if digits.startswith("00") else digits.removeprefix("0")
        if dialled != digits and len(dialled) >= 5:
            found.append(Account.phone.contains(dialled))
    return or_(*found)


def _newest_sale_is(session: Session, flt: AccountFilter):
    """The Sold filters (``sold_to``, ``sold_by``, ``sale_status``, the prices, the window and
    the dates) as one
    clause about an account: *its newest sale is one of these*. ``None`` when none is set.

    The newest sale, so a number sold a second time matches what the Sold tab shows for it.

    **A clause, not a list of numbers** (D264). This read every sale there is into the
    program, kept the newest of each number, and named every number that matched in the
    question about accounts. Past 32,766 matches that is more names than the database takes
    in one question, so the Sold tab of a large inventory answered with an error; and the
    panel of filters asks a dozen times for one visit, so one visit read every sale a dozen
    times. The database now answers for each account it is already looking at, by the index
    on the sale's number.

    Who a buyer or a seller *is* stays decided here, by the same words as before: there are
    a few of each, and what a seller is called (:func:`sellers.display_name`) is not something
    to say twice. Only the sales are left to the database.
    """
    if not (
        flt.sold_to
        or flt.sold_by
        or flt.sale_status
        or flt.sold_quoted
        or flt.sold_price
        or flt.sold_window
        or flt.sold_from is not None
        or flt.sold_to_date is not None
    ):
        return None
    from . import sellers

    sale = aliased(Sale)
    asked = [sale.account_phone == Account.phone]

    want_buyers = {b.lower() for b in flt.sold_to}
    if want_buyers:
        theirs = [
            row.id
            for row in session.execute(select(Buyer.id, Buyer.key))
            if (row.key or "").lower() in want_buyers
        ]
        asked.append(sale.buyer_id.in_(theirs))

    want_sellers = {s.lower() for s in flt.sold_by}
    if want_sellers:

        def wanted(label: str | None, username: str | None, phone: str | None) -> bool:
            name = (sellers.display_name(label, username, phone) or "").lower()
            return name in want_sellers or (phone or "").lower() in want_sellers

        desks = [
            row.id
            for row in session.execute(
                select(
                    SellerAccount.id,
                    SellerAccount.label,
                    SellerAccount.username,
                    SellerAccount.phone,
                )
            )
            if wanted(row.label, row.username, row.phone)
        ]
        sold_by = [
            exists(
                select(Offer.id).where(
                    Offer.id == sale.offer_id, Offer.seller_account_id.in_(desks)
                )
            )
        ]
        if wanted(None, None, None):
            # A sale nobody is named on: no offer behind it, or an offer with no account of
            # the operator's on it. Asked for only by an empty name, and answered as before.
            sold_by.append(
                ~exists(
                    select(Offer.id)
                    .join(SellerAccount, SellerAccount.id == Offer.seller_account_id)
                    .where(Offer.id == sale.offer_id)
                )
            )
        asked.append(or_(*sold_by))

    want_status = {s.lower() for s in flt.sale_status}
    if want_status:
        said = [inventory_facts.status_of(sale).in_(sorted(want_status))]
        if "unsigned_out" in want_status:
            said.append(
                exists(
                    select(Offer.id).where(Offer.id == sale.offer_id, Offer.signed_out.is_(False))
                )
            )
        asked.append(or_(*said))

    if flt.sold_quoted:
        asked.append(inventory_facts.quoted_tier(sale).in_(sorted(flt.sold_quoted)))
    if flt.sold_price:
        paid = [inventory_facts.paid_tier(sale).in_(sorted(flt.sold_price))]
        if "underquote" in flt.sold_price:
            paid.append(inventory_facts.under_quote(sale))
        asked.append(or_(*paid))
    if flt.sold_window:
        asked.append(inventory_facts.window_of(sale, utcnow()).in_(sorted(flt.sold_window)))

    if flt.sold_from is not None:
        asked.append(sale.sold_at >= flt.sold_from)
    if flt.sold_to_date is not None:
        asked.append(sale.sold_at <= flt.sold_to_date)

    asked.append(inventory_facts.is_newest(sale))
    return exists(select(sale.id).where(*asked))


def _apply(stmt: Select, flt: AccountFilter, *, session: Session | None = None) -> Select:
    stmt = stmt.where(Account.deleted_at.is_(None))
    if flt.only is not None:
        stmt = stmt.where(
            Account.id.in_(select(func.json_each(flt.only).table_valued("value").c.value))
        )
    if flt.worth_is is not None:
        stmt = stmt.where(flt.worth_is)
    # State axes: preserve strict AND for legacy `?availability=quarantined&disposition=frozen`
    # and `?availability=quarantined&undispositioned=true`, while ORing mutually-exclusive
    # buckets when the multi-select state filter combines them (e.g. sellable + held + frozen).
    avail_list = list(flt.availability)
    disp_list = list(flt.disposition)
    if len(
        [x for x in (bool(avail_list), bool(disp_list), bool(flt.twofa_waiting)) if x]
    ) > 1 and not (
        avail_list == [Availability.QUARANTINED]
        and disp_list
        and not flt.undispositioned
        and not flt.twofa_waiting
    ):
        state_clauses = []
        non_q_avail = [a for a in avail_list if a != Availability.QUARANTINED]
        has_q_avail = Availability.QUARANTINED in avail_list
        if non_q_avail:
            state_clauses.append(Account.availability.in_(non_q_avail))
        if has_q_avail:
            if flt.undispositioned:
                state_clauses.append(
                    and_(
                        Account.availability == Availability.QUARANTINED,
                        Account.disposition.is_(None),
                    )
                )
            else:
                state_clauses.append(Account.availability == Availability.QUARANTINED)
        if disp_list:
            state_clauses.append(Account.disposition.in_(disp_list))
        if flt.twofa_waiting:
            state_clauses.append(
                or_(
                    Account.availability == Availability.LOCKED_2FA,
                    Account.disposition == AccountDisposition.WAITING,
                )
            )
        if state_clauses:
            stmt = stmt.where(or_(*state_clauses))
    else:
        if avail_list:
            if (
                flt.undispositioned
                and Availability.QUARANTINED in avail_list
                and len(avail_list) > 1
            ):
                non_q = [a for a in avail_list if a != Availability.QUARANTINED]
                stmt = stmt.where(
                    or_(
                        Account.availability.in_(non_q),
                        and_(
                            Account.availability == Availability.QUARANTINED,
                            Account.disposition.is_(None),
                        ),
                    )
                )
            else:
                stmt = stmt.where(Account.availability.in_(avail_list))
                if flt.undispositioned:
                    stmt = stmt.where(Account.disposition.is_(None))
        elif flt.undispositioned:
            stmt = stmt.where(Account.disposition.is_(None))
        if disp_list:
            stmt = stmt.where(Account.disposition.in_(disp_list))
        if flt.twofa_waiting:
            stmt = stmt.where(
                or_(
                    Account.availability == Availability.LOCKED_2FA,
                    Account.disposition == AccountDisposition.WAITING,
                )
            )
    if flt.liveness:
        stmt = stmt.where(Account.liveness.in_(list(flt.liveness)))
    # Country + Ambiguous: when both real ISOs and ambiguous are picked, OR them together instead
    # of ANDing into an empty result.
    real_countries = [c.lower() for c in flt.country if c and c.lower() != "ambiguous"]
    want_ambiguous = bool(flt.country_ambiguous) or any(
        c.lower() == "ambiguous" for c in flt.country
    )
    if real_countries and want_ambiguous:
        stmt = stmt.where(
            or_(
                Account.country_iso.in_(real_countries),
                Account.country_iso.is_(None),
                Account.country_source == CountrySource.AMBIGUOUS,
            )
        )
    elif real_countries:
        stmt = stmt.where(Account.country_iso.in_(real_countries))
    elif want_ambiguous:
        stmt = stmt.where(
            or_(
                Account.country_source == CountrySource.AMBIGUOUS,
                Account.country_iso.is_(None),
            )
        )

    batch_ids = list(
        {*(flt.import_ids or ()), *([flt.import_id] if flt.import_id is not None else [])}
    )
    if batch_ids:
        stmt = stmt.where(Account.import_id.in_(batch_ids))

    if flt.has_2fa is not None:
        stmt = stmt.where(Account.twofa_present.is_(flt.has_2fa))
    if flt.twofa_wall is not None:
        stmt = stmt.where(Account.twofa_wall.is_(flt.twofa_wall))
    if flt.twofa:
        twofa_clauses = []
        for mode in {m.lower() for m in flt.twofa}:
            if mode == "none":
                twofa_clauses.append(
                    and_(Account.twofa_present.is_(False), Account.twofa_wall.is_(False))
                )
            elif mode == "stored":
                twofa_clauses.append(
                    and_(
                        Account.twofa_present.is_(True),
                        Account.twofa_password_enc.is_not(None),
                        Account.twofa_wall.is_(False),
                    )
                )
            elif mode == "gap":
                twofa_clauses.append(
                    and_(
                        Account.twofa_present.is_(True),
                        Account.twofa_password_enc.is_(None),
                        Account.twofa_wall.is_(False),
                    )
                )
            elif mode == "wall":
                twofa_clauses.append(Account.twofa_wall.is_(True))
        if twofa_clauses:
            stmt = stmt.where(or_(*twofa_clauses))

    if flt.proxy_health:
        health_vals = [h.lower() for h in flt.proxy_health]
        real_health = [h for h in health_vals if h != "none"]
        clauses = []
        if "none" in health_vals:
            clauses.append(Account.proxy_id.is_(None))
        if real_health:
            clauses.append(
                exists(
                    select(Proxy.id).where(
                        Proxy.id == Account.proxy_id,
                        Proxy.health.in_(real_health),
                    )
                )
            )
        if clauses:
            stmt = stmt.where(or_(*clauses))

    if flt.proxy_provider and session is not None:
        clauses = _on_a_provider(session, flt.proxy_provider)
        stmt = stmt.where(or_(*clauses)) if clauses else stmt.where(Account.id == -1)

    if flt.reg_outcome:
        outcomes = [o.lower() for o in flt.reg_outcome]
        real_outcomes = [o for o in outcomes if o != "unknown"]
        clauses = []
        if "unknown" in outcomes:
            clauses.append(or_(Account.reg_outcome.is_(None), Account.reg_outcome == ""))
        if real_outcomes:
            clauses.append(Account.reg_outcome.in_(real_outcomes))
        if clauses:
            stmt = stmt.where(or_(*clauses))

    if flt.has_notes is True:
        stmt = stmt.where(and_(Account.notes.is_not(None), func.trim(Account.notes) != ""))
    elif flt.has_notes is False:
        stmt = stmt.where(or_(Account.notes.is_(None), func.trim(Account.notes) == ""))

    if flt.imported_from is not None:
        stmt = stmt.where(Account.imported_at >= flt.imported_from)
    if flt.imported_to is not None:
        stmt = stmt.where(Account.imported_at <= flt.imported_to)
    if flt.registered_from is not None:
        stmt = stmt.where(Account.register_time >= flt.registered_from)
    if flt.registered_to is not None:
        stmt = stmt.where(Account.register_time <= flt.registered_to)

    if session is not None:
        newest_sale = _newest_sale_is(session, flt)
        if newest_sale is not None:
            stmt = stmt.where(newest_sale)

    if flt.stale is True:
        stmt = stmt.where(
            or_(Account.last_verified_at.is_(None), Account.last_verified_at < _stale_before())
        )
    elif flt.stale is False:
        stmt = stmt.where(Account.last_verified_at >= _stale_before())
    if flt.q and flt.q.strip():
        stmt = stmt.where(_says(flt.q))
    return stmt


def list_accounts(
    session: Session,
    flt: AccountFilter,
    *,
    page: int = 1,
    page_size: int = 50,
    sort: str = "-imported_at",
) -> tuple[list[Account], int]:
    descending = sort.startswith("-")
    column = _order_by(session, sort.lstrip("-"))
    order = column.desc() if descending else column.asc()
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))

    if flt.worth:
        flt = replace(flt, worth_is=inventory_facts.worth(session).is_one_of(tuple(flt.worth)))

    if flt.ready is not None or flt.blocker:
        # The page cannot be cut in the database, so the ids that pass are kept in order and
        # only the page is built: this built every matching account to show fifty (D264).
        kept = _passes_the_checks(
            session,
            flt,
            lambda stmt: _apply(stmt, flt, session=session),
            order_by=(order, Account.id.desc()),
        )
        start = (page - 1) * page_size
        wanted = kept[start : start + page_size]
        by_id = (
            {row.id: row for row in session.scalars(select(Account).where(Account.id.in_(wanted)))}
            if wanted
            else {}
        )
        return [by_id[account_id] for account_id in wanted if account_id in by_id], len(kept)

    total = session.scalar(_apply(select(func.count(Account.id)), flt, session=session)) or 0
    stmt = (
        _apply(select(Account), flt, session=session)
        .order_by(order, Account.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(session.scalars(stmt)), total


def facets(session: Session, flt: AccountFilter) -> dict[str, Any]:
    """Disjunctive facet counts for Inventory multi-select filters.

    Each axis is counted against all *other* active filters (excluding itself), so picking
    Germany in Country keeps Spain, France, etc. visible with their accurate real counts for
    true multi-selection across the entire server-paged dataset.
    """
    # What the checks and the prices say is looked up once, and every count below is taken under
    # it. The readiness filter was left out of all of them: France said 6 over an empty list.
    flt = _looked_up(session, flt)
    total = session.scalar(_apply(select(func.count(Account.id)), flt, session=session)) or 0

    # 1. Countries (disjunctive on country + country_ambiguous)
    c_flt = replace(flt, country=(), country_ambiguous=None)
    c_rows = session.execute(
        _apply(
            select(Account.country_iso, Account.country_source, func.count(Account.id)),
            c_flt,
            session=session,
        ).group_by(Account.country_iso, Account.country_source)
    ).all()
    iso_counts: dict[str, int] = {}
    ambiguous_count = 0
    for iso, src, count in c_rows:
        c = int(count)
        if not iso or src is CountrySource.AMBIGUOUS:
            ambiguous_count += c
        if iso:
            iso_l = str(iso).lower()
            iso_counts[iso_l] = iso_counts.get(iso_l, 0) + c
    countries: list[dict[str, Any]] = [
        {"value": iso_l, "label": country_name(iso_l) or iso_l.upper(), "count": cnt}
        for iso_l, cnt in sorted(iso_counts.items(), key=lambda pair: (-pair[1], pair[0]))
    ]
    if ambiguous_count > 0:
        countries.append(
            {"value": "ambiguous", "label": "No country / Ambiguous", "count": ambiguous_count}
        )

    # 2. Availabilities (disjunctive on state axes)
    state_flt = replace(
        flt, availability=(), disposition=(), undispositioned=None, twofa_waiting=None
    )
    av_labels = {
        "sellable": "Active",
        "unverified": "Unverified",
        "locked_2fa": "2FA Waiting",
        "held": "Held",
        "offered": "Offered",
        "sold": "Sold",
        "quarantined": "Set aside",
    }
    av_rows = session.execute(
        _apply(
            select(Account.availability, func.count(Account.id)), state_flt, session=session
        ).group_by(Account.availability)
    ).all()
    availabilities = [
        {
            "value": av.value if hasattr(av, "value") else str(av),
            "label": av_labels.get(av.value if hasattr(av, "value") else str(av), str(av)),
            "count": int(count),
        }
        for av, count in av_rows
        if count > 0
    ]

    # 3. Dispositions (fates)
    disp_labels = {
        "frozen": "Frozen",
        "banned": "Banned",
        "dead": "Dead",
        "deleted": "Deleted",
        "waiting": "Waiting",
        "duplicate": "Duplicate",
    }
    disp_rows = session.execute(
        _apply(select(Account.disposition, func.count(Account.id)), state_flt, session=session)
        .where(Account.disposition.is_not(None))
        .group_by(Account.disposition)
    ).all()
    dispositions = [
        {
            "value": d.value if hasattr(d, "value") else str(d),
            "label": disp_labels.get(d.value if hasattr(d, "value") else str(d), str(d)),
            "count": int(count),
        }
        for d, count in disp_rows
        if d is not None and count > 0
    ]

    # 4. Liveness
    live_flt = replace(flt, liveness=())
    live_labels = {
        "alive": "Alive",
        "unknown": "Unchecked",
        "dead": "Dead",
        "banned": "Banned",
    }
    live_rows = session.execute(
        _apply(
            select(Account.liveness, func.count(Account.id)), live_flt, session=session
        ).group_by(Account.liveness)
    ).all()
    liveness_opts = [
        {
            "value": lv.value if hasattr(lv, "value") else str(lv),
            "label": live_labels.get(lv.value if hasattr(lv, "value") else str(lv), str(lv)),
            "count": int(count),
        }
        for lv, count in live_rows
        if count > 0
    ]

    # 5. 2FA breakdown (none / stored / gap / wall)
    t_flt = replace(flt, twofa=(), has_2fa=None, twofa_wall=None)
    t_rows = session.execute(
        _apply(
            select(
                Account.twofa_present,
                Account.twofa_password_enc.is_not(None).label("has_pw"),
                Account.twofa_wall,
                func.count(Account.id),
            ),
            t_flt,
            session=session,
        ).group_by(
            Account.twofa_present, Account.twofa_password_enc.is_not(None), Account.twofa_wall
        )
    ).all()
    twofa_counts = {"none": 0, "stored": 0, "gap": 0, "wall": 0}
    for present, has_pw, wall, count in t_rows:
        n = int(count)
        if wall:
            twofa_counts["wall"] += n
        elif present and has_pw:
            twofa_counts["stored"] += n
        elif present:
            twofa_counts["gap"] += n
        else:
            twofa_counts["none"] += n
    twofa_labels = {
        "none": "No 2FA password",
        "stored": "2FA password held (removing)",
        "gap": "2FA password missing (7-day reset)",
        "wall": "Never signed in (2FA wall)",
    }
    twofa_opts = [
        {"value": k, "label": twofa_labels[k], "count": twofa_counts[k]}
        for k in ("none", "stored", "gap", "wall")
        if twofa_counts[k] > 0
    ]

    # 6. Proxy health & provider, counted by the database: one row for each health, and one
    #    for each host (`_whose_hosts`), where every exit used to be fetched to be looked up.
    #    The exit is joined under a name of its own, so the health filter's own question
    #    about `Proxy` still reads the account beside it.
    held = aliased(Proxy)
    no_exit = Account.proxy_id.is_(None)
    exit_gone = held.id.is_(None)  # the account names an exit that is no longer there

    def by_exit(axis: AccountFilter, fact):
        stmt = (
            select(no_exit, exit_gone, fact, func.count(Account.id))
            .select_from(Account)
            .outerjoin(held, held.id == Account.proxy_id)
        )
        return session.execute(
            _apply(stmt, axis, session=session).group_by(no_exit, exit_gone, fact)
        )

    ph_counts: dict[str, int] = {}
    for none, gone, health, count in by_exit(replace(flt, proxy_health=()), held.health):
        key = "none" if none else ("unknown" if gone else health or "unknown")
        ph_counts[key] = ph_counts.get(key, 0) + int(count)
    ph_labels = {
        "ok": "Exit up",
        "degraded": "Exit degraded",
        "dead": "Exit down",
        "unknown": "Exit unchecked",
        "none": "No exit proxy",
    }
    proxy_health_opts = [
        {"value": k, "label": ph_labels.get(k, k), "count": ph_counts[k]}
        for k in ("ok", "degraded", "dead", "unknown", "none")
        if ph_counts.get(k, 0) > 0
    ]

    whose = _whose_hosts(session)
    pp_counts: dict[str, int] = {}
    for none, gone, host, count in by_exit(replace(flt, proxy_provider=()), held.host):
        key = "none" if none else (_OTHER if gone else whose.get(host, _OTHER))
        pp_counts[key] = pp_counts.get(key, 0) + int(count)
    pp_labels = {
        "nodemaven": "NodeMaven",
        "kookeey": "Kookeey",
        "other": "Custom / other exit",
        "none": "No exit proxy",
    }
    proxy_provider_opts = [
        {"value": k, "label": pp_labels.get(k, k.title()), "count": n}
        for k, n in sorted(pp_counts.items(), key=lambda pair: -pair[1])
        if n > 0
    ]

    # 7. Registration outcomes
    reg_flt = replace(flt, reg_outcome=())
    reg_counts: dict[str, int] = {}
    for outcome, count in session.execute(
        _apply(
            select(Account.reg_outcome, func.count(Account.id)), reg_flt, session=session
        ).group_by(Account.reg_outcome)
    ):
        key = outcome or "unknown"
        reg_counts[key] = reg_counts.get(key, 0) + int(count)
    reg_labels = {
        "registered": "Fresh signup",
        "adopted": "Adopted session",
        "2fa": "2FA account",
        "2fa_workable": "2FA workable",
        "unknown": "Not recorded",
    }
    reg_outcome_opts = [
        {"value": k, "label": reg_labels.get(k, k), "count": n}
        for k, n in sorted(reg_counts.items(), key=lambda pair: -pair[1])
        if n > 0
    ]

    # 8. Delivery batches (imports)
    imp_flt = replace(flt, import_id=None, import_ids=())
    imp_rows = session.execute(
        _apply(select(Account.import_id, func.count(Account.id)), imp_flt, session=session)
        .where(Account.import_id.is_not(None))
        .group_by(Account.import_id)
        .order_by(Account.import_id.desc())
        .limit(60)
    ).all()
    import_opts = [
        {"value": str(imp_id), "label": f"Batch {batch_id(imp_id)}", "count": int(count)}
        for imp_id, count in imp_rows
        if imp_id is not None and count > 0
    ]

    # 9. Freshness & Notes counts
    st_flt = replace(flt, stale=None)
    cutoff = _stale_before()
    stale_count = int(
        session.scalar(
            _apply(select(func.count(Account.id)), st_flt, session=session).where(
                or_(Account.last_verified_at.is_(None), Account.last_verified_at < cutoff)
            )
        )
        or 0
    )
    fresh_count = int(
        session.scalar(
            _apply(select(func.count(Account.id)), st_flt, session=session).where(
                Account.last_verified_at >= cutoff
            )
        )
        or 0
    )

    notes_flt = replace(flt, has_notes=None)
    with_notes_count = int(
        session.scalar(
            _apply(select(func.count(Account.id)), notes_flt, session=session).where(
                and_(Account.notes.is_not(None), func.trim(Account.notes) != "")
            )
        )
        or 0
    )
    without_notes_count = int(
        session.scalar(
            _apply(select(func.count(Account.id)), notes_flt, session=session).where(
                or_(Account.notes.is_(None), func.trim(Account.notes) == "")
            )
        )
        or 0
    )

    # 9b. Readiness & blockers (disjunctive on ready + blocker, over sellable rows matching other axes)
    blk_flt = replace(flt, ready=None, blocker=(), only=None)
    from . import readiness as readiness_service

    # Counted by kind, never by building every sellable account (`readiness.tally`, D264):
    # this panel is asked for again every few seconds by each open Inventory tab.
    blk_counts: dict[str, int] = {}
    for _availability, count, verdict in readiness_service.tally(
        session,
        lambda stmt: _apply(stmt, blk_flt, session=session).where(
            Account.availability == Availability.SELLABLE
        ),
    ):
        if verdict is None:  # pragma: no cover - only sellable accounts are in scope
            continue
        tag = "ready" if verdict.ready else (verdict.blocker or "not_sellable")
        blk_counts[tag] = blk_counts.get(tag, 0) + count
    blocker_opts: list[dict[str, Any]] = []
    if blk_counts:
        blk_labels = {
            "ready": "Ready to sell now",
            "twofa_held": "2FA removing (held)",
            "twofa": "No cloud password",
            "other_sessions": "Shared (other devices)",
            "exit": "Exit not working",
            "flood": "Telegram wait",
            "alive": "Not verified yet",
            "stale": "Checked too long ago",
            "cleared": "Clearing first",
            "country": "Country unresolved",
            "buyer": "No buyer now",
            "credentials": "No API credentials",
        }
        order_keys = list(blk_labels.keys())
        for k in order_keys:
            if blk_counts.get(k, 0) > 0:
                blocker_opts.append({"value": k, "label": blk_labels[k], "count": blk_counts[k]})
        for k, cnt in sorted(blk_counts.items()):
            if k not in blk_labels and cnt > 0:
                blocker_opts.append({"value": k, "label": k.replace("_", " "), "count": cnt})

    # Of the whole list, and not of the page the table holds: what is ready in it, and what it is
    # worth. *N ready* and *Worth* changed with the page.
    asked_for = {b.lower() for b in flt.blocker}
    ready_count = 0
    if flt.ready is not False and (not asked_for or "ready" in asked_for):
        ready_count = blk_counts.get("ready", 0)

    worth = inventory_facts.worth(session)

    def by_country(axis: AccountFilter) -> list[tuple[str | None, int]]:
        stmt = _apply(select(Account.country_iso, func.count(Account.id)), axis, session=session)
        return [
            (iso, int(count)) for iso, count in session.execute(stmt.group_by(Account.country_iso))
        ]

    worth_cents = worth_stale_count = 0
    for iso, count in by_country(flt):
        worth_cents += count * worth.cents.get((iso or "").lower(), 0)
        worth_stale_count += count if (iso or "").lower() in worth.stale else 0
    worth_counts: dict[str, int] = {}
    for iso, count in by_country(replace(flt, worth=(), worth_is=None)):
        for tag in worth.tags(iso):
            worth_counts[tag] = worth_counts.get(tag, 0) + count
    worth_opts = [
        {"value": tier, "label": label, "count": worth_counts[tier]}
        for tier, label in inventory_facts.TIER_LABEL.items()
        if worth_counts.get(tier, 0) > 0
    ] + [
        {"value": key, "label": worth.names[key], "count": count}
        for key, count in sorted(worth_counts.items(), key=lambda pair: (-pair[1], pair[0]))
        if key in worth.names
    ]

    return {
        "total": int(total),
        "ready_count": ready_count,
        "worth": worth_opts,
        "worth_cents": worth_cents,
        "worth_stale_count": worth_stale_count,
        **_sale_facets(session, flt),
        "countries": countries,
        "availabilities": availabilities,
        "dispositions": dispositions,
        "liveness": liveness_opts,
        "twofa": twofa_opts,
        "proxy_health": proxy_health_opts,
        "proxy_providers": proxy_provider_opts,
        "reg_outcomes": reg_outcome_opts,
        "imports": import_opts,
        "blockers": blocker_opts,
        "fresh_count": fresh_count,
        "stale_count": stale_count,
        "with_notes_count": with_notes_count,
        "without_notes_count": without_notes_count,
    }


#: The words of the sale menus that are the same on every installation, in the order they show.
_SALE_LABEL = {
    "sale_status": {
        "verified": "Verified (paid)",
        "waiting": "Waiting verification",
        "refused": "Refused / disputed",
        "blocked": "Blocked by buyer",
        "unsigned_out": "Not signed out yet",
    },
    "sold_quoted": {
        "high": "High quote ($1.50+)",
        "mid": "Standard quote ($0.80 – $1.49)",
        "low": "Budget quote (< $0.80)",
        "unquoted": "No quote stated",
    },
    "sold_price": {
        "high": "High value ($1.50+)",
        "mid": "Standard ($0.80 – $1.49)",
        "low": "Budget (< $0.80)",
        "underquote": "Paid under quote",
        "unpriced": "Unstated / pending",
    },
    "sold_window": {
        "open": "Inside window (running)",
        "overdue": "Window expired (overdue)",
        "closed": "Window closed (resolved)",
        "nowindow": "No window set",
    },
}


def _sale_facets(session: Session, flt: AccountFilter) -> dict[str, Any]:
    """The menus of the Sold tab and its two totals, from the newest sale of each number.

    Each menu is counted under every *other* sale filter, as the rest of the panel is. They left
    each other out: with one buyer picked, the payments of every buyer were counted.
    """
    from . import ledger, sellers

    facts = inventory_facts
    # The sold numbers that match are a question inside the question about their sales, not
    # a list in it: past 32,766 sold numbers the list was more names than the database takes,
    # and the panel is asked for on every visit (D264).
    unsold = replace(
        flt,
        sold_to=(),
        sold_by=(),
        sale_status=(),
        sold_quoted=(),
        sold_price=(),
        sold_window=(),
        sold_from=None,
        sold_to_date=None,
    )
    phones = _apply(select(Account.phone), unsold, session=session).where(
        Account.availability == Availability.SOLD
    )
    asked = [Sale.account_phone.in_(phones), facts.is_newest(Sale)]
    if flt.sold_from is not None:
        asked.append(Sale.sold_at >= flt.sold_from)
    if flt.sold_to_date is not None:
        asked.append(Sale.sold_at <= flt.sold_to_date)
    rows = session.execute(
        select(
            Buyer.key,
            Buyer.display_name,
            Offer.signed_out,
            SellerAccount.label,
            SellerAccount.username,
            SellerAccount.phone,
            Sale.quoted_price_cents,
            Sale.rejected_at,
            facts.status_of(Sale).label("status"),
            facts.quoted_tier(Sale).label("quoted_tier"),
            facts.paid_tier(Sale).label("paid_tier"),
            facts.under_quote(Sale).label("under_quote"),
            facts.window_of(Sale, utcnow()).label("window"),
            ledger.net_sql().label("net_cents"),
        )
        .join(Buyer, Buyer.id == Sale.buyer_id)
        .outerjoin(Offer, Offer.id == Sale.offer_id)
        .outerjoin(SellerAccount, SellerAccount.id == Offer.seller_account_id)
        .where(*asked)
    ).all()

    wanted = {
        axis: {value.lower() for value in getattr(flt, axis)}
        for axis in (
            "sold_to",
            "sold_by",
            "sale_status",
            "sold_quoted",
            "sold_price",
            "sold_window",
        )
    }
    counts: dict[str, dict[str, int]] = {axis: {} for axis in wanted}
    buyer_names: dict[str, str] = {}
    quoted_cents = paid_cents = 0
    for row in rows:
        seller = sellers.display_name(row.label, row.username, row.phone)
        # What each menu files the sale under. A seller is asked for by its name or its number.
        says = {
            "sold_to": {row.key},
            "sold_by": {seller} if seller else set(),
            "sale_status": {row.status, *(["unsigned_out"] if row.signed_out is False else [])},
            "sold_quoted": {row.quoted_tier},
            "sold_price": {row.paid_tier, *(["underquote"] if row.under_quote else [])},
            "sold_window": {row.window},
        }
        buyer_names[row.key] = row.display_name
        failed = [
            axis
            for axis, values in wanted.items()
            if values
            and not values & {value.lower() for value in says[axis]}
            and not (axis == "sold_by" and (row.phone or "").lower() in values)
        ]
        if not failed:
            quoted_cents += row.quoted_price_cents or 0
            # A refused sale stays in the list, and its money leaves the total (`saleMoney.ts`).
            paid_cents += 0 if row.rejected_at is not None else int(row.net_cents)
        for axis in wanted if not failed else failed if len(failed) == 1 else ():
            for value in says[axis]:
                counts[axis][value] = counts[axis].get(value, 0) + 1

    def by_size(axis: str, label) -> list[dict[str, Any]]:
        ordered = sorted(counts[axis].items(), key=lambda pair: (-pair[1], pair[0]))
        return [{"value": key, "label": label(key), "count": count} for key, count in ordered]

    return {
        "sold_to": by_size("sold_to", buyer_names.__getitem__),
        "sold_by": by_size("sold_by", str),
        **{
            axis: [
                {"value": key, "label": label, "count": counts[axis][key]}
                for key, label in labels.items()
                if counts[axis].get(key, 0) > 0
            ]
            for axis, labels in _SALE_LABEL.items()
        },
        "quoted_cents": quoted_cents,
        "paid_cents": paid_cents,
    }


def get_account(session: Session, phone: str) -> Account:
    account = session.scalar(
        select(Account).where(Account.phone == phone, Account.deleted_at.is_(None))
    )
    if account is None:
        raise NotFoundError(f"No account with the number {phone}.")
    return account


def stats(session: Session) -> dict[str, Any]:
    """Everything the dashboard and the table header need, in a handful of aggregates."""
    by_availability = dict(
        session.execute(
            select(Account.availability, func.count(Account.id))
            .where(Account.deleted_at.is_(None))
            .group_by(Account.availability)
        ).all()
    )
    by_country = dict(
        session.execute(
            select(Account.country_iso, func.count(Account.id))
            .where(Account.deleted_at.is_(None))
            .group_by(Account.country_iso)
            .order_by(func.count(Account.id).desc())
        ).all()
    )
    # *N with a 2FA gap*, under the Inventory mix on the dashboard. **Stock, not history**:
    # the count had no availability filter at all, so every sold number and every dead one
    # stayed in it for ever, and §240's wall sessions — which the flag then included — added
    # 23 per import to a figure the operator reads as sellable stock at risk. A gap only
    # means something where it can still be closed, and a wall session's cannot be (§240).
    twofa_gap = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None),
                Account.twofa_present.is_(True),
                Account.twofa_password_enc.is_(None),
                Account.twofa_wall.is_(False),
                Account.availability.notin_([Availability.SOLD, Availability.QUARANTINED]),
            )
        )
        or 0
    )
    # Cloud-password-wall sessions: saved at the wall, never signed in (§240), so unrecoverable.
    # Counted over all undeleted rows because that is the set the *never signed in* filter and
    # pill act on — a fact about the file, independent of how the dial went (they verify dead).
    twofa_wall = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None),
                Account.twofa_wall.is_(True),
            )
        )
        or 0
    )
    stale = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None),
                Account.availability.in_([Availability.SELLABLE, Availability.HELD]),
                or_(
                    Account.last_verified_at.is_(None),
                    Account.last_verified_at < _stale_before(),
                ),
            )
        )
        or 0
    )
    ambiguous = (
        session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None),
                Account.country_source == CountrySource.AMBIGUOUS,
            )
        )
        or 0
    )
    # Numbers, not files — the same count the sidebar badge and the Imports tab show.
    from .importing import open_quarantine_count

    open_quarantine = open_quarantine_count(session)
    # Liveness is a different axis from availability, and the table's quick filters used to
    # read `banned` out of the availability map — where it can never appear, so the count was
    # silently always zero. Both axes are now returned, and neither has to be guessed from
    # the other.
    by_liveness = dict(
        session.execute(
            select(Account.liveness, func.count(Account.id))
            .where(Account.deleted_at.is_(None))
            .group_by(Account.liveness)
        ).all()
    )
    # The fate of stock that did not sell — the operator's own verdict, a different axis
    # again. Only quarantined accounts carry one, so this is a breakdown *within* the
    # `quarantined` availability: the *Set aside* tab shows the rest (quarantined − these).
    by_disposition = dict(
        session.execute(
            select(Account.disposition, func.count(Account.id))
            .where(Account.deleted_at.is_(None), Account.disposition.is_not(None))
            .group_by(Account.disposition)
        ).all()
    )
    # What the operator actually came to find out. `sellable` is a stored state; `ready` is
    # today's answer, and the two differ whenever an exit is down or a buyer stops wanting a
    # country — on this desktop every sellable account reads `blocked`.
    from . import readiness as readiness_service

    ready = readiness_service.summarise(session).ready
    # Accounts whose last dial never reached Telegram. Counted over the whole inventory
    # rather than the page in view, because the header's *Fresh exit* acts on all of them:
    # a delivery whose unreachable accounts span three pages needed a click per page. Counted
    # over exactly the set the button acts on (`fresh_exit_can_reach`), or the two drift apart.
    unreachable = session.scalar(select(func.count(Account.id)).where(*fresh_exit_can_reach())) or 0
    # Can anything actually *sell* this stock? Readiness answers six questions about the
    # account and none about the app: with nothing connected, every sellable account still
    # reads `ready`, the rail badges it, and the run refuses at the last moment. The rule
    # lives in `seller_choices` and is read from there rather than restated here.
    from ..domain.states import SellerRole
    from .price_sync import seller_choices

    sellers_ready = sum(1 for _row, ok, _why in seller_choices(session, SellerRole.OFFERS) if ok)

    return {
        "total": sum(by_availability.values()),
        "by_availability": {str(k): v for k, v in by_availability.items()},
        "by_liveness": {str(k): v for k, v in by_liveness.items()},
        "by_disposition": {str(k): v for k, v in by_disposition.items()},
        "ready": ready,
        "by_country": {(k or "??"): v for k, v in by_country.items()},
        "twofa_gap": twofa_gap,
        "twofa_wall": twofa_wall,
        "stale": stale,
        "country_ambiguous": ambiguous,
        "unreachable": unreachable,
        "sellers_ready": sellers_ready,
        "open_quarantine": open_quarantine,
        "imports": session.scalar(select(func.count(ImportRun.id))) or 0,
    }


def set_availability(
    session: Session,
    account: Account,
    target: Availability,
    *,
    reason: str | None = None,
    disposition: AccountDisposition | None = None,
    actor: str = "operator",
    until: datetime | None = None,
    kind: str | None = None,
) -> Account:
    """The single place an account changes availability.

    ``until`` is the date a *Waiting* fate ends — a sessions reset Telegram will allow from
    then, a cloud-password reset that completes then. Stored only with that fate, cleared by
    every other change, and read by the hourly sweep that puts the account back (**D57**).

    ``sold`` is terminal and unreachable from here — settlement owns it (P3).

    ``disposition`` says *why* an account is being set aside — ``frozen`` · ``banned`` ·
    ``dead`` · ``deleted`` — and is stored only when ``target`` is ``quarantined``. Any
    other target clears it, so releasing a fated account back to ``sellable`` also forgets
    its fate: the same reversibility a hold has.
    """
    if account.availability is Availability.SOLD:
        raise ConflictError("A sold account is terminal and cannot change state.")
    if target is Availability.SOLD:
        raise ConflictError("Only a confirmed settlement may mark an account sold.")

    previous = account.availability
    previous_disposition = account.disposition
    if previous is target and previous_disposition == disposition:
        if disposition is AccountDisposition.WAITING and until is not None:
            _wait_until(session, account, until, kind=kind, reason=reason, actor=actor)
        return account

    account.availability = target
    account.held_reason = reason if target is Availability.HELD else None
    account.disposition = disposition if target is Availability.QUARANTINED else None
    waiting = target is Availability.QUARANTINED and disposition is AccountDisposition.WAITING
    # A *Waiting* row with no date is not a fate, it is a disappearance: `possession.sweep`
    # selects on `waiting_until IS NOT NULL`, so nothing would ever have released it. The
    # operator's own button sends no date (`BulkAction.until` defaults to null), which made
    # every hand-applied Waiting permanent — the opposite of the one fate that is meant to end.
    account.waiting_until = (until or utcnow() + HAND_WAIT) if waiting else None
    account.waiting_kind = kind if waiting else None
    account.updated_at = utcnow()

    kind = {
        Availability.HELD: AccountEventKind.HELD,
        Availability.SELLABLE: AccountEventKind.RELEASED,
        Availability.QUARANTINED: AccountEventKind.QUARANTINED,
    }.get(target, AccountEventKind.RESOLVED)

    detail: dict[str, object] = {}
    if reason:
        detail["reason"] = reason
    if disposition is not None:
        detail["disposition"] = disposition.value
    if account.waiting_until is not None:
        detail["until"] = account.waiting_until.isoformat()
    if account.waiting_kind:
        detail["kind"] = account.waiting_kind
    audit.account_event(
        session,
        account_id=account.id,
        kind=kind,
        from_state=previous.value,
        to_state=target.value,
        actor=actor,
        detail=detail or None,
    )
    # A fate reads better named for itself — `account.frozen`, not `account.quarantined` —
    # so the audit trail says which dead end a number reached.
    action = (
        f"account.{disposition.value}" if disposition is not None else f"account.{target.value}"
    )
    audit.record(
        session,
        action=action,
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        before={"availability": previous.value, "disposition": _disp(previous_disposition)},
        after={
            "availability": target.value,
            "disposition": _disp(account.disposition),
            "reason": reason,
        },
    )
    return account


def _wait_until(
    session: Session,
    account: Account,
    until: datetime,
    *,
    kind: str | None,
    reason: str | None,
    actor: str,
) -> None:
    """A number that is *Waiting* already is given another date: that is the date now.

    It was thrown away with the click that changes nothing (todo.md §53, 23). A password reset
    put off a second time kept the day that was past, and Telegram was asked again every hour.

    ``kind`` is what the wait is for, and each ends in its own way (`possession.sweep`). No kind
    keeps the one there is. Another kind leaves the wait as it is: a day's wait for the other
    devices put over a password reset would mean that the reset is never asked for again.
    """
    if kind is not None and account.waiting_kind not in (None, kind):
        return
    before = account.waiting_until
    if before == until and kind in (None, account.waiting_kind):
        return
    account.waiting_until = until
    account.waiting_kind = kind or account.waiting_kind
    account.updated_at = utcnow()
    audit.account_event(
        session,
        account_id=account.id,
        kind=AccountEventKind.QUARANTINED,
        from_state=account.availability.value,
        to_state=account.availability.value,
        actor=actor,
        detail={
            "disposition": AccountDisposition.WAITING.value,
            "until": until.isoformat(),
            **({"until_before": before.isoformat()} if before is not None else {}),
            **({"kind": account.waiting_kind} if account.waiting_kind else {}),
            **({"reason": reason} if reason else {}),
        },
    )


def _disp(value: AccountDisposition | None) -> str | None:
    return value.value if value is not None else None


def refuse_after_handover(
    session: Session,
    account: Account,
    *,
    buyer_name: str,
    event: BuyerEvent,
    signed_out: bool,
    when: datetime,
    actor: str = "buyer",
    offer_id: int | None = None,
) -> bool:
    """The buyer took this number and handed it back: set it aside as *frozen*, with a note
    saying so (**D62**). Returns whether anything changed.

    The one way an account leaves ``sold`` other than by hand, and it is the buyer's own
    message that opens it — :func:`set_availability` keeps refusing ``sold`` for every other
    caller, because a bulk action must never reach or leave the terminal state by accident.
    The fate is the one the operator's *Frozen or banned* button already files a spam-blocked
    number under, so the tab, the filter and the Status column need no new word.
    """
    if (
        account.availability is Availability.QUARANTINED
        and account.disposition is AccountDisposition.FROZEN
    ):
        return False
    previous, previous_disposition = account.availability, account.disposition
    note = refusal_note(buyer_name, event, signed_out=signed_out, when=when)
    account.availability = Availability.QUARANTINED
    account.disposition = AccountDisposition.FROZEN
    account.held_reason = None
    account.waiting_until = None
    account.waiting_kind = None
    account.notes = f"{account.notes.rstrip()}\n{note}" if account.notes else note
    account.updated_at = utcnow()
    audit.account_event(
        session,
        account_id=account.id,
        kind=AccountEventKind.QUARANTINED,
        from_state=previous.value,
        to_state=Availability.QUARANTINED.value,
        actor=actor,
        detail={
            "disposition": AccountDisposition.FROZEN.value,
            "reason": note,
            "offer_id": offer_id,
        },
    )
    audit.record(
        session,
        action="account.frozen",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        before={"availability": previous.value, "disposition": _disp(previous_disposition)},
        after={
            "availability": Availability.QUARANTINED.value,
            "disposition": AccountDisposition.FROZEN.value,
            "reason": note,
        },
    )
    return True


def refusal_note(buyer_name: str, event: BuyerEvent, *, signed_out: bool, when: datetime) -> str:
    """One dated line on the account: who refused it, whether our session was already gone,
    and the code the buyer handed back — the only thing it gives us about a number it took."""
    code = f" (🔓 {event.code})" if event.code else ""
    ours = (
        "Our session had already been signed out; the sale is void."
        if signed_out
        else "Our session is still ours — nothing was signed out; the sale is void."
    )
    return f"{when:%Y-%m-%d %H:%M}Z — {buyer_name} refused this number as spam after the hand-over{code}. {ours}"


def record_manual_sale_state(
    session: Session, account: Account, *, offer_id: int, actor: str = "operator"
) -> Account:
    """Mark an account sold because the operator sold it by hand.

    Deliberately separate from :func:`set_availability`, which refuses ``sold`` so that a
    bulk action can never reach the terminal state by accident. This is the one other
    door, and it is audited as its own action. It changes nothing about the credential:
    signing out stays with settlement.
    """
    if account.availability is Availability.SOLD:
        raise ConflictError("That account is already sold.")
    if account.availability is Availability.QUARANTINED:
        raise ConflictError("A quarantined account cannot be recorded as sold.")

    previous = account.availability
    account.availability = Availability.SOLD
    account.held_reason = None
    account.disposition = None
    # A hand sale reaches `sold` from a sellable/unverified/held row (a quarantined one is
    # refused above), so a *Waiting* fate's dates are already clear — cleared anyway so all
    # three doors to `sold` leave a terminal row that carries nothing reading as parked stock.
    account.waiting_until = None
    account.waiting_kind = None
    # Which hand-over ended this account. Settlement and reconciliation have both written it
    # for years and this door did not, so an account sold by hand pointed at nothing — which
    # is what `notifications` reads to tell a stale offer from the one that actually sold it,
    # and what the drawer follows to draw the sale.
    account.sold_offer_id = offer_id
    account.updated_at = utcnow()
    audit.account_event(
        session,
        account_id=account.id,
        kind=AccountEventKind.SOLD,
        from_state=previous.value,
        to_state=Availability.SOLD.value,
        actor=actor,
        detail={"offer_id": offer_id, "manual": True},
    )
    audit.record(
        session,
        action="account.sold_manually",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        before={"availability": previous.value},
        after={"availability": Availability.SOLD.value, "offer_id": offer_id},
    )
    return account


def mark_sold_on_the_books(
    session: Session,
    account: Account,
    *,
    offer_id: int,
    actor: str,
    detail: dict | None = None,
) -> Account:
    """Mark an account sold because the books say a buyer paid for it.

    The door the record pass has always used for a buyer's credit (`reconciliation._apply`),
    and since the review of the merge of 2026-11-18 (finding 2) also the one a refusal is
    undone through when the money comes after it (`refusals.overrule`) — one door, so a
    credit and a person's *Mark verified* leave the same row. Like
    :func:`record_manual_sale_state`, deliberately apart from :func:`set_availability`, which
    refuses ``sold``. It changes nothing about the credential.
    """
    previous = account.availability
    account.availability = Availability.SOLD
    account.liveness = Liveness.DEAD
    account.sold_offer_id = offer_id
    # Sold is terminal, so it must carry no leftover reason for having been *parked*: a
    # buyer can pay for a number that was sitting in `2FA Waiting` (a reset that completed,
    # or a hand sale off the tab), or one a refusal had filed *frozen*. Left set,
    # `waiting_kind`/`waiting_until`/`disposition` made a sold row read as parked stock and drew
    # a queued reset that then died "A sold account is not ours to touch" (the settlement and
    # manual-sale doors clear `disposition`/`held_reason` for the same reason).
    account.disposition = None
    account.held_reason = None
    account.waiting_until = None
    account.waiting_kind = None
    account.updated_at = utcnow()
    audit.account_event(
        session,
        account_id=account.id,
        kind=AccountEventKind.SOLD,
        from_state=previous.value,
        to_state=Availability.SOLD.value,
        actor=actor,
        detail=detail,
    )
    return account


#: Telegram's refusal → the fate it is filed under. The same two the operator sets by hand from
#: the sell-by-hand drawer, deliberately: a number nobody can sign into is *dead* whether it was
#: Telegram or the operator who found that out, and the Inventory page has one tab for it (**D69**).
REFUSAL_DISPOSITION: dict[QuarantineReason, AccountDisposition] = {
    QuarantineReason.DEAD_SESSION: AccountDisposition.DEAD,
    QuarantineReason.BANNED_ACCOUNT: AccountDisposition.BANNED,
}


#: The fates that are **about the session** rather than about the number's commercial history.
#: Telegram's own refusal writes one of these, so Telegram's own acceptance is what ends it: a
#: number that signs in again is not dead any more, and the row must stop saying it is. Every
#: other fate outranks a fresh sign-in — a *frozen* account is one a buyer refused (**D62**) and a
#: live session is not the buyer changing its mind, exactly as a *held* account stays held.
SESSION_FATES: frozenset[AccountDisposition] = frozenset(
    {AccountDisposition.DEAD, AccountDisposition.BANNED}
)


#: Availabilities a rejection must never touch. An offer in flight and a completed sale are
#: the ledger's facts; whatever Telegram says about the session afterwards, the record of
#: what we did with the number stays where the books can find it.
NEVER_REJECT: frozenset[Availability] = frozenset({Availability.OFFERED, Availability.SOLD})


def refuse_frozen(account: Account, act: str) -> None:
    """Refuse a Telegram act on an account filed **frozen**, before anything is queued (§258).

    Telegram refuses a frozen account the calls this app makes of one — the cloud-password
    reset, *sign the other devices out*, and every step of *Clear all data* that writes — with
    *"a method that is not available for frozen accounts"*. §224 taught the reset and the
    sign-out to file that verdict when they meet it; this stops offering the act at all once it
    is filed, where every door used to queue a task bound to fail and file the account again.

    The fate has two writers — Telegram's own freeze and a buyer's spam refusal (**D62**) — and
    this does not try to tell them apart: an account in either is out of the pool, and nothing
    here is worth doing to stock nobody will sell. The sentence names the way back instead.
    """
    if account.disposition is AccountDisposition.FROZEN:
        raise ConflictError(
            f"This account is filed as frozen, and Telegram refuses {act} on a frozen account — "
            "nothing was queued. If the freeze has lifted, put it back to sellable first.",
            code="account.frozen",
        )


def refuse_undialable(account: Account, *, needs_exit: bool = True) -> None:
    """Refuse to queue a dial for a row no Telegram client can be built for (§258).

    The same sentence ``verification.build_credential`` raises at dial time, said at the door
    instead — where it used to be learned three times over, one failed attempt at a time.

    **An account with no exit is one of them** (review T2): the dial would leave from this
    machine's own IP. ``needs_exit=False`` is for the doors that *give* an exit — *Fresh exit*,
    *Change proxy* — and verify through it afterwards.
    """
    if not account.dialable:
        raise ConflictError(
            f"{account.phone} has no API credentials in its sidecar; it cannot be dialled.",
            code="account.undialable",
        )
    if needs_exit and account.proxy_id is None:
        raise NoExitError.for_phone(account.phone)


#: Where the books are asked whether a buyer has the number (**D140**): set aside, and in stock
#: but not for sale. A number **for sale** is not asked about: a person released it, or a run put
#: it back after the buyer's answer, and a run dials it. Nor an *offered* one, which the sale in
#: progress dials, nor a *sold* one, which every door refuses for that alone.
_ASKED_OF_THE_BOOKS = (
    Availability.QUARANTINED,
    Availability.UNVERIFIED,
    Availability.HELD,
    Availability.LOCKED_2FA,
)


def who_has_it(account: Account, books: dict | None = None) -> str | None:
    """Which buyer has this number, in words, or ``None`` (**D140**).

    Asked of the books each time (``ledger.sold_before``), as the import's scan asks it. So a sale
    the buyer refused lets the number go with nothing to clear, and a number a person released by
    hand is that person's word.

    ``books`` is that answer when a page of rows has asked it once for all of them.
    """
    if account.availability not in _ASKED_OF_THE_BOOKS:
        return None
    if books is None:
        session = object_session(account)
        if session is None:
            # The books cannot be asked, and *not asked* must not read as *nobody has it*.
            raise RuntimeError("who_has_it needs an account its session still holds")
        from . import ledger

        books = ledger.sold_before(session, [account.phone])
    held = books.get(account.phone)
    if held is None:
        return None
    aside = account.availability is Availability.QUARANTINED
    return f"{account.phone} is {'set aside' if aside else 'with a buyer'}: {held.words}"


def refuse_a_buyers_number(account: Account, books: dict | None = None) -> None:
    """Refuse to dial a number that a buyer has (**D140**).

    The number is the buyer's, and a dial can end the buyer's own session. The import's scan
    asked this (``importing.held_back_by_a_sale``) and the doors a person presses did not: on
    2026-12-22 a real import held 117 numbers back, and all of them were dialled two hours later.

    ``verification.build_credential`` asks it for every dial of a stock account. The doors ask it
    too, so that a person is told at once instead of by a task.
    """
    who = who_has_it(account, books)
    if who is not None:
        raise BuyersNumberError(
            f"{who}. A dial can end the buyer's own session, so it is not dialled. If the buyer "
            "gave the number back, mark that sale refused or release the number first."
        )


def is_a_buyers():
    """:func:`who_has_it` as SQL, for a query that acts on every row it finds."""
    from .ledger import a_buyer_has

    return and_(Account.availability.in_(_ASKED_OF_THE_BOOKS), a_buyer_has(Account.phone))


def fresh_exit_can_reach() -> tuple:
    """The accounts *Fresh exit · N* counts and acts on — whose last dial never reached Telegram.

    The same set in both places, and without the three a fresh exit cannot help (§258): a sold
    account (terminal — the re-proxy refuses it by raising, three times, into a dead task), an
    offered one (its exit would move out from under the sale dialling it), and a row with no
    credentials (no exit changes what the sidecar never carried). ``dialable`` restated as SQL.

    Nor one whose miss was a wait Telegram named (review T3): its exit carried that answer, and
    :func:`refuse_dial` refuses the same account one at a time.

    Nor one a buyer has (**D140**), which it refuses too, unless it is *held*: that one can still
    owe its sign-out, and the sign-out needs an exit.
    """
    return (
        Account.deleted_at.is_(None),
        Account.verify_result == "unreachable",
        Account.flood_until.is_(None),
        Account.availability.notin_([Availability.SOLD, Availability.OFFERED]),
        Account.api_id.is_not(None),
        Account.api_id != 0,
        Account.api_hash_enc.is_not(None),
        or_(Account.availability == Availability.HELD, not_(is_a_buyers())),
    )


def refuse_dial(account: Account, *, new_exit: bool = False, books: dict | None = None) -> None:
    """The door every *Verify now*, *Try a fresh exit* and *Change proxy* goes through (§258).

    A sold account is terminal — the task has always refused it, by raising, three times, into a
    dead task — and a row with no credentials cannot be dialled at all. ``new_exit`` adds two more,
    because it writes a new exit onto the row: the offered account (a fresh exit written *before*
    the verify that follows takes the account's lease would move the exit out from under the run or
    hand sale dialling it), and the working one.

    **A working account keeps its exit.** An ALIVE account proved a sign-in through the exit it is
    on now, so that exit works and a new one fixes nothing — while pointing a live, established
    session at a cold new IP is exactly what made Telegram revoke sessions on 2026-10-20 (a bulk
    kookeey → NodeMaven move, same country throughout, answered AUTH_KEY_UNREGISTERED /
    SESSION_REVOKED). So *Change proxy* and *Try a fresh exit* refuse an alive account; only one
    whose exit is in doubt — unreachable, unknown, a revoked session that might recover — is
    re-exited. The operator chose this after that loss (2026-10-21: "block moving alive accounts").

    An account with **no** exit has nothing to keep (:func:`exit_in_doubt`), and these doors are
    its way out; every other door refuses to dial it (review T2).

    **A number a buyer has is not dialled**, on its own exit or a new one
    (:func:`refuse_a_buyers_number`, **D140**). A *held* one is given a new exit all the same: its
    sale can still owe the buyer a sign-out, which no dead exit carries. The verify that follows
    is refused where the dial is built.
    """
    if account.availability is Availability.SOLD:
        raise ConflictError(
            "That account is sold — there is nothing left to dial.", code="account.sold"
        )
    if not (new_exit and account.availability is Availability.HELD):
        refuse_a_buyers_number(account, books)
    if new_exit and account.availability is Availability.OFFERED:
        raise ConflictError(
            "That account is being offered to a buyer right now; its exit stays as it is until "
            "the offer ends.",
            code="account.offered",
        )
    if new_exit and account.flood_until is not None and account.proxy_id is not None:
        # Before the *working account* line below, because this is true of accounts that line
        # does not cover — one that has never proved a sign-in — and because the sentence is
        # the one the operator needs: it was Telegram, not the exit (review T3).
        waiting = account.flood_wait_left() > 0
        raise ConflictError(
            (
                f"Telegram asked this number to wait until {account.flood_until:%d %b %H:%M} UTC. "
                if waiting
                else "The last dial met a wait Telegram asked for, which is over now. "
            )
            + "That is not the exit's fault, so its exit is not changed — a new IP under a "
            "signed-in session is what makes Telegram revoke it. It is verified again on the "
            "exit it has" + (" once the wait is over." if waiting else "; use Verify now."),
            code="account.flood_wait",
        )
    if not new_exit and account.flood_wait_left() > 0:
        # *Verify now* inside the wait can only be answered with the wait again, or a longer
        # one. Refused here in words rather than queued to sit unclaimed (`worker.claim_one`).
        raise ConflictError(
            f"Telegram asked this number to wait until {account.flood_until:%d %b %H:%M} UTC, "
            "so nothing was queued. It is verified again on its own after that.",
            code="account.flood_wait",
        )
    if new_exit and account.liveness is Liveness.ALIVE and not exit_in_doubt(account):
        raise ConflictError(
            "That account is working on the exit it has, so its exit is not changed — moving a "
            "live session to a new exit can make Telegram revoke it. Change it only once the "
            "account stops being reachable.",
            code="account.alive",
        )
    refuse_undialable(account, needs_exit=not new_exit)


def new_exit_refusals(session: Session, accounts: list[Account]) -> dict[str, str]:
    """Why each of these takes no new exit, in the words :func:`refuse_dial` would use.

    Asked for a page of rows before *Try a fresh exit* and *Change proxy* are offered, so that
    neither is offered only to be refused. The books are read once for all of them. A number that
    is not in the answer is given an exit when one is asked for.
    """
    from . import ledger

    asked = [account.phone for account in accounts if account.availability in _ASKED_OF_THE_BOOKS]
    books = ledger.sold_before(session, asked) if asked else {}
    refused: dict[str, str] = {}
    for account in accounts:
        try:
            refuse_dial(account, new_exit=True, books=books)
        except AppError as error:
            refused[account.phone] = str(error)
    return refused


def exit_in_doubt(account: Account) -> bool:
    """Did the last dial fail to reach Telegram through the account's exit?

    Verification never demotes liveness on a network failure, so an account whose kookeey IP
    died is ``alive`` *and* ``unreachable`` — the state the *Fresh exit* button exists for.
    :func:`refuse_dial` used to test liveness alone and refuse it as "working on the exit it
    has", while ``POST /accounts/reproxy:unreachable`` queued the very same account.

    An account with no exit at all is in doubt by definition (review T2). One verified from this
    machine's own IP is *alive* and was refused an exit as "working on the exit it has" — the
    one it did not have.

    **A miss that was Telegram's wait is not the exit's** (review T3). Verification files it
    *unreachable* like any other miss, and it used to pass here as one — so *Fresh exit* and
    *Change proxy* were offered for a signed-in account whose exit had just carried Telegram's
    answer. ``flood_until`` stays on the row until Telegram answers again, which is what makes
    this true after the wait has run out as well as during it.
    """
    if account.proxy_id is None:
        return True
    return (account.verify_result or "") == "unreachable" and account.flood_until is None


def refuse_account(
    session: Session,
    account: Account,
    *,
    reason: QuarantineReason,
    result: str,
    detail: str = "",
    actor: str = "verifier",
) -> dict[str, object]:
    """Telegram will not accept this account, so it is **set aside** — with its own words on it.

    This is **D69**, and it reverses half of **D41**. That decision deleted the row: inventory
    means numbers that can be sold, and 31 of 50 accounts on the operator's laptop were revoked
    sessions every screen counted as stock. The counting problem was real and the fix went one
    step too far — a deleted row left the number visible only as a *filename*, so the app grew a
    second screen (*Refused*) that answered the same question as the **Dead** tab beside it, from
    a different table, in different words. The operator's reading of the two: *"Telegram answered
    dead: Telegram holds no authorisation — that means session dead. This two pages meaning same
    things."*

    So the row stays, as `quarantined` with `disposition = dead` (or `banned`) and Telegram's own
    sentence in `notes`, which is exactly what an operator setting a number aside by hand
    produces (**D42**) — one bucket, one vocabulary, one place to look. `quarantined` is outside
    every sellable count and every run's pre-flight, so nothing that D41 fixed comes back.

    **And the pair stays in the vault**, where the row points at it. Nothing is copied into
    `data/quarantine/` and nothing is removed: the files are the evidence, the row is the record
    of what Telegram said about them, and the drawer's *Session* tab can still read the session
    database — which is how an operator tells *the key was revoked* from *the file was never a
    session*.

    Never called for ``UNREACHABLE`` — that is a fact about the network, not the account (the
    caller guarantees it) — and never for an account with an offer or a sale against it
    (:data:`NEVER_REJECT`), whose ledger record outranks a later opinion of the session.
    """
    phone = account.phone
    if account.availability in NEVER_REJECT:
        raise ConflictError(
            f"{phone} is {account.availability.value}; a refusal would take the ledger's "
            "own record of the sale with it."
        )

    before = {
        "availability": account.availability.value,
        "liveness": account.liveness.value,
        "disposition": account.disposition.value if account.disposition else None,
    }
    #: Telegram's own sentence, kept as the note the operator reads on the row. Not `held_reason`:
    #: that is what *holding* means and this account is not held, it is set aside.
    note = f"Telegram answered {result}" + (f": {detail}" if detail else "")
    disposition = REFUSAL_DISPOSITION[reason]

    account.availability = Availability.QUARANTINED
    account.disposition = disposition
    # Telegram has answered, so nothing is waited for: the row went on naming the day a dead
    # number would become sellable (todo.md §53, 6).
    account.waiting_until = None
    account.waiting_kind = None
    # Appended, never assigned (§198): the line above it may be the import saying the session
    # was saved at the cloud-password wall (§240) — the *why* that this sentence lacks — or
    # the operator's own words. A re-dial that answers the same sentence adds nothing.
    #
    # **Anywhere in the note, not only at the end.** `endswith` only holds while this is the
    # last thing that wrote here, and it is not: a scrub, `outcomes.file_outcome` and
    # `refuse_after_handover` all append below it, after which every re-scan cycle added the
    # same sentence again and the note grew without bound.
    existing = (account.notes or "").rstrip()
    if not existing:
        account.notes = note
    elif note not in existing:
        account.notes = f"{existing}\n{note}"
    account.held_reason = None
    account.updated_at = utcnow()

    audit.account_event(
        session,
        account_id=account.id,
        kind=AccountEventKind.QUARANTINED,
        from_state=before["availability"],
        to_state=Availability.QUARANTINED.value,
        actor=actor,
        detail={"reason": note, "disposition": disposition.value, "refused_by": "telegram"},
    )
    audit.record(
        session,
        action="account.rejected",
        actor=actor,
        entity_type="account",
        entity_id=phone,
        before=before,
        after={
            "reason": reason.value,
            "result": result,
            "detail": detail,
            "availability": Availability.QUARANTINED.value,
            "disposition": disposition.value,
        },
        note="set aside where the operator's own fates are; the pair stays in the vault",
    )
    session.flush()
    return {"phone": phone, "reason": reason.value, "disposition": disposition.value, "note": note}


def record_verification(
    session: Session,
    account: Account,
    *,
    liveness: Liveness,
    availability: Availability,
    result: str,
    actor: str = "verifier",
) -> Account:
    """Reserved for P1's proved sign-in (B3). Kept here so there is one state door."""
    before = {"liveness": account.liveness.value, "availability": account.availability.value}
    account.liveness = liveness
    account.availability = availability
    account.verify_result = result
    account.last_verified_at = utcnow()
    audit.account_event(
        session,
        account_id=account.id,
        kind=AccountEventKind.VERIFIED,
        from_state=before["availability"],
        to_state=availability.value,
        actor=actor,
        detail={"result": result},
    )
    return account
