"""Making an account ours alone before it is handed over (**D57**).

The session that blocks a sale is not ours. Six TG GET refusals in two days — *"you have an
active session you haven't logged out from. Please wait 24 hours"* — every one on an account
settlement had provably signed out of within eight seconds of the receipt, and every one on an
account that carried **another device's** session at its last verification: the registrator's
login, or an earlier buyer's attempt. Nothing with another device on it has ever been paid
for; nothing without one has ever been refused. **Q10** answered *no* to ending those sessions,
and **D46** named the one moment it would be safe: *before* the hand-over, never after, because
after the receipt the buyer's own login is one of the "others".

This module is that moment. From the account's own connection — the one a run opens anyway
to read the login code, and the one the hand-sale drawer opens at step 2 — it lists the
devices, signs the others out, lists them again, and hands back a :class:`Possession` that
says whether the account is alone. Only an account that is alone goes to a buyer that requires
it; the rest are parked as *Waiting* until Telegram will allow the reset, which it refuses
from a session under a day old (the very rule behind the buyer's "24 hours").

Three rules:

* **Before, never after.** Nothing here is reachable from settlement or from anything that
  runs once a number has gone out. The run calls it between opening the account's client and
  its first message; the drawer calls it before the number is copied.
* **A fact is written every time.** The list read here is stored on the account whether or
  not the reset succeeded, with the devices themselves, so "1 other session" becomes a device,
  an app, an address and a date on the drawer.
* **Nothing is inferred.** *Alone* means the second read came back with no other device —
  not that the reset call returned without an error.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError
from ..domain.states import (
    AccountDisposition,
    AccountEventKind,
    Availability,
    OfferState,
    TaskState,
    Verdict,
)
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, AuditEvent, Buyer, Offer, Task
from ..infra.telegram import Authorization, SessionTooYoung, account_frozen
from ..infra.telegram.gateway import iso_utc
from . import app_settings, audit, inventory, outcomes

log = get_logger("possession")

#: Telegram lets a session end the others only once it has been signed in for this long.
RESET_ALLOWED_AFTER = timedelta(hours=24)

#: How long a shared account waits when Telegram refused the reset and gave no date — the
#: rule is a day, so a day from now is the latest it can possibly be allowed.
DEFAULT_WAIT = timedelta(hours=24)

#: What a Waiting row parked here is waiting for (`accounts.waiting_kind`).
WAITING_KIND = "sessions"


@dataclass(frozen=True, slots=True)
class Possession:
    """What one attempt found and did. ``alone`` is the only thing a hand-over may rely on."""

    phone: str
    others_before: int
    ended: int
    others_after: int
    devices: list[dict] = field(default_factory=list)

    @property
    def alone(self) -> bool:
        return self.others_after == 0

    def as_dict(self) -> dict:
        return {
            "phone": self.phone,
            "others_before": self.others_before,
            "ended": self.ended,
            "others_after": self.others_after,
            "alone": self.alone,
            "devices": list(self.devices),
        }


# ------------------------------------------------------------------ the policy


def policy_on() -> bool:
    """Sign the other devices out before a hand-over (Site Settings → Selling)."""
    return bool(app_settings.value("sole_possession_before_handover"))


def shared_allowed() -> bool:
    """Hand a still-shared account over anyway, when the reset was refused."""
    return bool(app_settings.value("offer_shared_accounts"))


def clear_others_during_runs() -> bool:
    """May an **automated run** sign the other devices out before it hands a number over?

    Separate from :func:`policy_on` on the operator's instruction (2026-09-15): *"when user
    sell the account with automatically selling workflows, that time our system logout from
    that account only from our device, don't be try from others device signout"*.

    **Off by default**, which is a deliberate reversal of **D57** for this one path and worth
    reading twice:

    * A run that signs another device out is doing something **irreversible to somebody
      else's session**, unattended, in a loop, on up to 500 numbers. The hand-sale drawer does
      the same thing with a person watching one number; those are not the same risk.
    * The buyer's refusal it was written to avoid (**B7b** — *"you have an active session you
      haven't logged out from"*) is a **recoverable** outcome: the offer is refused, nothing is
      paid, and the number is still ours. The sign-out is not recoverable.
    * This installation already sets ``offer_shared_accounts``, which says the operator would
      rather hand a shared number over and take the refusal than wait.

    What is **not** optional either way: our own session is signed out and our copy destroyed at
    settlement. That is the sale (**B7**, **I3**), it runs through settlement's one door, and
    nothing here touches it.
    """
    return bool(app_settings.value("sign_out_other_devices_during_runs"))


def endable_at(account: Account, *, now: datetime | None = None) -> datetime | None:
    """When Telegram will let this account's session end the others.

    ``None`` means *now, as far as we know*: either the session is a day old already, or
    Telegram never told us when it was created — in which case the attempt itself is the
    only way to find out.
    """
    if account.session_created_at is None:
        return None
    at = account.session_created_at + RESET_ALLOWED_AFTER
    return at if at > (now or utcnow()) else None


def shared_until(account: Account, buyer: Buyer | None, *, now: datetime | None = None):
    """The date a run has to wait for before this account can go to this buyer, or ``None``.

    Only a buyer that requires sole possession is stopped, only while the policy is on and
    still-shared hand-overs are off, and only when the wait is *known* — an unknown creation
    date is tried live rather than assumed.
    """
    if buyer is not None and not buyer.requires_sign_out:
        return None
    if not (account.other_sessions or 0):
        return None
    if not policy_on() or shared_allowed():
        return None
    return endable_at(account, now=now)


# ------------------------------------------------------------------ the facts


def record_sessions(session: Session, account: Account, entries: list[Authorization]) -> None:
    """Store what a live session list said: the count, the devices, and our own start date."""
    others = [entry for entry in entries if not entry.current]
    mine = next((entry for entry in entries if entry.current), None)
    account.other_sessions = len(others)
    account.other_sessions_at = utcnow()
    account.other_sessions_detail = [entry.as_dict() for entry in others]
    if mine is not None and mine.created_at is not None:
        account.session_created_at = mine.created_at
    account.updated_at = utcnow()


# ------------------------------------------------------- before, never after

#: The refusal's code, when a door is asked to end the other devices of a number a buyer has.
WITH_A_BUYER = "account.with_a_buyer"


def with_a_buyer(session: Session, account: Account) -> str | None:
    """Who has this account's number right now, as a sentence — or ``None`` when nobody does.

    **Before, never after** is this module's first rule, and nothing in it used to ask which
    side of the hand-over an account was on. After one, the buyer's own login is one of the
    "others" (**D46**), so ending them ends the sale: the buyer is signed out and never pays
    (review **S3**, 2026-11-11).

    Four states say the number is with a buyer:

    * ``offered`` — a sale is in progress. A run takes possession itself, from its own
      connection, before its first message. The one thing left for a task is a **hand-sale
      no login code has been read for**: the reservation queues the reset with itself and the
      drawer has a button for it, and both are for the time before the buyer has something
      to sign in with. *The buyer asked* is not that time's end. The code is: once one has
      been read for the number since the hand-sale began, the buyer may be on the account.
    * ``held``, when **any offer of the number is still open**: neither ``settled`` nor
      ``aborted``. That is an offer waiting for a person — for its sign-out (a receipt, then
      a door that refused or was put off to the end of the batch), for somebody to read an
      answer nobody could (**D98**), or after a power cut — and it is also one that stopped
      *inside* the sign-out door (``settling``: the sale written, the archive not verified).
      A number the operator is merely keeping has no such offer, and one a person released
      is ``sellable`` again: their word that the buyer does not have it.
    * **set aside**, not checked yet, or behind a cloud password, while nobody has answered for
      such an offer (:func:`unanswered_offer`). A fate says what became of the account, not who
      is signed in to it, and neither does the place it waits in. Not asked until 2026-12-26,
      so any fate filed on a held number let both buttons below end the buyer's own sign-in.

    In the last two, a hand-sale that ended after its login code counts as well
    (:func:`standing_offer`).

    * **not for sale, and a buyer has it** (**D140**): the books or the buyer's own chat say so
      (``inventory.who_has_it``), whether it was set aside for that or came in before anybody
      knew. Not asked until 2026-12-23, and *Sign out other devices* and *Clear all data* went
      through on such a number.

    *Any* offer, not the newest. An offer written after the hand-over says nothing about who
    has the number: a hand-sale closed unrecorded is ``aborted``, and the history sync files
    one as ``settled`` for every number another buyer's chat mentions. The first version of
    this asked for the newest offer that was not aborted, and the second of those hid the
    offer that was waiting (the second read of **S3**, 2026-11-11).

    A hand-sale opened **on** a held number is set aside: *Sell by hand* is how such a sale
    is finished (**D98**), its reservation makes the account ``offered``, and what was open
    before the reservation still decides.

    The cost of asking this widely is a number left alone that could have been cleared: one
    released, offered again, and held with its old offer never closed. The button says which
    offer, and closing it or releasing the number is one click. The other mistake signs a
    buyer out of an account it has paid for.

    Asked by the hourly sweep, by the task at the moment it runs (it may have been queued
    while the number was still in stock), by the drawer's button, and by *Clear all data*,
    whose last step ends the other devices too.
    """
    reservation = None
    if account.availability is Availability.OFFERED:
        from . import manual_sales  # it imports this module

        reservation = manual_sales.open_reservation(session, account)
        if reservation is None:
            offer = _newest_offer(session, account.phone)
            return f"{account.phone} is being sold to {_buyer_name(session, offer)} right now"
        if manual_sales.code_was_read(session, reservation):
            return (
                f"{account.phone} is being sold by hand to {_buyer_name(session, reservation)}, "
                "and a login code has been read for it"
            )
    elif account.availability in (Availability.SELLABLE, Availability.SOLD):
        return inventory.who_has_it(account)
    if account.availability is Availability.OFFERED:
        standing = open_offer(session, account.phone, besides=reservation)
    elif account.availability is Availability.HELD:
        standing = standing_offer(session, account.phone)
    else:
        standing = unanswered_offer(session, account)
    if standing is not None:
        return (
            f"{account.phone} is with {_buyer_name(session, standing)} ({how_it_stands(standing)})"
        )
    return inventory.who_has_it(account)


def refuse_with_a_buyer(session: Session, account: Account) -> None:
    """The same question at a door a person pushes. Raises :class:`ConflictError` in words."""
    who = with_a_buyer(session, account)
    if who is not None:
        raise ConflictError(_left_alone(who), code=WITH_A_BUYER)


def _left_alone(who: str) -> str:
    return (
        f"{who}. Its other devices are left alone, because the buyer's own sign-in is one of "
        "them — close the sale or release the number first."
    )


# ------------------------------------------------- a click from the list (2026-11-18)

#: The skip's code, when *Hold back*, *Put back to sellable*, *Set aside* or a fate lands on a
#: number a sale is still using.
IN_A_SALE = "account.in_a_sale"


def in_a_sale(session: Session, account: Account, *, ends_a_hand_sale: bool) -> str | None:
    """Why a move from the list must leave this ``offered`` number alone, or ``None``.

    The bulk door — a row's menu, or the bar over a selection — refused ``sold`` and nothing
    else, and a tick outlives its row when a poll takes the row off the tab. So a click could
    set aside a number while its run was sending the buyer the login code, or put it back in
    stock for the next run to hand to somebody else (`bugs.md`, 2026-11-18).

    * **A run's offer** is the run's until it ends: every move is refused. The run files the
      number where the buyer's answer says it belongs, and a stop is how a person ends it.
    * **A hand-sale** is the operator's own sale, and its drawer ends it with a fate — the
      five buttons under *Didn't sell?*, *Set aside* among them — through this same door
      (**D42**). Those stay. *Hold back* and *Put back to sellable* are not how a hand-sale
      ends: closing its drawer is, and it decides what the number goes back to (**D98**).
    """
    if account.availability is not Availability.OFFERED:
        return None
    from . import manual_sales  # it imports this module

    reservation = manual_sales.open_reservation(session, account)
    if reservation is None:
        offer = _newest_offer(session, account.phone)
        return (
            f"{account.phone} is being sold to {_buyer_name(session, offer)} right now. Its "
            "run files it where the buyer's answer puts it; stop the run to end the sale"
        )
    if ends_a_hand_sale:
        return None
    return (
        f"{account.phone} is being sold by hand to {_buyer_name(session, reservation)}. "
        "Record the sale or what happened in its drawer, or close the drawer"
    )


def a_buyer_may_have(session: Session, account: Account) -> Offer | None:
    """For a release: the offer that says a buyer may be signed in to this number, or ``None``.

    And for *Waiting*, which is a release with a date: when the date comes the number is on
    sale (:func:`sweep`), so the click is asked what a release is (2026-12-26).

    The same offer :func:`with_a_buyer` reads for a held number, asked of every state a
    release moves — so a fate filed first does not get round the question: a number a buyer
    has, set aside as a duplicate and then released, is still released from that buyer.

    A verdict that ended a hand-sale is the person's own to take back while the row carries it:
    *a misclick costs one click* (**D42**). So that sale is asked about here once something else
    has taken the verdict's place, or when another offer is open and the question is asked
    anyway. The one answer is then for both.

    ``sellable`` is already where a release goes, ``offered`` is :func:`in_a_sale`'s, and
    ``sold`` is settlement's.
    """
    if account.availability in (Availability.SELLABLE, Availability.OFFERED, Availability.SOLD):
        return None
    from . import manual_sales  # it imports this module

    its_verdict = account.disposition in manual_sales.IT_WILL_NOT_BE_SOLD
    if its_verdict and open_offer(session, account.phone) is None:
        return None
    return standing_offer(session, account.phone)


def refuse_a_release(
    session: Session, account: Account, offer: Offer, *, waits: bool = False
) -> ConflictError:
    """What a release of a number a buyer may have says before it is done.

    ``waits`` is *Waiting*: the same end, on a later day, and the words say so.

    The buyer and the offer ride along as details, so the screen can ask the person by name
    without reading a sentence that changes the day a buyer is renamed.
    """
    buyer = _buyer_name(session, offer)
    means = (
        "When its wait ends it is back on sale and the next run can give it to another buyer. "
        "Let it wait only once the buyer's chat says the buyer does not have it"
        if waits
        else "Released, it is back on sale and the next run can give it to another buyer. "
        "Release it only once the buyer's chat says the buyer does not have it"
    )
    return ConflictError(
        f"{account.phone} is with {buyer} ({how_it_stands(offer)}). {means}",
        code=WITH_A_BUYER,
        details={"buyer": buyer, "offer_id": offer.id},
    )


def owed_sign_outs(session: Session, accounts) -> dict[str, tuple[int, str]]:
    """``{phone: (offer_id, buyer_key)}`` for each **held** number a buyer received and whose
    sign-out is still owed, in one query for the page.

    A buyer's receipt — ``handover_ack_at`` — on an offer that is still open and not signed
    out: the end-of-batch sign-out an emergency stop halted (``batch_sign_out_missed``), or a
    sign-out that failed. Such a number has no sale yet, so the row had nothing to sign it out
    with (`bugs.md`, 2026-11-18, F1). The verdicts that never sign anything out are left out;
    the door asks everything again when it is pressed (``settlement.settle``).
    """
    phones = [a.phone for a in accounts if a.availability is Availability.HELD]
    if not phones:
        return {}
    rows = session.execute(
        select(Offer.account_phone, Offer.id, Buyer.key)
        .join(Buyer, Buyer.id == Offer.buyer_id)
        .where(
            Offer.account_phone.in_(phones),
            Offer.state.notin_([OfferState.SETTLED, OfferState.ABORTED]),
            Offer.handover_ack_at.is_not(None),
            Offer.signed_out.is_not(True),
            Offer.dry_run.is_not(True),
            or_(Offer.verdict.is_(None), Offer.verdict.notin_(list(_NEVER_SIGNED_OUT))),
        )
        .order_by(Offer.id.desc())
    ).all()
    owed: dict[str, tuple[int, str]] = {}
    for phone, offer_id, buyer_key in rows:
        owed.setdefault(str(phone), (int(offer_id), str(buyer_key)))
    return owed


#: What the one-way door refuses whatever else is true (``check_sign_out_eligibility``).
_NEVER_SIGNED_OUT = frozenset(
    {
        Verdict.DUPLICATE,
        Verdict.REJECTED,
        Verdict.COUNTRY_FULL,
        Verdict.NEEDS_2FA,
        Verdict.FAILED,
    }
)


#: On the trail when a person says that the buyer of an open offer does not have the number.
RELEASED_FROM_A_BUYER = "account.released_from_a_buyer"


def released_from_a_buyer(session: Session, account: Account, offer: Offer, *, actor: str) -> None:
    """A person's word, on the trail: the buyer of this open offer does not have the number.

    The offer is left as it was. Releasing is a word about the number, not about the sale —
    a credit that comes later is still read against it, and the trail says who said so.
    """
    audit.record(
        session,
        action=RELEASED_FROM_A_BUYER,
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        after={
            "offer_id": offer.id,
            "buyer": _buyer_name(session, offer),
            "offer_state": str(offer.state),
        },
    )


def _newest_offer(session: Session, phone: str) -> Offer | None:
    return session.scalar(
        select(Offer).where(Offer.account_phone == phone).order_by(Offer.id.desc()).limit(1)
    )


def open_offer(session: Session, phone: str, *, besides: Offer | None = None) -> Offer | None:
    """The newest offer of this number that is still open, whatever was written after it.

    Two states close an offer. ``settled`` is one that reached its end: sold and signed out,
    refused, or nothing to hand over. ``aborted`` is one that reached nobody: a pre-flight
    stop, a hand-sale closed unrecorded, and at start-up an offer whose number had not gone
    out. Everything else is in flight, in the sign-out door, or waiting for a person.
    ``besides`` is the hand-sale reservation the question is being asked through.
    """
    query = select(Offer).where(
        Offer.account_phone == phone,
        Offer.state.notin_([OfferState.SETTLED, OfferState.ABORTED]),
    )
    if besides is not None:
        query = query.where(Offer.id != besides.id)
    return session.scalar(query.order_by(Offer.id.desc()).limit(1))


def standing_offer(session: Session, phone: str, *, besides: Offer | None = None) -> Offer | None:
    """The newest offer that says a buyer may have this number.

    One that is still open (:func:`open_offer`), or a **hand-sale that ended after its login
    code was read, with no sale recorded** (``manual_sales.ended_after_its_code``). *Dead*,
    *Banned*, *Frozen* or *Deleted* in the sale window ends the sale (**D42**), because nobody
    has a number that is gone. But the number can come back: Telegram says that it is alive, a
    fresh pair is imported over it, a person moves it. Then that word is gone, and nothing else
    says that the buyer, who has had a code, does not have it. It went back on sale (2026-12-26).

    Read from the offers and the trail, and not marked on the row where the fate is dropped:
    there are several such places, and each one that forgot was a way round the question.
    """
    from . import manual_sales  # it imports this module

    ended = manual_sales.ended_after_its_code(session, phone)
    still_open = open_offer(session, phone, besides=besides)
    return max(
        (offer for offer in (ended, still_open) if offer is not None),
        key=lambda offer: offer.id,
        default=None,
    )


def how_it_stands(offer: Offer) -> str:
    """What is the matter with such an offer, for the sentence that names it."""
    if offer.state is OfferState.ABORTED:
        return f"offer #{offer.id} ended after a login code was read, and no sale was recorded"
    return f"offer #{offer.id} is not closed"


def unanswered_offer(session: Session, account: Account) -> Offer | None:
    """The offer that says a buyer may have this number, while nobody has said otherwise.

    A person's word leaves its offer open (:func:`released_from_a_buyer`), so an open offer
    alone does not say that the question still is. The trail does. The word names the newest
    offer that was open then, and it is about the number: it answers for that offer and for
    every older one. An offer made after it is another hand-over, and a new question.

    A hand-sale that is still open counts once a login code has been read for it. Before that
    its buyer has nothing to sign in with, and what was open before it decides.

    Asked where nobody is there to be asked: by the pass that ends a wait, by the check that
    finds a number alive (``verification``), and of a number that is neither held nor for sale.
    A *held* number is asked about any standing offer (:func:`with_a_buyer`).
    """
    from . import manual_sales  # it imports this module

    own = manual_sales.open_reservation(session, account)
    if own is not None and manual_sales.code_was_read(session, own):
        own = None
    offer = standing_offer(session, account.phone, besides=own)
    if offer is None or offer.id <= answered_up_to(session, account.phone):
        return None
    return offer


def answered_up_to(session: Session, phone: str) -> int:
    """The newest offer that a person's word answers for, by its id. ``0`` where nobody has said.

    The word is about the number, so it answers for every older offer too.
    """
    word = session.scalar(
        select(AuditEvent)
        .where(AuditEvent.action == RELEASED_FROM_A_BUYER, AuditEvent.entity_id == phone)
        .order_by(AuditEvent.id.desc())
        .limit(1)
    )
    return int((word.after or {}).get("offer_id") or 0) if word is not None else 0


def hold_for_an_answer(
    session: Session,
    account: Account,
    offer: Offer,
    *,
    because: str,
    actor: str,
    ends_the_hold: bool = False,
) -> None:
    """*Held*, where a release asks first: the buyer of this offer may have the number.

    For what happens with nobody there and would have put it on sale (**D98**): a wait that is
    over, Telegram's word that our own session is alive, a reset taken back. None of them is the
    buyer's answer. ``because`` is which one it was. The buyer and the offer follow it, so the
    row says whose chat to read. A hand-sale that had ended is opened again for that person.

    A number that is held already keeps the reason it has, which can be a person's.
    ``ends_the_hold`` is for a caller whose own hold that is and who has just ended it: the hub's,
    of a lease it granted again. The question then takes the place of that reason.
    """
    if offer.state is OfferState.ABORTED:
        from . import manual_sales  # it imports this module

        manual_sales.ask_again(session, offer, actor=actor)
    reason = (
        f"{because}, and {_buyer_name(session, offer)} may have this number (offer "
        f"#{offer.id} is not closed); check the buyer's chat, then record the sale or "
        "release the number"
    )
    if ends_the_hold and account.availability is Availability.HELD:
        before, account.held_reason = account.held_reason, reason
        account.updated_at = utcnow()
        audit.account_event(
            session,
            account_id=account.id,
            kind=AccountEventKind.HELD,
            from_state=Availability.HELD.value,
            to_state=Availability.HELD.value,
            actor=actor,
            detail={"reason": reason, "reason_before": before},
        )
        audit.record(
            session,
            action="account.held",
            actor=actor,
            entity_type="account",
            entity_id=account.phone,
            before={"availability": Availability.HELD.value, "reason": before},
            after={"availability": Availability.HELD.value, "reason": reason},
        )
        return
    inventory.set_availability(session, account, Availability.HELD, reason=reason, actor=actor)


def _buyer_name(session: Session, offer: Offer | None) -> str:
    buyer = session.get(Buyer, offer.buyer_id) if offer is not None and offer.buyer_id else None
    return buyer.display_name if buyer is not None else "a buyer"


# ------------------------------------------------------------------ the act


async def observe(client, phone: str, *, actor: str) -> int:
    """List the other devices and **write them down, ending nothing** (§227).

    Reading a device list is not signing anyone out, and a run still needs the answer for three
    reasons that survive **D83**:

    * The *Ready* column's `shared` pill, the drawer's device list and the possession sweep all
      read `accounts.other_sessions`. A run that never looked would let that fact go stale on
      exactly the numbers being sold.
    * ``record_sessions`` also learns **our own session's creation date**, which is what the
      day-old rule is measured from everywhere else.
    * **It is the call that catches a revoked session.** Telegram answering *"the authorization
      has been invalidated"* to the first thing a run asks is the number being gone (**D41**),
      and that has to be caught whether or not the run would have ended anything.

    Returns how many other devices are signed in. Raises whatever Telegram raised: the caller
    decides what an unreadable list means, which is the rule the module opens with.
    """
    entries = await client.sessions()
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        record_sessions(session, account, entries)
    return len([entry for entry in entries if not entry.current])


async def take_sole_possession(
    client,
    phone: str,
    *,
    actor: str,
    reason: str,
    run_id: int | None = None,
    offer_id: int | None = None,
) -> Possession:
    """Sign the other devices out and prove the account is alone.

    Raises :class:`SessionTooYoung` when Telegram refuses the reset — after the list it read
    has been written to the account, so the drawer can show who is there and from when the
    reset will be allowed. Any other failure raises as it is: a fact that could not be read
    is not a verdict, and the caller decides what an unreadable list means for its hand-over.
    """
    before = await client.sessions()
    others = [entry for entry in before if not entry.current]
    devices = [entry.as_dict() for entry in others]
    ended = 0
    after = before
    if others:
        try:
            ended = await client.end_other_sessions()
        except SessionTooYoung as exc:
            with session_scope() as session:
                account = inventory.get_account(session, phone)
                record_sessions(session, account, before)
                audit.record(
                    session,
                    action="account.sessions_not_ended",
                    actor=actor,
                    entity_type="account",
                    entity_id=phone,
                    run_id=run_id,
                    after={
                        "others": len(others),
                        "until": iso_utc(exc.until),
                        "reason": reason,
                        "offer_id": offer_id,
                    },
                )
            log.info("possession.too_young", phone=phone, others=len(others), until=exc.until)
            raise
        after = await client.sessions()

    left = len([entry for entry in after if not entry.current])
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        record_sessions(session, account, after)
        if others:
            state = account.availability.value
            audit.account_event(
                session,
                account_id=account.id,
                kind=AccountEventKind.SESSIONS_ENDED,
                from_state=state,
                to_state=state,
                actor=actor,
                detail={
                    "ended": ended,
                    "left": left,
                    "devices": devices,
                    "reason": reason,
                    "offer_id": offer_id,
                },
            )
            audit.record(
                session,
                action="account.sessions_ended",
                actor=actor,
                entity_type="account",
                entity_id=phone,
                run_id=run_id,
                after={"ended": ended, "left": left, "reason": reason, "offer_id": offer_id},
            )
    result = Possession(phone, len(others), ended, left, devices)
    log.info("possession.taken", phone=phone, ended=ended, left=left, alone=result.alone)
    return result


def park_until_alone(
    session: Session,
    account: Account,
    until: datetime | None,
    *,
    actor: str,
    offer_id: int | None = None,
) -> datetime:
    """Set a shared account aside as *Waiting* until Telegram will allow the reset.

    The one fate that is expected to end: :func:`sweep` releases it on the day and queues the
    reset, so the account sells itself the moment it can.
    """
    when = until or (
        account.session_created_at + RESET_ALLOWED_AFTER
        if account.session_created_at is not None
        else utcnow() + DEFAULT_WAIT
    )
    if when <= utcnow():
        when = utcnow() + DEFAULT_WAIT
    reason = (
        f"another device is signed in; this session can sign it out from {when:%Y-%m-%d %H:%M} UTC"
    )
    inventory.set_availability(
        session,
        account,
        Availability.QUARANTINED,
        reason=reason,
        disposition=AccountDisposition.WAITING,
        actor=actor,
        until=when,
        kind=WAITING_KIND,
    )
    log.info("possession.parked", phone=account.phone, until=when, offer_id=offer_id)
    return when


# ------------------------------------------------------------------ the background


async def end_other_sessions_task(phone: str, *, owner: str, reason: str) -> dict:
    """One account, one dial: list, end, list again. The worker's ``end_other_sessions``."""
    from . import verification

    with session_scope() as session:
        account = inventory.get_account(session, phone)
        if account.availability is Availability.SOLD:
            raise ConflictError("A sold account is not ours to touch.")
        who = with_a_buyer(session, account)
        if who is not None:
            # Queued while the number was ours to prepare, reached after it had gone to a
            # buyer. An answer rather than a failure, the way a clear reached too late is
            # (§258): nothing is dialled, and the task is not retried into the same answer.
            others = account.other_sessions
            log.info("possession.left_alone", phone=phone, reason=who)
            return {
                "phone": phone,
                "others_before": others,
                "ended": 0,
                "others_after": others,
                "alone": False,
                "left_alone": True,
                "detail": _left_alone(who),
            }
        if not verification._acquire_lease(session, account, owner):
            raise ConflictError(f"{phone} is already leased by {account.lease_owner}.")
        credential = verification.build_credential(session, account)

    client = None
    try:
        try:
            # Inside the guard below, with the call it serves (review T6): a key Telegram
            # revoked *at the connect* is the same answer as one it revokes a call later, and
            # outside it that answer was raised three times into a dead task.
            client = await verification.open_account(credential, actor=owner)
            result = await take_sole_possession(client, phone, actor=owner, reason=reason)
        except SessionTooYoung as exc:
            with session_scope() as session:
                account = inventory.get_account(session, phone)
                left = account.other_sessions or 0
            return {
                "phone": phone,
                "others_before": left,
                "ended": 0,
                "others_after": left,
                "alone": False,
                "too_young_until": iso_utc(exc.until),
                "detail": exc.message,
            }
        except Exception as exc:
            if account_frozen(exc):
                # Telegram refuses `ResetAuthorizationsRequest` on a frozen account, and will
                # keep refusing it. **19 of the 21 dead `end_other_sessions` tasks on the
                # operator's machine were this one sentence** — one number collected five of
                # them — and six of those accounts ended up filed *duplicate* by hand, because
                # the app had nothing to say about why they would not clear.
                #
                # It is the same verdict `reset_cloud_password` meets down its own call, filed
                # in the same place (§222, §224).
                with session_scope() as session:
                    account = inventory.get_account(session, phone)
                    outcomes.file_telegram_freeze(session, account, str(exc), actor=owner)
                log.warning("possession.account_frozen", phone=phone, error=str(exc)[:160])
                return {
                    "phone": phone,
                    "others_before": None,
                    "ended": 0,
                    "others_after": None,
                    "alone": False,
                    "detail": f"Telegram says the account is frozen ({str(exc)[:120]}); filed",
                }
            if not session_revoked(exc):
                raise
            # The session is gone — somebody terminated every session on the account, or the
            # key is no longer registered. Not work to retry three times an hour, every hour:
            # it is a dead account, and verification is what records that (**D41**) and takes
            # the row out of the sweep's reach. Ten dead tasks on two numbers in one afternoon.
            with session_scope() as session:
                account = inventory.get_account(session, phone)
                from ..worker import enqueue

                enqueue(
                    session,
                    "verify_account",
                    {"phone": phone},
                    idempotency_key=f"verify:{phone}:{utcnow():%Y%m%d%H}",
                    account_id=account.id,
                )
            log.warning("possession.session_revoked", phone=phone, error=str(exc)[:160])
            return {
                "phone": phone,
                "others_before": None,
                "ended": 0,
                "others_after": None,
                "alone": False,
                "detail": f"the session is revoked ({str(exc)[:120]}); verification queued",
            }
        return result.as_dict()
    finally:
        if client is not None:
            await client.close()
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == phone))
            if account is not None:
                verification._release_lease(account)


