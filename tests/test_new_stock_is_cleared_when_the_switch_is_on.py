"""New stock is cleared by the app when the operator has said so once — and not otherwise.

The manual-work audit's item 5 (§255): *Clear all data* was asked for **69** times in 15
sittings on the operator's other machine, and **41** times for 36 accounts on this one — one
account at a time, the chore the scrubbing module's own docstring describes as *"the thing they
did before every hand sale"*.

The audit proposed a **per-buyer** policy. Read against this machine's record, that is not the
shape of the work: of the cleared accounts that sold, the sales went to **all three** buyers
(TG-LioN 10, TG GET 4, NewOne 3). And a clear cannot happen at the moment of an offer — it is
minutes of work per number, and a run or a buyer on the same session file at the same time is
the two-clients fault **B23** exists to prevent. It has to happen **ahead**, which means before
anybody knows the buyer. So it is one installation-wide switch:

    Site Settings → Selling → *Clear an account as it joins Active Stock* — **off** by default.

Off, nothing changes. On:

* **The app clears it.** Every ten minutes ``clear_sweep`` queues *Clear all data* for each
  account in Active Stock that this app has never cleared — through ``scrubbing.queue``, the
  button's own door, which dedupes and refuses what a clear must never touch.
* **Nothing goes out uncleared.** A run's pre-flight stops at an account still waiting for its
  clear — for free: an aborted row, which **B6** does not count — and the *Ready* column says
  *waiting to be cleared* rather than green. The switch is a promise about what a buyer
  receives, and a race between the sweep and a run would break it at random.

Clearing destroys photos, contacts and chats at Telegram (``scrubbing``'s header), which is why
this is a switch a person turns on and never a default.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Task
from app.server.services import app_settings, inventory, readiness, scrubbing, selling
from app.server.services.buyers import get_buyer
from tests.conftest import SELL_PHONE


def _switch(on: bool) -> None:
    with session_scope() as session:
        app_settings.set_value(session, "clear_new_stock_automatically", on, actor="test")


def _clears() -> list[Task]:
    with session_scope() as session:
        return list(
            session.scalars(
                select(Task).where(
                    Task.kind == "scrub_account",
                    Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
                )
            )
        )


def _sweep() -> dict:
    with session_scope() as session:
        return scrubbing.sweep(session)


# ------------------------------------------------------------------------------ the switch


def test_it_is_off_until_the_operator_turns_it_on(selling_world) -> None:
    assert app_settings.value("clear_new_stock_automatically") is False

    answer = _sweep()

    assert answer == {"queued": [], "skipped": "switched off"}
    assert _clears() == []


def test_with_the_switch_on_new_stock_is_queued_for_a_clear(selling_world) -> None:
    _switch(True)

    answer = _sweep()

    assert answer["queued"] == [SELL_PHONE]
    [task] = _clears()
    assert task.payload["phone"] == SELL_PHONE
    assert task.payload["actor"] == "system", "the app asked, and the audit says so"


def test_what_this_app_has_cleared_is_not_cleared_again(selling_world) -> None:
    _switch(True)
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).scrubbed_at = utcnow()

    assert _sweep()["queued"] == []


def test_a_clear_already_waiting_is_not_queued_twice(selling_world) -> None:
    _switch(True)
    _sweep()
    _sweep()

    assert len(_clears()) == 1


@pytest.mark.parametrize(
    "availability",
    [
        Availability.UNVERIFIED,
        Availability.HELD,
        Availability.LOCKED_2FA,
        Availability.OFFERED,
        Availability.QUARANTINED,
        Availability.SOLD,
    ],
)
def test_only_active_stock_is_cleared(selling_world, availability) -> None:
    """A held number is a decision, a locked one is cleared on Telegram's *ok* already (§229),
    and the rest are not stock."""
    _switch(True)
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).availability = availability

    assert _sweep()["queued"] == []


def test_the_sweep_is_a_job_that_runs_on_its_own(selling_world) -> None:
    from app.server import jobs, lanes, worker

    assert "clear_sweep" in {job.kind for job in jobs.JOBS}
    assert "clear_sweep" in worker._handlers
    assert lanes.lane_of("clear_sweep").name == "maintenance"


# ------------------------------------------------------------ nothing goes out uncleared


def _preflight():
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        buyer = get_buyer(session, "tglion")
        return selling.preflight(session, account, buyer, dry_run=True)


def test_a_run_waits_for_the_clear(selling_world) -> None:
    assert _preflight().ok, "the premise: with the switch off this account is offerable"

    _switch(True)
    check = _preflight()

    assert not check.ok
    assert "clear" in check.detail


def test_a_cleared_account_goes_out(selling_world) -> None:
    _switch(True)
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).scrubbed_at = utcnow()

    assert _preflight().ok


def test_the_row_says_it_is_waiting_for_the_clear(selling_world) -> None:
    _switch(True)
    with session_scope() as session:
        report = readiness.for_account(session, inventory.get_account(session, SELL_PHONE))

    [check] = [c for c in report.checks if c.key == "cleared"]
    assert not check.ok
    assert "clear" in check.detail


def test_with_the_switch_off_the_row_does_not_mention_clearing(selling_world) -> None:
    """The check exists only while clearing is a requirement: a ready row stays one line."""
    with session_scope() as session:
        report = readiness.for_account(session, inventory.get_account(session, SELL_PHONE))

    assert "cleared" not in [c.key for c in report.checks]


def test_active_stock_only_means_what_signs_in(selling_world) -> None:
    """Liveness decides too: a sellable row whose last answer was not *alive* is not stock the
    sweep should dial — verification will move it before anything else does."""
    _switch(True)
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).liveness = Liveness.UNKNOWN

    assert _sweep()["queued"] == []
