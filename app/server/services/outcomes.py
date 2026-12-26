"""Where a number goes when a run could not sell it — and the buyer's own words on the row.

A run used to end and leave almost nothing behind. Nine of the ten things a buyer can say
about a number put it straight back in the sellable pool with no fate and no note, so the next
run offered a deleted account to the next buyer, and the operator's only record of *"❄️ - The
account is frozen by the company"* was a transcript behind an offer id. One path did it
properly — **D62**, a spam refusal arriving after the hand-over — and that path is the shape
this module generalises.

**The rule.** After every offer, the buyer's reply is read once more and the number is filed
where that reply says it belongs, with a dated line in the buyer's own words appended to the
account's note. The note is what the *Note* column on the Inventory table draws, so what
happened to a number is on the row, not two clicks inside a drawer.

**Only the number's own faults leave the pool** (operator's decision, 2026-09-10). Frozen,
deleted, spam-limited and cloud-password-refused are properties of the account: it will be
refused the same way tomorrow, so it is set aside with a fate. *This country is full*, *you
still have an active session* and *the bot is under maintenance* are not — the first is the
buyer's business, the second is ours, the third is nobody's — and a number set aside for one of
those is stock removed from sale for a reason that will not survive the hour. Those get the
note and stay sellable.

**A duplicate is filed the moment a buyer says it** (operator's decision, 2026-09-15, §239 —
reversing the same day's *wait for the last buyer*). *"Number already exists"* means *this*
buyer has seen the number, and for five days the rule kept such a number in the pool while
another buyer pricing its country had not been offered it. What that looked like on the
operator's stock: the buyers "left to try" were the two hand-sale-only bots, so the number sat
in *Active* reading *2 buyers left to try*, was never tried, and was picked for the same
buyer again. Now it goes to the **Duplicate** tab at once; the note names who said it and which
buyers have not seen it, so *Release* — which puts it straight back — is an informed click.

Nothing here signs anything out, and nothing here touches a `sold` account: settlement is the
one door (**B7**, **I3**), and a number that reached this module did not sell.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.buyer_messages import BuyerEvent, EventKind
from ..domain.states import AccountDisposition, AccountEventKind, Availability, Transport
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Buyer, BuyerCountryPrice, CountryCapacity
from . import audit, inventory
from .pricing import DEFAULT_MAX_AGE

log = get_logger("outcomes")


@dataclass(frozen=True, slots=True)
class Outcome:
    """What one buyer reply means for the number it was about.

    ``disposition`` and ``availability`` are ``None`` together for the replies that are not
    about the account at all — the number stays exactly where it was and only the note is
    written. ``words`` is the phrase the note uses, in the operator's vocabulary rather than
    the buyer's: the buyer's own sentence is quoted after it.
    """

    words: str
    availability: Availability | None = None
    disposition: AccountDisposition | None = None

    @property
    def leaves_pool(self) -> bool:
        return self.availability is not None


#: The buyer refused the *number*, and would refuse it again tomorrow.
_FROZEN = Outcome(
    "frozen — the buyer will not take it", Availability.QUARANTINED, AccountDisposition.FROZEN
)
_BANNED = Outcome("banned at Telegram", Availability.QUARANTINED, AccountDisposition.BANNED)
_BANNED_WORD = re.compile(r"\bbanned\b", re.IGNORECASE)
_SPAM = Outcome("spam-limited at Telegram", Availability.QUARANTINED, AccountDisposition.FROZEN)
_DELETED = Outcome("the account is deleted", Availability.QUARANTINED, AccountDisposition.DELETED)
#: A cloud password we hold cannot be sent to a buyer that wants it *removed*, and a buyer that
#: asks for one we do not have cannot be answered either. Both end in the 2FA bucket, which is
#: an availability rather than a fate — the account is fine, it is the password that is in the
#: way, and clearing it (the drawer's seven-day reset, **D59**) puts the number straight back.
_TWO_FA = Outcome("a cloud password is in the way", Availability.LOCKED_2FA)

#: How much of a buyer's own sentence a note carries. See :func:`note_line` for why 56.
_SAID_MAX = 56

#: Nothing about the number: it stays sellable and the note says what was said.
_NOT_THE_NUMBER = {
    EventKind.FULL: Outcome("the buyer has stopped taking this country for now"),
    EventKind.BLOCKED: Outcome("our own session was still live, so the buyer could not verify"),
}

#: One reply, one destination. Keyed on the **event** rather than on the verdict, because the
#: verdict cannot tell these apart: a freeze, a deletion and a spam limit are all `rejected`,
#: and they are three different buckets. Markers decide what a run *does*; the buyer's own
#: format decides where the number belongs afterwards.
_BY_KIND: dict[EventKind, Outcome] = {
    EventKind.FROZEN: _FROZEN,
    EventKind.DELETED: _DELETED,
    EventKind.SECRET_REQUIRED: _TWO_FA,
    EventKind.TWO_STEP_REFUSED: _TWO_FA,
    **_NOT_THE_NUMBER,
}


def outcome_for(event: BuyerEvent | None) -> Outcome | None:
    """Where this reply puts the number, or ``None`` when it says nothing about one.

    ``DUPLICATE`` is deliberately absent from the table: it is the one answer that depends on
    something other than the reply — whether any buyer is left — so it has :func:`duplicate_outcome`
    of its own. ``SOLD``, ``RECEIVED`` and ``CODE_REQUESTED`` are absent because a number that
    reached any of them did not end up here.
    """
    if event is None:
        return None
    if event.kind is EventKind.REJECTED:
        # `refusals.is_spam` reads the same prefix, so one sentence files to one bucket
        # whichever of the three buyers said it and whichever path read it.
        if event.detail.startswith("refused as spam"):
            return _SPAM
        # A buyer that says the number is *banned* — the word, not three letters of it: a
        # substring test read "Bangladesh" and "abandoned" as bans, and "delete" anywhere in a
        # reply as a deleted account, which has an event of its own (`EventKind.DELETED`).
        if _BANNED_WORD.search(event.detail or "") or _BANNED_WORD.search(event.raw or ""):
            return _BANNED
        return _FROZEN
    if event.kind is EventKind.UNAVAILABLE:
        # Nothing about the number, and two reasons for it: the event says which.
        return Outcome(event.detail or "the buyer was not taking numbers")
    return _BY_KIND.get(event.kind)


def priced_buyers_for(session: Session, account: Account) -> list[tuple[int, str]]:
    """Every active buyer publishing a live, open price for this account's country.

    Kept apart from :func:`buyers_left_for` because *nobody prices this country* and *everybody
    who prices it has refused it* are opposite facts that both come back as an empty list, and
    reading the first as the second is what turns a number nobody has offered anywhere into a
    duplicate.
    """
    if not account.country_iso:
        return []
    return [
        (buyer_id, key)
        for buyer_id, key in session.execute(
            select(Buyer.id, Buyer.key)
            .join(BuyerCountryPrice, BuyerCountryPrice.buyer_id == Buyer.id)
            .where(
                Buyer.active.is_(True),
                BuyerCountryPrice.country_iso == account.country_iso,
                BuyerCountryPrice.delisted_at.is_(None),
                BuyerCountryPrice.capacity != "full",
            )
        ).all()
    ]


def runnable_buyers_for(session: Session, account: Account) -> list[tuple[int, str]]:
    """Of the buyers publishing a price for this country, the ones a **run could actually
    try** right now.

    :func:`priced_buyers_for` answers a question about the market — *who pays for this
    country* — and that is not the question a *Release* click turns on. The Duplicate note it
    fed named buyers no run could reach, which is the very defect **D85** cites as its reason
    for reversing D73: on the operator's stock the "buyers left to try" were the two
    hand-sale-only bots, so the number sat reading *2 buyers left to try*, was never tried,
    and came round to the same buyer again.

    So this asks what the run asks, in the run's own order:

    * the buyer can be run at all — live runs on, a pinned peer, a settlement path and a
      script. `_preflight` refuses each of these by name, and NewOne Receiver is every one of
      them at once: `live_runs_enabled`, and a mini app with no dialogue (**D20**).
    * the country is not shut for that buyer — the buyer's own *Full*, **or** the operator's
      close (§242), which `buyers_left_for` could not see at all because it never read
      `country_capacity`.
    * the price is fresh enough to route on, the same `DEFAULT_MAX_AGE` `readiness.for_account`
      applies three lines from where it names the best buyer.
    """
    if not account.country_iso:
        return []
    iso = account.country_iso
    now = utcnow()
    shut = {
        row.buyer_id
        for row in session.scalars(
            select(CountryCapacity).where(CountryCapacity.country_iso == iso)
        )
        if row.shut(now)
    }
    fresh_since = now - DEFAULT_MAX_AGE
    out: list[tuple[int, str]] = []
    for buyer, price in session.execute(
        select(Buyer, BuyerCountryPrice)
        .join(BuyerCountryPrice, BuyerCountryPrice.buyer_id == Buyer.id)
        .where(
            Buyer.active.is_(True),
            Buyer.live_runs_enabled.is_(True),
            Buyer.supports_automated_settlement.is_(True),
            Buyer.peer_id.is_not(None),
            BuyerCountryPrice.country_iso == iso,
            BuyerCountryPrice.delisted_at.is_(None),
            BuyerCountryPrice.capacity != "full",
        )
    ).all():
        if buyer.id in shut:
            continue
        if not (buyer.dialogue or []) and buyer.transport is not Transport.MINI_APP:
            continue
        if price.observed_at < fresh_since:
            continue
        out.append((buyer.id, buyer.key))
    return out


def _seen_by(session: Session, account: Account) -> set[int]:
    """The buyers that have seen this number, asked the way the run's pre-flight asks (**B6**)."""
    from . import hub_offers
    from .selling import buyers_that_saw

    local = buyers_that_saw(session, [account.phone]).get(account.phone, set())
    remote = hub_offers.other_computer_buyers(session, [account.phone]).get(account.phone, set())
    return set(local) | set(remote)


