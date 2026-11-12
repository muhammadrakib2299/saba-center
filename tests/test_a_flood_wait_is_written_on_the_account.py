# ruff: noqa: F811 — see the import of `env` below
"""A wait Telegram asks of a stock account is written on the account, and nothing dials into it.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **T3**). The operator's own
accounts have had a cool-down column since 2026-09-08 (`sellers._note_flood_wait`): Telegram
names a wait, the wait is written on the account, and the next run waits it out instead of
meeting the same wall. A *stock* account had no such column, so its wait was known for the
length of one function call and then forgotten:

* **A verify** filed it as *unreachable* — the word for an exit that did not answer — and the
  row then read *"fix the exit, then re-verify"* about an exit that had just carried the answer.
* **A run** wrote *"could not connect through its exit"* on the offer and put the number
  straight back to *sellable*. An aborted offer does not count as offered (**B6**), so the
  next run took the same number and dialled into the same wait.
* **The hourly ladder** asked again on its own clock, not Telegram's, and — until review T1 —
  from a new IP. *Fresh exit* still offered to do the same by hand.

Now the date is on the row (``accounts.flood_until``), written by the one door every dial of a
stock account opens through, and read by the run's pre-flight, by the Sell dialog, by the
ladder, by the queue's claim and by the exit doors. Nothing that only dials goes out before it.

No network: Telegram is the in-memory one, and the wait is scripted on its connect.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    BUYER,
    PHONE,
    _rows,
    _rows_without_an_offer,
    _run,
    _seed,
    env,  # noqa: F401
)

from app.server import worker
from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, Liveness, OfferState
from app.server.infra.db import utcnow
from app.server.infra.models import AuditEvent, Buyer, Task
from app.server.infra.telegram import VerifyOutcome
from app.server.infra.telegram.fake import FakeAccount
from app.server.infra.telegram.gateway import FloodWait
from app.server.services import (
    inventory,
    possession,
    readiness,
    selling,
    unreachable,
    verification,
)
from app.server.services.settlement import issue_confirm_token

#: The figure from the live log of 2026-09-08: *"a wait of 517 seconds"*.
WAIT = 517


def _account(env):
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        session.expunge(account)
        return account


def _waiting(env, *, seconds: float, verify_result: str | None = None) -> None:
    """The account as an earlier dial left it: Telegram's wait on the row, ``seconds`` to go
    (negative for one that has already run out)."""
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.flood_until = utcnow() + timedelta(seconds=seconds)
        if verify_result is not None:
            account.verify_result = verify_result
        session.commit()


def _opens(env) -> list[str]:
    """Every connection the in-memory Telegram was asked to open for this account."""
    return [phone for phone in env["gw"].opens if phone == PHONE]


def _about(until, seconds: float) -> bool:
    """Is ``until`` the moment ``seconds`` from now, give or take the length of a test?"""
    return until is not None and abs((until - utcnow()).total_seconds() - seconds) < 30


# ------------------------------------------------------------------ the in-memory Telegram


async def test_the_in_memory_telegram_can_answer_a_connect_with_a_wait(env):
    """The seam the rest of this file stands on (the first part of review T7): a scripted wait
    at the connect, raised the way the real adapter raises it, and every open counted."""
    _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE].connect_flood_s = WAIT
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        credential = verification.build_credential(session, account)

    with pytest.raises(FloodWait) as asked:
        await env["gw"].account_session(credential)

    assert asked.value.retry_after_s == WAIT
    assert _opens(env) == [PHONE]


# ------------------------------------------------------------------ written down


async def test_a_verify_that_meets_a_wait_at_the_connect_writes_it_on_the_account(env):
    _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE].connect_flood_s = WAIT

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert report.retry_after_s == WAIT
    account = _account(env)
    assert _about(account.flood_until, WAIT), "the wait was not written on the account"
    # A wait is not a verdict: the number is as alive, and as much in stock, as it was.
    assert account.liveness is Liveness.ALIVE
    assert account.availability is Availability.SELLABLE
    assert account.lease_owner is None


async def test_a_verify_that_meets_a_wait_on_its_first_question_writes_it_too(env):
    """The other shape: the connect went through and *who am I?* was answered with a wait."""
    _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE] = FakeAccount(
        outcome=VerifyOutcome.UNREACHABLE, detail="flood wait 300s", retry_after_s=300
    )

    await verification.verify_account(PHONE, owner="worker-test")

    assert _about(_account(env).flood_until, 300)


async def test_a_run_that_meets_a_wait_says_so_and_writes_it(env):
    """The review's own case: *"could not connect through its exit"*, and back to sellable."""
    token = _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE].connect_flood_s = WAIT

    await _run(token)

    with env["sf"]() as session:
        offer, account = _rows(session)
        said = offer.error_detail or ""
        assert "could not connect through its exit" not in said, (
            "the exit was blamed for a wait Telegram asked for"
        )
        assert "wait" in said.lower() and "Telegram" in said
        # Nothing reached the buyer, so the number is still ours to offer — after the wait.
        assert offer.state is OfferState.ABORTED
        assert account.availability is Availability.SELLABLE
        assert _about(account.flood_until, WAIT), "the wait was not written on the account"
    assert env["gw"].sent == [], "something was sent to the buyer"


