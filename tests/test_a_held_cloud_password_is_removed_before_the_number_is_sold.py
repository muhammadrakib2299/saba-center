"""A cloud password the app holds is removed before the number is offered, and at once.

The owner's first sale from the installed app (2026-11-29, 0.2.3): five numbers to TG-LioN, and
two of them came back *Send Password [two-step]*. Both had arrived with their cloud password in
the sidecar; the app held it, read the number as ready (*password stored*), and never used it.
TG GET and BOT-STAR refuse such a number outright. ``bbd2c4d5`` gave the held password a use:
Telegram removes the cloud password when asked with the current one
(``account.updatePasswordSettings``), no seven days about it, and until it is gone the number
is not ready. It arrived with no test of its own, and went live through a gate that ran none.

Two faults it shared with the seven-day reset, found reading it and held here:

* **Nothing was queued by the verification that found the password.** Both
  ``found_at_verification`` and ``held_found_at_verification`` ask whether another task is
  queued or running for the account, and the verification that calls them *is* one: running,
  and on that account. So the removal, and the reset before it, waited for the hourly sweep —
  up to an hour of a number that could have been on sale in seconds. The owner's import that
  morning parked fifty numbers in 2FA Waiting, and half an hour later none had a reset queued.
* **The row said the opposite.** Whatever the reason nothing was queued, the note read
  *found at verification; a reset is already queued*.

And the same question was asked from inside the removal itself: a held password Telegram
refuses falls back to the seven-day reset, which was refused in turn by the removal task
asking for it.

Held here: the removal's four answers (removed, none standing, refused, asked to wait), what
each leaves on the row, and that each of the three is queued by the task that finds it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    PHONE,
    _rows_without_an_offer,
    _seed,
    env,  # noqa: F401
)

from app.server import worker
from app.server.domain.states import Availability, TaskState
from app.server.infra.db import utcnow
from app.server.infra.models import AuditEvent, Task
from app.server.infra.secrets import secret_box
from app.server.services import cloud_password, readiness

PASSWORD = "the-registrator's-own"


def _with_a_password(env, *, held: bool = True, on_telegram: str | None = PASSWORD) -> None:  # noqa: F811
    """The number in stock, alive and sellable, with a cloud password standing on it."""
    _seed(env, after_the_code=[])
    state = env["gw"].accounts[PHONE]
    state.cloud_password = True
    state.cloud_password_value = on_telegram
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.twofa_present = True
        if held:
            account.twofa_password_enc = secret_box.encrypt(
                PASSWORD, table="accounts", column="twofa", row=PHONE
            )
        else:
            account.availability = Availability.LOCKED_2FA
        session.commit()


def _account(env):  # noqa: F811
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        session.expunge(account)
        return account


def _tasks(env, kind: str) -> list[Task]:  # noqa: F811
    with env["sf"]() as session:
        rows = list(session.scalars(select(Task).where(Task.kind == kind).order_by(Task.id)))
        session.expunge_all()
        return rows


def _running(env, kind: str) -> int:  # noqa: F811
    """A task of ``kind`` for the number, as the worker holds it while its handler runs."""
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        task = worker.enqueue(session, kind, {"phone": PHONE}, account_id=account.id)
        task.state = TaskState.LEASED
        task.lease_owner = "worker-test"
        session.commit()
        return task.id


class _Inside:
    """What a handler's code sees while the worker runs it: this task as the one running."""

    def __init__(self, task_id: int) -> None:
        self._task_id = task_id

    def __enter__(self) -> None:
        self._token = worker._current_task_id.set(self._task_id)

    def __exit__(self, *_exc) -> None:
        worker._current_task_id.reset(self._token)


# ------------------------------------------------------------------ not ready while it stands


def test_a_number_whose_password_is_held_is_not_ready_until_it_is_gone(env):  # noqa: F811
    _with_a_password(env)

    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        check = next(c for c in readiness.for_account(session, account).checks if c.label == "2FA")
        decision = cloud_password.removal_eligibility(session, account)

    assert check.ok is False and "not ready until it is gone" in check.detail
    assert decision["status"] == "eligible"


# ------------------------------------------------------------------ the removal's four answers


async def test_removed_with_the_held_password_and_proved_again(env):  # noqa: F811
    _with_a_password(env)

    result = await cloud_password.remove_task(PHONE, owner="worker-test", reason="the sweep")

    assert result["state"] == "ok"
    account = _account(env)
    assert account.twofa_present is False and account.twofa_password_enc is None
    assert account.availability is Availability.SELLABLE
    assert account.lease_owner is None, "the account was left held"
    assert "removed with the held password" in (account.notes or "")
    assert PASSWORD not in (account.notes or ""), "the password is never written down"
    assert env["gw"].accounts[PHONE].cloud_password is False
    assert [task.state for task in _tasks(env, "verify_account")] == [TaskState.PENDING]
    with env["sf"]() as session:
        _, row = _rows_without_an_offer(session)
        assert readiness.for_account(session, row).ready or all(
            c.ok for c in readiness.for_account(session, row).checks if c.label == "2FA"
        )
        said = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "account.cloud_password_removed")
        ).all()
        assert len(said) == 1 and PASSWORD not in str(said[0].after)


