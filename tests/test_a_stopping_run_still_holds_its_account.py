"""A run asked to stop holds its connected account until its ending is written.

``sellers_running`` counted only ``running`` rows. A run in ``stopping`` keeps its seller
client open through the rest of the account in the door, its settlement and — with *sign out
at the end* — every sign-out of the batch; an emergency stop marks the row ``stopped`` while
the thread does the same. The preview named that account as free, the balancer admitted the
new run, and it failed thirty seconds later on the seller lock with its confirmation already
spent. ``ended_at`` is written by the closing block after the client is closed, so a run with
none is one still holding its account.
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.states import OfferStage, OfferState, RunState, SellerRole, Verdict
from app.server.infra.db import utcnow
from app.server.infra.models import Base, Buyer, Offer, SellerAccount, SellRun
from app.server.services import selling, settlement


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_holds_test_")
    engine = create_engine(
        f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", factory)
    yield factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def _run(session, seller_id: int, buyer_id: int, state: RunState, *, ended: bool) -> int:
    run = SellRun(
        buyer_id=buyer_id,
        seller_account_id=seller_id,
        dry_run=False,
        state=state,
        params={"phones": []},
        ended_at=utcnow() if ended else None,
    )
    session.add(run)
    session.flush()
    return run.id


def test_stopping_and_an_unfinished_emergency_stop_hold_the_seller(db) -> None:
    with db() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        sellers = [
            SellerAccount(
                phone=f"88017000000{n}", authorized=True, active=True, role=SellerRole.BOTH
            )
            for n in range(5)
        ]
        session.add_all(sellers)
        session.flush()
        ids = [row.id for row in sellers]
        running = _run(session, ids[0], buyer.id, RunState.RUNNING, ended=False)
        stopping = _run(session, ids[1], buyer.id, RunState.STOPPING, ended=False)
        halted = _run(session, ids[2], buyer.id, RunState.STOPPED, ended=False)
        _run(session, ids[3], buyer.id, RunState.STOPPED, ended=True)
        _run(session, ids[4], buyer.id, RunState.COMPLETED, ended=True)
        session.commit()

        held = selling.sellers_running(session)
        assert held == {ids[0]: running, ids[1]: stopping, ids[2]: halted}
        assert settlement.runs_in_flight(session) == [running, stopping, halted]


def test_an_emergency_stop_whose_process_died_lets_its_account_go_at_the_next_start(db) -> None:
    """The other half of the rule above: *no ending yet* is only true while a process is there
    to write one.

    An emergency stop marks the row ``stopped`` at once, and only the run's own closing block
    writes ``ended_at``. A process that dies in between — the window closed, a power cut —
    left the row ``stopped`` with no ending for ever, and startup did not look at it: it closes
    the *live* states, and ``stopped`` is not one. So the account read *already selling — run
    #N* for good, every run through it was refused (``run.seller_busy``), and so was a
    recovery pass (``POST /sell/recovery``).
    """
    with db() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        seller = SellerAccount(
            phone="880170000009", authorized=True, active=True, role=SellerRole.BOTH
        )
        session.add_all([buyer, seller])
        session.flush()
        run = SellRun(
            buyer_id=buyer.id,
            seller_account_id=seller.id,
            dry_run=False,
            state=RunState.STOPPED,
            stop_reason="emergency_stopped",
            params={"phones": ["5215512340001"]},
        )
        session.add(run)
        session.flush()
        # The emergency stop aborted what had not gone out yet, and stamped it as it did.
        stopped_at = utcnow() - timedelta(minutes=5)
        session.add(
            Offer(
                run_id=run.id,
                account_phone="5215512340001",
                buyer_id=buyer.id,
                state=OfferState.ABORTED,
                stage=OfferStage.DONE,
                verdict=Verdict.STOPPED,
                queued_at=stopped_at - timedelta(minutes=1),
                stage_at=stopped_at,
                settled_at=stopped_at,
            )
        )
        session.commit()
        run_id = run.id
        assert selling.sellers_running(session) == {seller.id: run_id}

    closed = selling.recover_abandoned_runs()

    with db() as session:
        row = session.get(SellRun, run_id)
        assert row.ended_at is not None, "the row still says a process is selling through it"
        assert closed == [run_id]
        assert selling.sellers_running(session) == {}
        assert settlement.runs_in_flight(session) == []
        # What the operator did stands: it was an emergency stop, not an interruption.
        assert row.state is RunState.STOPPED
        assert row.stop_reason == "emergency_stopped"
        # And the end is the last thing the run did, not this start-up.
        assert abs((row.ended_at - stopped_at).total_seconds()) < 1


def test_a_run_that_wrote_its_own_ending_is_left_alone(db) -> None:
    with db() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.flush()
        ended = utcnow() - timedelta(hours=1)
        for state, reason in (
            (RunState.STOPPED, "emergency_stopped"),
            (RunState.STOPPED, "stop_requested"),
            (RunState.COMPLETED, "completed"),
        ):
            session.add(
                SellRun(
                    buyer_id=buyer.id,
                    dry_run=False,
                    state=state,
                    stop_reason=reason,
                    params={"phones": []},
                    ended_at=ended,
                )
            )
        session.commit()

    assert selling.recover_abandoned_runs() == []