def buyers_left_for(
    session: Session, account: Account, *, exclude_buyer_id: int | None = None
) -> list[str]:
    """Which buyers a run could still be started for with this number — reachable, open for
    its country, priced freshly enough to route on, and not already spent on it.

    The same questions the run's own pre-flight asks (**B6**, **B27**, §242), asked here about
    *every* buyer rather than about the one in hand. An account with no country resolves to an
    empty list: nothing can be routed without one, so there is no next buyer to wait for.
    """
    rows = runnable_buyers_for(session, account)
    # Spent already, by the run's own rule (`selling.buyers_that_saw`): an offer of this
    # *number* that reached the buyer. Not a `country_full` or a `stopped` one — the run never
    # asked — and not a pre-flight stop, which sent nothing. This asked by `account_id` and
    # counted the stops, so a number stopped once at pre-flight had no buyers left for good,
    # and a sale rebuilt from a buyer's chat (no account row on its offer) was not counted.
    spent = set(_seen_by(session, account))
    if exclude_buyer_id is not None:
        spent.add(exclude_buyer_id)
    return sorted(key for buyer_id, key in rows if buyer_id not in spent)


def duplicate_outcome(session: Session, account: Account, *, buyer_id: int) -> Outcome:
    """*Number already exists* — filed as **Duplicate** the moment a buyer says it (§239).

    The words carry the one fact a release needs: which buyers a run could still be started
    for with this number. Since §239 that note is the *only* information behind the Release
    click, so it has to name buyers the run would actually accept — :func:`buyers_left_for`
    asks what `_preflight` asks (**B6**, **B27**, §242) rather than merely who publishes a
    price. Named by display name, because the note is read on the row and a key is not a name.

    **Four answers, because an empty list has four meanings** and three of them used to come
    back as *every buyer for this country has seen it*: nobody else prices the country at all;
    everybody who does has been offered it; or somebody does, has not seen it, and cannot be
    run right now — a country the operator closed, a buyer's *Full*, a price too old to route
    on, a bot with no script. The last one is the one worth saying, because it is the one that
    changes on its own.
    """
    left = buyers_left_for(session, account, exclude_buyer_id=buyer_id)
    if left:
        names = dict(
            session.execute(select(Buyer.key, Buyer.display_name).where(Buyer.key.in_(left))).all()
        )
        return Outcome(
            "already sent — not yet: " + ", ".join(names.get(key, key) for key in left),
            Availability.QUARANTINED,
            AccountDisposition.DUPLICATE,
        )

    others = [other for other, _ in priced_buyers_for(session, account) if other != buyer_id]
    if not others:
        words = "already sent — nobody else prices this country"
    else:
        spent = _seen_by(session, account)
        unspent = [other for other in others if other not in spent]
        if not unspent:
            words = "already sent — every buyer for this country has seen it"
        else:
            # Somebody prices it and has not seen it, and no run can reach them: live runs
            # off, a mini app, no script, a country shut, a price too old to route on. That
            # is not *every buyer has seen it*, and it is not *release it for a run* either —
            # it is a hand sale, which is the one thing the operator can still do about it.
            names = dict(
                session.execute(
                    select(Buyer.id, Buyer.display_name).where(Buyer.id.in_(unspent))
                ).all()
            )
            words = "already sent — by hand only: " + ", ".join(
                names.get(other, str(other))
                for other in sorted(unspent, key=lambda i: names.get(i, ""))
            )
    return Outcome(words, Availability.QUARANTINED, AccountDisposition.DUPLICATE)