async def test_a_task_that_meets_a_wait_writes_it_too(env):
    """Every dial opens through one door, so the sign-out of other devices — and the clear, the
    cloud-password reset, the scan, the login-code reader — writes the wait the same way."""
    _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE].connect_flood_s = WAIT

    with pytest.raises(FloodWait):
        await possession.end_other_sessions_task(
            PHONE, owner="worker-test", reason="the hourly sweep found another device"
        )

    assert _about(_account(env).flood_until, WAIT)


def test_a_shorter_wait_never_replaces_a_longer_one(env):
    """Two dials can meet one wall a second apart, and the second one's figure is the smaller."""
    _seed(env, after_the_code=[])

    verification.note_flood_wait(PHONE, 600, actor="test")
    verification.note_flood_wait(PHONE, 60, actor="test")

    assert _about(_account(env).flood_until, 600)


def test_the_wait_is_in_the_trail(env):
    _seed(env, after_the_code=[])

    verification.note_flood_wait(PHONE, WAIT, actor="test")

    with env["sf"]() as session:
        event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "account.flood_wait", AuditEvent.entity_id == PHONE
            )
        )
    assert event is not None, "nothing in the audit trail says Telegram asked for a wait"
    assert (event.after or {}).get("seconds") == WAIT


async def test_telegrams_next_answer_ends_the_wait_on_the_row(env):
    """The date is the last thing Telegram said. Once it says something else, it goes."""
    _seed(env, after_the_code=[])
    _waiting(env, seconds=-5, verify_result="unreachable")

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert report.outcome == "alive"
    assert _account(env).flood_until is None


# ------------------------------------------------------------------ nothing dials into it


async def test_a_verify_inside_the_wait_answers_without_dialling(env):
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT)

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert _opens(env) == [], "the account was dialled inside Telegram's wait"
    assert report.outcome == "flood_wait"
    assert report.retry_after_s and 0 < report.retry_after_s <= WAIT
    account = _account(env)
    # Nothing was asked of Telegram, so nothing it would have answered is changed.
    assert account.liveness is Liveness.ALIVE
    assert account.availability is Availability.SELLABLE
    assert account.unreachable_attempts == 0, "a wait sat out is not a miss"
    assert account.lease_owner is None


async def test_the_next_run_does_not_dial_into_the_wait(env):
    """The review's own sequence: a run meets the wait, and the next run takes the same number —
    an aborted offer is not an offer the buyer has seen (**B6**), so nothing else stops it."""
    token = _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE].connect_flood_s = WAIT
    await _run(token)
    assert _opens(env) == [PHONE]

    # The Sell dialog again: preview the same tick, and confirm what the preview leaves.
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == BUYER["key"]))
        taken, skipped = selling.eligible(session, buyer, [PHONE])
        again, _ = issue_confirm_token(
            session, buyer_key=BUYER["key"], phones=[account.phone for account in taken]
        )
        session.commit()
    await _run(again)

    assert [(phone, reason.kind) for phone, reason in skipped] == [(PHONE, "flood_wait")]
    assert _opens(env) == [PHONE], "the next run dialled into the same wait"
    assert env["gw"].sent == []


