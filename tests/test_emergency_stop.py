"""The emergency stop: it must actually stop the run, and stop nothing that is mid-handover.

Every assertion here pins a defect that shipped working-looking code:

* `request_stop(emergency=True)` reached for `run.offers`, a relationship `SellRun` does not
  have, so the endpoint answered 500 and the run carried on selling.
* It wrote `verdict = "aborted"`, which is not a `Verdict`; the column validates its strings,
  so the flush would have raised even once the attribute error was gone.
* It wrote `offer.stop_reason`, which is not a column on `Offer` — a transient attribute that
  never reached the database.
* It marked the run `stopped`, while the run loop only ever recognised `stopping`. The
  operator pressed the button, the row read *stopped*, and every remaining account was still
  handed over.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.domain.states import (
    Availability,
    Liveness,
    OfferStage,
    OfferState,
    RunState,
    Verdict,
)
from app.server.infra.models import Account, Base, Buyer, Offer, SellRun
from app.server.services import selling


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_emergency_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def _seed(session_factory) -> tuple[int, int, int]:
    """A live run with one account still queued and one already in front of the buyer."""
    with session_factory() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.flush()
        run = SellRun(
            buyer_id=buyer.id, dry_run=False, state=RunState.RUNNING, params={"phones": []}
        )
        session.add(run)
        session.flush()
        waiting = Offer(
            run_id=run.id,
            account_phone="1000000001",
            buyer_id=buyer.id,
            state=OfferState.QUEUED,
            stage=OfferStage.QUEUED,
            dry_run=False,
        )
        inflight = Offer(
            run_id=run.id,
            account_phone="1000000002",
            buyer_id=buyer.id,
            state=OfferState.AWAITING_REPLY,
            stage=OfferStage.AWAITING_RECEIPT,
            dry_run=False,
        )
        session.add_all([waiting, inflight])
        for phone in ("1000000001", "1000000002"):
            session.add(
                Account(
                    phone=phone,
                    availability=Availability.OFFERED,
                    liveness=Liveness.ALIVE,
                    vault_path=f"accounts/{phone}",
                )
            )
        session.commit()
        return run.id, waiting.id, inflight.id


def test_emergency_stop_halts_the_run_and_frees_untouched_stock(db):
    run_id, waiting_id, inflight_id = _seed(db)

    with db() as session:
        selling.request_stop(session, run_id, emergency=True)
        session.commit()

    with db() as session:
        run = session.get(SellRun, run_id)
        assert run.state is RunState.STOPPED
        assert run.stop_reason == "emergency_stopped"

        # The account that had not been put in front of the buyer: aborted, under a verdict
        # that exists and is not destructive, and handed back to stock.
        waiting = session.get(Offer, waiting_id)
        assert waiting.state is OfferState.ABORTED
        assert waiting.verdict is Verdict.STOPPED
        assert waiting.error_code == "run.emergency_stopped"
        freed = session.scalar(select(Account).where(Account.phone == "1000000001"))
        assert freed.availability is Availability.SELLABLE

        # The one already in the buyer's hands is left exactly as it was: its row is the only
        # record that the number went over, and an emergency must not erase it.
        inflight = session.get(Offer, inflight_id)
        assert inflight.state is OfferState.AWAITING_REPLY
        assert inflight.verdict is None
        held = session.scalar(select(Account).where(Account.phone == "1000000002"))
        assert held.availability is Availability.OFFERED


def test_the_run_loop_sees_an_emergency_stop(db):
    """`_stop_requested` is what the loop reads between accounts. It must answer."""
    run_id, _, _ = _seed(db)
    assert selling._stop_requested(run_id) is None

    with db() as session:
        selling.request_stop(session, run_id, emergency=True)
        session.commit()

    # Truthy, so the loop breaks — and it carries the reason, so the run closes as the
    # emergency it was rather than as an ordinary operator stop.
    assert selling._stop_requested(run_id) == "emergency_stopped"


def test_an_ordinary_stop_still_asks_rather_than_halts(db):
    run_id, waiting_id, _ = _seed(db)

    with db() as session:
        selling.request_stop(session, run_id, emergency=False)
        session.commit()

    with db() as session:
        run = session.get(SellRun, run_id)
        assert run.state is RunState.STOPPING
        assert run.stop_reason == "stop_requested"
        # Nothing is aborted: the run finishes the account it is on.
        waiting = session.get(Offer, waiting_id)
        assert waiting.state is OfferState.QUEUED
        assert waiting.verdict is None

    assert selling._stop_requested(run_id) == "stop_requested"


def test_emergency_stop_is_idempotent_on_a_finished_run(db):
    run_id, _, _ = _seed(db)
    with db() as session:
        selling.request_stop(session, run_id, emergency=True)
        session.commit()
    with db() as session:
        run = selling.request_stop(session, run_id, emergency=True)
        session.commit()
        assert run.state is RunState.STOPPED
        assert run.stop_reason == "emergency_stopped"
