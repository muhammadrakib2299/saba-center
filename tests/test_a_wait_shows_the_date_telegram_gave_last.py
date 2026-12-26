"""*Waiting until* is the date Telegram gave last, and it goes when Telegram has answered.

Two ways the row kept a date that was no longer so (``todo.md`` §53, 6 and 23):

* **Refused as dead or banned**, a number that had been *Waiting* went on saying *becomes sellable
  on 3 January*: ``inventory.refuse_account`` set the fate and left the date and its kind.
* **Put off a second time**, it kept the first date. ``inventory.set_availability`` returned as soon
  as the state and the fate were the same, before it looked at the date. A password reset is asked
  for again on its day; Telegram can answer with a later one; the row kept the day that was past, so
  the hourly pass (``possession.sweep``) asked Telegram again every hour until it said yes.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.server.domain.states import (
    AccountDisposition,
    Availability,
    Liveness,
    QuarantineReason,
)
from app.server.infra.db import utcnow
from app.server.infra.models import Account, AccountEvent, Base, Proxy, Task
from app.server.services import cloud_password, inventory, possession


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        yield db
    engine.dispose()


def _waiting(session: Session, *, kind: str | None, until) -> Account:
    exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
    session.add(exit_)
    session.flush()
    account = Account(
        phone="15550007001",
        vault_path="accounts/15550007001",
        availability=Availability.QUARANTINED,
        disposition=AccountDisposition.WAITING,
        waiting_kind=kind,
        waiting_until=until,
        liveness=Liveness.ALIVE,
        twofa_present=kind == cloud_password.WAITING_KIND,
        api_id=12345,
        api_hash_enc=b"encrypted-api-hash",
        proxy_id=exit_.id,
    )
    session.add(account)
    session.flush()
    return account


def _events(session: Session) -> int:
    return session.scalar(select(func.count(AccountEvent.id))) or 0


def _asks(session: Session) -> int:
    return (
        session.scalar(select(func.count(Task.id)).where(Task.kind == "reset_cloud_password")) or 0
    )


@pytest.mark.parametrize("reason", [QuarantineReason.DEAD_SESSION, QuarantineReason.BANNED_ACCOUNT])
def test_a_number_telegram_refused_waits_for_nothing(session, reason):
    account = _waiting(session, kind="sessions", until=utcnow() + timedelta(days=1))
    inventory.refuse_account(session, account, reason=reason, result="dead")
    assert account.disposition is inventory.REFUSAL_DISPOSITION[reason]
    assert (account.waiting_until, account.waiting_kind) == (None, None)


def test_a_reset_put_off_again_is_asked_for_on_the_new_day_and_not_every_hour(session, monkeypatch):
    account = _waiting(
        session, kind=cloud_password.WAITING_KIND, until=utcnow() - timedelta(minutes=5)
    )
    later = utcnow() + timedelta(days=3)
    cloud_password.park(session, account, until=later, actor="test")
    assert (account.waiting_until, account.waiting_kind) == (later, cloud_password.WAITING_KIND)

    possession.sweep(session)
    assert _asks(session) == 0, "the date is ahead, so there is nothing to ask yet"
    on_the_day = later + timedelta(minutes=1)
    monkeypatch.setattr(cloud_password, "utcnow", lambda: on_the_day)
    possession.sweep(session, now=on_the_day)
    assert _asks(session) == 1


def test_the_new_date_is_on_the_account_s_own_trail_once(session):
    account = _waiting(session, kind="sessions", until=utcnow() + timedelta(hours=1))
    later = utcnow() + timedelta(days=1)

    def give() -> None:
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            disposition=AccountDisposition.WAITING,
            until=later,
            kind="sessions",
        )
        session.flush()

    give()
    assert account.waiting_until == later and _events(session) == 1
    give()
    assert _events(session) == 1, "the same date again is not news"


def test_the_button_pressed_again_with_no_date_moves_nothing(session):
    until = utcnow() + timedelta(days=2)
    account = _waiting(session, kind="sessions", until=until)
    inventory.set_availability(
        session, account, Availability.QUARANTINED, disposition=AccountDisposition.WAITING
    )
    session.flush()
    assert (account.waiting_until, account.waiting_kind) == (until, "sessions")
    assert _events(session) == 0


def test_a_date_with_no_kind_of_its_own_keeps_what_the_wait_is_for(session):
    """A person moves the day of a password reset. It is still a password reset: without its
    kind the day would end in *sellable* and Telegram would never be asked."""
    account = _waiting(
        session, kind=cloud_password.WAITING_KIND, until=utcnow() + timedelta(days=1)
    )
    later = utcnow() + timedelta(days=4)
    inventory.set_availability(
        session,
        account,
        Availability.QUARANTINED,
        disposition=AccountDisposition.WAITING,
        until=later,
    )
    assert (account.waiting_until, account.waiting_kind) == (later, cloud_password.WAITING_KIND)


def test_a_wait_for_something_else_does_not_take_its_place(session):
    """Both can be true of one number. The password's day must still come: only it is asked again."""
    until = utcnow() + timedelta(days=5)
    account = _waiting(session, kind=cloud_password.WAITING_KIND, until=until)
    inventory.set_availability(
        session,
        account,
        Availability.QUARANTINED,
        disposition=AccountDisposition.WAITING,
        until=utcnow() + timedelta(days=1),
        kind="sessions",
    )
    assert (account.waiting_until, account.waiting_kind) == (until, cloud_password.WAITING_KIND)