def test_the_pre_flight_stops_it_for_free_and_does_not_blame_the_exit(env):
    """The belt to the dialog's brace: a wait written while a run is already going."""
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT, verify_result="unreachable")

    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == BUYER["key"]))
        _, account = _rows_without_an_offer(session)
        answer = selling.preflight(session, account, buyer, dry_run=False)

    assert not answer.ok
    assert "wait" in answer.detail.lower()
    assert "exit" not in answer.detail.lower(), "the exit was blamed for Telegram's wait"


def test_the_sell_dialog_names_the_wait_before_the_run(env):
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT)

    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == BUYER["key"]))
        taken, skipped = selling.eligible(session, buyer, [PHONE])

    assert taken == []
    assert [(phone, reason.kind) for phone, reason in skipped] == [(PHONE, "flood_wait")]
    assert "wait" in skipped[0][1].text.lower()


def test_a_wait_that_has_run_out_stops_nothing(env):
    _seed(env, after_the_code=[])
    _waiting(env, seconds=-5)

    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == BUYER["key"]))
        _, account = _rows_without_an_offer(session)
        taken, _skipped = selling.eligible(session, buyer, [PHONE])
        answer = selling.preflight(session, account, buyer, dry_run=False)

    assert [row.phone for row in taken] == [PHONE]
    assert answer.ok, answer.detail


def test_the_ladder_does_not_ask_again_before_telegrams_own_time(env):
    """Its first step is an hour. A wait of two is Telegram's clock, and it outranks ours."""
    _seed(env, after_the_code=[])
    now = utcnow()
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.verify_result = "unreachable"
        account.unreachable_since = now - timedelta(hours=1, minutes=5)
        account.unreachable_last_at = now - timedelta(hours=1, minutes=5)
        account.unreachable_attempts = 1
        account.flood_until = now + timedelta(hours=1)
        session.commit()

        inside = [row.phone for row in unreachable.due(session, now=now)]
        after = [row.phone for row in unreachable.due(session, now=now + timedelta(hours=2))]

    assert inside == [], "the ladder queued a dial inside Telegram's wait"
    assert after == [PHONE], "…and it must ask again once the wait is over"


# ------------------------------------------------------------------ the queue


def _queue(env, kind: str) -> int:
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        task = worker.enqueue(session, kind, {"phone": PHONE}, account_id=account.id)
        session.commit()
        return task.id


def _claimed(env) -> int | None:
    with env["sf"]() as session:
        task = worker.claim_one(session, "worker-test")
        session.commit()
        return task.id if task is not None else None


@pytest.mark.parametrize(
    "kind",
    [
        "verify_account",
        "reproxy_and_verify",
        "conversation_scan",
        "end_other_sessions",
        "scrub_account",
        "reset_cloud_password",
    ],
)
def test_a_dial_for_a_waiting_account_is_not_claimed_yet(env, kind):
    """The quiet wait a leased account already gets: the task stays due and spends no attempt."""
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT)
    task_id = _queue(env, kind)

    assert _claimed(env) is None, f"a {kind} was handed out inside Telegram's wait"

    with env["sf"]() as session:
        assert session.get(Task, task_id).attempts == 0
    _waiting(env, seconds=-5)
    assert _claimed(env) == task_id, "…and it must be handed out once the wait is over"


def test_waiting_accounts_do_not_hide_the_work_behind_them(env):
    """The claim reads twenty candidates. Twenty-five dials for waiting accounts ahead of one
    for an account that can be dialled must not be the whole of what it sees."""
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT)
    for _ in range(25):
        _queue(env, "verify_account")
    with env["sf"]() as session:
        behind = worker.enqueue(session, "verify_sweep", {})
        session.commit()
        behind_id = behind.id

    assert _claimed(env) == behind_id


