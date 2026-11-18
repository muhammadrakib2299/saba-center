"""Reading and moving inventory state.

The database is the state authority; the filesystem holds the files (B20). Every state
change goes through here, so there is exactly one place that knows how an account moves.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from ..config import MAX_PAGE_SIZE
from ..domain.buyer_messages import BuyerEvent
from ..domain.errors import ConflictError, NoExitError, NotFoundError
from ..domain.states import (
    AccountDisposition,
    AccountEventKind,
    Availability,
    CountrySource,
    Liveness,
    QuarantineReason,
)
from ..infra.db import utcnow
from ..infra.models import Account, ImportRun, Sale
from . import app_settings, audit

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

#: When a number left, for the Sold tab to order itself by.
#:
#: The sale lives on another table and is joined *after* the accounts are chosen and paged, so
#: ordering by it has to happen inside the accounts query or not at all — a browser sort would
#: only reorder the fifty rows the server already picked, which is the wrong fifty. A
#: correlated ``max(sold_at)`` names the same row the screen draws: ``_sales_for`` takes the
#: newest sale per number too, so a re-sold number sorts by the date printed in its cell rather
#: than by an older one hidden behind it.
#:
#: An account that never sold has no date. NULL sorts smallest in SQLite, so ``-sold_at`` puts
#: the unsold last rather than first — which matters on the tabs that are not Sold, where this
#: key is reachable by hand through ``?sort=``.
_SOLD_AT = (
    select(func.max(Sale.sold_at))
    .where(Sale.account_phone == Account.phone)
    .correlate(Account)
    .scalar_subquery()
)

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
    "sold_at": _SOLD_AT,
}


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
    """``True`` gathers the cloud-password problem and its waiting room into one set.

    The only filter here that is an **or**: ``locked_2fa`` is an availability and ``waiting`` a
    disposition, so no combination of the two fields above can express it — they are ``and``ed,
    and a ``locked_2fa`` account carries no disposition at all, so asking for both returns
    nothing.

    They are two halves of one mechanism (**D59**). *2FA* is the problem — Telegram wants a
    cloud password nobody here holds, and the account cannot be sold. *Waiting* is the way out
    — ``account.resetPassword`` is running its seven days. Two tabs made the operator read one
    worklist in two places and learn which half a number was in; one tab is the worklist.

    It takes every *Waiting* row, not only ``twofa_reset``: a sessions reset (**D57**) and a
    date the operator typed both wait here too, and splitting the fate by ``waiting_kind``
    would leave those rows with no tab at all."""
    country: Sequence[str] = ()
    q: str | None = None
    stale: bool | None = None
    has_2fa: bool | None = None
    twofa_wall: bool | None = None
    """``True`` narrows to the **cloud-password-wall** sessions — the registrator saved them at
    the wall and never signed in (§240), so Telegram refuses them (dead) and no reset can be
    asked for. They are unrecoverable, and they land in **Dead** mixed with genuinely-revoked
    numbers; this is how the operator tells the two apart and isolates the walls."""
    import_id: int | None = None
    country_ambiguous: bool | None = None
    ready: bool | None = None
    """Can it be sold *right now* — not merely `sellable`.

    Readiness is computed, never stored: it depends on today's prices, the exit's health and
    whether a buyer still wants the country. So this cannot be a `WHERE` clause, and
    :func:`list_accounts` evaluates it over the filtered set before paging. Kept out of
    :func:`_apply` for exactly that reason."""


def _stale_before():
    return utcnow() - timedelta(days=int(app_settings.value("verification_stale_days")))


def _apply(stmt: Select, flt: AccountFilter) -> Select:
    stmt = stmt.where(Account.deleted_at.is_(None))
    if flt.availability:
        stmt = stmt.where(Account.availability.in_(list(flt.availability)))
    if flt.liveness:
        stmt = stmt.where(Account.liveness.in_(list(flt.liveness)))
    if flt.disposition:
        stmt = stmt.where(Account.disposition.in_(list(flt.disposition)))
    if flt.undispositioned:
        stmt = stmt.where(Account.disposition.is_(None))
    if flt.twofa_waiting:
        stmt = stmt.where(
            or_(
                Account.availability == Availability.LOCKED_2FA,
                Account.disposition == AccountDisposition.WAITING,
            )
        )
    if flt.country:
        stmt = stmt.where(Account.country_iso.in_([c.lower() for c in flt.country]))
    if flt.import_id is not None:
        stmt = stmt.where(Account.import_id == flt.import_id)
    if flt.has_2fa is not None:
        stmt = stmt.where(Account.twofa_present.is_(flt.has_2fa))
    if flt.twofa_wall is not None:
        stmt = stmt.where(Account.twofa_wall.is_(flt.twofa_wall))
    if flt.country_ambiguous:
        stmt = stmt.where(Account.country_source == CountrySource.AMBIGUOUS)
    if flt.stale is True:
        stmt = stmt.where(
            or_(Account.last_verified_at.is_(None), Account.last_verified_at < _stale_before())
        )
    elif flt.stale is False:
        stmt = stmt.where(Account.last_verified_at >= _stale_before())
    if flt.q:
        raw = flt.q.strip()
        needle = f"%{raw}%"
        digits = "".join(ch for ch in raw if ch.isdigit())
        conditions = [
            Account.phone.like(needle),
            Account.username.like(needle),
            Account.first_name.ilike(needle),
            Account.last_name.ilike(needle),
        ]
        if digits and digits != raw:
            conditions.append(Account.phone.like(f"%{digits}%"))
        stmt = stmt.where(or_(*conditions))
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
    column = SORTABLE.get(sort.lstrip("-"), Account.imported_at)
    order = column.desc() if descending else column.asc()
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))

    if flt.ready is not None:
        # Readiness is a computation over today's prices, exits and buyer demand, so it
        # cannot be paged in SQL. Evaluate the whole filtered set — one price index and one
        # capacity pass for all of it, the same batch call the list endpoint already makes —
        # then page the survivors. Inventory is hundreds of rows, not millions; when that
        # stops being true this wants a materialised readiness column, not a bigger query.
        from . import readiness as readiness_service

        matched = list(
            session.scalars(_apply(select(Account), flt).order_by(order, Account.id.desc()))
        )
        verdicts = readiness_service.evaluate(session, matched)
        kept = [row for row in matched if verdicts[row.id][0] is flt.ready]
        start = (page - 1) * page_size
        return kept[start : start + page_size], len(kept)

    total = session.scalar(_apply(select(func.count(Account.id)), flt)) or 0
    stmt = (
        _apply(select(Account), flt)
        .order_by(order, Account.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(session.scalars(stmt)), total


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


def fresh_exit_can_reach() -> tuple:
    """The accounts *Fresh exit · N* counts and acts on — whose last dial never reached Telegram.

    The same set in both places, and without the three a fresh exit cannot help (§258): a sold
    account (terminal — the re-proxy refuses it by raising, three times, into a dead task), an
    offered one (its exit would move out from under the sale dialling it), and a row with no
    credentials (no exit changes what the sidecar never carried). ``dialable`` restated as SQL.

    Nor one whose miss was a wait Telegram named (review T3): its exit carried that answer, and
    :func:`refuse_dial` refuses the same account one at a time.
    """
    return (
        Account.deleted_at.is_(None),
        Account.verify_result == "unreachable",
        Account.flood_until.is_(None),
        Account.availability.notin_([Availability.SOLD, Availability.OFFERED]),
        Account.api_id.is_not(None),
        Account.api_id != 0,
        Account.api_hash_enc.is_not(None),
    )


def refuse_dial(account: Account, *, new_exit: bool = False) -> None:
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
    """
    if account.availability is Availability.SOLD:
        raise ConflictError(
            "That account is sold — there is nothing left to dial.", code="account.sold"
        )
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
