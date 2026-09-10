"""Importing a folder and selling a batch are two workflows, and they run at the same time.

The operator's words, on 2026-09-10: *"I need at the same time our system can do both things
— user imports numbers workflow running, also user runs the automatically selling workflow."*

They could not, and it had nothing to do with safety. The worker claimed a **batch**, ran it,
and claimed nothing more until every task in that batch had finished:

* ``import_path`` was not a batchable kind, so while an import ran the loop claimed nothing
  else **at all** — a run pressed during an import never began.
* Reverse the order and it is the same wall from the other side. A ``sell_run`` *was*
  batchable, and it is minutes of buyer conversation, so it held the batch window open and an
  import queued behind it waited for the buyer to stop talking.

So the answer was no in both directions, because the queue had one door. **D74** gives each
kind of work its own lane with its own width, and a full lane stops asking for work — which
is what makes the two overlap, and also what stops four hundred queued verifications hiding
an import behind them.

Every test here drives ``worker.loop`` with fake handlers, because what is being asserted is
the *scheduler's* behaviour: which tasks were in flight at the same moment.
"""

from __future__ import annotations

import asyncio
import itertools
import time
from pathlib import Path

import pytest

from app.server import lanes, worker
from app.server.infra.db import session_scope
from app.server.services import balancer


def register(monkeypatch, kind: str, func) -> None:
    """Register a handler for one test only — ``worker.handler`` has no way back."""
    monkeypatch.setitem(worker._handlers, kind, func)


class Spans:
    """Who ran, and between which two moments. The only measurement these tests make."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, float, float]] = []

    def handler(self, kind: str, hold: float):
        def run(_payload: dict) -> dict:
            began = time.perf_counter()
            time.sleep(hold)
            self.rows.append((kind, began, time.perf_counter()))
            return {"ok": True}

        return run

    def first(self, kind: str) -> tuple[str, float, float] | None:
        return next((row for row in self.rows if row[0] == kind), None)

    def overlapped(self, one: str, other: str) -> bool:
        a, b = self.first(one), self.first(other)
        if a is None or b is None:
            return False
        return a[1] < b[2] and b[1] < a[2]

    def count(self, kind: str) -> int:
        return sum(1 for row in self.rows if row[0] == kind)


async def drive(seconds: float) -> None:
    """Run the real loop for a while, then stop it and wait for it to wind down."""
    stop = asyncio.Event()
    task = asyncio.create_task(worker.loop(stop))
    await asyncio.sleep(seconds)
    stop.set()
    await asyncio.wait_for(task, timeout=15)


@pytest.fixture(autouse=True)
def _forget_pressure():
    """The balancer's feedback is process-global and in memory; a test must not inherit it."""
    balancer.reset()
    yield
    balancer.reset()


# ============================================================ the thing that was asked for


@pytest.mark.asyncio
async def test_an_import_and_a_selling_run_are_in_flight_at_the_same_moment(
    data_dir: Path, monkeypatch
) -> None:
    """The headline, and the whole reason **D74** exists.

    Asserted as *overlap* rather than as elapsed time: a later task began before an earlier
    one ended. Serially that is impossible however fast or slow the machine is, which makes
    this a test about the scheduler and not about the runner it happens to be on.
    """
    spans = Spans()
    register(monkeypatch, "import_path", spans.handler("import_path", 0.4))
    register(monkeypatch, "sell_run", spans.handler("sell_run", 0.4))

    with session_scope() as session:
        worker.enqueue(session, "import_path", {"source_path": "/pretend"})
        worker.enqueue(session, "sell_run", {"buyer": "tg_get2"})

    await drive(1.6)

    assert spans.first("import_path") is not None, f"the import never ran: {spans.rows}"
    assert spans.first("sell_run") is not None, f"the run never ran: {spans.rows}"
    assert spans.overlapped("import_path", "sell_run"), (
        f"the import and the run still took turns: {spans.rows}"
    )


@pytest.mark.asyncio
async def test_the_order_they_were_pressed_in_does_not_decide_it(
    data_dir: Path, monkeypatch
) -> None:
    """Both directions, because the old failure was direction-dependent and that is exactly
    the sort of thing that is fixed in one direction and quietly left in the other."""
    spans = Spans()
    register(monkeypatch, "import_path", spans.handler("import_path", 0.4))
    register(monkeypatch, "sell_run", spans.handler("sell_run", 0.4))

    with session_scope() as session:
        # The run first this time, and a hand-sale watch beside it — a third workflow.
        worker.enqueue(session, "sell_run", {"buyer": "tg_get2"})
        worker.enqueue(session, "import_path", {"source_path": "/pretend"})

    await drive(1.6)

    assert spans.overlapped("sell_run", "import_path"), (
        f"pressing Sell first put the import back behind it: {spans.rows}"
    )


