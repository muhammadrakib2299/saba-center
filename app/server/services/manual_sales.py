"""Selling one account by hand.

Sometimes the operator sells outside the run: a buyer's mini app, a bot whose dialogue has
not been captured yet, a single number that deserves a look. The app still has three jobs
on that path:

1. **Hand over what the buyer needs** — the number, and the login code Telegram sends to
   the account while the buyer signs in (``verification.read_login_code``).
2. **Keep the books** — the sale is a row in integer cents with the buyer named, exactly
   like an automated one (**B12**, **B17**). An account sold by hand and not recorded is
   spent stock that looks sellable.
3. **Walk through the same door** — if the buyer needs the account signed out to pay
   (**B7b**), the sign-out runs through settlement with a confirmation token, an archive
   and the single ``log_out`` call site. There is no second, quieter way to destroy a
   credential just because a human is at the keyboard.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError
from ..domain.phones import country_name, mask
from ..domain.states import (
    TERMINAL_OFFER_STATES,
    AccountDisposition,
    AccountEventKind,
    Availability,
    OfferStage,
    OfferState,
    RunState,
    TaskState,
    Verdict,
)
from ..infra.db import utcnow
from ..infra.models import (
    Account,
    AccountEvent,
    AuditEvent,
    Buyer,
    BuyerCountryPrice,
    Offer,
    Sale,
    SellRun,
    Task,
    Transcript,
)
from . import audit, inventory, ledger, login_codes, possession, safety, settlement
from .buyers import get_buyer

#: What to tell the operator to do, per buyer, in the buyer's own words.
ENTRY_HINTS: dict[str, str] = {
    "tglion": "Open @TGLionAPI_bot, press “Sell Account”, then send the number.",
    "tg_get2": "Open @tg_get2_bot and simply send the number — there is no command.",
    "newone": "Open @Virtual_Nuumberr_bot → Open App → “＋ Sell account”, then enter the number.",
}


def entry_hint(buyer) -> str:
    """How a number is handed to this buyer: in words of its own, or read off its script."""
    if buyer.key in ENTRY_HINTS:
        return ENTRY_HINTS[buyer.key]
    first = next((s.get("text") for s in buyer.dialogue or [] if s.get("step") == "send"), None)
    if first:
        return f"Open {buyer.bot_handle}, send {first}, then the number."
    return f"Open {buyer.bot_handle} and submit the number."


#: What a hand-sale may start from. **`OFFERED` is not on this list**, and its absence is the
#: point: an `offered` account is one an automated run is already talking to a buyer about, so
#: selling it by hand books two sales for one number and signs out a session the run still
#: believes it owns. §69 found exactly that and fixed it in the *drawer* — `canSellByHand`
#: excludes `offered` — while the service went on accepting it, so the guard lived in the one
#: layer that cannot enforce it. A reservation of our own (below) re-enters through
#: :func:`open_reservation`, never through this set.
SELLABLE_BY_HAND = frozenset(
    {
        Availability.SELLABLE,
        Availability.UNVERIFIED,
        Availability.HELD,
        Availability.LOCKED_2FA,
    }
)


#: What verification writes as its result when Telegram says the session no longer exists.
_SESSION_GONE = frozenset({"dead", "banned"})


def open_reservation(session: Session, account) -> Offer | None:
    """The hand-sale already in progress for this account, if there is one.

    A reservation is just an `Offer` with `source="manual"` that has not reached a verdict yet.
    Finding one is what makes :func:`start` idempotent — a reload, a second tab and a double
    click all resume *the same* sale rather than opening a second one.
    """
    return session.scalar(
        select(Offer)
        .where(
            Offer.account_phone == account.phone,
            Offer.source == "manual",
            Offer.verdict.is_(None),
            Offer.state.notin_(list(TERMINAL_OFFER_STATES)),
        )
        .order_by(Offer.id.desc())
    )


#: What the reader writes on the trail when it found a code (``verification.read_login_code``).
#: That a code was read, never what it was.
CODE_READ = "account.login_code_read"


def code_was_read(session: Session, offer: Offer) -> bool:
    """Has a login code been read for this number since this hand-sale began?

    The one thing the app can see that says the buyer may be signed in. The stage cannot: it
    moves to *the buyer asked* on the drawer's button and on the watch of the buyer's chat,
    and a code read from the row's own action or from TG Lab moves nothing. Asking is not
    signing in either. A code is what the buyer signs in with, and the reader writes one line
    for each it finds.

    Counted from the reservation, because a code read before it — an earlier sale that came
    to nothing, an account opened in TG Lab — is not this buyer's. Nor is one read after the
    sale was closed.
    """
    read = select(AuditEvent.id).where(
        AuditEvent.action == CODE_READ,
        AuditEvent.entity_id == offer.account_phone,
        AuditEvent.at >= offer.queued_at,
    )
    if offer.settled_at is not None:
        read = read.where(AuditEvent.at <= offer.settled_at)
    return session.scalar(read.limit(1)) is not None


#: The drawer's *it will not be sold* (**D42**): the buyer's answer or Telegram's, written down by
#: a person. Its other three, *Waiting*, *Duplicate* and *Set aside*, say nothing about the buyer.
IT_WILL_NOT_BE_SOLD = frozenset(
    {
        AccountDisposition.FROZEN,
        AccountDisposition.BANNED,
        AccountDisposition.DEAD,
        AccountDisposition.DELETED,
    }
)

#: On a hand-sale that was closed, unrecorded, after a login code had been read for it.
CLOSED_AFTER_THE_CODE = "manual_sale.closed_after_code"

#: The refusal's code, when a number one buyer may have is being sold by hand to another.
WITH_ANOTHER_BUYER = "account.with_another_buyer"


def with_another_buyer(
    session: Session, account, buyer, *, reservation: Offer | None = None
) -> str | None:
    """Who else has this number, as a sentence — or ``None`` when it is free to sell to ``buyer``.

    A number is *held* by a person's decision, and also when a buyer may have it: the login
    code went and nothing settled the sale (**D98**). *Sell by hand* is how such a sale is
    finished, and it is finished with the buyer that has the number. This door used to take
    a held number for any buyer, and the already-sold check is per buyer, so a number one
    buyer was signed in to could be recorded as sold to a second (review **S5**).

    Asked of what the account was **before** this hand-sale reserved it, so a reservation
    opened for the right buyer and then recorded for another is refused too. A number a
    person released is ``sellable``: their word that the first buyer does not have it.

    One that is not checked yet, or behind a password, can be sold by hand too, and it is no
    more that buyer's to lose there than in *held*. It is asked about until a person has
    answered (2026-12-26).
    """
    was = (
        account.availability
        if reservation is None
        else _availability_before_reservation(session, account)
    )
    if was not in (Availability.HELD, Availability.UNVERIFIED, Availability.LOCKED_2FA):
        return None
    standing = possession.standing_offer(session, account.phone, besides=reservation)
    if standing is None or standing.buyer_id == buyer.id:
        return None
    if was is not Availability.HELD and standing.id <= possession.answered_up_to(
        session, account.phone
    ):
        return None
    holder = session.get(Buyer, standing.buyer_id) if standing.buyer_id else None
    name = holder.display_name if holder is not None else "another buyer"
    return (
        f"{account.phone} is with {name} ({possession.how_it_stands(standing)}). Finish that "
        f"sale with {name}, or release the number first."
    )


def open_reservations_for(session: Session, accounts) -> dict[str, int]:
    """``{phone: offer_id}`` for every hand-sale open across these accounts, in one query.

    The inventory row needs this. A reserved account is `offered`, and the row refuses to open
    *Sell by hand* on `offered` — correctly, since that is usually a run talking to a buyer. But
    a reservation of our own is the operator's own sale, and without this the drawer they closed
    by closing the tab could not be reopened at all: the row was disabled until the reaper ran.
    """
    phones = [account.phone for account in accounts]
    if not phones:
        return {}
    rows = session.execute(
        select(Offer.account_phone, Offer.id)
        .where(
            Offer.account_phone.in_(phones),
            Offer.source == "manual",
            Offer.verdict.is_(None),
            Offer.state.notin_(list(TERMINAL_OFFER_STATES)),
        )
        .order_by(Offer.id)
    ).all()
    return dict(rows)  # type: ignore[arg-type]


def _selling_account_id(session: Session) -> int | None:
    """Whose Telegram this hand-over goes through.

    A hand sale is made in the operator's own Telegram — the same account `hand_sale_watch`
    reads the buyer's reply on — and the offer never said so. `/sales` follows the connected
    account, and both of its conditions (`earned_here`, `earned_by`) deliberately exclude a
    sale that names none, so a number sold by hand was reachable from no option the page
    offers: the operator sold `+584244951134`, went to look for it, and it was nowhere.

    ``None`` when the app holds no Telegram, which is the honest answer rather than a guess —
    the sale is still recorded, and it reads *not traceable to an account* until something
    with evidence fills it in.
    """
    from .sellers import connected_account

    row = connected_account(session)
    return row.id if row is not None else None


def _availability_before_reservation(session: Session, account) -> Availability:
    """What the account was before it was reserved, read from its own history.

    The reservation writes an `offered` account event with `from_state`; cancelling reads it
    back. Storing it a second time on the offer would be a second source of truth for a fact the
    timeline already holds.
    """
    event = session.scalar(
        select(AccountEvent)
        .where(
            AccountEvent.account_id == account.id,
            AccountEvent.kind == AccountEventKind.OFFERED,
        )
        .order_by(AccountEvent.id.desc())
    )
    if event is not None and event.from_state:
        try:
            return Availability(event.from_state)
        except ValueError:
            pass
    return Availability.SELLABLE


def start(session: Session, phone: str, buyer_key: str, *, actor: str = "operator") -> dict:
    """Reserve an account for a hand-sale, and say where the sale has got to.

    Idempotent: an account already reserved returns its existing reservation, so two tabs show
    one sale instead of racing. The account leaves `sellable` for `offered` — which is what
    `offered` means — so a run's pre-flight will not pick it up mid-sale, and neither will a
    second hand-sale.
    """
    account = inventory.get_account(session, phone)
    existing = open_reservation(session, account)
    if existing is not None:
        return _reservation_state(session, account, existing)

    if account.availability not in SELLABLE_BY_HAND:
        raise ConflictError(
            f"An account that is {account.availability} cannot be sold by hand."
            if account.availability is not Availability.OFFERED
            else "That account is already being offered to a buyer."
        )

    buyer = get_buyer(session, buyer_key)
    if (who := with_another_buyer(session, account, buyer)) is not None:
        raise ConflictError(who, code=WITH_ANOTHER_BUYER)
    previous = account.availability
    offer = Offer(
        account_id=account.id,
        account_phone=account.phone,
        buyer_id=buyer.id,
        seller_account_id=_selling_account_id(session),
        state=OfferState.PRECHECK,
        stage=OfferStage.SUBMITTING_NUMBER,
        stage_at=utcnow(),
        dry_run=False,
        source="manual",
        sign_out_required=bool(buyer.requires_sign_out),
        queued_at=utcnow(),
    )
    session.add(offer)
    session.flush()

    account.availability = Availability.OFFERED
    account.held_reason = f"hand-sale to {buyer.display_name} in progress"
    account.updated_at = utcnow()
    audit.account_event(
        session,
        account_id=account.id,
        kind=AccountEventKind.OFFERED,
        from_state=previous.value,
        to_state=Availability.OFFERED.value,
        actor=actor,
        detail={"buyer": buyer.key, "offer_id": offer.id, "manual": True},
    )
    audit.record(
        session,
        action="sale.started_manually",
        actor=actor,
        entity_type="offer",
        entity_id=offer.id,
        after={"phone": account.phone, "buyer": buyer.key, "from": previous.value},
    )
    _queue_possession(session, account, buyer, offer)

    return _reservation_state(session, account, offer)


def _possession_key(offer_id: int) -> str:
    return f"possession:offer:{offer_id}"


def _queue_possession(session: Session, account, buyer, offer: Offer) -> Task | None:
    """Sign the other devices out before the operator copies the number (**D57**).

    Queued with the reservation, so by the time the drawer has drawn step 1 the task is
    usually done. Only when the policy is on, only for a buyer that requires sole possession,
    only when the last check saw another device, and only when Telegram will allow it — a
    session under a day old gets the date instead, and the drawer says so.
    """
    if not possession.policy_on() or not buyer.requires_sign_out:
        return None
    if not (account.other_sessions or 0) or possession.endable_at(account) is not None:
        return None
    from ..worker import enqueue

    return enqueue(
        session,
        "end_other_sessions",
        {"phone": account.phone, "reason": f"hand-sale to {buyer.display_name}"},
        idempotency_key=_possession_key(offer.id),
        account_id=account.id,
    )


def end_other_sessions_now(session: Session, phone: str, *, actor: str) -> Task:
    """The drawer's own button, and the row action: one task, this account, now."""
    from ..worker import enqueue

    account = inventory.get_account(session, phone)
    if account.availability is Availability.SOLD:
        raise ConflictError("A sold account is not ours to touch.")
    # **Before, never after** (D57). A number a buyer has — a sale a login code has been read
    # for, or one held with an offer that is not closed — carries the buyer's own sign-in among
    # its other devices. Said here in words, with who has it, rather than queued (review S3).
    possession.refuse_with_a_buyer(session, account)
    # Said at the door rather than learned from a dead task (§258): Telegram refuses the call on
    # a frozen account, and nothing can dial a row with no credentials.
    inventory.refuse_frozen(account, "signing the other devices out")
    inventory.refuse_undialable(account)
    reservation = open_reservation(session, account)
    key = _possession_key(reservation.id) if reservation is not None else None
    audit.record(
        session,
        action="account.sessions_end_requested",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        after={"other_sessions": account.other_sessions},
    )
    return enqueue(
        session,
        "end_other_sessions",
        {"phone": account.phone, "reason": "asked for from the drawer"},
        idempotency_key=key,
        account_id=account.id,
    )


