"""The unreachable ladder runs while its switch is on (**D175**).

Since 2026-10-18 (``c50751c``) the hourly ``unreachable_sweep`` sat in ``jobs.AUTO_DISABLED_JOBS``
beside the re-check of working stock, the hourly exit probe and the connected accounts' whoami,
so nothing ever scheduled it. App settings → Workers went on offering *Keep asking about
accounts Telegram could not be reached for*, on by default, and the switch did nothing either
way: on, no account was asked again; off, there was nothing to stop.

The owner's decision of 2026-11-18: the app fixes accounts that do not work yet on its own, and
the ladder is its last step, so the ladder follows that switch — scheduled while it is on, kept
in the queue across a restart while it is on, taken out of the queue at a start while it is off.
The other three stay off whatever the settings say: that was the owner's choice of 2026-10-18,
and he kept it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.server import jobs, lanes, worker
from app.server.config import get_settings
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import SettingRow, Task
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import app_settings

LADDER = "unreachable_sweep"
SWITCH = "retry_unreachable_accounts"
#: The owner's choice of 2026-10-18, kept on 2026-11-18: off whatever the settings say.
ALWAYS_OFF = ("verify_sweep", "check_proxies", "seller_health")


@pytest.fixture(autouse=True)
def _schema() -> None:
    ensure_schema()


def _set(key: str, value: object) -> None:
    with session_scope() as session:
        app_settings.set_value(session, key, value)


def _due() -> set[str]:
    with session_scope() as session:
        return {job.kind for job in jobs.due(session)}


def _ran(kind: str, ago: timedelta) -> None:
    """The job's clock, as the scheduler writes it, ``ago`` in the past."""
    stamp = (utcnow() - ago).isoformat().replace("+00:00", "Z")
    with session_scope() as session:
        row = session.get(SettingRow, jobs.last_run_key(kind))
        if row is None:
            session.add(SettingRow(key=jobs.last_run_key(kind), value=stamp, updated_by="test"))
        else:
            row.value = stamp


def _queued(kind: str) -> int:
    with session_scope() as session:
        return worker.enqueue(session, kind, {}).id


def _task(task_id: int) -> Task:
    with session_scope() as session:
        return session.get(Task, task_id)


# ------------------------------------------------------------------ the switch decides


def test_the_ladder_is_on_by_default_and_follows_its_switch() -> None:
    assert app_settings.value(SWITCH) is True, "on unless somebody turns it off"
    assert jobs.enabled(LADDER) is True, "the switch reads on, so the ladder runs"

    _set(SWITCH, False)
    assert jobs.enabled(LADDER) is False

    _set(SWITCH, True)
    assert jobs.enabled(LADDER) is True


def test_the_ladder_is_offered_when_its_clock_is_up_and_queued() -> None:
    assert LADDER in _due(), "a new installation has never run it, so it is due"

    _ran(LADDER, timedelta(minutes=5))
    assert LADDER not in _due(), "hourly: five minutes after a pass it is not due"

    _ran(LADDER, timedelta(hours=1, minutes=1))
    assert LADDER in _due()
    with session_scope() as session:
        assert LADDER in jobs.schedule_due(session), "due, and put on the queue"

    _ran(LADDER, timedelta(hours=2))
    _set(SWITCH, False)
    assert LADDER not in _due(), "switched off, its clock is never asked"


def test_opening_the_vault_makes_the_ladder_due_only_while_it_is_on() -> None:
    """The start-up tick finds the vault shut (``Job.needs_vault``); opening it clears the
    clocks of the vault's jobs so the next tick runs them for real — the ladder among them
    while its switch is on, and not the exit probe, which stays off."""
    for job in jobs.JOBS:
        _ran(job.kind, timedelta(minutes=1))

    with session_scope() as session:
        cleared = jobs.rearm_vault_jobs(session)
    assert LADDER in cleared
    assert "check_proxies" not in cleared

    _ran(LADDER, timedelta(minutes=1))
    _set(SWITCH, False)
    with session_scope() as session:
        assert LADDER not in jobs.rearm_vault_jobs(session)