@pytest.mark.asyncio
async def test_a_full_lane_does_not_hide_another_lane_behind_it(
    data_dir: Path, monkeypatch
) -> None:
    """The import that waits behind four hundred verifications is the ordinary case.

    A fresh delivery queues one proof of sign-in per account, all of them ahead of anything
    pressed afterwards. Under one queue that is a wall: the import (or the run) is claimed
    when its turn comes, and its turn is four hundred network round trips away.

    Under lanes it is not an ordering problem at all. Once the verify lane is full it
    contributes **no kinds** to the claim, so its backlog is invisible — the import is not
    prioritised past it, it is simply never in the same queue.
    """
    spans = Spans()
    register(monkeypatch, "verify_account", spans.handler("verify_account", 0.6))
    register(monkeypatch, "import_path", spans.handler("import_path", 0.1))

    with session_scope() as session:
        for index in range(40):
            worker.enqueue(session, "verify_account", {"phone": f"38000000{index:04d}"})
        # Queued last, behind every one of them.
        worker.enqueue(session, "import_path", {"source_path": "/pretend"})

    await drive(1.2)

    assert spans.first("import_path") is not None, (
        f"the import waited behind the verify backlog again: ran {spans.rows}"
    )
    # And the verify lane really was saturated while that happened, or this proves nothing.
    assert spans.count("verify_account") >= 4, f"the lane was not busy: {spans.rows}"


@pytest.mark.asyncio
async def test_a_finished_slot_is_refilled_without_waiting_for_its_neighbours(
    data_dir: Path, monkeypatch
) -> None:
    """``gather`` waited for the whole batch; ``FIRST_COMPLETED`` waits for one task.

    Three verifications finishing in a moment used to leave three idle slots until the
    fourth one's forty-five-second timeout expired. Here: four slots, one slow task and
    several quick ones, and more quick ones must get through than there were free slots.
    """
    spans = Spans()

    def mixed(payload: dict) -> dict:
        return spans.handler("verify_account", 1.0 if payload.get("slow") else 0.05)(payload)

    register(monkeypatch, "verify_account", mixed)

    with session_scope() as session:
        worker.enqueue(session, "verify_account", {"slow": True, "phone": "1"})
        for index in range(12):
            worker.enqueue(session, "verify_account", {"phone": f"3800000{index:04d}"})

    await drive(0.9)

    quick = [row for row in spans.rows if row[2] - row[1] < 0.5]
    # Four slots, one of them held by the slow task for the whole window: three usable slots
    # at ~0.05s each over ~0.9s is far more than the three a batch would have allowed.
    assert len(quick) > 4, (
        f"slots were not refilled until the batch drained — only {len(quick)} quick tasks ran"
    )


# ============================================================ what still runs alone


@pytest.mark.asyncio
async def test_a_backup_waits_for_the_lanes_to_empty_and_then_has_the_machine(
    data_dir: Path, monkeypatch
) -> None:
    """One thing must still be able to stop the world, and it is the one that copies it.

    A snapshot taken while another task is writing a session file is a corrupt snapshot. So
    the exclusive lane is a *drain*: new work stops being admitted, the lanes empty, and only
    then does the backup start — which is a stronger guarantee than "runs alone" ever was,
    because on a busy installation "wait for a gap" means waiting for ever.
    """
    spans = Spans()
    register(monkeypatch, "sell_run", spans.handler("sell_run", 0.4))
    register(monkeypatch, "verify_account", spans.handler("verify_account", 0.15))
    register(monkeypatch, "backup", spans.handler("backup", 0.2))

    with session_scope() as session:
        worker.enqueue(session, "sell_run", {"buyer": "tg_get2"})
        for index in range(6):
            worker.enqueue(session, "verify_account", {"phone": f"3800000{index:04d}"})
        worker.enqueue(session, "backup", {})

    await drive(2.0)

    backup = spans.first("backup")
    assert backup is not None, f"the backup never got its turn: {spans.rows}"
    _kind, began, ended = backup
    overlapping = [
        row for row in spans.rows if row[0] != "backup" and row[1] < ended and began < row[2]
    ]
    assert not overlapping, f"something ran while the backup was copying the data: {overlapping}"


@pytest.mark.asyncio
async def test_the_lanes_that_run_one_at_a_time_still_do(data_dir: Path, monkeypatch) -> None:
    """Widening the queue must not widen the reconcilers, which rewrite the ledger."""
    spans = Spans()
    register(monkeypatch, "reconcile_all", spans.handler("reconcile_all", 0.12))
    register(monkeypatch, "reconcile_buyer", spans.handler("reconcile_buyer", 0.12))

    with session_scope() as session:
        for index in range(4):
            worker.enqueue(session, "reconcile_buyer", {"buyer": f"b{index}"})
        worker.enqueue(session, "reconcile_all", {})

    await drive(1.2)

    ledger = sorted(
        (row for row in spans.rows if row[0].startswith("reconcile")), key=lambda row: row[1]
    )
    assert len(ledger) >= 3, f"not enough ran to prove anything: {spans.rows}"
    for earlier, later in itertools.pairwise(ledger):
        assert later[1] >= earlier[2], f"two ledger passes overlapped: {earlier} and {later}"


