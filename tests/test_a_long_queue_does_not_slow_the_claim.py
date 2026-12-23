"""A queue of forty thousand tasks is claimed from as quickly as a queue of four (D264).

An import of 40,000 numbers leaves 40,000 proofs of sign-in waiting. Every claim read all of
them and sorted them to take the first twenty, and it did so once for each lane on each pass
of the worker: 45 ms a claim and about 0.7 s a pass on the 40,000 of the measurement, with the
database's one write lock held for the whole of it.

The claim now asks each kind of work for its own first twenty, which an index gives in the
order they are wanted. Held here three ways: the twenty are the same twenty in the same order
as the old question's, no claim sorts or reads the queue through, and the index is there.
"""

from __future__ import annotations

import random
import re
from datetime import timedelta

import pytest
from sqlalchemy import case, event, inspect, or_, select, text

from app.server import schema, worker
from app.server.domain.states import Availability, TaskState
from app.server.infra.db import get_engine, session_scope, utcnow
from app.server.infra.models import Account, Task
from app.server.lanes import LANES

INDEX = "ix_tasks_kind_state_next_run"

KINDS = [
    "read_login_code",  # goes first
    "reset_cloud_password",
    "scrub_account",
    "verify_account",
    "reproxy_and_verify",
    "check_proxies",
    "import_path",
    "conversation_scan",
    "backup",
    "a_kind_no_lane_has",
]


def a_queue(count: int, seed: int = 3) -> None:
    """``count`` tasks of every kind and state, due and not, some for numbers told to wait."""
    schema.ensure_schema()
    dice = random.Random(seed)
    now = utcnow()
    with session_scope() as session:
        accounts = []
        for index in range(40):
            phone = f"1666{index:07d}"
            account = Account(
                phone=phone,
                vault_path=f"vault/{phone}",
                availability=Availability.UNVERIFIED,
                # A third are waiting out a flood wait; one wait is already over.
                flood_until=(
                    now + timedelta(hours=1)
                    if index % 3 == 0
                    else now - timedelta(hours=1)
                    if index % 3 == 1
                    else None
                ),
            )
            session.add(account)
            accounts.append(account)
        session.flush()
        states = [TaskState.PENDING] * 6 + [TaskState.LEASED] * 2 + [TaskState.DONE, TaskState.DEAD]
        for _ in range(count):
            state = dice.choice(states)
            leased = state is TaskState.LEASED
            session.add(
                Task(
                    kind=dice.choice(KINDS),
                    payload={},
                    state=state,
                    # Many share one moment, so the order is settled by the id as well.
                    next_run_at=now + timedelta(seconds=dice.choice([-900, -900, -60, -5, 600])),
                    lease_owner="another" if leased else None,
                    lease_until=(
                        now + timedelta(seconds=dice.choice([-30, 240])) if leased else None
                    ),
                    account_id=dice.choice(accounts).id if dice.random() < 0.7 else None,
                )
            )


def the_old_question(session, now, kinds) -> list[int]:
    """The claim's candidates as they were read before D264: everything due, sorted."""
    priority = case(
        *((Task.kind == kind, rank) for kind, rank in worker.CLAIM_RANK.items()),
        else_=max(worker.CLAIM_RANK.values()) + 1,
    )
    stmt = select(Task.id).where(
        Task.state.in_([TaskState.PENDING, TaskState.LEASED]), Task.next_run_at <= now
    )
    if kinds is not None:
        stmt = stmt.where(Task.kind.in_(sorted(kinds)))
    stmt = stmt.where(
        or_(
            Task.account_id.is_(None),
            Task.kind.notin_(sorted(worker.WAITS_OUT_A_FLOOD_WAIT)),
            Task.account_id.notin_(select(Account.id).where(Account.flood_until > now)),
        )
    )
    return list(session.scalars(stmt.order_by(priority, Task.next_run_at, Task.id).limit(20)))


LANE_KINDS = [(lane.name, lane.kinds) for lane in LANES] + [
    ("any kind", None),
    ("two ranks", frozenset({"read_login_code", "verify_account", "scrub_account"})),
    ("nothing queued", frozenset({"hub_lease_renew"})),
]


@pytest.mark.parametrize("kinds", [k for _, k in LANE_KINDS], ids=[n for n, _ in LANE_KINDS])
@pytest.mark.parametrize("seed", [3, 4])
def test_the_claim_reads_the_same_twenty_in_the_same_order(kinds, seed):
    a_queue(900, seed)
    now = utcnow()
    with session_scope() as session:
        expected = the_old_question(session, now, kinds)
        found = [task.id for task in worker._candidates(session, now, kinds)]

    assert found == expected
    if kinds is None:
        assert len(found) == 20  # the queue is long enough to fill the twenty