def note_line(
    buyer_name: str, outcome: Outcome, event: BuyerEvent | None, *, when: datetime
) -> str:
    """One dated line for the account's note, in the operator's words and then the buyer's.

    The buyer's sentence is quoted rather than paraphrased: it is the evidence, it is what a
    marker would be written against, and a paraphrase of a bot's own wording is the thing this
    app exists not to do. Newlines inside it are flattened so one reply stays one line.

    **The quote has to earn its place** (2026-09-15, at the operator's request: the notes were
    "too much big"). Measured on this installation first — 1,011 note lines, median **55**
    characters, and only **39** over eighty. The median was never the problem; the tail was,
    and the tail is one buyer: TG GET answers a cloud password with a hundred characters of
    apology, *"❕- Sorry, you must cancel two-step verification before adding the account due
    to tight restrictions."*, while `outcome.words` immediately before it already says *a cloud
    password is in the way*. That note was 163 characters to say one thing twice.

    So a reply is quoted **whole or not at all**, and only when it fits in 56. Not truncated:
    a half-sentence ending in an ellipsis is the worst of both — still long, no longer exact,
    and no longer the thing a marker could be written against. The verdicts that *are* the
    whole message stay untouched, because they are short by nature — TG-Lion's *"👎 Number
    already exists"* (23) and *"🔴 Deleted +… No Add"* (30). The ones that go were boilerplate
    restating the verdict beside them.

    Nothing is lost. The reply is in `buyer_messages` in full and in the offer's transcript,
    which is where reconciliation reads it from (**§207**) and where evidence belongs; the note
    names the buyer, which is the pointer to the chat it was said in.
    """
    said = " ".join((event.raw if event else "").split())
    quoted = f' — "{said}"' if said and len(said) <= _SAID_MAX else ""
    return f"{when:%Y-%m-%d %H:%M}Z — {buyer_name}: {outcome.words}{quoted}"