async def test_none_standing_after_all_clears_the_flag(env):  # noqa: F811
    _with_a_password(env)
    env["gw"].accounts[PHONE].cloud_password = False

    result = await cloud_password.remove_task(PHONE, owner="worker-test", reason="the sweep")

    assert result["state"] == "none"
    account = _account(env)
    assert account.twofa_present is False and account.twofa_password_enc is None


async def test_a_password_telegram_refuses_is_dropped_and_the_seven_days_begin(env):  # noqa: F811
    """Asked once. A second try with the same wrong password is a flood wait and nothing else."""
    _with_a_password(env, on_telegram="another one altogether")
    task_id = _running(env, "remove_cloud_password")

    with _Inside(task_id):
        result = await cloud_password.remove_task(PHONE, owner="worker-test", reason="the sweep")

    assert result["state"] == "wrong_password"
    account = _account(env)
    assert account.twofa_password_enc is None, "a password that does not open it is not kept"
    assert account.twofa_present is True
    assert account.availability is Availability.LOCKED_2FA
    assert env["gw"].calls.count(("remove_cloud_password", PHONE)) == 1
    resets = _tasks(env, "reset_cloud_password")
    assert [task.state for task in resets] == [TaskState.PENDING], (
        "the removal that fell back to the reset refused its own reset"
    )
    assert "7-day reset queued" in (account.notes or "")


async def test_asked_to_wait_the_removal_is_put_back_past_the_date(env):  # noqa: F811
    _with_a_password(env)
    until = utcnow() + timedelta(hours=20)
    env["gw"].accounts[PHONE].removal_retry_at = until

    with pytest.raises(worker.NotYet) as put_back:
        await cloud_password.remove_task(PHONE, owner="worker-test", reason="the sweep")

    assert put_back.value.until == until
    account = _account(env)
    assert account.twofa_present is True and account.twofa_password_enc is not None
    assert account.lease_owner is None
    assert _tasks(env, "verify_account") == []


# ------------------------------------------------------------------ queued by what finds it


def test_the_verification_that_finds_a_held_password_queues_its_removal(env):  # noqa: F811
    _with_a_password(env)
    verifying = _running(env, "verify_account")

    with env["sf"]() as session, _Inside(verifying):
        _, account = _rows_without_an_offer(session)
        queued = cloud_password.held_found_at_verification(session, account, actor="worker-test")
        session.commit()

    assert queued is True, "left for the hourly sweep by the verification that found it"
    assert [task.state for task in _tasks(env, "remove_cloud_password")] == [TaskState.PENDING]
    assert "removal queued" in (_account(env).notes or "")


def test_the_verification_that_finds_a_password_nobody_holds_starts_the_reset(env):  # noqa: F811
    _with_a_password(env, held=False)
    verifying = _running(env, "verify_account")

    with env["sf"]() as session, _Inside(verifying):
        _, account = _rows_without_an_offer(session)
        queued = cloud_password.found_at_verification(session, account, actor="worker-test")
        session.commit()

    assert queued is True, "left for the hourly sweep by the verification that found it"
    assert [task.state for task in _tasks(env, "reset_cloud_password")] == [TaskState.PENDING]
    assert "found at verification; reset queued" in (_account(env).notes or "")


@pytest.mark.parametrize("held", [True, False], ids=["a held password", "one nobody holds"])
def test_another_tasks_turn_on_the_account_is_still_waited_for(env, held):  # noqa: F811
    """The rule itself stands: two tasks never dial one account. Only the one asking is not
    *another*."""
    _with_a_password(env, held=held)
    verifying = _running(env, "verify_account")
    _running(env, "scrub_account")

    with env["sf"]() as session, _Inside(verifying):
        _, account = _rows_without_an_offer(session)
        found = (
            cloud_password.held_found_at_verification
            if held
            else cloud_password.found_at_verification
        )
        queued = found(session, account, actor="worker-test")
        session.commit()

    assert queued is False
    assert _tasks(env, "remove_cloud_password") == [] and _tasks(env, "reset_cloud_password") == []
    said = _account(env).notes or ""
    assert "already queued" not in said, "the row said a reset was queued, and none was"
    if not held:
        assert "Another account task is queued or running" in said


def test_a_reset_really_queued_already_is_said_as_that(env):  # noqa: F811
    _with_a_password(env, held=False)
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        assert cloud_password.queue_reset(session, account, reason="the hourly sweep") is True
        session.commit()
    verifying = _running(env, "verify_account")

    with env["sf"]() as session, _Inside(verifying):
        _, account = _rows_without_an_offer(session)
        queued = cloud_password.found_at_verification(session, account, actor="worker-test")
        session.commit()

    assert queued is False
    assert "found at verification; a reset is already queued" in (_account(env).notes or "")
    assert len(_tasks(env, "reset_cloud_password")) == 1


# ------------------------------------------------------------------ the sweep, as before


def test_the_hourly_sweep_queues_a_held_passwords_removal_once(env):  # noqa: F811
    _with_a_password(env)

    with env["sf"]() as session:
        first = cloud_password.sweep(session)
        session.commit()
    with env["sf"]() as session:
        second = cloud_password.sweep(session)
        session.commit()

    assert first["queued_removals"] == [PHONE] and first["queued"] == []
    assert second["queued_removals"] == []
    assert len(_tasks(env, "remove_cloud_password")) == 1
