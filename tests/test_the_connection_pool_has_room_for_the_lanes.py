"""The database's connection pool is not narrower than the work the lanes can run.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **W7**). The worker's thread
pool is sized from the lanes (**D74**), because lanes configured wide and silently run narrow
is a queue nobody can see. The database pool was left at the library's default: five
connections and ten more on demand. Every task in flight, its heartbeat, every request and
every open tab's live stream take a connection from it, and the lanes alone can be set to
fifty-seven tasks. The sixteenth to ask waits thirty seconds and then fails with a timeout
that names none of this.

The ceiling is raised to cover every lane at its widest, twice over, and the requests beside
them. What is kept open is not: five, as before, so the memory an idle app holds is the same.
And the pool says how full it has been, which is how the review's question — *does this
happen on a real day?* — gets an answer from the machine it happens on.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server.infra import db
from app.server.infra.db import get_engine, get_session_factory, session_scope
from app.server.lanes import LANES
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import app_settings

#: Starlette runs plain routes on anyio's thread pool, forty threads by default.
REQUEST_THREADS = 40
#: The most threads `main._size_worker_threads` will ever give the lanes.
WORKER_THREADS = 128


def _every_lane_at_its_widest() -> int:
    return sum(
        definition.maximum
        if (definition := app_settings.BY_KEY.get(lane.setting)) is not None
        and definition.maximum is not None
        else lane.width
        for lane in LANES
    )


@pytest.fixture
def engine():
    ensure_schema()
    return get_engine()


def test_there_is_room_for_every_lane_at_its_widest(engine) -> None:
    """A task and its heartbeat each take a connection; requests take theirs beside them."""
    limit = db.pool_status()["limit"]

    assert limit >= 2 * _every_lane_at_its_widest() + REQUEST_THREADS
    assert limit >= WORKER_THREADS + REQUEST_THREADS


def test_what_is_kept_open_is_what_it_was(engine) -> None:
    """Each open connection has its own page cache. The ceiling moved; the idle cost did not."""
    assert db.pool_status()["kept_open"] == 5


def test_forty_sessions_can_be_open_at_once(engine) -> None:
    """Four runs, an import, four verifies, their heartbeats and a few tabs. The sixteenth
    used to wait thirty seconds and raise."""
    factory = get_session_factory()
    sessions = [factory() for _ in range(40)]
    try:
        for session in sessions:
            session.connection()  # a session takes its connection at first use
        assert db.pool_status()["in_use"] == 40
    finally:
        for session in sessions:
            session.close()
    assert db.pool_status()["in_use"] == 0


def test_the_pool_remembers_the_most_it_has_carried(engine) -> None:
    before = db.pool_status()["most_in_use"]
    factory = get_session_factory()
    sessions = [factory() for _ in range(before + 3)]
    try:
        for session in sessions:
            session.connection()
    finally:
        for session in sessions:
            session.close()

    status = db.pool_status()
    assert status["in_use"] == 0
    assert status["most_in_use"] == before + 3


def test_the_state_snapshot_says_how_full_the_pool_has_been() -> None:
    """Where a person or a program looks to know whether the ceiling is ever near."""
    ensure_schema()
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    answer = client.get(
        "/api/v1/state", headers={"x-requested-with": "tg-sell", "x-api-key": token}
    )

    assert answer.status_code == 200, answer.text
    pool = answer.json()["work"]["db_pool"]
    assert set(pool) == {"kept_open", "limit", "in_use", "most_in_use"}
    assert pool["limit"] >= 150 and pool["in_use"] >= 1
