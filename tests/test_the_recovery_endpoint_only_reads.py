"""`GET /sell/recovery` reads what the last recovery pass found. It does not run one.

It used to call `settlement.recover()` on every request — the pass that aborts every offer in
flight, returns their accounts to stock and pauses every running run. A browser prefetch, a
health probe or a curl during run #30 aborted the account the run was mid-offer on, and
`sellers_running()` then read the seller as free, so a second run could be admitted on the
same connected account: two scripts in one buyer chat, the condition that function exists to
refuse. The pass is now a POST, and it refuses while a run is going.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.api.routes.selling import recovery_state, run_recovery
from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, Liveness, OfferState, RunState
from app.server.infra.models import Account, Base, Buyer, Offer, SellRun


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_recovery_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def _seed(session_factory) -> tuple[int, int]:
    """A live run with one account in front of the buyer."""
    with session_factory() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.flush()
        run = SellRun(
            buyer_id=buyer.id, dry_run=False, state=RunState.RUNNING, params={"phones": []}
        )
        session.add(run)
        session.flush()
        session.add(
            Account(
                phone="5215550000001",
                vault_path="accounts/5215550000001",
                availability=Availability.OFFERED,
                liveness=Liveness.ALIVE,
            )
        )
        offer = Offer(
            run_id=run.id,
            buyer_id=buyer.id,
            account_phone="5215550000001",
            dry_run=False,
            state=OfferState.OFFERED,
        )
        session.add(offer)
        session.commit()
        return run.id, offer.id


def test_a_read_changes_nothing_while_a_run_is_going(db) -> None:
    run_id, offer_id = _seed(db)

    found = recovery_state(_="operator")

    assert found.resumable == [] and found.aborted == [] and found.needs_attention == []
    assert found.at is None
    with db() as session:
        assert session.get(Offer, offer_id).state is OfferState.OFFERED
        assert session.get(SellRun, run_id).state is RunState.RUNNING
        account = session.scalar(select(Account).where(Account.phone == "5215550000001"))
        assert account.availability is Availability.OFFERED


def test_the_pass_refuses_under_a_run_and_runs_when_it_is_over(db) -> None:
    run_id, offer_id = _seed(db)

    with db() as session, pytest.raises(ConflictError, match="still going"):
        run_recovery(session=session, _="operator")
    with db() as session:
        assert session.get(Offer, offer_id).state is OfferState.OFFERED

    with db() as session:
        session.get(SellRun, run_id).state = RunState.COMPLETED
        session.commit()
    with db() as session:
        found = run_recovery(session=session, _="operator")
    assert found.aborted == [offer_id]
    assert found.at is not None
    with db() as session:
        assert session.get(Offer, offer_id).state is OfferState.ABORTED
        account = session.scalar(select(Account).where(Account.phone == "5215550000001"))
        assert account.availability is Availability.SELLABLE

    # And the read now reports what that pass found, without running another.
    again = recovery_state(_="operator")
    assert again.aborted == [offer_id]
    assert again.at == found.at
