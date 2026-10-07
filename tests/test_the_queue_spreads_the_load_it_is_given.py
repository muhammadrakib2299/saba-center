"""The balancer: a lane's width is a ceiling, and what it may actually use is worked out.

A width is a static number, and three of the things this app queues behind are not static:

* **Connected accounts.** A run needs one nobody else is holding. Claim four runs with two
  accounts free and two of them fail on ``run.seller_busy``, burn an attempt, and come back on
  a backoff — the queue was never the constraint.
* **Exits.** Several stock accounts can arrive behind one IP, and dialling six of them through
  it at once is what gets an exit throttled.
* **Flood waits.** Every account here shares one official ``api_id`` (**V5**), so Telegram
  telling us to wait is a fact about the installation. Running four wide into that wall is
  four times as fast at hitting it, and the log carried twenty-five waits between 385 and 576
  seconds in one afternoon.

So :mod:`app.server.services.balancer` decides what each lane may do on each pass, and says
in words why it is not more — which is the difference between a queue that is idle and a
queue that can tell you what it is waiting for.
"""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from pathlib import Path

import pytest

from app.server import lanes, worker
from app.server.domain.states import RunState, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, SellerAccount, SellRun, Task
from app.server.infra.telegram.gateway import FloodWait
from app.server.services import balancer


@pytest.fixture(autouse=True)
def _forget_pressure():
    balancer.reset()
    yield
    balancer.reset()


def connect(session, phone: str) -> SellerAccount:
    row = SellerAccount(phone=phone, authorized=True, active=True, label=phone)
    session.add(row)
    session.flush()
    return row


# ============================================================ connected accounts


def test_a_run_is_not_claimed_while_every_account_is_mid_run(data_dir: Path) -> None:
    """Two connected accounts, both selling. A third run waits rather than failing."""
    from app.server.services import buyers as buyers_service

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = session.query(Buyer).first()
        first, second = connect(session, "10000000001"), connect(session, "10000000002")
        for seller in (first, second):
            session.add(
                SellRun(
                    buyer_id=buyer.id,
                    seller_account_id=seller.id,
                    state=RunState.RUNNING,
                    dry_run=False,
                )
            )
        worker.enqueue(session, "sell_run", {"buyer": buyer.key})

    with session_scope() as session:
        admission = balancer.admit(session, lanes.BY_NAME["sell"], configured=4)
        assert admission.caps.get("sell_run") == 0
        assert "mid-run" in admission.note, admission.note
        # And the lane still has room for the work that needs no account of its own: a watch
        # is what advances the operator's open hand sale, and holding it would be the queue
        # punishing the wrong thing.
        assert admission.room_for("watch_hand_sale", {})
        assert not admission.room_for("sell_run", {})

    with session_scope() as session:
        assert worker._claim("tester", frozenset({"sell_run"}), session=session) is not None, (
            "the guard belongs to the balancer, not to the claim — the claim itself is blind"
        )


def test_the_run_is_claimed_the_moment_an_account_comes_free(data_dir: Path) -> None:
    """Held, not refused. The first run to finish releases the one that was waiting."""
    from app.server.services import buyers as buyers_service

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = session.query(Buyer).first()
        seller = connect(session, "10000000001")
        run = SellRun(
            buyer_id=buyer.id, seller_account_id=seller.id, state=RunState.RUNNING, dry_run=False
        )
        session.add(run)
        session.flush()
        run_id = run.id

    with session_scope() as session:
        assert balancer.admit(session, lanes.BY_NAME["sell"], configured=4).caps["sell_run"] == 0

    with session_scope() as session:
        session.get(SellRun, run_id).state = RunState.COMPLETED

    with session_scope() as session:
        admission = balancer.admit(session, lanes.BY_NAME["sell"], configured=4)
        assert admission.caps["sell_run"] == 1
        assert admission.note == "", "nothing is in the way any more, so nothing should be said"


def test_a_run_with_no_connected_account_at_all_is_let_through_to_be_refused(
    data_dir: Path,
) -> None:
    """The one shortage that does not end by itself must never become a silent hold.

    *"I pressed Sell and nothing happened"* is the exact failure
    ``test_a_run_does_not_queue_behind_an_import`` was written about, and a balancer that held
    a run back for ever with no error would have rebuilt it in a new place. So a run is only
    held while accounts exist and are busy. With none connected it is claimed, and
    ``run_offers`` refuses it by name — *"Connect one on Connects → Telegram Accounts first"* — which is a sentence
    the operator can act on.
    """
    with session_scope() as session:
        admission = balancer.admit(session, lanes.BY_NAME["sell"], configured=4)
        assert "sell_run" not in admission.caps, "a run must not be held when nothing can free up"
        assert admission.room_for("sell_run", {})


