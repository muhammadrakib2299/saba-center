"""*I copied the number* starts a watcher again once the earlier chain has ended.

The first task of a watch chain finishes within seconds and keeps ``watch:<offer>`` on a
``done`` row for ever — the follow-up passes are queued unkeyed — and ``note_handed_over``
looked the key up with no state filter. A second click after the chain had ended ("watched
long enough", three dead passes) bumped the clock and started nothing, and the drawer spun on
*Watching the buyer's chat* with nobody watching.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.domain.states import Availability, Liveness, OfferStage, OfferState, TaskState
from app.server.infra.models import Account, Base, Buyer, Offer, Task
from app.server.services import manual_sales
from app.server.worker import enqueue

PHONE = "5215550000777"


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_watch_test_")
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


def test_a_finished_watch_does_not_block_the_next(db) -> None:
    with db() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.flush()
        session.add(
            Account(
                phone=PHONE,
                vault_path=f"accounts/{PHONE}",
                availability=Availability.OFFERED,
                liveness=Liveness.ALIVE,
            )
        )
        offer = Offer(
            buyer_id=buyer.id,
            account_phone=PHONE,
            dry_run=False,
            source="manual",
            state=OfferState.OFFERED,
            stage=OfferStage.SUBMITTING_NUMBER,
        )
        session.add(offer)
        session.flush()
        key = f"watch:{offer.id}"
        first = enqueue(session, "watch_hand_sale", {"phone": PHONE}, idempotency_key=key)
        first.state = TaskState.DONE  # the chain ran and ended
        session.commit()

        manual_sales.note_handed_over(session, PHONE, actor="operator")
        session.commit()

        live = session.scalars(
            select(Task).where(
                Task.kind == "watch_hand_sale",
                Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
            )
        ).all()
        assert len(live) == 1
        assert live[0].id != first.id
        assert live[0].payload == {"phone": PHONE}
