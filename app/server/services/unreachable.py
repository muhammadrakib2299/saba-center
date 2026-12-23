"""Accounts Telegram could not be reached for: retried by the app, proposed to a person once.

The manual-work audit's item 3 (§255, built in §260). Over eleven days on the operator's other
machine verification ended *unreachable* **482** times, **96** accounts sat at *unknown*
liveness, and **240** unverified accounts were marked dead by hand ahead of any verdict — 126 of
which Telegram later refused, so the call was right, and 98 of which were still unreachable when
the audit ran. On the laptop all **86** accounts at *unknown* are the same shape.

*Unreachable* is a fact about the network, not the account (**D41**), so the retrying is the
app's. The verdict *dead* is not — an unreachable account may be alive — so the app's part ends
in **one** proposal with the evidence, where there used to be a click per account:

* **The streak** — three columns on the account, written by verification (a miss starts or
  extends it, any answer ends it) and by the re-proxy (a fresh exit that finds no working exit
  moves the clock and charges no attempt).
* **The ladder** — :func:`sweep`, hourly: a re-verify for each account in a streak whose wait
  is up — 1h after the first miss, then 3h, 6h, 12h, then daily — for :data:`GIVE_UP_AFTER`
  from the streak's start. **Through the exit it is on while that exit answers, and through a
  fresh one only when it does not** (review T1, 2026-11-11): a miss is the exit's, Telegram's
  flood wait or Telegram's silence, and a new IP mends only the first. **Not before Telegram's
  own time** when the miss was a wait it named (``accounts.flood_until``, review T3), and
  never through a new exit for that miss. An account marked dead
  **by hand** is retried too, inside the same window: a late *alive* clears a hand-dead fate
  and puts the number back (**D69**), so a retry can only recover stock.
* **The proposal** — :func:`proposal`: still in the pool after :data:`PROPOSE_AFTER` and
  :data:`PROPOSE_MIN_ATTEMPTS` real attempts. :func:`mark_dead` is the one act a person makes on
  it, and it checks every number again at the moment it is pressed.

Nothing here dials. The ladder queues ``reproxy_and_verify``, one task per account, exactly as
the other sweeps queue theirs.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, not_, or_, select
from sqlalchemy.orm import Session

from ..domain.errors import ValidationError
from ..domain.phones import mask
from ..domain.states import AccountDisposition, Availability, TaskState
from ..infra.db import in_parts, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Task
from . import app_settings, audit, inventory

log = get_logger("unreachable")

#: How long the ladder waits after each miss: the first, the second, … and then daily.
BACKOFF: tuple[timedelta, ...] = (
    timedelta(hours=1),
    timedelta(hours=3),
    timedelta(hours=6),
    timedelta(hours=12),
    timedelta(hours=24),
)

#: A streak older than this is proposed to a person, if it has the attempts behind it.
PROPOSE_AFTER = timedelta(days=7)

#: Real attempts — dials through an exit that got no answer — before a proposal can name it.
#: A week of *no working exit* is the provider's outage, not evidence about the account.
PROPOSE_MIN_ATTEMPTS = 3

#: When the ladder stops. Past this Telegram has had two weeks of retries to answer, and the
#: number is either proposed, decided, or waiting on the Fresh exit button.
GIVE_UP_AFTER = timedelta(days=14)

#: How many accounts one pass queues. The verify lane is a few wide and every one of these is
#: a kookeey session composed, probed and dialled; a backlog drains over hours, not in a burst.
SWEEP_LIMIT = 20

#: The work that is already an answer on its way — the ladder never queues beside it.
_DIALS = ("verify_account", "reproxy_and_verify")


def automatic() -> bool:
    """App settings → Workers → *Fix stuck accounts automatically* (**D175**)."""
    return bool(app_settings.value("retry_unreachable_accounts"))


def wait_after(attempts: int) -> timedelta:
    """The back-off after ``attempts`` misses."""
    return BACKOFF[min(max(attempts, 1), len(BACKOFF)) - 1]


def _in_a_streak():
    """Every account the ladder may dial: in a streak, dialable, and not somebody else's.

    Not a sold account (terminal), not one offered right now (a run or a hand sale is on it),
    not a row with no credentials (§258), and of the set-aside ones only those marked **dead**
    — the fate a Telegram answer overturns. A frozen, banned, deleted, waiting or duplicate row
    is a decision a retry cannot improve on, and a ``locked_2fa`` one is the 2FA path's. Nor one
    a buyer has (**D140**): that dial can end the buyer's own session.
    """
    return and_(
        Account.deleted_at.is_(None),
        Account.unreachable_since.is_not(None),
        Account.api_id.is_not(None),
        Account.api_id != 0,
        Account.api_hash_enc.is_not(None),
        or_(
            Account.availability.in_(
                [Availability.UNVERIFIED, Availability.SELLABLE, Availability.HELD]
            ),
            and_(
                Account.availability == Availability.QUARANTINED,
                Account.disposition == AccountDisposition.DEAD,
            ),
        ),
        not_(inventory.is_a_buyers()),
    )


#: The availabilities the ladder dials — `_in_a_streak`'s set, for one row in memory.
_IN_THE_POOL = (Availability.UNVERIFIED, Availability.SELLABLE, Availability.HELD)


def next_try_at(account: Account, *, now: datetime | None = None) -> datetime | None:
    """When the ladder asks Telegram about this account again by itself — ``None`` if it will not.

    What a stuck row says on Inventory (**D175**: an automatic behaviour needs a state a person
    can see). One word, *unreachable*, covered three different rows: one the app tries again in
    ten minutes, one whose fourteen days are over, and one on an installation where the switch
    is off — and it is the word that sends a person to *Try a fresh exit*.

    :func:`_in_a_streak` and :func:`due`, restated for one row already in memory, so a page of
    fifty asks only about the rows in a streak: in one that has not run out, something the ladder may dial, the
    switch on. The moment is the last try plus the wait for that many misses, or the end of a
    wait Telegram named when that is later (review T3) — the two clocks :func:`due` obeys. The
    pass is hourly, so the dial follows within the hour after it.
    """
    if account.unreachable_since is None or account.deleted_at is not None:
        return None
    if not account.dialable:
        return None
    in_the_pool = account.availability in _IN_THE_POOL
    hand_dead = (
        account.availability is Availability.QUARANTINED
        and account.disposition is AccountDisposition.DEAD
    )
    if not (in_the_pool or hand_dead):
        return None
    now = now or utcnow()
    if account.unreachable_since <= now - GIVE_UP_AFTER:
        return None
    if not automatic():
        return None
    # Last, because it is the one question here that costs a query: only a row the ladder would
    # dial asks it, and not one that is for sale.
    if inventory.who_has_it(account) is not None:
        return None
    at = (
        account.unreachable_last_at + wait_after(account.unreachable_attempts)
        if account.unreachable_last_at is not None
        else now
    )
    if account.flood_until is not None and account.flood_until > at:
        return account.flood_until
    return at


def _dialling(session: Session, account_ids: list[int]) -> set[int]:
    """Which of these already have a verify or a re-proxy queued or running."""
    busy: set[int] = set()
    for part in in_parts(account_ids):  # every account in a streak is not one question (D264)
        busy.update(
            session.scalars(
                select(Task.account_id).where(
                    Task.kind.in_(_DIALS),
                    Task.account_id.in_(part),
                    Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
                )
            )
        )
    return busy


def due(session: Session, *, now: datetime | None = None) -> list[Account]:
    """The accounts whose wait is up, oldest try first. Nothing queued, nothing dialled."""
    now = now or utcnow()
    candidates = list(
        session.scalars(
            select(Account)
            .where(_in_a_streak(), Account.unreachable_since > now - GIVE_UP_AFTER)
            .order_by(Account.unreachable_last_at.is_not(None), Account.unreachable_last_at)
        )
    )
    busy = _dialling(session, [account.id for account in candidates])
    return [
        account
        for account in candidates
        if account.id not in busy
        # Telegram's clock outranks the ladder's (review T3): its first step is an hour, and a
        # wait Telegram named can be longer. Asking inside it is how a wait grows.
        and account.flood_wait_left(now) == 0
        and (
            account.unreachable_last_at is None
            or now - account.unreachable_last_at >= wait_after(account.unreachable_attempts)
        )
    ]


def sweep(session: Session, *, now: datetime | None = None, limit: int = SWEEP_LIMIT) -> dict:
    """The hourly ``unreachable_sweep``: queue a re-verify for every account whose wait is up,
    with a fresh exit when the one it is on has stopped answering (``reproxy_and_verify`` asks
    it first). Returns ``{queued, skipped}``."""
    from ..worker import enqueue

    if not automatic():
        return {"queued": [], "skipped": "switched off"}
    now = now or utcnow()
    queued: list[str] = []
    for account in due(session, now=now)[:limit]:
        enqueue(
            session,
            "reproxy_and_verify",
            {"phone": account.phone, "reason": "the unreachable ladder"},
            account_id=account.id,
        )
        # The clock moves when the try is *asked for*, so a task that sits in a busy lane is not
        # asked for again next hour; the dial writes its own time over this when it runs.
        account.unreachable_last_at = now
        queued.append(account.phone)
    if queued:
        log.info("unreachable.sweep", queued=len(queued))
    return {"queued": queued, "skipped": ""}


def proposal(session: Session, *, now: datetime | None = None) -> list[Account]:
    """The accounts to put to a person: a week of misses, still in the pool.

    The hand-dead ones are not here — somebody has already decided them — and the ladder goes
    on asking Telegram about them regardless, inside its fourteen days.
    """
    now = now or utcnow()
    return list(
        session.scalars(
            select(Account)
            .where(
                _in_a_streak(),
                Account.availability.in_(
                    [Availability.UNVERIFIED, Availability.SELLABLE, Availability.HELD]
                ),
                Account.unreachable_since <= now - PROPOSE_AFTER,
                Account.unreachable_attempts >= PROPOSE_MIN_ATTEMPTS,
            )
            .order_by(Account.unreachable_since, Account.id)
        )
    )


def mark_dead(
    session: Session, phones: list[str], *, actor: str, now: datetime | None = None
) -> dict:
    """The person's answer to the proposal: these are dead. Returns ``{marked, skipped}``.

    **Every number is checked again now**, against the proposal as it stands at the moment the
    button is pressed rather than the list the screen was drawn from: Telegram may have answered
    in between, and a number that signed in must not be filed dead by a list a minute old. It is
    set aside as ``dead`` with the evidence on the row — the same fate the drawer's *Dead* files,
    reversed the same way (release, or a later *alive*, **D69**).
    """
    if not phones:
        raise ValidationError("Name at least one account to mark dead.")
    now = now or utcnow()
    standing = {account.phone: account for account in proposal(session, now=now)}
    marked: list[str] = []
    skipped: list[dict] = []
    for phone in dict.fromkeys(phones):
        account = standing.get(phone)
        if account is None:
            skipped.append(
                {
                    "phone": phone,
                    "reason": (
                        f"{mask(phone)} is no longer on the list — Telegram may have answered "
                        "since, or it was decided another way."
                    ),
                }
            )
            continue
        days = (now - account.unreachable_since).days
        tries = account.unreachable_attempts
        line = (
            f"{now:%Y-%m-%d %H:%M}Z — Marked dead by {actor}: no answer from Telegram in "
            f"{days} days, {tries} attempts"
        )
        existing = (account.notes or "").rstrip()
        account.notes = f"{existing}\n{line}" if existing else line
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            reason=f"unreachable for {days} days through {tries} attempts",
            disposition=AccountDisposition.DEAD,
            actor=actor,
        )
        marked.append(phone)
    if marked:
        audit.record(
            session,
            action="accounts.unreachable_marked_dead",
            actor=actor,
            entity_type="account",
            entity_id=",".join(marked)[:120],
            after={"marked": marked, "skipped": len(skipped)},
        )
    return {"marked": marked, "skipped": skipped}