@pytest.mark.parametrize("kind", ["settle_offer", "read_login_code"])
def test_what_a_buyer_is_waiting_on_is_not_held_back(env, kind):
    """A sale is written inside ``settle_offer`` before anything is dialled, and a login code
    is read for a buyer who is waiting for it. Neither sits behind a date on the row."""
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT)
    task_id = _queue(env, kind)

    assert _claimed(env) == task_id


# ------------------------------------------------------------------ the exit is not blamed


def test_a_wait_is_not_an_exit_in_doubt(env):
    """*Fresh exit* and *Change proxy* are for an exit that does not answer. This one did."""
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT, verify_result="unreachable")

    account = _account(env)
    assert not inventory.exit_in_doubt(account)
    with pytest.raises(ConflictError) as refused:
        inventory.refuse_dial(account, new_exit=True)
    assert refused.value.code == "account.flood_wait"
    assert "wait" in refused.value.message.lower()


def test_the_wait_still_protects_the_exit_after_it_has_run_out(env):
    """Until Telegram answers again, the last thing it said was *wait* — not *bad exit*."""
    _seed(env, after_the_code=[])
    _waiting(env, seconds=-5, verify_result="unreachable")

    account = _account(env)
    assert not inventory.exit_in_doubt(account)
    with pytest.raises(ConflictError) as refused:
        inventory.refuse_dial(account, new_exit=True)
    assert refused.value.code == "account.flood_wait"


def test_verify_now_is_refused_inside_the_wait_and_allowed_after(env):
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT, verify_result="unreachable")
    with pytest.raises(ConflictError) as refused:
        inventory.refuse_dial(_account(env))
    assert refused.value.code == "account.flood_wait"

    _waiting(env, seconds=-5)
    inventory.refuse_dial(_account(env))  # no refusal: the wait is over


def test_fresh_exit_does_not_count_a_waiting_account(env):
    """The header's *Fresh exit · N* is a button over the whole inventory."""
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT, verify_result="unreachable")

    with env["sf"]() as session:
        assert inventory.stats(session)["unreachable"] == 0


# ------------------------------------------------------------------ what the row says


def _blocker(env):
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        return readiness.for_account(session, account).blocker


def test_the_row_says_telegram_asked_for_a_wait(env):
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT, verify_result="unreachable")

    blocker = _blocker(env)

    assert blocker is not None and blocker.key == "flood"
    assert "fix the exit" not in blocker.detail
    assert re.search(r"\d{2}:\d{2} UTC", blocker.detail), "the row does not say until when"
    # …and the line below it does not say the opposite: the drawer lists every failed check.
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        said = [check.detail for check in readiness.for_account(session, account).checks]
    assert not any("fix the exit" in line or "over now" in line for line in said), said


def test_a_wait_met_by_a_run_blocks_the_row_too(env):
    """A run's wait leaves ``verify_result`` at *alive*, so nothing else would say why the
    number is not going out."""
    _seed(env, after_the_code=[])
    _waiting(env, seconds=WAIT)

    blocker = _blocker(env)

    assert blocker is not None and blocker.key == "flood"


def test_after_the_wait_the_row_does_not_send_anyone_to_the_exit(env):
    _seed(env, after_the_code=[])
    _waiting(env, seconds=-5, verify_result="unreachable")

    blocker = _blocker(env)

    assert blocker is not None and blocker.key == "alive"
    assert "fix the exit" not in blocker.detail
    assert "wait" in blocker.detail.lower()


# ------------------------------------------------------------------ one door


def test_every_dial_of_a_stock_account_opens_through_the_one_door():
    """``sellers.open_seller`` is why the operator's own accounts never lose a wait: one
    opener, so one place writes it. This holds the stock to the same shape — a ninth caller
    that asks the gateway itself would bring the finding back for its own dials."""
    services = Path(verification.__file__).parent
    asks_the_gateway = {
        path.name: len(re.findall(r"\.account_session\(", path.read_text(encoding="utf-8")))
        for path in sorted(services.glob("*.py"))
    }
    callers = {name: count for name, count in asks_the_gateway.items() if count}

    assert callers == {"verification.py": 1}, (
        "a stock account's connection is opened somewhere other than verification.open_account"
    )
