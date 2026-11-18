"""What a request wrote is committed before its answer leaves. Every route, at one door.

**Found twice, two hours apart, on the same new PC.**

The first time it signed a person out (2026-11-17, 19:32 UTC; `lessons.md` §44). A sign-in's
answer left before its transaction was committed, and the browser's next request took a person
it could not see yet for a deleted one. It was mended where it hurt: a sign-in commits before
it makes a session.

The second time it was every import (21:23, 21:29 and 21:40 UTC). A ``POST`` queues the import
and answers with the task's id; the Imports page asks for that task at once; and ``GET
/api/v1/tasks/245`` answered *No task with id 245.* A second later task 245 finished. The row
had been written. It had not been committed: the request's session was a dependency with
``yield``, and the framework runs what follows a ``yield`` after it has sent the response.

Three screens ask for a task the moment they are handed its id — the import run, the selling
selection, the login-code reader — the routes queue one in twenty-four places, and any route may
answer with something the next request will ask about. So it is not a route's to remember.
The request's transaction is finished **before the answer is sent**, by the dependency every
route already takes.

No sleeps and no timing. The app is called the way a server calls it, and the question is
asked at the instant the answer is handed over: *can somebody else read what this request
wrote?*
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json

import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.server.api import deps
from app.server.api.openapi import api_routes
from app.server.infra.db import get_session_factory
from app.server.infra.models import Task
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth

HOST = "127.0.0.1:8765"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    secret_box.lock()
    auth.reset_for_tests()
    yield
    secret_box.lock()
    auth.reset_for_tests()


# ------------------------------------------------------------------ a request, as a server makes it


async def _ask(app, method: str, path: str, *, token: str | None = None, on_message=None):
    """One request, sent the way a server sends it, and everything the app sent back.

    ``on_message`` is called with each message **as the app hands it over** — before this
    side has done anything with it. That is the instant a browser could have the answer, and
    so the instant the next request could be on its way.
    """
    headers = [(b"host", HOST.encode()), (b"x-requested-with", b"tg-sell")]
    if token:
        headers.append((b"cookie", f"{deps.SESSION_COOKIE}={token}".encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8765),
    }
    asked = False

    async def receive():
        nonlocal asked
        if not asked:
            asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()  # a client that stays on the line

    sent: list[dict] = []

    async def send(message) -> None:
        if on_message is not None:
            await on_message(message)
        sent.append(message)

    await app(scope, receive, send)
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body") or b"" for m in sent if m["type"] == "http.response.body")
    return status, body


def _path_of(app, function_name: str) -> str:
    return next(path for path, route in api_routes(app) if route.name == function_name)


def _what_somebody_else_can_read(kind: str) -> int:
    """How many tasks of this kind a *second* connection sees: committed ones, and no others."""
    with get_session_factory()() as other:
        return int(
            other.scalar(select(func.count()).select_from(Task).where(Task.kind == kind)) or 0
        )


# ------------------------------------------------------------------ the fault, as it happened


async def test_a_task_can_be_asked_for_the_moment_its_id_is_handed_over():
    """The Imports page, on 2026-11-17: handed a task's id, it asked for the task, and was
    told there was none. Here the second request is made from inside the first one's answer —
    as early as any browser could make it."""
    ensure_schema()
    app = create_app()
    token = auth.issue_token_for_tests()
    queue_it, ask_for_it = _path_of(app, "run_backup"), _path_of(app, "get_task")
    answers: list[tuple[int, bytes]] = []

    async def the_next_request(message) -> None:
        if message["type"] != "http.response.body" or not message.get("body"):
            return
        task_id = json.loads(message["body"])["id"]
        answers.append(
            await _ask(app, "GET", ask_for_it.replace("{task_id}", str(task_id)), token=token)
        )

    status, _ = await _ask(app, "POST", queue_it, token=token, on_message=the_next_request)

    assert status == 202
    assert len(answers) == 1
    asked_status, asked_body = answers[0]
    assert asked_status == 200, f"the task just handed over was not there: {asked_body[:120]!r}"


async def test_what_a_request_wrote_is_committed_before_the_first_byte_of_its_answer():
    """The same fact without a second request: at the moment the answer begins, a second
    connection can already read the row."""
    ensure_schema()
    app = create_app()
    token = auth.issue_token_for_tests()
    seen: list[int] = []

    async def at_the_first_byte(message) -> None:
        if message["type"] == "http.response.start":
            seen.append(await asyncio.to_thread(_what_somebody_else_can_read, "backup"))

    status, _ = await _ask(
        app, "POST", _path_of(app, "run_backup"), token=token, on_message=at_the_first_byte
    )

    assert status == 202
    assert seen == [1], "the answer left before what it describes was committed"


# ------------------------------------------------------------------ the door itself


def _a_small_app() -> tuple[FastAPI, dict]:
    """Three routes over the app's own door, and what they saw."""
    app = FastAPI()
    saw: dict = {}

    def a_helper(session: Session = Depends(deps.db_session)) -> Session:
        return session

    @app.post("/write")
    def write(
        session: Session = Depends(deps.db_session), helper: Session = Depends(a_helper)
    ) -> dict:
        saw["one_session"] = session is helper
        session.add(Task(kind="written_by_a_test", payload={}))
        return {"ok": True}

    @app.post("/fail")
    def fail(session: Session = Depends(deps.db_session)) -> dict:
        session.add(Task(kind="written_then_failed", payload={}))
        raise RuntimeError("the route failed after it wrote")

    return app, saw


