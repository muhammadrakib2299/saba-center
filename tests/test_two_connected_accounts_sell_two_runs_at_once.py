"""One run per connected Telegram account — and a run is counted once (D151, 2026-11-18).

WORKFLOWS §4: *several batches may run at once, one per connected Telegram account.* The
balancer capped ``sell_run`` at the accounts that are free, which already leaves out the
ones mid-run, and then ``room_for`` counted the same runs again as in flight. With two
connected accounts and one run going, *free* was 1 and so was the run in flight: the second
run waited for the first to finish.

Counted once, two runs can be claimed in one pass — and ``run_offers``, left to choose
*whichever is free* on its own, chose the same account for both, because each asked before
either had written its row. So the fill gives each run its account as it claims it, on the
run's own task, and a run whose operator named an account that is taken stays queued until
it is free rather than being claimed into a refusal.
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server import worker
from app.server.domain.states import RunState, SellerRole, TaskState
from app.server.infra.db import utcnow
from app.server.infra.models import Base, Buyer, SellerAccount, SellRun, Task
from app.server.services import balancer

FIRST, SECOND = "8801700000001", "8801700000002"


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_two_runs_test_")
    engine = create_engine(
        f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", factory)
    balancer.reset()
    yield factory
    balancer.reset()
    shutil.rmtree(temp_dir, ignore_errors=True)


def _connected(session, *phones: str) -> dict[str, int]:
    rows = [
        SellerAccount(
            phone=phone,
            authorized=True,
            active=True,
            role=SellerRole.BOTH,
            is_default=index == 0,
            created_at=utcnow() + timedelta(seconds=index),
        )
        for index, phone in enumerate(phones)
    ]
    session.add_all(rows)
    session.flush()
    return {row.phone: row.id for row in rows}


def _buyer(session) -> int:
    buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
    session.add(buyer)
    session.flush()
    return buyer.id


def _queued_run(session, phones: list[str], *, seller: str | None = None) -> int:
    """A run as `run_queue.put_on_the_queue` leaves it."""
    task = worker.enqueue(
        session,
        "sell_run",
        {
            "buyer": "tglion",
            "phones": phones,
            "dry_run": False,
            "limit": None,
            "confirm_set_hash": "the set a person said yes to",
            "seller_phone": seller,
            "retry_tried": False,
            "sign_out_at_end": False,
        },
    )
    task.max_attempts = 1
    session.flush()
    return task.id


def _going(session, buyer_id: int, seller_id: int, phones: list[str]) -> int:
    """A run this process is running: its task on the worker's lease, its row holding its
    account. Its task names no account, as one claimed before the fill chose them does."""
    task_id = _queued_run(session, phones)
    task = session.get(Task, task_id)
    task.state = TaskState.LEASED
    task.lease_owner = "tester"
    task.lease_until = utcnow() + timedelta(minutes=5)
    task.attempts = 1
    session.add(
        SellRun(
            buyer_id=buyer_id,
            seller_account_id=seller_id,
            dry_run=False,
            state=RunState.RUNNING,
            params={"phones": phones},
        )
    )
    session.flush()
    return task_id


def _in_flight(*task_ids: int) -> worker._InFlight:
    return worker._InFlight(
        by_lane={"sell": {"sell_run": len(task_ids)}} if task_ids else {},
        proxies={},
        total=len(task_ids),
        ids=frozenset(task_ids),
    )


def test_a_second_connected_account_takes_a_second_run_while_the_first_is_going(db) -> None:
    with db() as session:
        sellers = _connected(session, FIRST, SECOND)
        buyer_id = _buyer(session)
        going = _going(session, buyer_id, sellers[FIRST], ["5215512340001"])
        waiting = _queued_run(session, ["5215512340002"])
        session.commit()

    claimed = worker._fill("tester", _in_flight(going))

    assert [(task.id, task.kind) for task in claimed] == [(waiting, "sell_run")], (
        "the second run waited for the first, with a connected account free"
    )
    assert claimed[0].payload["seller_phone"] == SECOND
    with db() as session:
        row = session.get(Task, waiting)
        assert row.state is TaskState.LEASED
        assert row.payload["seller_phone"] == SECOND, "the run's own row names its account"


def test_the_cap_counts_a_run_once(db) -> None:
    """`admit` itself: two accounts, one holding a run that is in flight — room for one more."""
    from app.server.lanes import BY_NAME

    with db() as session:
        sellers = _connected(session, FIRST, SECOND)
        _going(session, _buyer(session), sellers[FIRST], ["5215512340001"])
        session.commit()

        admission = balancer.admit(session, BY_NAME["sell"], configured=4, running={"sell_run": 1})

    assert admission.room_for("sell_run", {"sell_run": 1})
    assert not admission.room_for("sell_run", {"sell_run": 2})


def test_two_runs_claimed_in_one_pass_are_given_two_accounts(db) -> None:
    with db() as session:
        _connected(session, FIRST, SECOND)
        _buyer(session)
        runs = [
            _queued_run(session, ["5215512340001"]),
            _queued_run(session, ["5215512340002"]),
        ]
        session.commit()

    claimed = worker._fill("tester", _in_flight())

    assert sorted(task.id for task in claimed) == sorted(runs)
    given = [task.payload.get("seller_phone") for task in claimed]
    assert sorted(given, key=str) == [FIRST, SECOND], "both runs would pick the same account"


def test_a_run_naming_an_account_that_is_selling_waits_for_it(db) -> None:
    """Claimed, it would be refused (*already selling — run #N*) and, tried once, spent."""
    with db() as session:
        sellers = _connected(session, FIRST, SECOND)
        buyer_id = _buyer(session)
        going = _going(session, buyer_id, sellers[FIRST], ["5215512340001"])
        named = _queued_run(session, ["5215512340002"], seller=FIRST)
        either = _queued_run(session, ["5215512340003"])
        session.commit()

    claimed = worker._fill("tester", _in_flight(going))

    assert [(task.id, task.payload["seller_phone"]) for task in claimed] == [(either, SECOND)]
    with db() as session:
        row = session.get(Task, named)
        assert row.state is TaskState.PENDING
        assert row.attempts == 0


def test_with_every_account_selling_nothing_more_is_claimed(db) -> None:
    with db() as session:
        sellers = _connected(session, FIRST, SECOND)
        buyer_id = _buyer(session)
        first = _going(session, buyer_id, sellers[FIRST], ["5215512340001"])
        second = _going(session, buyer_id, sellers[SECOND], ["5215512340002"])
        _queued_run(session, ["5215512340003"])
        session.commit()

    assert worker._fill("tester", _in_flight(first, second)) == []


def test_with_no_account_able_to_sell_a_run_is_let_through_to_be_refused_by_name(db) -> None:
    """Unchanged: that shortage does not end by itself, and *Connect one on Connects →
    Telegram Accounts first* is a sentence a person can act on; a queue that never moves
    is not."""
    with db() as session:
        _buyer(session)
        run = _queued_run(session, ["5215512340001"])
        session.commit()

    claimed = worker._fill("tester", _in_flight())

    assert [(task.id, task.payload.get("seller_phone")) for task in claimed] == [(run, None)]
