"""An idempotency key names work that is *pending*, not work that is over.

`enqueue` returned whatever row carried the key, whatever its state. So the first time a
settlement refused three times and the task died, *Settle* answered 202 with that dead row for
the life of the database — the sale was on the books, the buyer held a still-signed-in account,
and the button that exists for exactly this did nothing. The same semantics kept a hand-sale's
``watch:<offer>`` chain from ever restarting once its original had finished.

A key still deduplicates what has not run yet. A terminal row keeps a traceable key of its own
(``key#id``) and stops standing in the way.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.server.domain.states import TaskState
from app.server.infra.models import Base, Task
from app.server.worker import enqueue


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


def test_a_pending_task_is_still_returned_for_its_key(session: Session) -> None:
    first = enqueue(session, "settle_offer", {"offer_id": 7}, idempotency_key="settle:7")
    again = enqueue(session, "settle_offer", {"offer_id": 7}, idempotency_key="settle:7")
    assert again.id == first.id
    first.state = TaskState.LEASED
    session.flush()
    assert (
        enqueue(session, "settle_offer", {"offer_id": 7}, idempotency_key="settle:7").id == first.id
    )


@pytest.mark.parametrize("terminal", [TaskState.DEAD, TaskState.DONE, TaskState.FAILED])
def test_a_finished_task_does_not_answer_for_new_work(session: Session, terminal) -> None:
    first = enqueue(session, "settle_offer", {"offer_id": 7}, idempotency_key="settle:7")
    first.state = terminal
    session.flush()

    second = enqueue(session, "settle_offer", {"offer_id": 7}, idempotency_key="settle:7")

    assert second.id != first.id
    assert second.state is TaskState.PENDING
    assert second.idempotency_key == "settle:7"
    # The old row is still findable by what it was — just not in the way.
    assert first.idempotency_key == f"settle:7#{first.id}"
    assert session.scalar(select(Task).where(Task.idempotency_key == "settle:7")).id == second.id
