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
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.states import RunState, SellerRole
from app.server.infra.db import utcnow
from app.server.infra.models import Base, Buyer, SellerAccount, SellRun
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
