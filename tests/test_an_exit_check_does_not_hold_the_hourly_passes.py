"""A check of tens of thousands of exits does not keep the hourly passes waiting.

*Check exits* on 40,000 is eighty tasks of 500 (D264), and they were *Housekeeping*'s, a lane one
wide: the pass that puts a waiting account back on sale, the hub's handoff and the reconcilers all
stood behind the last of them, for hours (``todo.md`` §50). The check has its own lane now.
"""

from __future__ import annotations

from app.server import lanes, worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Task
from app.server.lanes import lane_of
from app.server.schema import ensure_schema


def test_a_pass_is_taken_while_the_exits_are_checked() -> None:
    ensure_schema()
    with session_scope() as session:
        for _part in range(3):
            session.add(Task(kind="check_proxies", payload={}, state=TaskState.PENDING))
        session.flush()
        session.add(Task(kind="possession_sweep", payload={}, state=TaskState.PENDING))
    one_part_is_running = worker._InFlight(
        by_lane={lane_of("check_proxies").name: {"check_proxies": 1}},
        proxies={},
        total=1,
        ids=frozenset({99}),
    )

    taken = [task.kind for task in worker._fill("tester", one_part_is_running)]

    assert taken == ["possession_sweep"], "and no second part beside the first"


def test_the_ledgers_own_work_stays_one_at_a_time() -> None:
    """The reconcilers rewrite the ledger: only the exit check left their lane."""
    assert lane_of("check_proxies").kinds == {"check_proxies"}
    assert lanes.BY_NAME["maintenance"].width == 1
    assert {"reconcile_buyer", "reconcile_all", "buyer_stats"} <= lanes.BY_NAME["maintenance"].kinds
