"""Telegram's cloud-password reset is a seven-day wait, and the wait has to be re-asked.

Review I1 (`docs/REVIEW-2026-11-11.md`). A reset is not done on the day it is requested:
Telegram names a date (``park`` stores it as ``waiting_until``, the account sitting
*Waiting · twofa_reset*), and only a second ask on that date removes the password. The hourly
possession sweep is what makes the second ask — for every ``twofa_reset`` row whose
``waiting_until`` has passed it calls :func:`cloud_password.queue_reset`.

The bug: ``queue_reset`` asks :func:`cloud_password.reset_eligibility`, and that answered
``already_active`` for *every* account already waiting on a reset — the running timer and the
expired one alike — with the reason *"a timer is already running; do not start another"*. So
the day-seven ask was refused as a duplicate of the very wait it was meant to end, and the
account waited past its date for ever. The check arrived with ``cedfe75`` (2026-10-24) and no
test covered the day-seven path.

The fix: a ``twofa_reset`` waiter whose ``waiting_until`` is in the past is *due*, not active,
and is eligible for the second ask — subject to the same dial-safety gate every reset passes
(a reset not already in flight, a session to dial, an exit to dial through (review T2), a free
lease). A timer still running is still left strictly alone.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.server.domain.states import AccountDisposition, Availability, Liveness, TaskState
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Base, Proxy, Task
from app.server.services import cloud_password, possession


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


def _an_exit(session: Session) -> int:
    exit_ = session.scalar(select(Proxy).limit(1))
    if exit_ is None:
        exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
        session.add(exit_)
        session.flush()
    return exit_.id


def _waiting_on_a_reset(session: Session, phone: str, *, due: bool, **overrides) -> Account:
    """An account parked by ``park`` after a reset was requested: Waiting · twofa_reset, with
    the date Telegram named either already past (``due``) or still ahead."""
    offset = timedelta(minutes=1) if due else timedelta(days=5)
    when = utcnow() - offset if due else utcnow() + offset
    values = {
        "phone": phone,
        "vault_path": f"accounts/{phone}",
        "availability": Availability.QUARANTINED,
        "disposition": AccountDisposition.WAITING,
        "waiting_kind": cloud_password.WAITING_KIND,
        "waiting_until": when,
        "liveness": Liveness.ALIVE,
        "twofa_present": True,
        "twofa_wall": False,
        "api_id": 12345,
        "api_hash_enc": b"encrypted-api-hash",
    }
    values.update(overrides)
    if "proxy_id" not in overrides:
        values["proxy_id"] = _an_exit(session)
    row = Account(**values)
    session.add(row)
    session.flush()
    return row


def _reset_tasks(session: Session, phone: str) -> list[Task]:
    return list(
        session.scalars(
            select(Task).where(Task.kind == "reset_cloud_password", Task.account_id.is_not(None))
        )
    )


# ----------------------------------------------------------------- the day-seven sweep


def test_the_day_seven_sweep_queues_the_second_ask(session: Session) -> None:
    account = _waiting_on_a_reset(session, "15550007001", due=True)

    found = possession.sweep(session)
    session.commit()

    assert account.phone in found["queued"], "the seven days are up and the second ask was not made"
    tasks = _reset_tasks(session, account.phone)
    assert len(tasks) == 1
    assert tasks[0].account_id == account.id
    assert tasks[0].state is TaskState.PENDING


def test_a_due_waiter_is_eligible_for_another_reset(session: Session) -> None:
    account = _waiting_on_a_reset(session, "15550007002", due=True)

    assert cloud_password.reset_eligibility(session, account)["status"] == "eligible"


# ----------------------------------------------------------- a running timer is left alone


def test_a_reset_timer_still_running_is_not_asked_again(session: Session) -> None:
    account = _waiting_on_a_reset(session, "15550007003", due=False)

    answer = cloud_password.reset_eligibility(session, account)
    found = possession.sweep(session)
    session.commit()

    assert answer["status"] == "already_active"
    assert "another timer" in answer["reason"]
    assert account.phone not in found["queued"]
    assert _reset_tasks(session, account.phone) == []


# --------------------------------------------------- the dial-safety gate still applies


def test_a_due_waiter_with_no_exit_is_not_queued(session: Session) -> None:
    """The second ask is a dial, and a dial has nowhere to go without an exit (review T2)."""
    account = _waiting_on_a_reset(session, "15550007004", due=True, proxy_id=None)

    answer = cloud_password.reset_eligibility(session, account)
    found = possession.sweep(session)
    session.commit()

    assert answer["status"] == "blocked"
    assert "exit" in answer["reason"]
    assert account.phone not in found["queued"]
    assert _reset_tasks(session, account.phone) == []


def test_a_due_waiter_is_not_queued_while_a_reset_is_already_in_flight(session: Session) -> None:
    account = _waiting_on_a_reset(session, "15550007005", due=True)
    session.add(
        Task(
            kind="reset_cloud_password",
            account_id=account.id,
            payload={"phone": account.phone},
            state=TaskState.PENDING,
        )
    )
    session.flush()

    answer = cloud_password.reset_eligibility(session, account)
    found = possession.sweep(session)
    session.commit()

    assert answer["status"] == "already_active"
    assert account.phone not in found["queued"]
    assert len(_reset_tasks(session, account.phone)) == 1, (
        "a second reset was queued over the first"
    )


def test_a_frozen_due_waiter_is_blocked_not_re_asked(session: Session) -> None:
    """A terminal fate outranks the timer: Telegram will refuse the reset, every time."""
    account = _waiting_on_a_reset(
        session, "15550007006", due=True, disposition=AccountDisposition.FROZEN
    )

    assert cloud_password.reset_eligibility(session, account)["status"] == "blocked"