def test_a_queue_is_drained_in_the_order_it_always_was():
    """Two hundred due tasks, taken one at a time: by rank, then the oldest, then the id."""
    schema.ensure_schema()
    dice = random.Random(9)
    now = utcnow()
    verify = next(lane for lane in LANES if lane.name == "verify")
    kinds = frozenset(verify.kinds | {"read_login_code", "scrub_account"})
    with session_scope() as session:
        for index in range(200):
            phone = f"1555{index:07d}"
            account = Account(
                phone=phone,
                vault_path=f"vault/{phone}",
                availability=Availability.UNVERIFIED,
                flood_until=now + timedelta(hours=1) if index % 9 == 0 else None,
            )
            session.add(account)
            session.flush()
            expired = index % 17 == 0  # a lease whose worker is gone comes back
            session.add(
                Task(
                    kind=dice.choice(sorted(kinds)),
                    payload={},
                    state=TaskState.LEASED if expired else TaskState.PENDING,
                    lease_owner="gone" if expired else None,
                    lease_until=now - timedelta(seconds=30) if expired else None,
                    next_run_at=now - timedelta(seconds=dice.choice([900, 900, 60, 5])),
                    account_id=account.id if index % 5 else None,
                )
            )

    taken: list[int] = []
    with session_scope() as session:
        rank = worker.CLAIM_RANK
        floor = max(rank.values()) + 1
        waiting = set(session.scalars(select(Account.id).where(Account.flood_until > now)))
        expected = [
            task.id
            for task in sorted(
                session.scalars(select(Task)),
                key=lambda task: (rank.get(task.kind, floor), task.next_run_at, task.id),
            )
            if not (task.account_id in waiting and task.kind in worker.WAITS_OUT_A_FLOOD_WAIT)
        ]
        while (task := worker.claim_one(session, "test", kinds=kinds)) is not None:
            taken.append(task.id)
            task.state = TaskState.DONE  # finished at once, so nothing is held
            task.lease_until = None
            session.flush()

    assert taken == expected
    assert 150 < len(taken) < 200  # the numbers told to wait are still waiting


def _how(statement: str, parameters) -> str:
    with get_engine().connect() as connection:
        rows = connection.exec_driver_sql(f"EXPLAIN QUERY PLAN {statement}", parameters).all()
    return "\n".join(str(row[-1]) for row in rows)


class _Flight:
    """What the worker's loop holds when nothing is running."""

    total = 0
    ids: frozenset[int] = frozenset()
    by_lane: dict = {}
    proxies: dict = {}


def test_no_claim_sorts_the_queue_or_reads_it_through():
    a_queue(200)
    asked: list[tuple] = []

    def note(_connection, _cursor, statement, parameters, _context, _many) -> None:
        if "FROM tasks" in statement and statement.lstrip().startswith("SELECT"):
            asked.append((statement, parameters))

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        worker._fill("test", _Flight())
        with session_scope() as session:
            worker.claim_one(session, "test")
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)

    candidates = [(s, p) for s, p in asked if "next_run_at" in s and "ORDER BY" in s]
    assert candidates, "the premise: a claim asks for what is due, in order"
    for statement, parameters in candidates:
        plan = _how(statement, parameters)
        assert f"INDEX {INDEX} (kind=? AND state=? AND next_run_at<?)" in plan, plan
        assert "TEMP B-TREE" not in plan, plan
        # "SCAN tasks" since SQLite 3.36, "SCAN TABLE tasks" before it: either is a failure.
        assert not re.search(r"SCAN (TABLE )?tasks\b", plan), plan
        # Whether a number is waiting is asked of that number, not read out of every account.
        assert not re.search(r"SCAN (TABLE )?accounts\b", plan), plan


#: Every index of this change: its table's model, and the columns it is over.
ADDED = {
    INDEX: (Task, ["kind", "state", "next_run_at"]),
    "ix_tasks_account_kind": (Task, ["account_id", "kind"]),
    "ix_accounts_imported_at": (Account, ["imported_at"]),
    "ix_accounts_availability_imported": (Account, ["availability", "imported_at"]),
}


@pytest.mark.parametrize("name", sorted(ADDED))
def test_the_model_names_the_same_index_as_the_migration(name):
    schema.ensure_schema()
    model, columns = ADDED[name]
    table = model.__table__
    (ours,) = [index for index in table.indexes if index.name == name]
    (made,) = [i for i in inspect(get_engine()).get_indexes(table.name) if i["name"] == name]
    assert [column.name for column in ours.columns] == made["column_names"] == columns


@pytest.mark.every_migration
def test_an_installation_that_is_updated_gets_them_and_can_go_back():
    config = schema.alembic_config()
    schema.run_upgrade(config, "d1a6f3c8b047")
    with get_engine().begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value, updated_at) VALUES ('kept', '1', '2026-12-23')")
        )
    for name, (model, _columns) in ADDED.items():
        assert name not in _indexes(model.__table__.name), name

    schema.run_upgrade(config)
    for name, (model, _columns) in ADDED.items():
        assert name in _indexes(model.__table__.name), name

    from alembic import command

    with get_engine().begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "d1a6f3c8b047")
    for name, (model, _columns) in ADDED.items():
        assert name not in _indexes(model.__table__.name), name
    with get_engine().connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM settings WHERE key = 'kept'")).scalar()


def _indexes(table: str) -> set[str]:
    return {index["name"] for index in inspect(get_engine()).get_indexes(table)}