# ============================================================ the lane table itself


def test_every_kind_of_work_has_a_lane() -> None:
    """A kind with no lane falls to the cautious default and runs alone for ever, silently.

    That is a reasonable *fallback* and a terrible thing to discover six months later, so the
    lane table and the handler table are asserted equal. Adding a handler without a lane is a
    failure here, which is the cheapest place for it to be.
    """
    import app.server.worker  # noqa: F401  (registers every handler on import)

    handlers = set(worker._handlers)
    named = lanes.named_kinds()
    assert not (handlers - named), f"these task kinds have no lane: {sorted(handlers - named)}"
    assert not (named - handlers), (
        f"these lanes name work nobody handles: {sorted(named - handlers)}"
    )


def test_the_kinds_that_must_run_alone_are_still_alone() -> None:
    """The list §148 wrote by hand, now a property of the lane each kind sits in."""
    for kind in ("import_path", "reconcile_all", "backup", "purge_sessions"):
        assert kind not in worker.PARALLEL_KINDS, f"{kind} must never share a worker"
    for kind in ("verify_account", "sell_run", "read_login_code"):
        assert kind in worker.PARALLEL_KINDS, f"{kind} is meant to run beside its neighbours"


def test_the_panel_can_tell_a_jam_from_a_quiet_afternoon(client, data_dir: Path) -> None:
    """``GET /lanes`` — one request for the whole panel, and the three counts kept apart.

    The distinction this endpoint exists for: *queued* (due now, waiting for a slot) is not
    *scheduled_later* (a deferred retry, a flood wait being sat out). A lane with fifty of the
    second is idle **correctly**, and a panel that added them together would report a jam that
    is not there — which is the single thing that would make an operator stop trusting it.
    """
    from datetime import timedelta

    from app.server.infra.db import utcnow
    from tests.conftest import TEST_PASSPHRASE

    headers = {"X-Requested-With": "tg-sell"}
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=headers)

    with session_scope() as session:
        worker.enqueue(session, "import_path", {"source_path": "/pretend"})
        for index in range(3):
            worker.enqueue(session, "verify_account", {"phone": f"3800000{index:04d}"})
        # Not due yet: what a flood wait or a busy account leaves behind.
        later = worker.enqueue(session, "verify_account", {"phone": "380000009999"})
        later.next_run_at = utcnow() + timedelta(minutes=5)

    body = client.get("/api/v1/lanes").json()
    lanes_by_name = {row["name"]: row for row in body["lanes"]}
    assert set(lanes_by_name) == {lane.name for lane in lanes.LANES}, "every lane, every time"

    assert lanes_by_name["import"]["queued"] == 1
    assert lanes_by_name["verify"]["queued"] == 3
    assert lanes_by_name["verify"]["scheduled_later"] == 1, (
        "work that is deliberately not due yet must not read as a backlog"
    )
    assert lanes_by_name["verify"]["configured"] == 4
    assert lanes_by_name["sync"]["queued"] == 0

    # Every lane carries what the panel needs to explain itself without a second request.
    for row in body["lanes"]:
        assert row["label"] and row["description"] and row["setting"]
        assert row["width"] <= row["configured"]
    assert lanes_by_name["exclusive"]["exclusive"] is True

    # And the sell lane's real bound, which is not a width at all. On an installation with no
    # connected account the note has to say *that* — an earlier cut composed the busy sentence
    # unconditionally and reported "all 0 connected accounts are mid-run", which is a true
    # number in a claim that means nothing.
    sellers = body["sellers"]
    assert (sellers["connected"], sellers["free"], sellers["busy"]) == (0, 0, 0)
    assert "connect one" in sellers["note"].lower(), sellers["note"]
    assert "mid-run" not in sellers["note"]


def test_a_width_the_operator_set_is_the_width_the_lane_uses(data_dir: Path) -> None:
    """Site Settings outranks `.env` for a lane exactly as it does for everything else."""
    from app.server.services import app_settings

    verify = lanes.BY_NAME["verify"]
    assert lanes.configured_width(verify) == 4
    with session_scope() as session:
        app_settings.set_value(session, "verify_concurrency", 7, actor="tester")
    assert lanes.configured_width(verify) == 7, "the database did not outrank the environment"

    # And the exclusive lane, which has no Site Settings key, still resolves rather than
    # falling over — it reads `.env` and the code's default like any other configuration.
    assert lanes.configured_width(lanes.BY_NAME["exclusive"]) == 1