def session_revoked(exc: BaseException | str) -> bool:
    """Telegram's own words for a session that no longer exists, as Telethon raises them.

    Also takes the text a clear's step recorded — ``"AuthKeyUnregisteredError: The key is not
    registered …"``, the adapter's ``f"{type(exc).__name__}: {exc}"`` — the way
    ``account_frozen`` does, because a step reports its refusal rather than raising it (§258).

    **And the gateway's own word for it**, ``SessionEnded`` (review **T6**). A key Telegram
    revokes *while we connect* — ``AUTH_KEY_DUPLICATED`` — never reaches a caller as a
    Telethon error: the adapter raises it in the gateway's words, so that no service handles
    a Telethon type. This knew Telethon's names only, so every caller that asks it read that
    answer as *not revoked*: a run blamed the exit and put the number back to sellable, and
    the tasks that dial one account failed three times into a dead task.
    """
    if isinstance(exc, BaseException):
        name = exc.__class__.__name__
    else:
        name = str(exc).split(":", 1)[0].strip()
    text = str(exc).lower()
    return (
        name
        in {
            "SessionRevokedError",
            "AuthKeyUnregisteredError",
            "AuthKeyInvalidError",
            "AuthKeyDuplicatedError",
            "UserDeactivatedError",
            "UserDeactivatedBanError",
            "SessionEnded",
        }
        or "authorization has been invalidated" in text
        or "key is not registered" in text
    )


