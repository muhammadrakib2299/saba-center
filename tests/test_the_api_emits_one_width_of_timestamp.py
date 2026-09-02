"""The fixed-width rule, enforced where the serialising actually happens.

`main.FixedWidthJSONResponse` was written to guarantee that every timestamp this API emits is
the same width, so the strings sort chronologically. It never fired. FastAPI serialises a
route's return value **through its response model** before any response class is reached, so
what arrives at `render` is already a dict of strings and its `custom_encoder` has nothing
left to convert. Nearly every endpoint declares a `response_model`.

So the rule was enforced nowhere, and the exact failure it was written for was live the whole
time:

    GET /tasks/1  ->  {"at":"2026-09-02T01:01:40Z"}          <- whole second, fraction gone
    GET /tasks/2  ->  {"at":"2026-09-02T01:01:40.002000Z"}   <- its neighbour, microseconds

``'.'`` is 0x2E and ``'Z'`` is 0x5A, so the *earlier* value sorts *after* the later one, and
``/audit`` is ordered newest first. That is the CI failure `test_timestamps_sort_as_text`
documents; its own end-to-end case passes because it renders a plain dict, which is the one
shape that never reaches a response model.

Found on 2026-09-02 by a test comparing a timestamp just written with the same value read
back and finding they differed.
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel

from app.server.api import schemas
from app.server.domain.states import TaskState
from app.server.infra.db import iso_millis, session_scope
from app.server.infra.models import Task

WHOLE_SECOND = datetime(2026, 9, 2, 1, 1, 40, 0, tzinfo=UTC)
TWO_MILLIS = datetime(2026, 9, 2, 1, 1, 40, 2000, tzinfo=UTC)
WIDTH = len("2026-09-02T01:01:40.000Z")


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock",
        json={"passphrase": "test-passphrase-123"},
        headers={"X-Requested-With": "tg-sell"},
    )
    assert response.status_code == 200


# --- every model, not just the ones somebody remembered ---------------------------------


def _models() -> list[type[BaseModel]]:
    return [
        obj
        for _name, obj in inspect.getmembers(schemas, inspect.isclass)
        if issubclass(obj, BaseModel)
        and obj is not BaseModel
        and obj.__module__ == schemas.__name__
    ]


def test_there_are_models_to_check() -> None:
    """The sweep below is worthless if it enumerates nothing."""
    assert len(_models()) > 30


@pytest.mark.parametrize("model", _models(), ids=lambda m: m.__name__)
def test_no_response_model_declares_a_bare_datetime(model: type[BaseModel]) -> None:
    """A bare ``datetime`` field is one Pydantic will spell its own way.

    This is the guard that makes the fix hold: a field added next month gets the same
    treatment without anybody having to remember, because this test fails if it does not.
    """
    for name, field in model.model_fields.items():
        rendered = str(field.annotation)
        if "datetime" not in rendered or "timedelta" in rendered:
            continue
        # A plain `Utc` field carries the serializer in its metadata; a `Utc | None` field
        # carries it inside the annotation, because the Annotated sits within the Union.
        carried = "PlainSerializer" in rendered or "PlainSerializer" in str(field.metadata)
        assert carried, (
            f"{model.__name__}.{name} is a bare datetime; declare it as `Utc` so it is "
            "emitted in the one width"
        )


# --- the pair that sorts backwards ------------------------------------------------------


def test_a_whole_second_keeps_its_fraction_through_a_response_model(data_dir, client) -> None:
    """The bug, end to end through a real endpoint rather than a hand-built dict."""
    _unlock(client)
    with session_scope() as session:
        for moment in (WHOLE_SECOND, TWO_MILLIS):
            session.add(
                Task(
                    kind="backup",
                    payload={},
                    state=TaskState.DONE,
                    created_at=moment,
                    updated_at=moment,
                )
            )

    earlier = client.get("/api/v1/tasks/1").json()["created_at"]
    later = client.get("/api/v1/tasks/2").json()["created_at"]

    assert earlier == "2026-09-02T01:01:40.000Z", "the zero fraction must survive"
    assert later == "2026-09-02T01:01:40.002Z"
    assert earlier < later, "text order must follow time order"


def test_every_timestamp_in_a_real_response_is_the_same_width(data_dir, client) -> None:
    _unlock(client)
    with session_scope() as session:
        session.add(
            Task(
                kind="backup",
                payload={},
                state=TaskState.DONE,
                created_at=WHOLE_SECOND,
                updated_at=TWO_MILLIS,
            )
        )

    body = client.get("/api/v1/tasks/1").json()
    stamps = [body["created_at"], body["updated_at"]]

    assert all(len(text) == WIDTH for text in stamps), stamps
    assert all(text.endswith("Z") for text in stamps), "never +00:00"


def test_the_wire_and_the_database_agree_exactly(data_dir, client) -> None:
    """One formatter, so the string stored and the string emitted are the same string."""
    _unlock(client)
    with session_scope() as session:
        session.add(
            Task(
                kind="backup",
                payload={},
                state=TaskState.DONE,
                created_at=TWO_MILLIS,
                updated_at=TWO_MILLIS,
            )
        )

    emitted = client.get("/api/v1/tasks/1").json()["created_at"]

    import sqlite3

    con = sqlite3.connect(str(data_dir / "app.db"))
    stored = con.execute("select created_at from tasks where id = 1").fetchone()[0]
    con.close()

    assert emitted == stored == iso_millis(TWO_MILLIS)


def test_a_run_of_moments_across_a_second_boundary_sorts(data_dir, client) -> None:
    """The arrangement that broke: a sequence straddling the round second."""
    _unlock(client)
    base = WHOLE_SECOND - timedelta(milliseconds=2)
    with session_scope() as session:
        for step in range(5):
            session.add(
                Task(
                    kind="backup",
                    payload={},
                    state=TaskState.DONE,
                    created_at=base + timedelta(milliseconds=step),
                    updated_at=base + timedelta(milliseconds=step),
                )
            )

    stamps = [client.get(f"/api/v1/tasks/{i}").json()["created_at"] for i in range(1, 6)]

    assert stamps == sorted(stamps), stamps
    assert any(text.endswith(".000Z") for text in stamps), "the boundary must be included"


# --- the two things the alias must not break --------------------------------------------


def test_a_python_caller_still_gets_a_datetime(data_dir) -> None:
    """``when_used="json"`` — ``model_dump()`` is for Python, and must stay typed."""
    out = schemas.TaskOut(
        id=1,
        kind="backup",
        state="done",
        attempts=0,
        last_error=None,
        result=None,
        created_at=TWO_MILLIS,
        updated_at=TWO_MILLIS,
    )
    assert isinstance(out.model_dump()["created_at"], datetime)
    assert out.model_dump(mode="json")["created_at"] == "2026-09-02T01:01:40.002Z"


def test_a_null_timestamp_stays_null(data_dir, client) -> None:
    """The serializer must not turn an absent moment into a string."""
    _unlock(client)
    with session_scope() as session:
        session.add(Task(kind="backup", payload={}, state=TaskState.DONE))

    assert client.get("/api/v1/tasks/1").json()["acknowledged_at"] is None