async def test_one_request_has_one_transaction_however_it_is_asked_for():
    """A route and a dependency of that route both ask for the session. They must be handed
    the same one: two would be two transactions, and a request that half happened."""
    ensure_schema()
    app, saw = _a_small_app()

    status, _ = await _ask(app, "POST", "/write")

    assert status == 200
    assert saw["one_session"] is True
    assert _what_somebody_else_can_read("written_by_a_test") == 1


async def test_a_route_that_fails_leaves_nothing_behind():
    """A guard: finishing the transaction earlier must not mean keeping what a failure wrote."""
    ensure_schema()
    app, _ = _a_small_app()

    with pytest.raises(RuntimeError):
        await _ask(app, "POST", "/fail")

    assert _what_somebody_else_can_read("written_then_failed") == 0


async def test_a_commit_that_fails_is_not_answered_with_success(monkeypatch):
    """While the commit ran after the answer, a commit that failed was a ``200`` for something
    that never happened — and nobody was told. Now the failure is the answer."""
    ensure_schema()
    app, _ = _a_small_app()

    def never(self) -> None:
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(Session, "commit", never)
    statuses: list[int] = []

    async def note(message) -> None:
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    with pytest.raises(RuntimeError, match="the disk is full"):
        await _ask(app, "POST", "/write", on_message=note)

    assert statuses in ([], [500]), f"told the caller it worked: {statuses}"
    assert _what_somebody_else_can_read("written_by_a_test") == 0


async def test_in_the_app_itself_a_commit_that_fails_is_answered_in_the_apps_own_words(
    monkeypatch,
):
    """The same, through the whole app and one of its own routes: the caller is told
    *something went wrong*, in the shape every other error has, and no task is left behind.
    Only the request's own transaction is made to fail — nothing else that commits."""
    ensure_schema()
    app = create_app()
    token = auth.issue_token_for_tests()
    real = deps.get_session_factory()

    class _OnAFullDisk(Session):
        def commit(self) -> None:
            raise RuntimeError("the disk is full")

    full_disk = sessionmaker(bind=real.kw["bind"], class_=_OnAFullDisk, expire_on_commit=False)
    monkeypatch.setattr(deps, "get_session_factory", lambda: full_disk)
    sent: list[dict] = []

    async def note(message) -> None:
        sent.append(message)

    # The app answers and then lets the failure go on up to the server, for its log.
    with contextlib.suppress(RuntimeError):
        await _ask(app, "POST", _path_of(app, "run_backup"), token=token, on_message=note)

    statuses = [m["status"] for m in sent if m["type"] == "http.response.start"]
    body = b"".join(m.get("body") or b"" for m in sent if m["type"] == "http.response.body")
    assert statuses == [500], f"told the caller {statuses}"
    assert json.loads(body)["code"] == "internal.error"
    assert b"disk is full" not in body, "what went wrong inside is for the log, not the caller"
    assert _what_somebody_else_can_read("backup") == 0


# ------------------------------------------------------------------ every route


def _generators_in(dependant):
    """Every dependency with a ``yield`` that a route runs, the nested ones included."""
    for inner in getattr(dependant, "dependencies", ()):
        if inspect.isgeneratorfunction(inner.call) or inspect.isasyncgenfunction(inner.call):
            yield inner
        yield from _generators_in(inner)


def test_no_route_holds_a_transaction_open_past_its_answer():
    """**Counted, not assumed** (`lessons.md` §40). Every route the app answers is asked what
    it runs that has a ``yield`` — which is where something can be left to happen after the
    answer — and each must be finished with the route's own function.

    A route that streams from the database while it answers would need the other order, and
    would be named here with its reason. There is none: the four that stream build their whole
    answer first.
    """
    may_outlive_the_answer: dict[str, str] = {}

    ensure_schema()
    routes = list(api_routes(create_app()))
    assert len(routes) > 200, f"the walk saw {len(routes)} routes; the app has some 260"

    late = [
        f"{sorted(route.methods)} {path}: {inner.call.__name__}"
        for path, route in routes
        for inner in _generators_in(route.dependant)
        if inner.scope != "function" and path not in may_outlive_the_answer
    ]
    assert late == [], (
        f"{len(late)} routes finish something after their answer has left, the first of them:\n"
        + "\n".join(late[:5])
    )

    # And the walk was not empty-handed: it is the request's transaction it found, on the
    # routes that take one, and not on none of them.
    with_a_transaction = sum(
        any(inner.call is deps.request_transaction for inner in _generators_in(route.dependant))
        for _path, route in routes
    )
    assert with_a_transaction > 150, (
        f"only {with_a_transaction} routes were seen taking the request's transaction"
    )