def _queue_reset(session: Session, account: Account, reason: str) -> bool:
    """One open reset task per account. Says whether this call created it."""
    from ..worker import enqueue

    open_task = session.scalar(
        select(Task).where(
            Task.kind == "end_other_sessions",
            Task.account_id == account.id,
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    )
    if open_task is not None:
        return False
    enqueue(
        session,
        "end_other_sessions",
        {"phone": account.phone, "reason": reason},
        account_id=account.id,
    )
    return True


def sweep(session: Session, *, now: datetime | None = None) -> dict:
    """The hourly pass: release the *Waiting* accounts whose day is up, and queue the reset
    for every sellable account another device is still signed in to, once Telegram allows it.

    Two lists, one reason: a shared account should sell itself the moment it can, without a
    person remembering a date. Nothing dials here — each account gets its own task.

    A third list since 2026-11-11: the numbers **left alone** because a buyer has them
    (:func:`with_a_buyer`). *Held* is where a number in stock is kept and also where a
    handed-over one waits, and the reset used to be queued for both.

    A wait can end for such a number too. Then it ends in *held* and not on sale (2026-12-26).
    """
    from ..worker import enqueue

    now = now or utcnow()
    released: list[str] = []
    queued: list[str] = []
    left_alone: list[str] = []

    due = session.scalars(
        select(Account).where(
            Account.deleted_at.is_(None),
            Account.availability == Availability.QUARANTINED,
            Account.disposition == AccountDisposition.WAITING,
            Account.waiting_until.is_not(None),
            Account.waiting_until <= now,
        )
    ).all()
    for account in due:
        # Back on sale it would be dialled, and nothing asks about a number that is on sale. It
        # stays where it is until the buyer gives it back or a person releases it (**D140**).
        if inventory.who_has_it(account) is not None:
            left_alone.append(account.phone)
            continue
        # Nor does a date answer for a buyer (**D98**). The code went to one, nobody could read
        # what it said, and no person has said since that it does not have the number. On sale,
        # the next run could give it to a second buyer. So it is *held* again, where a release
        # asks first, and it is not dialled.
        offer = unanswered_offer(session, account)
        if offer is not None:
            hold_for_an_answer(
                session, account, offer, because="the wait is over", actor="scheduler"
            )
            left_alone.append(account.phone)
            continue
        # A cloud-password reset is not over on the day — Telegram has to be asked again, and
        # only its answer puts the account back. That task releases it (D59).
        if account.waiting_kind == "twofa_reset":
            from . import cloud_password

            if cloud_password.queue_reset(session, account, reason="the seven days are up"):
                queued.append(account.phone)
            continue
        inventory.set_availability(
            session,
            account,
            Availability.SELLABLE,
            reason="the waiting period ended",
            actor="scheduler",
        )
        released.append(account.phone)
        if (account.other_sessions or 0) > 0 and policy_on():
            if _queue_reset(session, account, "the waiting period ended"):
                queued.append(account.phone)
        else:
            enqueue(
                session,
                "verify_account",
                {"phone": account.phone},
                idempotency_key=f"verify:{account.phone}:{now:%Y%m%d%H}",
                account_id=account.id,
            )

    if policy_on():
        shared = session.scalars(
            select(Account).where(
                Account.deleted_at.is_(None),
                Account.availability.in_([Availability.SELLABLE, Availability.HELD]),
                Account.other_sessions > 0,
                # The reset is a dial, refused for an account with no exit (review T2): queued
                # here it would be refused every hour, for every such account.
                Account.proxy_id.is_not(None),
            )
        ).all()
        for account in shared:
            if account.phone in queued or account.phone in left_alone:
                continue
            if endable_at(account, now=now) is not None:
                continue
            if with_a_buyer(session, account) is not None:
                left_alone.append(account.phone)
                continue
            if _queue_reset(session, account, "the hourly sweep found another device"):
                queued.append(account.phone)

    if released or queued or left_alone:
        log.info(
            "possession.sweep",
            released=len(released),
            queued=len(queued),
            left_alone=len(left_alone),
        )
    return {"released": released, "queued": queued, "left_alone": left_alone}