def test_the_pass_and_the_dials_it_queues_each_have_their_lane() -> None:
    # The pass reads and queues; each account's dial runs in the verify lane, a few at a time.
    assert lanes.lane_of(LADDER).name == "maintenance"
    assert lanes.lane_of("reproxy_and_verify").name == "verify"
    assert {LADDER, "reproxy_and_verify"} <= lanes.named_kinds()


# --------------------------------------------------------------------------- a start


@pytest.fixture
def start(monkeypatch):
    """The app's own start-up, for real, with the worker it would start left out — so nothing
    claims the queued task the test is asking about."""
    monkeypatch.setenv("TGSELL_WORKER_ENABLED", "false")
    get_settings.cache_clear()

    def run() -> None:
        with TestClient(create_app(), base_url="http://127.0.0.1:8765"):
            pass  # the app starting, and stopping again

    return run


def test_a_queued_ladder_pass_survives_a_restart_while_the_switch_is_on(start) -> None:
    ladder = _queued(LADDER)
    others = {kind: _queued(kind) for kind in ALWAYS_OFF}

    start()

    kept = _task(ladder)
    assert kept.state is TaskState.PENDING, f"withdrawn at the start: {kept.last_error}"
    for kind, task_id in others.items():
        withdrawn = _task(task_id)
        assert withdrawn.state is TaskState.DEAD, f"{kind} is off and must leave the queue"
        assert withdrawn.acknowledged_at is not None, "withdrawn on purpose, not news"


def test_a_queued_ladder_pass_is_withdrawn_at_a_start_while_the_switch_is_off(start) -> None:
    _set(SWITCH, False)
    ladder = _queued(LADDER)

    start()

    withdrawn = _task(ladder)
    assert withdrawn.state is TaskState.DEAD
    assert withdrawn.acknowledged_at is not None, "withdrawn on purpose, not work that gave up"


# ------------------------------------------------------------------------- the words


def test_the_switch_says_what_the_app_does_by_itself() -> None:
    """App settings → Workers is where the owner's decision is read: the four steps in plain
    words, that a working account keeps its exit, and what is left to a person when it is off.
    The screen draws the server's label and description (``SiteSettings.tsx``), so these are the
    words on the page. The key stays, so a switch somebody already set keeps its value."""
    setting = app_settings.BY_KEY[SWITCH]
    words = setting.description

    assert setting.label == "Fix stuck accounts automatically"
    assert setting.section == "workers"
    # 1. No proxy account for its exit, no dial — and a check once one is connected.
    assert "no proxy account" in words and "not dialled" in words
    # 2. A fresh exit from the same provider, in the same country, proved by Telegram first.
    assert "same provider" in words and "same country" in words and "handshake" in words
    # 3. Nothing working there: the other provider.
    assert "other connected provider" in words
    # 4. The ladder, and its one proposal.
    assert "1, 3, 6 and 12 hours" in words and "daily for fourteen days" in words
    assert "nothing is marked dead without you" in words
    # A working account's exit is never changed (lessons.md §28).
    assert "never changed" in words
    # Off: the two buttons.
    assert "Try a fresh exit" in words and "Change proxy" in words


# ------------------------------------------------------- the other three stay off, pinned


@pytest.mark.parametrize("value", [True, False])
def test_the_other_automatic_checks_stay_off_whatever_the_settings_say(value) -> None:
    """Re-checking working stock every twelve hours, the hourly exit probe and the connected
    accounts' whoami every five minutes: the owner switched them off on 2026-10-18 and kept
    them off on 2026-11-18. No switch on any settings page turns one on."""
    for definition in app_settings.DEFINITIONS:
        if definition.kind == "bool":
            _set(definition.key, value)

    due = _due()
    for kind in ALWAYS_OFF:
        assert jobs.enabled(kind) is False, kind
        assert kind not in due, kind
    assert frozenset(ALWAYS_OFF) == jobs.AUTO_DISABLED_JOBS, "these three, and only these"
