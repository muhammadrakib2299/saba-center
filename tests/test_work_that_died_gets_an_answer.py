"""Work that died gets the answer its error deserves (§224).

A task reaches ``dead`` after its last attempt and stays there. That is right — a dead row is
evidence. What was missing is that the **account** behind it stayed stranded too, and the
operator's own machine shows the cost:

* **19 dead ``end_other_sessions``**, every one carrying the same sentence: *"You tried to use a
  method that is not available for frozen accounts (caused by ResetAuthorizationsRequest)"*. One
  number collected five. **Six of those accounts were filed ``duplicate`` by hand** — the
  operator's best guess, because nothing in the app would say why they would not clear.
* **17 dead ``reset_cloud_password``**, the same verdict down a different call (§222 fixed the
  path; the dead rows it left behind are what the sweep here is for).
* **2 dead scans** on a transient sign-in timeout, which would have succeeded on any later
  attempt and which nobody ever asked for again.

Three errors, three answers: a verdict is **filed**, a transient failure is **tried once more**,
and anything unfamiliar is **left for a person**. A sweep that guesses at an error it does not
know is how one fault becomes a loop.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Task
from app.server.services import inventory, possession, task_triage
from tests.conftest import SELL_PHONE

FROZEN = (
    "You tried to use a method that is not available for frozen accounts "
    "(caused by ResetAuthorizationsRequest)"
)
TIMEOUT = (
    "963938706315: the exit is fine (gate.kookeey.info:1000 answered in 530 ms) "
    "— Telegram did not finish the sign-in within 45s"
)


def _account(phone: str = SELL_PHONE) -> Account:
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        session.expunge(account)
        return account


def _dead(kind: str, error: str, *, age_hours: float = 2.0, with_account: bool = True) -> int:
    """A task that has already died, the way the worker leaves one."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE) if with_account else None
        task = Task(
            kind=kind,
            payload={"phone": SELL_PHONE},
            state=TaskState.DEAD,
            attempts=3,
            last_error=error,
            account_id=account.id if account else None,
            created_at=utcnow() - timedelta(hours=age_hours),
        )
        session.add(task)
        session.flush()
        return task.id


def _kinds() -> list[str]:
    with session_scope() as session:
        return [t.kind for t in session.scalars(select(Task).where(Task.state != TaskState.DEAD))]


def _triage() -> dict:
    with session_scope() as session:
        return task_triage.triage(session)


# ------------------------------------------------------------------ a verdict


def test_a_dead_task_carrying_telegrams_verdict_files_it(selling_world) -> None:
    _dead("end_other_sessions", FROZEN)

    report = _triage()

    assert report["filed"] == [SELL_PHONE]
    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.FROZEN
    assert "frozen accounts" in (account.notes or ""), "in Telegram's own words"


def test_filing_the_same_verdict_twice_changes_nothing(selling_world) -> None:
    """The sweep runs hourly and at startup over a table that keeps its dead rows for ever."""
    _dead("end_other_sessions", FROZEN)
    _triage()

    again = _triage()

    assert again["filed"] == [], "already frozen; nothing to move"
    assert _account().disposition is AccountDisposition.FROZEN


def test_the_dead_row_is_left_as_evidence(selling_world) -> None:
    """Filing the account does not rewrite history: the task still died, and still says so."""
    task_id = _dead("end_other_sessions", FROZEN)

    _triage()

    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.DEAD
        assert task.last_error == FROZEN
        assert task.attempts == 3


# ------------------------------------------------------------------ transient


def test_a_transient_failure_is_tried_once_more(selling_world) -> None:
    _dead("conversation_scan", TIMEOUT)

    report = _triage()

    assert report["requeued"] and report["requeued"][0].startswith("conversation_scan#")
    assert "conversation_scan" in _kinds()


def test_it_is_tried_once_and_only_once(selling_world) -> None:
    """The dead task's own id is the idempotency key, so this survives restarts."""
    _dead("conversation_scan", TIMEOUT)
    _triage()

    again = _triage()

    assert again["requeued"] == []
    assert _kinds().count("conversation_scan") == 1


def test_a_failure_that_has_not_rested_yet_is_left(selling_world) -> None:
    """Retrying inside the hour would re-dial the exit that was down a minute ago."""
    _dead("conversation_scan", TIMEOUT, age_hours=0.1)

    report = _triage()

    assert report["requeued"] == [] and report["left"] == 1


def test_nothing_destructive_or_money_bearing_is_ever_retried(selling_world) -> None:
    """`settle_offer` is absent from the allow-list on purpose.

    Its two dead rows on the operator's machine were refused by **safe mode** — the guard
    working — and a sweep that re-queued them would be a robot pushing on the one door the
    design deliberately puts a human at.
    """
    _dead("settle_offer", TIMEOUT)
    _dead("scrub_account", TIMEOUT)
    _dead("reset_cloud_password", TIMEOUT)

    report = _triage()

    assert report["requeued"] == []
    assert report["left"] == 3


def test_an_unfamiliar_error_is_left_for_a_person(selling_world) -> None:
    _dead("conversation_scan", "something nobody has written a rule about")

    report = _triage()

    assert (report["filed"], report["requeued"], report["left"]) == ([], [], 1)


# ------------------------------------------------------- the path that produced them


@pytest.mark.asyncio
async def test_a_frozen_account_stops_the_sign_out_from_dying_silently(selling_world) -> None:
    """The fix at the source: 19 of the 21 dead sign-outs came down this one path."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.availability = Availability.SELLABLE
        account.other_sessions = 2
    state = selling_world.accounts[SELL_PHONE]
    state.account_frozen = True
    state.other_authorizations = ["Xiaomi Pad 5 / Telegram Android / 1.2.3.4"]

    result = await possession.end_other_sessions_task(SELL_PHONE, owner="test", reason="test")

    assert "frozen" in result["detail"]
    account = _account()
    assert account.disposition is AccountDisposition.FROZEN
    assert account.lease_owner is None, "the lease is given back"