def file_telegram_freeze(
    session: Session, account: Account, sentence: str, *, actor: str = "worker"
) -> bool:
    """Telegram refuses a call because the **account** is frozen: file that, with its own words.

    Not a buyer's verdict, so it does not go through :func:`file_outcome` — but it lands in the
    same bucket, because ``AccountDisposition.FROZEN`` already means both: *"Refused as frozen …
    **or Telegram's own account freeze**"*. So the tab, the filter and the Status column need no
    new word for it.

    This is **D69**'s argument applied to a third verdict. Telegram's refusal at verification
    already files `dead` and `banned` rather than leaving a person to read it off a failed task;
    a freeze is the same kind of answer arriving down a different call. Before §222/§224 it
    arrived as an exception, burned three attempts, died silently, and left the account exactly
    where it was — which is how one number collected six dead tasks and six clicks.

    Returns whether anything moved. A number already filed as frozen is left alone, so a sweep
    over old dead tasks can run as often as it likes.
    """
    if (
        account.availability is Availability.QUARANTINED
        and account.disposition is AccountDisposition.FROZEN
    ):
        return False
    # 160 was the widest note this app wrote. Telethon's exception text is a sentence and a
    # half — "You tried to use a method that is not available for frozen accounts (caused by
    # ResetPasswordRequest)" — of which only the first clause is the fact.
    #
    # So the *clause* is kept whole and the parenthetical goes, unlike a buyer's reply in
    # `note_line`: there is no `outcome.words` beside this one saying the same thing in our
    # vocabulary, so the sentence *is* the note. §231 applied `_SAID_MAX` here too, and the
    # sixty-six characters of that clause were cut at fifty-six — to "…not available for
    # froz…", which drops the one word the note exists to carry. The whole string stays on
    # the task row's `last_error`.
    said = " ".join(str(sentence).split())
    said = said.split(" (caused by", 1)[0].rstrip()
    line = f"{utcnow():%Y-%m-%d %H:%M}Z — Telegram: {said}"
    account.notes = f"{account.notes.rstrip()}\n{line}" if account.notes else line
    inventory.set_availability(
        session,
        account,
        Availability.QUARANTINED,
        reason="Telegram refuses this call while the account is frozen",
        disposition=AccountDisposition.FROZEN,
        actor=actor,
    )
    log.info("account.frozen_by_telegram", phone=account.phone)
    return True


