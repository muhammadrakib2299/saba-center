"""§211 — the run that opened a second client on a number somebody else was already on.

The operator started an automatic run from *Inventory → sellable*, and the console showed one
row: `+58424…984`, **Done**, **Failed**, *"could not connect through its exit: database is
locked"*, with a timeline one line long. The exit was fine. Nothing had been sent.

What actually happened is in `run.logs`. At 11:43:02 a `read_login_code` began on that number —
a hand sale the operator had just closed, whose code read the worker had already leased and so
was left to finish. At 11:44:00 run 24 picked the same number up (closing the hand sale had put
it back to `sellable`) and opened the account's own Telethon client on the same ``.session``
file. SQLite answers the second connection *"database is locked"*, and the offer died there.

Two guards should each have caught it and neither could:

* **The account lease.** Every dialler in the app takes it before it connects —
  `verify_account`, `read_login_code`, `scrub_account`, `end_other_sessions`,
  `conversation_scan`, `reset_cloud_password`. A run did not, and neither did the settlement
  that signs an account out. `verification.verify_lease_seconds` was written around this exact
  rule and says what is at stake: two clients on one session file can leave the file *corrupt*,
  which loses the account outright (**B23**, **I6**). A lock is the lucky outcome.
* **`worker.claim_one`.** Its docstring says it claims "the oldest due task whose account is
  not already leased", and it read *task* leases — so it could only see work that names one
  account. A `sell_run` names none, because a run is a batch.

So: a run holds each number for its turn and gives it back, settlement holds the number it is
about to sign out, and the queue reads the account lease as well as the task one.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, OfferState, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, Offer, SellRun
from app.server.services import buyers as buyers_service
from app.server.services import selling, settlement, verification
from app.server.worker import claim_one, enqueue
from tests.conftest import SELL_PHONE, script

CODE_READ = "read_login_code"


def _account(session) -> Account:
    return session.scalar(select(Account).where(Account.phone == SELL_PHONE))


def _allow_live(monkeypatch) -> str:
    """What the operator does deliberately before a live run, and the token it issues."""
    from app.server import config

    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    config.reset_settings_cache()
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=[SELL_PHONE])
    return token


def _somebody_else_is_on_it(seconds: int = 200) -> None:
    """A code read the worker has already leased — exactly what the operator left running."""
    with session_scope() as session:
        verification._acquire_lease(session, _account(session), CODE_READ, seconds=seconds)


# ------------------------------------------------------------------ the hold itself


def test_a_free_number_is_taken_and_the_offer_goes_on(selling_world) -> None:
    with session_scope() as session:
        account = _account(session)

        assert selling.hold_for_the_offer(session, account, "run 24").ok
        assert account.lease_owner == "run 24"
        assert account.lease_until > utcnow()


def test_a_number_somebody_else_is_on_stops_the_offer_and_names_them(selling_world) -> None:
    """The stop the operator needed and did not get. It says *who*, because "busy" with no name
    is a dead end — there is nothing to go and look at."""
    with session_scope() as session:
        account = _account(session)
        verification._acquire_lease(session, account, CODE_READ, seconds=200)

        check = selling.hold_for_the_offer(session, account, "run 24")

        assert not check.ok
        assert check.verdict is Verdict.SKIPPED_ALREADY_TRIED
        assert CODE_READ in check.detail
        assert account.lease_owner == CODE_READ, "and it did not take the hold anyway"


def test_the_same_run_may_take_its_own_hold_again(selling_world) -> None:
    """Settlement dials the same number straight after the offer. It is handed the run's own
    owner, so the second take renews the hold instead of being refused by it."""
    with session_scope() as session:
        account = _account(session)
        selling.hold_for_the_offer(session, account, "run 24")

        assert selling.hold_for_the_offer(session, account, "run 24").ok


def test_a_lapsed_hold_is_not_a_hold(selling_world) -> None:
    """Expiry is the backstop for a process that died mid-offer. Without it one crash would
    take a number out of inventory for good."""
    with session_scope() as session:
        account = _account(session)
        account.lease_owner = "run 23"
        account.lease_until = utcnow() - timedelta(seconds=1)

        assert selling.hold_for_the_offer(session, account, "run 24").ok
        assert account.lease_owner == "run 24"


# ------------------------------------------------------------------ giving it back


def test_the_number_is_given_back_by_whoever_holds_it(selling_world) -> None:
    with session_scope() as session:
        selling.hold_for_the_offer(session, _account(session), "run 24")

    verification.release_lease_held_by(SELL_PHONE, "run 24")

    with session_scope() as session:
        assert _account(session).lease_owner is None


def test_one_job_cannot_hand_away_the_number_another_one_holds(selling_world) -> None:
    """Why the release is owner-checked rather than a blind clear. A hold that lapsed mid-work
    can already have been taken by somebody else, and clearing it *then* is how two clients end
    up on one session file — the very thing the hold exists to prevent."""
    _somebody_else_is_on_it()

    verification.release_lease_held_by(SELL_PHONE, "run 24")

    with session_scope() as session:
        assert _account(session).lease_owner == CODE_READ, "still theirs"


# ------------------------------------------------------------------ through a real run


async def test_a_live_run_holds_the_number_while_it_dials_it(selling_world, monkeypatch) -> None:
    """The fix where it matters: at the moment the account's own client is opened the number is
    held, so anything else that wants to dial it is refused instead of colliding."""
    token = _allow_live(monkeypatch)
    script(selling_world, f"\U0001f389 Congrats +{SELL_PHONE} Add 1$")

    held: list[str | None] = []
    original = type(selling_world).account_session

    async def spy(self, credential):
        with session_scope() as session:
            held.append(_account(session).lease_owner)
        return await original(self, credential)

    monkeypatch.setattr(type(selling_world), "account_session", spy)

    await selling.run_offers(
        buyer_key="tglion", phones=[SELL_PHONE], dry_run=False, confirm_token=token
    )

    assert held, "the run never opened the account's own client"
    # Every dial — the offer's, and the sign-out's after it — under the run's own hold.
    assert all(owner is not None and owner.startswith("run ") for owner in held), held


async def test_a_live_run_gives_the_number_back_when_it_is_done(selling_world, monkeypatch) -> None:
    """The other half. A hold that outlives the run is a number nothing can verify, scan or read
    a code for until it lapses."""
    token = _allow_live(monkeypatch)
    script(selling_world, "unrecognised")

    await selling.run_offers(
        buyer_key="tglion", phones=[SELL_PHONE], dry_run=False, confirm_token=token
    )

    with session_scope() as session:
        account = _account(session)
        assert account.lease_owner is None
        assert account.lease_until is None


async def test_a_rehearsal_holds_nothing(selling_world) -> None:
    """A dry run opens no client, so it has nothing to protect — and holding the number through
    one would block the login-code read the operator is standing over, for a conversation that
    never happens."""
    script(selling_world, "unrecognised")

    await selling.run_offers(buyer_key="tglion", phones=[SELL_PHONE], dry_run=True)

    with session_scope() as session:
        assert _account(session).lease_owner is None


async def test_the_number_a_code_read_still_has_comes_back_skipped_not_failed(
    selling_world, monkeypatch
) -> None:
    """The operator's own case, end to end.

    A `read_login_code` the worker had already leased is still listening on the number when the
    run reaches it. Before: an offer that died on a lock, reported as an exit failure. Now a
    **Skipped** row that names the job to wait for, the number still sellable, and — because a
    pre-flight stop is an aborted row — **B6** has not spent it on this buyer either.
    """
    token = _allow_live(monkeypatch)
    script(selling_world, f"\U0001f389 Congrats +{SELL_PHONE} Add 1$")
    _somebody_else_is_on_it()

    outcome = await selling.run_offers(
        buyer_key="tglion", phones=[SELL_PHONE], dry_run=False, confirm_token=token
    )

    assert outcome.offers[0].verdict is Verdict.SKIPPED_ALREADY_TRIED
    assert not selling_world.sent, "not one message went out"
    with session_scope() as session:
        offer = session.scalar(select(Offer))
        assert offer.state is OfferState.ABORTED
        assert CODE_READ in (offer.error_detail or "")
        assert _account(session).availability is Availability.SELLABLE


# ------------------------------------------------------------------ the queue reads it too


def test_the_queue_leaves_a_number_a_run_is_dialling_alone(selling_world) -> None:
    """`claim_one` read task leases, and a `sell_run` carries no `account_id` — so the code read
    was claimed *while* the run was on the number. Now it waits its turn: still due, no attempt
    burned, no column of red."""
    with session_scope() as session:
        account = _account(session)
        verification._acquire_lease(session, account, "run 24", seconds=600)
        enqueue(session, CODE_READ, {"phone": SELL_PHONE}, account_id=account.id)

    with session_scope() as session:
        assert claim_one(session, owner="test", kinds=frozenset({CODE_READ})) is None


def test_and_claims_it_the_moment_the_run_lets_go(selling_world) -> None:
    """A wait, not a wall."""
    with session_scope() as session:
        account = _account(session)
        verification._acquire_lease(session, account, "run 24", seconds=600)
        task = enqueue(session, CODE_READ, {"phone": SELL_PHONE}, account_id=account.id)
        task_id = task.id

    verification.release_lease_held_by(SELL_PHONE, "run 24")

    with session_scope() as session:
        claimed = claim_one(session, owner="test", kinds=frozenset({CODE_READ}))
        assert claimed is not None and claimed.id == task_id


def test_a_power_cut_does_not_take_the_number_with_it(selling_world) -> None:
    """The hold is given back in a ``finally``, so only a process that *dies* leaves one — and
    on this machine that is a power cut, not a rarity. Nothing can be dialling before the app
    has started, so startup gives every held number back; without this the operator would come
    back up to a number the queue would not touch and a run would refuse to offer, for as long
    as twenty-two minutes, with no way to see why."""
    from app.server.worker import recover_stale_leases

    with session_scope() as session:
        # A live hold, expiry well in the future: exactly what a run interrupted mid-offer
        # leaves behind.
        verification._acquire_lease(session, _account(session), "run 24", seconds=1320)

    recover_stale_leases()

    with session_scope() as session:
        account = _account(session)
        assert account.lease_owner is None
        assert account.lease_until is None
        assert selling.hold_for_the_offer(session, account, "run 25").ok, "and it can be sold"


# --------------------------------------------------------- and it stops blaming the exit


def test_a_locked_session_file_is_not_an_exit_fault() -> None:
    """The sentence the operator was actually shown. The exit had nothing to do with it, and
    being sent to the proxy page for it is a wasted afternoon."""
    import sqlite3

    said = selling._why_the_dial_failed(sqlite3.OperationalError("database is locked"))

    assert "exit" not in said
    assert "session file was locked" in said


def test_a_real_exit_failure_still_says_so() -> None:
    """The common case is unchanged — it is the exit far more often than not."""
    said = selling._why_the_dial_failed(OSError("Connection refused"))

    assert said.startswith("could not connect through its exit:")
    assert "Connection refused" in said


# ------------------------------------------------------------------ settlement holds it too


async def test_signing_out_a_number_somebody_else_is_on_is_refused_with_nothing_written(
    selling_world, monkeypatch
) -> None:
    """The same hole in the most destructive path there is. `settle` opens a client to
    `log_out`, and racing another one on that session file risks the file — and the account
    with it.

    Refused *before* the sale is written, so nothing is left half-done: it can be settled again
    the moment the other job lets go.
    """
    _allow_live(monkeypatch)
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        account = _account(session)
        run = SellRun(
            buyer_id=buyer.id,
            state="running",
            dry_run=False,
            params={"phones": [SELL_PHONE]},
            confirm_token_hash="hashed",
        )
        session.add(run)
        session.flush()
        offer = Offer(
            run_id=run.id,
            account_id=account.id,
            account_phone=SELL_PHONE,
            buyer_id=buyer.id,
            state=OfferState.CLASSIFIED,
            verdict=Verdict.SOLD,
            price_cents=100,
            dry_run=False,
            price_source="bot_field",
        )
        session.add(offer)
        session.flush()
        offer_id = offer.id
    _somebody_else_is_on_it()

    with pytest.raises(settlement.SettlementRefused) as refused:
        await settlement.settle(offer_id)

    assert refused.value.code == "settlement.account_in_use"
    assert CODE_READ in str(refused.value)
    with session_scope() as session:
        assert session.get(Offer, offer_id).state is OfferState.CLASSIFIED, "not started"
        assert _account(session).availability is not Availability.SOLD