# ============================================================ flood waits


@pytest.mark.asyncio
async def test_a_flood_wait_defers_the_task_and_narrows_the_lane(
    data_dir: Path, monkeypatch
) -> None:
    """Telegram's own figure, honoured twice: on the task, and on the lane.

    Before this, a flood wait fell through the generic failure path — 2s, 4s, 8s, dead. Three
    attempts spent inside a wait that is routinely five hundred seconds long, so the task was
    dead before the wall came down, and the rest of the lane walked into the same wall at full
    width because nothing told it.
    """

    def refused(_payload: dict) -> dict:
        raise FloodWait("Telegram is asking us to wait", retry_after_s=300)

    monkeypatch.setitem(worker._handlers, "verify_account", refused)

    with session_scope() as session:
        task = worker.enqueue(session, "verify_account", {"phone": "380000000000"})
        task_id = task.id

    assert worker.run_once("tester") is True

    with session_scope() as session:
        after = session.get(Task, task_id)
        assert after.state is TaskState.PENDING, "a wait is not a failure"
        assert after.attempts == 0, "a wait is not an attempt"
        assert after.next_run_at >= utcnow() + timedelta(seconds=250), (
            "the retry was scheduled inside the wait it was told about"
        )
        assert "300s" in (after.last_error or "")

    narrowed = balancer.pressure_snapshot()
    assert "verify" in narrowed, f"the lane was not told: {narrowed}"
    assert narrowed["verify"]["ceiling"] < 4, narrowed


def test_the_lane_takes_its_slots_back_one_at_a_time(data_dir: Path, monkeypatch) -> None:
    """Multiplicative decrease, additive increase — the control law every network uses.

    Halving on the signal reacts as fast as the problem arrives. Widening one slot at a time
    is what stops the recovery immediately re-causing it, which a jump straight back to four
    would do every time.
    """
    balancer.met_flood_wait("verify", 60, detail="Telegram asked for 60s")
    with session_scope() as session:
        first = balancer.admit(session, lanes.BY_NAME["verify"], configured=4)
    assert first.width == 1, f"a lane at 2 halves to 1: {first}"
    assert "narrowed to 1 of 4" in first.note

    # Wind the recovery clock forward rather than sleeping through it.
    monkeypatch.setattr(balancer, "RECOVER_STEP", timedelta(seconds=0))
    with balancer._lock:
        balancer._pressure["verify"].recover_at = utcnow() - timedelta(seconds=1)

    with session_scope() as session:
        recovered = balancer.admit(session, lanes.BY_NAME["verify"], configured=4)
    assert recovered.width == 4, "it should have walked back up to the width it was given"
    assert recovered.note == ""
    assert "verify" not in balancer.pressure_snapshot(), "and forgotten the episode"


def test_a_second_wait_never_widens_the_first(data_dir: Path) -> None:
    """Two tasks can meet the same wall a second apart, and the second one's remaining
    seconds are the smaller number. The same rule ``_note_flood_wait`` keeps on the account."""
    balancer.met_flood_wait("verify", 500)
    balancer.met_flood_wait("verify", 5)
    snapshot = balancer.pressure_snapshot()["verify"]
    assert snapshot["recovers_in_s"] > 400, snapshot
    assert snapshot["ceiling"] == 1


# ============================================================ spreading over exits