def file_outcome(
    session: Session,
    account: Account,
    *,
    buyer_name: str,
    outcome: Outcome,
    event: BuyerEvent | None,
    when: datetime | None = None,
    actor: str = "run",
    offer_id: int | None = None,
) -> bool:
    """Write the note, and move the number if this outcome moves it. Says whether it moved.

    **The note is appended, never overwritten.** It shares the field with whatever the operator
    typed there themselves, and losing an operator's own note to a bot's sentence would be the
    worst possible trade. The same rule `refuse_after_handover` has followed since **D62**.

    **A sold account is not touched at all.** Nothing that reached here sold, but a read-back
    can arrive after a settlement has already moved the row, and this must never be the thing
    that takes a number out of `sold`.
    """
    when = when or utcnow()
    if account.availability is Availability.SOLD:
        return False

    line = note_line(buyer_name, outcome, event, when=when)
    account.notes = f"{account.notes.rstrip()}\n{line}" if account.notes else line
    account.updated_at = when

    if not outcome.leaves_pool:
        return False
    if account.availability is outcome.availability and account.disposition is outcome.disposition:
        return False

    previous, previous_disposition = account.availability, account.disposition
    account.availability = outcome.availability
    account.disposition = outcome.disposition
    account.held_reason = None
    account.waiting_until = None
    account.waiting_kind = None
    audit.account_event(
        session,
        account_id=account.id,
        # `held` for the 2FA bucket: the account is out of the pool and nothing is wrong with
        # it — the password is what is in the way, and clearing it puts the number straight
        # back. There is no kind that means "locked on 2FA", and inventing one would put a
        # word in the timeline that no other screen knows.
        kind=(
            AccountEventKind.QUARANTINED
            if outcome.availability is Availability.QUARANTINED
            else AccountEventKind.HELD
        ),
        from_state=previous.value,
        to_state=outcome.availability.value,
        actor=actor,
        detail={
            "disposition": outcome.disposition.value if outcome.disposition else None,
            "reason": line,
            "offer_id": offer_id,
        },
    )
    audit.record(
        session,
        action="account.filed_by_buyer",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        before={
            "availability": previous.value,
            "disposition": previous_disposition.value if previous_disposition else None,
        },
        after={
            "availability": outcome.availability.value,
            "disposition": outcome.disposition.value if outcome.disposition else None,
            "reason": line,
        },
    )
    log.info(
        "outcome.filed",
        phone=account.phone,
        buyer=buyer_name,
        availability=outcome.availability.value,
        disposition=outcome.disposition.value if outcome.disposition else None,
    )
    return True
