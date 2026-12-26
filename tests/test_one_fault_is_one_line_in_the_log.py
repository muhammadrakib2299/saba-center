"""One thing that went wrong is one line in the log, and a thing that was dealt with is none.

Two seen in the owner's log on 2026-12-25 (``todo.md`` §52, 10, and ``bugs.md`` of the day after).

* One *database is locked* gave 22 lines of ``jobs.due_failed`` in one second. The pass over the
  jobs went on with a session that the first failure had already broken, so every job after it
  failed too, about something else.
* A line that dropped while it was being opened left *Future exception was never retrieved*.
  Telethon keeps the reason in a future of its own, for a caller that waits on it, and nobody
  here does. The drop itself had been read and answered.
"""

from __future__ import annotations

import asyncio
import gc
from collections import defaultdict

import pytest
from sqlalchemy.exc import OperationalError

from app.server import jobs
from app.server.infra.db import session_scope
from app.server.infra.telegram.telethon_gateway import _close_quietly
from app.server.schema import ensure_schema


@pytest.fixture
def said(monkeypatch):
    lines: list[str] = []
    monkeypatch.setattr(jobs.log, "error", lambda event, **_: lines.append(event))
    return lines


def test_a_locked_database_ends_the_pass(monkeypatch, said):
    ensure_schema()
    asked: list[str] = []

    def locked(_session, kind):
        asked.append(kind)
        raise OperationalError("SELECT 1", {}, Exception("database is locked"))

    monkeypatch.setattr(jobs, "get_last_run", locked)
    with session_scope() as session, pytest.raises(OperationalError):
        jobs.due(session)
    assert len(asked) == 1
    assert said == []  # the worker's own loop says it, once


def test_one_jobs_bad_switch_still_takes_only_its_own_turn(monkeypatch, said):
    ensure_schema()
    first = jobs.JOBS[0].kind
    enabled = jobs.enabled

    def switch(kind):
        if kind == first:
            raise ValueError("neither true nor false")
        return enabled(kind)

    monkeypatch.setattr(jobs, "enabled", switch)
    with session_scope() as session:
        assert jobs.due(session)
    assert said == ["jobs.due_failed"]


def test_a_line_that_dropped_while_it_opened_leaves_nothing_behind():
    from telethon.network import MTProtoSender

    unhandled: list[dict] = []

    class _Client:
        """A client whose connection has just been lost, as Telethon leaves it."""

        def __init__(self) -> None:
            import logging

            self._sender = MTProtoSender(
                None, loggers=defaultdict(lambda: logging.getLogger("telethon"))
            )
            lost = asyncio.get_running_loop().create_future()
            lost.set_exception(ConnectionError("Server closed the connection"))
            self._sender._MTProtoSender__disconnected = lost

        async def disconnect(self) -> None:
            return None

    async def open_and_lose() -> None:
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, context: unhandled.append(context)
        )
        await _close_quietly(_Client())
        gc.collect()
        await asyncio.sleep(0)

    asyncio.run(open_and_lose())
    gc.collect()
    assert unhandled == []