def note_handed_over(session: Session, phone: str, *, actor: str = "operator") -> dict:
    """The number has gone to the buyer — start watching that chat for the code request.

    The watch used to begin when the *drawer opened*, which is the wrong moment twice over. An
    operator can open a sale, read the checks and leave it sitting; meanwhile a poll runs every
    eight seconds against a buyer who has been sent nothing, spending flood-limit budget on a
    conversation that has not started. And the half-hour it watches for is counted from then,
    so a number copied twenty-five minutes later gets five minutes of watching.

    Copying the number is the operator's own act, observed by the app because they clicked the
    button — so recording it breaks no rule (**D44** forbids inferring what the *buyer* did, not
    noticing what the operator did). `stage_at` carries the moment; the stage itself stays
    `submitting_number`, which is exactly where the sale is.

    Idempotent: a second click, a reload, two tabs — all join the one watch.
    """
    account = inventory.get_account(session, phone)
    offer = open_reservation(session, account)
    if offer is None:
        raise ConflictError("There is no open hand-sale for that account.")
    if offer.stage is not OfferStage.SUBMITTING_NUMBER:
        # Already further along — the buyer has asked, or the code has been read. Nothing to
        # start, and nothing to reset.
        return _reservation_state(session, account, offer)

    # Only a watch that is still going. The first task of a chain finishes within seconds
    # and keeps its key on a `done` row for ever — the follow-up passes are queued unkeyed —
    # so without the state filter a second *I copied the number* after the chain had ended
    # ("watched long enough", three dead passes) bumped `stage_at` and started nothing, and
    # the drawer spun on "Watching the buyer's chat" with nobody watching.
    already = session.scalar(
        select(Task).where(
            Task.kind == "watch_hand_sale",
            Task.idempotency_key == f"watch:{offer.id}",
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    )
    offer.stage_at = utcnow()
    audit.record(
        session,
        action="manual_sale.number_handed_over",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        after={"offer_id": offer.id},
    )
    if already is None:
        # No `account_id`: see the handler for why that would block the login-code read.
        from ..worker import enqueue

        enqueue(
            session,
            "watch_hand_sale",
            {"phone": account.phone},
            idempotency_key=f"watch:{offer.id}",
        )
    return _reservation_state(session, account, offer)


def state(session: Session, phone: str) -> dict | None:
    """Where this account's open hand sale has got to, or ``None`` when there is not one.

    A **read**. `start` returns the same shape and is idempotent, so the drawer could have
    polled that instead — but polling a POST that reserves an account is how a page refresh
    quietly takes a number out of `sellable`. This is the door for watching.
    """
    account = inventory.get_account(session, phone)
    offer = open_reservation(session, account)
    if offer is None:
        return None
    return _reservation_state(session, account, offer)


def cancel(session: Session, phone: str, *, actor: str = "operator") -> dict:
    """Close a hand-sale that was not recorded.

    Before the buyer has anything to sign in with, the account goes back where it was:
    nothing was promised. **Once a login code has been read for the sale, it does not.** The
    buyer may be on the account, and a number back in stock is one the next run hands to
    somebody else. It is held, and its offer waits for a person, exactly as a run's is when
    the code went and nothing settled the sale (**D98**; :func:`code_was_read` is the
    evidence). The drawer closes by itself on Escape and on a click outside it, and the
    reaper closes one left open for an hour, so this is not a rare path.

    A number the person has put somewhere else meanwhile stays there. If that was not a verdict
    on it, its offer still waits for a person (2026-12-26): *Waiting*, *Duplicate* or *Set
    aside* closed the offer, and the next move put the number on sale with nobody asked.

    Returns ``{"cancelled", "availability", "detail"}``; ``detail`` is the sentence for the
    drawer to show when a code had been read and nobody has answered for the buyer.
    """
    account = inventory.get_account(session, phone)
    offer = open_reservation(session, account)
    if offer is None:
        return {"cancelled": False, "availability": account.availability.value, "detail": None}

    # Three of these are here for a drawer that was lost and not closed, whose number something
    # else has moved since: the pass that ended its wait has held it, an import over it has made
    # it *not checked yet*, a check has stopped at its password. None of that is an answer.
    no_answer = account.availability is Availability.OFFERED or (
        account.availability not in (Availability.SELLABLE, Availability.SOLD)
        and account.disposition not in IT_WILL_NOT_BE_SOLD
    )
    if no_answer and code_was_read(session, offer):
        return _hold_after_the_code(session, account, offer, actor=actor)

    offer.state = OfferState.ABORTED
    offer.stage = OfferStage.DONE
    offer.stage_at = utcnow()
    offer.error_detail = "the operator closed the hand-sale without recording one"
    offer.settled_at = utcnow()

    # Only give the account back if it is still where the reservation put it. The drawer can
    # also end with the operator marking the account frozen or banned — and then closing it,
    # which lands here. Restoring `sellable` on top of that would silently undo the fate they
    # had just recorded, which is the opposite of releasing a reservation.
    restored = account.availability
    if account.availability is Availability.OFFERED:
        restored = _availability_before_reservation(session, account)
        account.availability = restored
        account.held_reason = (
            _why_it_was_held(session, account, offer) if restored is Availability.HELD else None
        )
        account.updated_at = utcnow()
        audit.account_event(
            session,
            account_id=account.id,
            kind=AccountEventKind.RELEASED,
            from_state=Availability.OFFERED.value,
            to_state=restored.value,
            actor=actor,
            detail={"offer_id": offer.id, "manual": True},
        )
    dropped = _abandon_code_reads(session, account)
    if (account.verify_result or "") in _SESSION_GONE and restored is not Availability.SOLD:
        # Telegram said the session was gone while the sale was open, and verification left
        # the number with its offer (review I2). The offer is over and there was no sale, so
        # the verdict is owed: asked again now, by the door that files it, rather than found
        # by the next run. Once an hour at most, like every other *verify after a refusal*.
        from ..worker import enqueue

        enqueue(
            session,
            "verify_account",
            {"phone": account.phone},
            idempotency_key=f"verify:{account.phone}:{utcnow():%Y%m%d%H}",
            account_id=account.id,
        )
    audit.record(
        session,
        action="sale.cancelled_manually",
        actor=actor,
        entity_type="offer",
        entity_id=offer.id,
        after={"phone": account.phone, "restored": restored.value, "code_reads_dropped": dropped},
    )
    return {"cancelled": True, "availability": restored.value, "detail": None}


def _why_it_was_held(session: Session, account, reservation: Offer) -> str | None:
    """What a held number's row said before this hand-sale wrote its own line over it.

    A reservation replaces ``held_reason`` with *hand-sale to … in progress*, and closing it
    used to leave nothing there. A number held because a buyer may have it went back to
    *held* with no word about why. The offer that is still open carries the sentence. A
    number a person was merely keeping has no such offer, and gets nothing invented for it.
    """
    standing = possession.open_offer(session, account.phone, besides=reservation)
    if standing is None:
        return None
    return standing.error_detail or f"offer #{standing.id} is not closed"


def _name_of_the_buyer(session: Session, offer: Offer) -> str:
    buyer = session.get(Buyer, offer.buyer_id) if offer.buyer_id else None
    return buyer.display_name if buyer is not None else "the buyer"


def _closed_after_the_code(name: str) -> str:
    """What such a hand-sale says of itself, to the person it waits for."""
    return (
        f"a login code was read for {name} in a hand-sale that was closed without a record; "
        "check the buyer's chat, then record the sale or release the number"
    )


def _hold_after_the_code(session: Session, account, offer: Offer, *, actor: str) -> dict:
    """The drawer closed after a login code was read: the number waits for a person.

    Nothing is signed out and nothing is sold. The number only stops being offered. It leaves
    ``held`` the way a run's does: by the buyer's later credit, by *Sell by hand* with the
    same buyer, or by a person releasing it.

    A number the person has put somewhere else meanwhile stays there. Only its offer stays open,
    and the drawer says what that means.
    """
    name = _name_of_the_buyer(session, offer)
    sentence = _closed_after_the_code(name)
    offer.state = OfferState.NEEDS_ATTENTION
    offer.stage_at = utcnow()
    offer.error_code = CLOSED_AFTER_THE_CODE
    offer.error_detail = sentence
    held = account.availability is Availability.OFFERED
    if held:
        account.availability = Availability.HELD
        account.held_reason = sentence
        account.updated_at = utcnow()
        audit.account_event(
            session,
            account_id=account.id,
            kind=AccountEventKind.HELD,
            from_state=Availability.OFFERED.value,
            to_state=Availability.HELD.value,
            actor=actor,
            detail={"offer_id": offer.id, "manual": True, "login_code_read": True},
        )
    dropped = _abandon_code_reads(session, account)
    audit.record(
        session,
        action="sale.closed_after_code",
        actor=actor,
        entity_type="offer",
        entity_id=offer.id,
        after={"phone": account.phone, "held": held, "code_reads_dropped": dropped},
    )
    said = (
        sentence[0].upper() + sentence[1:]
        if held
        else f"A login code was read for {name} in this sale, so the number goes back on sale "
        f"only after you say that {name} does not have it"
    )
    return {"cancelled": True, "availability": account.availability.value, "detail": f"{said}."}


def ended_after_its_code(session: Session, phone: str) -> Offer | None:
    """The newest hand-sale that ended with no sale recorded, after its login code was read, and
    that no person has answered for since.

    Its buyer has had something to sign in with. What ended it was a word about the account and
    not about the buyer, and it holds only while the number is what that word says
    (``possession.standing_offer``).

    Not simply the number's newest offer: the history sync writes one for every number that
    another buyer's chat mentions.
    """
    ended = session.scalars(
        select(Offer)
        .where(
            Offer.account_phone == phone,
            Offer.source == "manual",
            Offer.state == OfferState.ABORTED,
            Offer.id > possession.answered_up_to(session, phone),
        )
        .order_by(Offer.id.desc())
    )
    return next((offer for offer in ended if code_was_read(session, offer)), None)


def ask_again(session: Session, offer: Offer, *, actor: str) -> None:
    """Such a hand-sale waits for a person now, as one whose window closed after the code does.

    Called when its number is held for it, and not before: while the number is dead there is
    nothing to ask, and *Offers flagged during a run* would show it for ever.
    """
    offer.state = OfferState.NEEDS_ATTENTION
    offer.stage_at = utcnow()
    offer.settled_at = None
    offer.error_code = CLOSED_AFTER_THE_CODE
    offer.error_detail = _closed_after_the_code(_name_of_the_buyer(session, offer))
    audit.record(
        session,
        action="sale.asked_again",
        actor=actor,
        entity_type="offer",
        entity_id=offer.id,
        after={"phone": offer.account_phone},
    )


def note_code_requested(session: Session, account) -> None:
    """The buyer asked for the code — move this hand-sale's reservation to that stage.

    The only thing recorded is the click the operator actually made: the drawer's button reads
    *"The buyer asked — get the code"*, and asking for the code is the operator asserting that.
    Nothing further is inferred — no *code sent*, no receipt, no stage they have not reached —
    because a stage nobody observed is a progress bar lying about a sale (**D44**).

    Its use is resumption: a reload finds the reservation past ``submitting_number`` and opens at
    step 2 rather than sending the operator back to "copy the number".
    """
    offer = open_reservation(session, account)
    if offer is None or offer.stage is OfferStage.OTP_REQUESTED:
        return
    offer.stage = OfferStage.OTP_REQUESTED
    offer.stage_at = utcnow()


def _abandon_code_reads(session: Session, account) -> int:
    """Nothing is waiting for this account's login code any more, so stop producing one.

    Closing the drawer used to leave the reader running: it dialled the account through its own
    exit, listened, and handed a code to nobody. Two things follow from the sale being over — a
    code already held is for a sign-in that is not happening, and a read not yet started should
    not start.

    A read the worker has **already leased** is left to finish; there is no way to interrupt a
    task mid-dial, and inventing one for this would be a large mechanism for a small waste. What
    it produces ages out of memory in :data:`login_codes.HOLD_SECONDS` and can only be taken
    through the audited reveal, so the exposure is bounded either way.
    """
    login_codes.forget(account.phone)
    pending = session.scalars(
        select(Task).where(
            Task.kind == "read_login_code",
            Task.account_id == account.id,
            Task.state == TaskState.PENDING,
        )
    ).all()
    for task in pending:
        task.withdraw("the hand-sale was closed before the code was needed")
    return len(pending)


def release_abandoned(session: Session, *, older_than_minutes: int = 60) -> int:
    """Give back accounts reserved by a hand-sale nobody finished.

    A reservation costs nothing to make and an operator who closes the tab makes one by
    accident, so without this an account could sit out of `sellable` for ever with no way back
    but the database. Bounded by age, and a sale that was recorded is no longer a reservation
    and is never touched.

    It closes each one through :func:`cancel`, so it asks what that asks: a hand-sale a login
    code was read for is **held**, not given back (review **S5**). The count is of
    reservations closed, either way.
    """
    cutoff = utcnow() - timedelta(minutes=older_than_minutes)
    stale = session.scalars(
        select(Offer).where(
            Offer.source == "manual",
            Offer.verdict.is_(None),
            Offer.state.notin_(list(TERMINAL_OFFER_STATES)),
            Offer.queued_at < cutoff,
        )
    ).all()
    released = 0
    for offer in stale:
        account = session.scalar(select(Account).where(Account.phone == offer.account_phone))
        if account is None:
            offer.state = OfferState.ABORTED
            continue
        cancel(session, account.phone, actor="reaper")
        released += 1
    return released


def _already_recorded(session: Session, offer_id: int, phone: str) -> dict | None:
    """The answer this exact sale already got, if it has been recorded once.

    Only a *sold* offer for *this* number replays. An offer that belongs to another account, or
    one still open, is not a repeat of anything and falls through to the ordinary path.
    """
    offer = session.get(Offer, offer_id)
    if offer is None or offer.account_phone != phone or offer.verdict is not Verdict.SOLD:
        return None
    sale = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
    if sale is None:
        return None
    account = session.scalar(select(Account).where(Account.phone == phone))
    return {
        "offer_id": offer.id,
        "sale_id": sale.id,
        "availability": account.availability.value if account else Availability.SOLD.value,
        "sign_out_task_id": None,
        "replayed": True,
    }


def _reservation_state(session: Session, account, offer: Offer) -> dict:
    buyer_key = None
    if offer.buyer_id is not None:
        row = session.get(Buyer, offer.buyer_id)
        buyer_key = row.key if row is not None else None
    task = session.scalar(select(Task).where(Task.idempotency_key == _possession_key(offer.id)))
    return {
        "offer_id": offer.id,
        "phone": account.phone,
        "buyer": buyer_key,
        "stage": str(offer.stage) if offer.stage else None,
        # When the sale reached that stage. For `submitting_number` this is the hand-over —
        # the moment the operator copied the number — which is what the drawer counts from.
        "stage_at": offer.stage_at,
        "started_at": offer.queued_at,
        "availability": account.availability.value,
        # D57 — whether the account is ours alone, and what is being done about it.
        "other_sessions": account.other_sessions,
        "sessions_endable_at": possession.endable_at(account),
        "possession_task_id": task.id if task is not None else None,
        "possession_task_state": str(task.state) if task is not None else None,
        "possession": task.result if task is not None and task.result else None,
    }


def preview(session: Session, phone: str, buyer_key: str, *, sign_out: bool) -> dict:
    """Everything the manual-sale panel shows before the operator records anything."""
    account = inventory.get_account(session, phone)
    buyer = get_buyer(session, buyer_key)

    warnings: list[str] = []
    blockers: list[str] = []
    reservation = open_reservation(session, account)
    if account.availability is Availability.SOLD:
        blockers.append("This account is already sold.")
    elif account.availability not in SELLABLE_BY_HAND and reservation is None:
        # `offered` *with* a reservation of ours is this very sale, not somebody else's.
        blockers.append(f"An account that is {account.availability} cannot be sold.")
    elif (paid := ledger.paid_sale(session, buyer.id, account.phone)) is not None:
        # One number, one sale, per buyer — said here, where *Record* would otherwise be the
        # first to find out (`ledger`).
        blockers.append(ledger.already_sold_words(buyer.display_name, paid))
    elif (who := with_another_buyer(session, account, buyer, reservation=reservation)) is not None:
        blockers.append(who)
    if account.last_verified_at is None:
        warnings.append("Never verified — the buyer may find it dead. Verify first if you can.")
    if account.twofa_present and not account.twofa_password_enc:
        warnings.append(
            "Two-step verification is set and no password is stored. A buyer that asks for it "
            "will refuse."
        )
    elif account.twofa_present and account.twofa_password_enc:
        warnings.append(
            "Two-step verification is still set (password held here). Remove it first — most "
            "buyers ask for the password or refuse the number while two-step is on."
        )
    elif account.twofa_wall and not account.twofa_password_enc:
        # The wall is its own column since §244 and is deliberately not `twofa_present`, so the
        # warning above no longer covers it — and this one is the harder news: there is not even
        # a seven-day reset to wait for.
        warnings.append(
            "The registrator saved this session at the cloud-password wall and never signed in. "
            "A password stands, nothing here can ask Telegram to remove it, and a buyer that "
            "asks for it will refuse."
        )
    if not buyer.active:
        warnings.append(
            f"{buyer.display_name} is marked inactive here; the sale is still recorded."
        )

    price_row = (
        session.get(BuyerCountryPrice, (buyer.id, account.country_iso))
        if account.country_iso
        else None
    )
    age = int((utcnow() - price_row.observed_at).total_seconds()) if price_row is not None else None

    # Safe mode stays ON globally; the sign-out itself opens a short, account-scoped
    # release window when it is queued (safety.defuse), so the preview can always offer it.
    sign_out_blockers: list[str] = []
    token = phrase = expires = None
    if sign_out and not blockers and not sign_out_blockers:
        token, _ = settlement.issue_confirm_token(session, buyer_key=buyer.key, phones=[phone])
        phrase = buyer.display_name
        expires = utcnow() + settlement.CONFIRM_TTL

    # What the row on Inventory already knew and this panel did not ask.
    #
    # The ritual below opens with "copy the number and paste it to the buyer" and only
    # reaches Telegram at step 2. So an account whose exit is down let the operator hand a
    # number to a buyer and *then* discover it: on 2026-08-31 step 2 answered "Could not
    # connect as …: Connection to Telegram failed 5 time(s)" after the number was already
    # sent. The verdict is not a blocker — a sale agreed out of band is still a sale worth
    # recording, and `record()` never dials — but it must be on screen before step 1.
    from . import readiness as readiness_service

    health = readiness_service.for_account(session, account)

    return {
        "buyer": buyer.key,
        "display_name": buyer.display_name,
        "buyer_handle": buyer.bot_handle,
        "ready": health.ready,
        "readiness_blocker": health.blocker.key if health.blocker else None,
        "readiness_checks": [
            {"key": check.key, "label": check.label, "ok": check.ok, "detail": check.detail}
            for check in health.checks
        ],
        "entry_hint": entry_hint(buyer),
        "phone": account.phone,
        "phone_masked": mask(account.phone),
        "country_iso": account.country_iso,
        "country_name": country_name(account.country_iso),
        "suggested_price_cents": price_row.price_cents if price_row is not None else None,
        "price_age_seconds": age,
        "requires_sign_out": bool(buyer.requires_sign_out),
        "verification_seconds": buyer.verification_seconds,
        "can_sign_out_now": not sign_out_blockers and not blockers,
        "sign_out_blockers": sign_out_blockers,
        "twofa_present": bool(account.twofa_present),
        "twofa_password_stored": account.twofa_password_enc is not None,
        "other_sessions": account.other_sessions,
        "sessions_endable_at": possession.endable_at(account),
        "sole_possession_policy": possession.policy_on(),
        "shared_allowed": possession.shared_allowed(),
        "warnings": warnings,
        "blockers": blockers,
        "confirm_token": token,
        "confirmation_phrase": phrase,
        "confirm_expires_at": expires,
    }


def verification_window(buyer, note: str | None) -> int | None:
    """How long this sale actually has, in seconds.

    ``buyers.verification_seconds`` is one number for the whole buyer, and for TG-Lion that
    is wrong: its receipt quotes a **per-country** wait — *"Country wait time: 6 hrs"* for
    Suriname against the buyer-wide 18. A sale recorded by hand therefore counted down to a
    deadline twelve hours later than the one the buyer had just stated, which is the
    difference between "chase this now" and "it is fine".

    The buyer's own receipt settles it, and the panel already asks for it: the note field's
    placeholder is *"paste the buyer's confirmation line"*. When that line parses as a
    receipt carrying a window, it wins — it is evidence, not a default. Anything else falls
    back to the buyer's figure, which is all we had before.

    The automated path has always done this (``selling.py`` uses the parsed reply's
    ``verification_seconds``); only the manual path was guessing.
    """
    from ..domain.buyer_messages import parse_event

    if note and note.strip():
        event = parse_event(note)
        if event is not None and event.verification_seconds:
            return event.verification_seconds
    return buyer.verification_seconds or None


def record(
    session: Session,
    phone: str,
    *,
    buyer_key: str,
    price_cents: int,
    quoted_price_cents: int | None = None,
    note: str | None = None,
    sign_out: bool = False,
    confirm_token: str | None = None,
    offer_id: int | None = None,
    actor: str = "operator",
) -> dict:
    """Write the sale, mark the account sold, and — only if asked and only with a token —
    queue the sign-out through settlement.

    ``offer_id`` is the reservation from :func:`start`, and it is the idempotency key: a second
    POST naming an offer that already sold replays the first answer instead of booking a second
    sale. It is optional, because a sale can still be recorded without ever opening the drawer.

    Returns ``{"offer_id", "sale_id", "availability", "sign_out_task_id", "replayed"}``.
    """
    account = inventory.get_account(session, phone)
    buyer = get_buyer(session, buyer_key)

    # A double click, a retried request, a browser that resent the POST: without a key, each of
    # those is a second sale for one number. The reservation is that key, so the replay is a
    # lookup and not a guess about what the caller meant.
    if offer_id is not None:
        replay = _already_recorded(session, offer_id, phone)
        if replay is not None:
            return replay

    # A reserved account is `offered`, which `SELLABLE_BY_HAND` deliberately excludes — so the
    # sale re-enters through its own reservation rather than through the guard that keeps an
    # automated run's account out.
    reservation = open_reservation(session, account)
    if offer_id is not None and reservation is not None and reservation.id != offer_id:
        raise ConflictError(
            "That reservation is not the one open for this account — reload the sale."
        )
    if account.availability not in SELLABLE_BY_HAND and reservation is None:
        raise ConflictError(
            f"An account that is {account.availability} cannot be recorded as sold."
        )
    # A number one buyer may have is not recorded as sold to another (review S5). Asked here
    # as well as at the drawer's door: a sale can be recorded without ever opening the drawer,
    # and the drawer's buyer can be changed after its reservation was made.
    if (who := with_another_buyer(session, account, buyer, reservation=reservation)) is not None:
        raise ConflictError(who, code=WITH_ANOTHER_BUYER)
    # One number, one sale, per buyer (`ledger`): refused before anything is written, in the
    # words the preview already showed.
    if (paid := ledger.paid_sale(session, buyer.id, account.phone)) is not None:
        raise ConflictError(
            ledger.already_sold_words(buyer.display_name, paid), code=ledger.ALREADY_SOLD
        )
    if sign_out:
        if not confirm_token:
            raise ConflictError(
                "Signing out needs the confirmation from the preview.",
                code="run.confirm_token_invalid",
            )
        settlement.verify_confirm_token(session, confirm_token, buyer_key=buyer.key, phones=[phone])
        # Safe mode stays on globally; the sign-out runs inside a short, account-scoped
        # release window that settlement re-locks the instant it finishes. Open it here so
        # the queued settle_offer task can pass the guard when the worker picks it up.
        safety.defuse(phone)

    now = utcnow()
    window_seconds = verification_window(buyer, note)
    run = SellRun(
        buyer_id=buyer.id,
        state=RunState.COMPLETED,
        dry_run=False,
        params={"phones": [phone], "manual": True},
        confirm_token_hash=settlement.account_set_hash([phone]) if sign_out else None,
        candidate_count=1,
        offered=1,
        sold=1,
        earned_cents=price_cents,
        stop_reason="manual",
        started_at=now,
        ended_at=now,
    )
    session.add(run)
    session.flush()

    # The reservation *becomes* the sale rather than being joined by a second offer: one
    # hand-sale is one offer, so the timeline the operator started is the one that ends up
    # carrying the verdict.
    offer = reservation or Offer(
        account_id=account.id,
        account_phone=account.phone,
        source="manual",
        dry_run=False,
    )
    offer.run_id = run.id
    offer.buyer_id = buyer.id
    # Only ever fills a blank: a reservation stamped it at `start`, and a sale recorded
    # without ever opening the drawer has nothing on it to keep.
    if offer.seller_account_id is None:
        offer.seller_account_id = _selling_account_id(session)
    offer.state = OfferState.CLASSIFIED if sign_out else OfferState.SETTLED
    offer.stage = OfferStage.SIGNING_OUT if sign_out else OfferStage.DONE
    offer.stage_at = now
    offer.verdict = Verdict.SOLD
    offer.quoted_price_cents = quoted_price_cents
    offer.price_cents = price_cents
    offer.price_source = "manual"
    # "A sign-out is owed on this offer" — which is what the automated path means by it
    # (`interpreter.sign_out_required or requires_sign_out`) and what the *"Handed over, but
    # still signed in"* alert counts. The manual path recorded only the buyer's policy, so an
    # optional sign-out the operator asked for and that then failed left an account marked sold
    # with a live session and nothing saying so. The sale is written before the credential is
    # destroyed on purpose (the reverse loses the money when the sign-out lands and the record
    # does not); this is what makes that order's window visible.
    offer.sign_out_required = sign_out or bool(buyer.requires_sign_out)
    offer.sent_at = offer.sent_at or now
    offer.replied_at = now
    offer.settled_at = None if sign_out else now
    offer.reviewed_at = now
    offer.verification_deadline_at = (
        now + timedelta(seconds=window_seconds) if window_seconds else None
    )
    if reservation is None:
        session.add(offer)
    session.flush()

    messages = [
        {
            "direction": "system",
            "text": f"Sold by hand to {buyer.display_name} by {actor}.",
            "at": now.isoformat(),
        },
        *(
            [{"direction": "system", "text": f"Note: {note}", "at": now.isoformat()}]
            if note
            else []
        ),
    ]
    # `transcripts.offer_id` is unique, and a reused reservation may already carry one.
    transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
    if transcript is None:
        session.add(Transcript(offer_id=offer.id, messages=messages, raw_reply=note or ""))
    else:
        transcript.messages = [*(transcript.messages or []), *messages]
        transcript.raw_reply = note or transcript.raw_reply

    # What the buyer was advertising for this country at the moment of sale. The preview
    # already reads exactly this row and shows it as the suggested price, so the operator
    # sold against a number the app was displaying — and then the sale recorded no quote at
    # all, because the screen never sent one back.
    #
    # An empty `quoted_price_cents` is not neutral: the Sales page reads it as "nothing was
    # underpaid" and reports *every sale paid what was quoted*, having compared nothing. A
    # buyer paying under its own advertised rate would be invisible, and noticing that is
    # most of why prices are collected. Recorded here so the comparison is real.
    if quoted_price_cents is None and account.country_iso:
        listed = session.get(BuyerCountryPrice, (buyer.id, account.country_iso))
        # A delisted country is not on offer at any price, so it is not a quote either.
        if listed is not None and listed.delisted_at is None:
            quoted_price_cents = listed.price_cents

    # Through the ledger, like the run's door. A number this buyer refused once — or one whose
    # sign-out failed — sold to it again by hand re-opens the pair's one row: written here as a
    # second `Sale`, it met `uq_sales_buyer_account_phone` and the panel answered with a 500.
    sale = ledger.book(
        session,
        offer=offer,
        price_cents=price_cents,
        price_source="manual",
        quoted_price_cents=quoted_price_cents,
        raw_price_line=note,
        verification_deadline_at=offer.verification_deadline_at,
        country_iso=account.country_iso,
        source="manual",
        sold_at=now,
        actor=actor,
    ).sale

    inventory.record_manual_sale_state(session, account, offer_id=offer.id, actor=actor)
    audit.record(
        session,
        action="sale.recorded_manually",
        actor=actor,
        entity_type="sale",
        entity_id=sale.id,
        run_id=run.id,
        after={
            "phone": account.phone,
            "buyer": buyer.key,
            "price_cents": price_cents,
            "quoted_price_cents": quoted_price_cents,
            "sign_out_requested": sign_out,
        },
        note=note,
    )

    task_id = None
    if sign_out:
        from ..worker import enqueue

        # A person's sign-out (the route refuses it to a key): the worker opens the window
        # again for a retry, whose own attempt the door relocks when a sign-out fails (G).
        task = enqueue(
            session,
            "settle_offer",
            {"offer_id": offer.id, "by_a_person": True},
            idempotency_key=f"settle:{offer.id}",
            account_id=account.id,
        )
        task_id = task.id

    return {
        "offer_id": offer.id,
        "sale_id": sale.id,
        "availability": account.availability.value,
        "sign_out_task_id": task_id,
        "replayed": False,
    }


def recent(session: Session, limit: int = 20) -> list[Offer]:
    return list(
        session.scalars(
            select(Offer).where(Offer.source == "manual").order_by(Offer.id.desc()).limit(limit)
        )
    )