def test_an_exit_already_carrying_its_share_is_stepped_over_not_blocked(data_dir: Path) -> None:
    """A crowded exit reorders the queue; it never stops it.

    The distinction matters: *blocking* an account whose exit is busy would stall the lane
    behind one shared IP. Skipping it means the lane keeps working on everything else and
    comes back to it on a later pass, which is what a balancer is for.
    """
    from app.server.infra.models import Account, Proxy

    assert balancer.crowded_exits([1, 1, 2], per_exit=2) == {1}
    assert balancer.crowded_exits([1, 2, 3], per_exit=2) == set()
    assert balancer.crowded_exits([1, 1, 1], per_exit=0) == set(), "zero turns the spread off"
    assert balancer.crowded_exits([None, None, None], per_exit=1) == set(), (
        "an exit we do not know about is not a busy one"
    )

    with session_scope() as session:
        shared = Proxy(kind="socks5", host="gate.kookeey.info", port=30000)
        alone = Proxy(kind="socks5", host="gate.kookeey.info", port=30001)
        session.add_all([shared, alone])
        session.flush()
        crowded = Account(phone="380000000001", proxy_id=shared.id, vault_path="a")
        spare = Account(phone="380000000002", proxy_id=alone.id, vault_path="b")
        session.add_all([crowded, spare])
        session.flush()
        worker.enqueue(session, "verify_account", {"phone": crowded.phone}, account_id=crowded.id)
        worker.enqueue(session, "verify_account", {"phone": spare.phone}, account_id=spare.id)
        crowded_id, spare_id, shared_id = crowded.id, spare.id, shared.id

    with session_scope() as session:
        claimed = worker.claim_one(
            session, "tester", kinds=frozenset({"verify_account"}), exclude_proxies={shared_id}
        )
        assert claimed is not None and claimed.account_id == spare_id, (
            "the busy exit's account should have been stepped over"
        )

    with session_scope() as session:
        # Still there, still due — the next pass takes it.
        again = worker.claim_one(session, "tester", kinds=frozenset({"verify_account"}))
        assert again is not None and again.account_id == crowded_id


# ============================================================ busy is not broken


def test_a_task_that_wanted_a_busy_account_waits_rather_than_fails(
    data_dir: Path, monkeypatch
) -> None:
    """The cost of the lanes, paid honestly.

    Before **D74** a price pass and a selling run could not run at the same time, so the pass
    simply *waited in the queue* for the length of the run. Now it is claimed, meets the run
    holding the only connected account, and — left to the generic failure path — would be a
    **failure**: an attempt burned, 2s/4s/8s, and on the third one a dead task and a notice on
    the bell. The outcome was always "no prices until the run ends". The difference would be a
    column of red where there used to be a quiet wait.

    So it is a deferral, the same shape a flood wait gets: the attempt is given back and the
    retry is pushed out past a short run's worth of conversation.
    """
    from app.server.services.sellers import SellerBusyError

    def held(_payload: dict) -> dict:
        raise SellerBusyError("10000000001 is being used by something else right now.")

    monkeypatch.setitem(worker._handlers, "sync_price_channels", held)

    with session_scope() as session:
        task = worker.enqueue(session, "sync_price_channels", {})
        task_id = task.id

    assert worker.run_once("tester") is True

    with session_scope() as session:
        after = session.get(Task, task_id)
        assert after.state is TaskState.PENDING, "queuing behind a run is not a failure"
        assert after.attempts == 0, "and it is not an attempt either"
        assert after.next_run_at > utcnow() + timedelta(seconds=30), (
            "it should come back after the account has had a chance to come free"
        )
        assert "in use" in (after.last_error or "")


# ============================================================ one account, one client


def test_one_connected_account_is_opened_once_across_threads(data_dir: Path) -> None:
    """The guarantee the lanes now depend on, tested at the boundary that was actually open.

    ``_seller_lock`` used to hang off the running event loop, and the worker gives **every
    task its own loop in its own thread** — so every task got a private lock, and a private
    lock excludes nobody. The existing test could not see it, because it ran both readers
    inside one loop, which is the one case the old scheduler already kept apart.

    This runs them the way the worker does: two threads, two loops, one account.
    """
    import threading

    from app.server.infra.telegram import set_gateway
    from app.server.infra.telegram.fake import FakeGateway
    from app.server.services.sellers import seller_client

    phone = "10000000001"
    open_now = 0
    high_water = 0
    guard = threading.Lock()

    class Counting(FakeGateway):
        async def seller_session(self, phone_: str, session_path):
            nonlocal open_now, high_water
            session = await super().seller_session(phone_, session_path)
            with guard:
                open_now += 1
                high_water = max(high_water, open_now)
            original = session.close

            async def close():
                nonlocal open_now
                with guard:
                    open_now -= 1
                return await original()

            session.close = close
            return session

    set_gateway(Counting())
    try:

        async def hold() -> None:
            async with seller_client(phone) as client:
                await client.whoami()
                await asyncio.sleep(0.3)

        def in_its_own_loop() -> None:
            asyncio.run(hold())  # exactly what `worker._call` does for an async handler

        threads = [threading.Thread(target=in_its_own_loop) for _ in range(3)]
        started = time.perf_counter()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        elapsed = time.perf_counter() - started
    finally:
        set_gateway(None)

    assert high_water == 1, (
        f"{high_water} clients held one session file at once — two Telethon clients on one "
        "SQLite session is how it is corrupted (I6)"
    )
    assert elapsed >= 0.6, "they did not actually take turns; the count may be a coincidence"
