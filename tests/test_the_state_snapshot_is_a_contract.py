"""`GET /api/v1/state` is a contract a program can hold the app to.

Review §7, item 1 (`docs/REVIEW-2026-11-11.md`), the first piece of *the base for programs*.
The snapshot answered (W3) but promised nothing: no version to tell a changed shape by, no
schema in the API document, nothing about what is asking for a person, and no way to tell
*the queue is moving* from *the queue is stuck* without a second request.

So: a `schema_version`; the same notices the bell shows; how long the oldest piece of queued
work has been waiting; and a schema in the OpenAPI document that says all of it — with a
check that nothing the route builds is dropped on the way out.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.server.domain.states import TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Task
from app.server.main import create_app
from app.server.schema import ensure_schema

LOCAL = {"x-requested-with": "tg-sell"}


@pytest.fixture
def app():
    ensure_schema()
    return create_app()


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:8765")


@pytest.fixture
def reader() -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token
    return {**LOCAL, "x-api-key": token}


def _state(client, reader) -> dict:
    answer = client.get("/api/v1/state", headers=reader)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _a_task(kind: str, state: TaskState, *, due: timedelta) -> None:
    """`due` is how long ago it became due; negative is still in the future."""
    with session_scope() as session:
        session.add(Task(kind=kind, payload={}, state=state, next_run_at=utcnow() - due))


def test_it_says_which_version_of_itself_it_is(client, reader) -> None:
    assert _state(client, reader)["schema_version"] == 1


def test_it_lists_what_is_asking_for_a_person(client, reader) -> None:
    """The bell's own list, so a program reads what a person would. (An installation with
    nothing in it is already asking for something: it has no backup.)"""
    assert "dead_tasks" not in [n["key"] for n in _state(client, reader)["notices"]]
    _a_task("verify_account", TaskState.DEAD, due=timedelta(minutes=5))

    notices = _state(client, reader)["notices"]
    bell = client.get("/api/v1/notifications", headers=reader).json()

    assert [notice["key"] for notice in notices] == [notice["key"] for notice in bell]
    (gave_up,) = [notice for notice in notices if notice["key"] == "dead_tasks"]
    assert set(gave_up) >= {"key", "severity", "title", "detail", "to", "count"}
    assert gave_up["count"] == 1 and gave_up["to"]


def test_nothing_queued_has_no_age(client, reader) -> None:
    assert _state(client, reader)["work"]["oldest_queued_seconds"] is None


def test_the_oldest_queued_work_has_an_age(client, reader) -> None:
    """Three minutes is a queue that is stuck. Nothing else in the document says so."""
    _a_task("verify_account", TaskState.PENDING, due=timedelta(seconds=30))
    _a_task("verify_account", TaskState.PENDING, due=timedelta(minutes=3))

    age = _state(client, reader)["work"]["oldest_queued_seconds"]

    assert 175 <= age <= 190


def test_work_set_for_later_is_not_waiting(client, reader) -> None:
    """A retry backing off, a price pass due on the hour: on time, not stuck."""
    _a_task("verify_account", TaskState.PENDING, due=-timedelta(hours=1))
    _a_task("import_path", TaskState.LEASED, due=timedelta(hours=2))

    assert _state(client, reader)["work"]["oldest_queued_seconds"] is None


def test_the_api_document_describes_it(app) -> None:
    """A program reads the schema before it reads the answer."""
    document = app.openapi()
    answer = document["paths"]["/api/v1/state"]["get"]["responses"]["200"]
    schema = answer["content"]["application/json"]["schema"]
    name = schema["$ref"].rsplit("/", 1)[-1]
    described = document["components"]["schemas"][name]["properties"]

    assert set(described) >= {
        "schema_version",
        "version",
        "posture",
        "stock",
        "ledger",
        "work",
        "notices",
        "consistency",
        "size",
        "durability",
    }


def _keys(value, at: str = "") -> set[str]:
    """Every key in a nested answer, as a path. Lists are described by their first item, and
    the open-ended maps (counts by state, rows by table) by their own name only."""
    open_ended = {"by_availability", "by_disposition", "tasks_by_state", "rows"}
    if isinstance(value, dict):
        found = set()
        for key, inner in value.items():
            path = f"{at}.{key}" if at else key
            found.add(path)
            if key not in open_ended:
                found |= _keys(inner, path)
        return found
    if isinstance(value, list) and value:
        return _keys(value[0], at + "[]")
    return set()


def test_nothing_the_route_builds_is_dropped_on_the_way_out(client, reader) -> None:
    """A response model drops what it does not declare, without a word. A key added to the
    route and not to the model would be a fact the app computes and nobody receives."""
    from app.server.api.routes.health import system_state

    _a_task("verify_account", TaskState.DEAD, due=timedelta(minutes=5))
    _a_task("verify_account", TaskState.DONE, due=timedelta(minutes=5))
    with session_scope() as session:
        built = system_state(session=session, _="test")

    sent = _state(client, reader)

    assert _keys(built) - _keys(sent) == set()
