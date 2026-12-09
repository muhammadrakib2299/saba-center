"""Every kind of task the app queues is named in a lane, or the worker never runs it.

The worker fills its lanes one at a time, and asks the queue only for the kinds each lane names
(``worker._fill``). A kind no lane names is never asked for: its task waits for ever, with no
error and nothing on the bell. ``run_once``, which the tests drive, takes any kind at all, so no
test of the work itself can notice. ``cleanup_sold_accounts`` sat a week that way.

Found again on the owner's installed app, 2026-11-29 (0.2.3). ``hub_sync``, ``hub_alerts_check``
and ``hub_anchor_copy`` had been queued since its first start and never run; the scheduler went
on marking each one as run, every minute, against the same waiting row. With ``hub_sync`` went
everything it does: nothing a desktop imported had ever been sent to the hub (H-36, **D235** —
*"the imports record and imports account files must be upload in the database"*). That
morning's import of 617 accounts sat *waiting · 0 tries*.

Held here:

* every handler and every scheduled job is named in a lane, and every kind a lane names has a
  handler — for all of them, not for the one a feature's own test remembered;
* the worker's own fill takes each of the three, from its lane;
* a job for one kind of copy is not queued on the other: the server's hub jobs on a PC, where
  they answered *no hub connected* once a minute, and the desk's hub turn where both of its
  switches are off or it has nothing to send.
"""

from __future__ import annotations

import pytest

from app.server import jobs, lanes, worker
from app.server.config import get_settings
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import HubUpload, Task
from app.server.schema import ensure_schema
from app.server.services import app_settings, hub_upload

HUB_KINDS = ("hub_sync", "hub_alerts_check", "hub_anchor_copy")
SERVER_ONLY = ("hub_handoff", "hub_alerts_check", "hub_anchor_copy")


def test_every_handler_and_every_job_is_named_in_a_lane():
    named = lanes.named_kinds()

    assert sorted(set(worker._handlers) - named) == [], "a handler the worker never claims for"
    assert sorted({job.kind for job in jobs.JOBS} - named) == [], "a job queued and never run"
    assert sorted(named - set(worker._handlers)) == [], "a lane names work nothing does"


@pytest.mark.parametrize("kind", HUB_KINDS)
def test_the_workers_own_fill_takes_the_hub_work(kind):
    ensure_schema()
    with session_scope() as session:
        task_id = worker.enqueue(session, kind, {}).id
    nothing_running = worker._InFlight(by_lane={}, proxies={}, total=0, ids=frozenset())

    claimed = worker._fill("tester", nothing_running)

    assert [task.id for task in claimed] == [task_id], f"{kind} waits in the queue for ever"
    with session_scope() as session:
        assert session.get(Task, task_id).state is TaskState.LEASED
    assert lanes.lane_of(kind).name == "maintenance", "it talks to the hub; nothing dials"


# ------------------------------------------------------------------- where each one runs


@pytest.fixture
def on_a_pc():
    """The suite's own copy is a PC: no public address, so no hub to read (D220)."""
    ensure_schema()
    assert get_settings().server_mode is False


@pytest.fixture
def on_the_server_with_the_hub(monkeypatch):
    """Center with the hub's address and key, as ``hub_staff.connected`` answers there."""
    from app.server.infra import hub_staff

    ensure_schema()
    monkeypatch.setattr(hub_staff, "connected", lambda: True)


def _due() -> set[str]:
    with session_scope() as session:
        return {job.kind for job in jobs.due(session)}


@pytest.mark.parametrize("kind", SERVER_ONLY)
def test_the_servers_hub_jobs_are_not_queued_on_a_pc(on_a_pc, kind):
    """Each answered *no hub connected* when it ran: a warning a minute, on every PC."""
    assert jobs.enabled(kind) is False
    assert kind not in _due()


@pytest.mark.parametrize("kind", SERVER_ONLY)
def test_the_servers_hub_jobs_run_on_the_server_with_the_hub_connected(
    on_the_server_with_the_hub, kind
):
    assert jobs.enabled(kind) is True
    assert kind in _due()


def _switch(key: str, value: bool) -> None:
    with session_scope() as session:
        app_settings.set_value(session, key, value, actor="test")


def test_a_desk_with_both_hub_switches_off_has_no_hub_turn(on_a_pc, monkeypatch):
    # Sending has no switch since D257: only a developer's environment turns it off.
    monkeypatch.setenv("TGSELL_SEND_IMPORTS_TO_THE_HUB", "false")
    get_settings.cache_clear()
    _switch("work_from_the_hub", False)

    assert jobs.enabled("hub_sync") is False
    assert "hub_sync" not in _due()


def test_a_desk_that_sends_its_imports_has_a_hub_turn_when_one_waits(on_a_pc):
    """On by default (D235). A minute with nothing to send queues nothing: the turn answered
    *off* then, a warning a minute for a desk doing exactly what it was asked."""
    assert hub_upload.enabled() is True, "the owner's default"
    assert jobs.enabled("hub_sync") is True
    assert "hub_sync" not in _due(), "nothing waits to be sent"

    with session_scope() as session:
        session.add(HubUpload(import_id=1, state=hub_upload.WAITING, phones=["15550001111"]))

    assert "hub_sync" in _due()


def test_a_desk_that_works_from_the_hub_has_its_turn_every_minute(on_a_pc, monkeypatch):
    """Leases are renewed and taken each minute, whether or not anything waits to be sent."""
    monkeypatch.setenv("TGSELL_SEND_IMPORTS_TO_THE_HUB", "false")
    get_settings.cache_clear()
    _switch("work_from_the_hub", True)

    assert "hub_sync" in _due()
