# ruff: noqa: F811 — see the import of `db` below
"""An account the queue gave a run is a choice, not a name (the review of the merge of the
sell-workflow fixes, 2026-11-18, finding 4).

**D151** has the queue choose the account a run left to *whichever is free* will sell through,
on the run's own task as ``seller_phone`` — exactly as though the operator had named it — so two
runs claimed in one pass never pick the same one. It stayed written there. A run put back on the
queue — its account found in use (`SellerBusyError`, the audit's K), ninety seconds at a time —
was claimed next as a run *named* to that account: held back while it was taken with another
account free (`runs_waiting_for_their_account`), and refused when it went into a flood-wait
cooldown (*"… is not a connected, active account able to sell"*), with the confirmation spent at
the click. **D151**'s own *Reconsider if* named this.

Now the task remembers the queue chose it, and a put-back takes the choice away: the next claim
chooses again. An account the operator named stays named.
"""

from __future__ import annotations

from datetime import timedelta

from test_two_connected_accounts_sell_two_runs_at_once import (
    FIRST,
    SECOND,
    _buyer,
    _connected,
    _going,
    _in_flight,
    _queued_run,
    db,  # noqa: F401
)

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import utcnow
from app.server.infra.models import SellerAccount, Task
from app.server.services.sellers import SellerBusyError


def _its_account_is_in_use(monkeypatch) -> None:
    """The price pass is holding the account: `run_offers` meets it before writing a row."""

    async def in_use(**_kwargs):
        raise SellerBusyError("the connected account is being used by something else right now")

    monkeypatch.setattr("app.server.services.selling.run_offers", in_use)


def _claimed_and_put_back(db, monkeypatch, task_id: int, given: str) -> None:
    (claimed,) = worker._fill("tester", _in_flight())
    assert (claimed.id, claimed.payload["seller_phone"]) == (task_id, given)
    _its_account_is_in_use(monkeypatch)
    worker._execute(*claimed)
    with db() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.PENDING, "the premise: a wait, not a failure"
        task.next_run_at = utcnow()  # the queue's own clock brings it back; here, now
        session.commit()


def test_a_run_put_back_is_given_whichever_account_is_free_next_time(db, monkeypatch) -> None:
    with db() as session:
        sellers = _connected(session, FIRST, SECOND)
        buyer_id = _buyer(session)
        waiting = _queued_run(session, ["5215512340001"])
        session.commit()
    _claimed_and_put_back(db, monkeypatch, waiting, FIRST)
    # Meanwhile another run started on the default account; the other one is free.
    with db() as session:
        going = _going(session, buyer_id, sellers[FIRST], ["5215512340009"])
        session.commit()

    claimed = worker._fill("tester", _in_flight(going))

    assert [(task.id, task.payload["seller_phone"]) for task in claimed] == [(waiting, SECOND)], (
        "the run waited for the account the queue had given it, with another free"
    )


def test_a_run_put_back_is_not_sent_to_an_account_gone_into_a_cooldown(db, monkeypatch) -> None:
    with db() as session:
        _connected(session, FIRST, SECOND)
        _buyer(session)
        waiting = _queued_run(session, ["5215512340001"])
        session.commit()
    _claimed_and_put_back(db, monkeypatch, waiting, FIRST)
    with db() as session:
        first = session.query(SellerAccount).filter_by(phone=FIRST).one()
        first.cooldown_until = utcnow() + timedelta(minutes=10)
        session.commit()

    (claimed,) = worker._fill("tester", _in_flight())

    assert claimed.payload["seller_phone"] == SECOND, (
        "the run was sent to the account the queue had given it, in a cooldown now"
    )


def test_an_account_the_operator_named_stays_named_after_a_wait(db, monkeypatch) -> None:
    """The operator's word stands: the run waits for that account, as **D151** has it."""
    with db() as session:
        sellers = _connected(session, FIRST, SECOND)
        buyer_id = _buyer(session)
        named = _queued_run(session, ["5215512340001"], seller=FIRST)
        session.commit()
    _claimed_and_put_back(db, monkeypatch, named, FIRST)
    with db() as session:
        assert session.get(Task, named).payload["seller_phone"] == FIRST
        going = _going(session, buyer_id, sellers[FIRST], ["5215512340009"])
        session.commit()

    assert worker._fill("tester", _in_flight(going)) == []
